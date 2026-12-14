import os
import sys
import json
import re
import time
import requests
import subprocess
import concurrent.futures
import feedparser
from bs4 import BeautifulSoup
from typing import Optional, Set, List, Dict
from dotenv import load_dotenv
from google import genai
from google.genai.types import HttpOptions, HttpRetryOptions
from pydantic import BaseModel

# Windows-Kompatibilitaet: UTF-8 fuer umgeleitete stdout/stderr erzwingen (verhindert cp1252-Crashes)
for _stream in (sys.stdout, sys.stderr):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

try:
    from harness.llm import generate_json, get_provider
except ImportError:
    from llm import generate_json, get_provider

try:
    from harness.check_links import cleanup_dead_drafts
    from harness.matcher import SKILLS_CATALOG, extract_skills, is_agency_posting, pre_filter_job
    from harness.paths import get_env_path, get_profile_path, get_sources_path, get_state_file
    from harness.privacy_guard import PiiVault
    from harness.skill_discovery import discover_missing_skills_from_jobs
except ImportError:
    from check_links import cleanup_dead_drafts
    from matcher import SKILLS_CATALOG, extract_skills, is_agency_posting, pre_filter_job
    from paths import get_env_path, get_profile_path, get_sources_path, get_state_file
    from privacy_guard import PiiVault
    from skill_discovery import discover_missing_skills_from_jobs

# 1. Pfade & Konfiguration
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ENV_PATH = get_env_path()
CONFIG_PATH = get_sources_path()
SEEN_JOBS_FILE = get_state_file("seen_jobs.json")
WEB_PROFILES_FILE = get_state_file("web_profiles.json")
TRACKER_API_BASE = (
    os.getenv("CAAT_API_URL")
    or f"http://127.0.0.1:{os.getenv('CAAT_PORT') or os.getenv('PORT') or '8000'}"
).rstrip("/")

load_dotenv(ENV_PATH)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:130.0) Gecko/20100101 Firefox/130.0",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "de,en-US;q=0.7,en;q=0.3"
}

def _build_client(api_key: Optional[str] = None):
    key = (api_key if api_key is not None else (os.getenv("GEMINI_API_KEY") or "")).strip()
    if not key:
        return None
    return genai.Client(
        api_key=key,
        http_options=HttpOptions(
            timeout=25000,
            retry_options=HttpRetryOptions(attempts=2)
        )
    )


def _get_client():
    global client
    if get_provider() != "gemini":
        return client
    if client is None:
        client = _build_client()
    if client is None and not (os.getenv("LLM_API_KEY") or "").strip():
        raise ValueError("GEMINI_API_KEY is not set.")
    return client


# Schneller Client mit 25s Deadline & 3-Modell-Fallback-Kaskade gegen 503/Hänger
client = _build_client()
CANDIDATE_MODELS = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash"]

# 2. Pydantic-Schema für die LLM-Auswertung
class JobEvaluation(BaseModel):
    is_match: bool
    company: str
    position: str
    job_type: str                   # z.B. "IT-Werkstudent", "Data-Werkstudent", "Sonstige"
    hourly_wage: Optional[float]    # z.B. 18.5 (nur falls im Text explizit genannt, sonst None)
    estimated_wage: Optional[str]   # z.B. "17–20 €/h (Marktüblich Tech Berlin)"
    hours_per_week: Optional[str]   # z.B. "10–20" oder "15" oder "20"
    location: Optional[str]         # z.B. "Berlin" oder "Remote"
    reason: str                     # Begründung der Kriterienprüfung


class BatchJobEvaluationItem(JobEvaluation):
    idx: int                        # 0-basierter Index der Stelle im Batch


class BatchJobEvaluationResponse(BaseModel):
    results: List[BatchJobEvaluationItem]

# 3. Hilfsfunktionen: Normalisierung & Persistenter Seen-Cache
def normalize_text(text: str) -> str:
    """Normalisiert Strings (Kleinschreibung, Sonderzeichen entfernen) für Signaturvergleich"""
    if not text:
        return ""
    text = text.lower()
    text = re.sub(r"[^a-z0-9äöüß]", "", text)
    return text

def create_job_signature(company: str, position: str) -> str:
    """Erstellt einen eindeutigen Fingerabdruck aus Firma + Rolle gegen Portal-Duplikate"""
    c = normalize_text(company)
    p = normalize_text(position)
    return f"{c}::{p}"

def normalize_job_type(raw_type: str, position: str = "") -> str:
    """Mappt freie LLM-Strings und Rollen exakt auf das SQLite/FastAPI Enum."""
    text = f"{raw_type or ''} {position or ''}".lower()
    if "mini" in text:
        return "Standard-Minijob"

    is_student_role = any(
        k in text for k in ("werkstudent", "working student", "student", "hiwi", "aushilfe", "praktik")
    )
    tech_keywords = [
        "it-", "it ", " it", "software", "data", "daten", "develop", "entwickl", "tech", "web",
        "cloud", "qa", "support", "engineer", "helpdesk", "code", "admin", "ai", "ki",
        "comput", "robot", "network", "system", "programm", "informatik"
    ]
    if is_student_role:
        if any(k in text for k in tech_keywords):
            return "IT-Werkstudent"
        return "Werkstudent (Non-IT)"

    # Vollzeit-/Fachkraft-Rollen (z.B. Marketing, Pflege, BWL, auch mit "Digital"/"CRM") niemals als IT-Werkstudent einstufen
    return "Sonstige"

def load_seen_cache() -> dict:
    """Lädt bereits geprüfte URLs und Signaturen aus seen_jobs.json"""
    if os.path.exists(SEEN_JOBS_FILE):
        try:
            with open(SEEN_JOBS_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"urls": [], "signatures": []}

def save_seen_cache(seen_data: dict):
    """Speichert den Seen-Cache dauerhaft ab"""
    with open(SEEN_JOBS_FILE, "w", encoding="utf-8") as f:
        json.dump(seen_data, f, indent=2, ensure_ascii=False)

def load_config() -> dict:
    """Lädt die Plattform- und Kriterien-Konfiguration aus sources_config.json"""
    default_config = {
        "settings": {
            "min_hourly_wage": 16.5,
            "target_roles": "Sachbearbeitung, Projektmanagement, Softwareentwicklung, Marketing, Fachkraft",
            "forbidden_fields": "Germanistik, Jura, Medizin, Pflege, Call Center, Telesales, Rezeption",
            "location": "Deutschlandweit"
        },
        "platforms": []
    }
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"[WARN] Konnte sources_config.json nicht lesen: {e}. Verwende Defaults.")
    return default_config

def load_profile() -> dict:
    """Lädt Profilangaben aus profile.json (Fallback: profile.example.json)."""
    candidates = []
    if os.getenv("JOB_TRACKER_DATA_DIR"):
        candidates.append(get_profile_path())
    candidates.extend([os.path.join(BASE_DIR, "profile.json"), os.path.join(BASE_DIR, "profile.example.json")])
    for p in candidates:
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
    return {}


# 4. LLM-Bewertungsfunktion mit Fallback-Kaskade & scharfem Informatik-Filter
def _is_student_search(settings: dict, profile: dict) -> bool:
    roles_low = (settings.get("target_roles") or "").lower()
    if any(k in roles_low for k in ("vollzeit", "full-time", "fulltime", "festanstellung", "fachkraft", "berufserfahren", "senior")):
        return False
    if (profile.get("semester") or "").strip():
        return True
    return any(k in roles_low for k in ("werkstudent", "working student", "praktik", "student", "hiwi", "minijob"))


def _build_eval_criteria(settings: dict, profile: dict) -> str:
    candidate_name = profile.get("first_name") or "den Kandidaten"
    degree = (profile.get("degree") or "").strip() or "Berufseinsteiger / Fachkraft"
    university = (profile.get("university") or "").strip()
    edu_line = f"{degree} ({university})" if university else degree

    min_wage = settings.get("min_hourly_wage", 16.5)
    target_roles = (settings.get("target_roles") or "").strip() or "Werkstudent, Praktikum, Einstiegsposition"
    forbidden = (settings.get("forbidden_fields") or "").strip() or "Call Center, Telesales, unbezahlte Praktika"
    location = (settings.get("location") or "").strip() or "Deutschland oder Remote"

    student_mode = _is_student_search(settings, profile)
    semester_info = (profile.get("semester") or "").strip()
    allow_dual = any(k in target_roles.lower() for k in ("dual", "ausbildung"))

    time_model = (
        "Werkstudent (10–20h/Woche), Praktikum oder flexible studentische Nebentätigkeit"
        if student_mode
        else "Passendes Arbeitszeitmodell (Vollzeit, Teilzeit oder flexibel laut Ausschreibung)"
    )
    senior_rule = (
        "\n    4. Vollzeit- oder Senior-Positionen:\n       - Positionen mit mehrjähriger Vollzeit-Berufserfahrung (>2-3 Jahre), Senior, Lead, Principal, oder reine 40h/Woche Vollzeitstellen -> KEIN Match."
        if student_mode
        else ""
    )
    wage_rule_num = 5 if student_mode else 4
    dual_rule = ""
    if semester_info and not allow_dual:
        dual_rule = f"\n    - Duales Studium / Ausbildung: Kandidat:in ist bereits immatrikuliert ({semester_info}) und sucht KEIN neues Studium/Ausbildung -> 'Duales Studium' oder 'Ausbildung' SOFORT ABLEHNEN (is_match = false)!"

    return f"""
    Du bist ein sorgfältiger Bewerbungs-Scout für {candidate_name} (Hintergrund: {edu_line}).
    Prüfe die Stellenanzeige(n) objektiv und entscheide, ob sie zu den gesuchten Rollen und dem Profil passen.

    KANDIDATEN-PROFIL:
    - Hintergrund / Abschluss: {edu_line}.
    - Gesuchte Rollen & Aufgabenbereiche: {target_roles}.
    - Zeitmodell: {time_model}.
    - Standort: {location}.

    AUSSCHLUSS-REGELN (is_match = false):
    1. Explizit ausgeschlossene Bereiche:
       - Wenn die Stelle klar zu den ausgeschlossenen Bereichen ({forbidden}) gehört -> KEIN Match!
    2. Völlig fachfremde Stellen & abweichende Studienrichtungen:
       - Stellen, die thematisch gar nichts mit den gesuchten Rollen ({target_roles}) zu tun haben -> KEIN Match.
       - Stellen, die ausdrücklich ein anderes Studium oder eine fachfremde Ingenieur-/Fachrichtung verlangen (z.B. Verfahrenstechnik, Elektrotechnik, Maschinenbau, Anlagenbau, Bauingenieurwesen, BWL), die nicht zu {edu_line} oder {target_roles} passt -> KEIN Match!
       - Allgemeine "Softwarekenntnisse", "Berechnungstools", "CAD" oder "MS Office" machen eine nicht-IT Ingenieur-/Technikstelle NICHT zu einem IT-/Software-Match.
       - Reine Abschluss-Stichworte in den gesuchten Rollen (z.B. "Bachelor", "Master", "Studium") sind für sich allein KEIN thematischer Match, wenn die Fachrichtung nicht passt.
    3. Standort-Prüfung:
       - Wenn Standort "{location}" eine konkrete Stadt vorgibt, lehne reine Vor-Ort-Stellen in anderen Städten (ohne explizites Remote/Homeoffice) ab!{senior_rule}
    {wage_rule_num}. Schlechter Stundenlohn:
       - Falls ein konkreter Stundenlohn unter {min_wage} €/h genannt wird -> KEIN Match.{dual_rule}

    MATCH-BEDINGUNGEN (is_match = true):
    - Die Stelle passt thematisch zu den gesuchten Rollen ({target_roles}) und dem Standort ({location} bzw. Remote).
    - Sei nicht übertrieben streng: Wenn Titel und Beschreibung gut zu mindestens einem der gesuchten Bereiche passen und keine Ausschlussregel greift, setze is_match = true!
    - Falls KEIN Stundenlohn im Text steht (Standard bei den meisten Stellenanzeigen), setze hourly_wage = None, gib bei estimated_wage eine realistische Spanne an (z.B. "17–20 €/h") und schließe die Stelle NICHT aus.

    FELD-EXTRAKTION (WICHTIG):
    - hourly_wage: Falls irgendwo im Text ein konkreter Stundenlohn steht (z.B. "17 Euro pro Stunde", "18,50 €/h"), trage exakt die Zahl als Float (17.0) ein!
    - hours_per_week: Extrahiere die Wochenstunden als Textstring (z.B. "10–20", "20" oder "40").
    """


def _generate_with_fallback(prompt: str, response_schema, profile: dict):
    active_client = _get_client()
    safe_prompt = PiiVault(profile).scrub(prompt)
    try:
        return generate_json(
            safe_prompt,
            response_schema,
            tier="fast",
            timeout=25,
            client=active_client,
            models=CANDIDATE_MODELS,
        )
    except ValueError:
        raise
    except Exception as e:
        print(f"[WARN] LLM-Auswertung fehlgeschlagen ({type(e).__name__}).")
        return None


def evaluate_job(raw_text: str, settings: dict = None) -> Optional[JobEvaluation]:
    settings = settings or {}
    profile = load_profile()
    criteria = _build_eval_criteria(settings, profile)
    prompt = f"{criteria}\n\n    Stellenanzeige:\n    {raw_text}\n    "
    return _generate_with_fallback(prompt, JobEvaluation, profile)


def evaluate_jobs_batch(raw_texts: List[str], settings: dict = None) -> List[Optional[JobEvaluation]]:
    """Bewertet mehrere Stellenanzeigen in einem einzigen API-Call (mit Einzel-Fallback bei fehlenden Indizes)."""
    if not raw_texts:
        return []
    if len(raw_texts) == 1:
        return [evaluate_job(raw_texts[0], settings=settings)]

    settings = settings or {}
    profile = load_profile()
    criteria = _build_eval_criteria(settings, profile)
    blocks = []
    for i, txt in enumerate(raw_texts):
        blocks.append(f"=== STELLE idx={i} ===\n{txt[:1600]}")

    prompt = (
        f"{criteria}\n\n"
        f"Bewerte ALLE {len(raw_texts)} folgenden Stellenanzeigen einzeln. "
        f"Gib in `results` für jeden Index idx (0 bis {len(raw_texts) - 1}) exakt ein Ergebnis-Objekt zurück.\n\n"
        + "\n\n".join(blocks)
    )
    parsed = _generate_with_fallback(prompt, BatchJobEvaluationResponse, profile)
    out: List[Optional[JobEvaluation]] = [None] * len(raw_texts)
    if parsed and getattr(parsed, "results", None):
        for item in parsed.results:
            if 0 <= item.idx < len(raw_texts) and out[item.idx] is None:
                out[item.idx] = JobEvaluation(**item.model_dump(exclude={"idx"}))

    # Einzel-Fallback für fehlende Indizes (z.B. falls Batch-Antwort unvollständig oder fehlgeschlagen)
    for i, res in enumerate(out):
        if res is None:
            out[i] = evaluate_job(raw_texts[i], settings=settings)
    return out

# 5. Tracker API & Benachrichtigung
def save_to_tracker(eval_data: JobEvaluation, job_url: str, raw_text: str = "") -> bool:
    clean_company = (eval_data.company or "Unbekannt").strip()
    clean_position = (eval_data.position or "Werkstudent").strip()
    clean_job_type = normalize_job_type(eval_data.job_type, eval_data.position)
    clean_location = (eval_data.location or "Berlin").strip()
    clean_url = job_url.strip() if job_url else None

    # Falls kein exakter Stundenlohn genannt war, Marktschätzung in die Notiz schreiben
    notes = eval_data.reason
    if not eval_data.hourly_wage and eval_data.estimated_wage:
        notes = f"Marktschätzung: {eval_data.estimated_wage} | {notes}"

    # Volltext-Skills für präzises Matching & Badges anhängen
    skills = extract_skills(f"{clean_position} {notes} {raw_text}")
    if skills:
        notes = f"{notes} | Tech-Stack: {', '.join(skills)}"

    if is_agency_posting(clean_company, clean_position, notes, clean_url or ""):
        notes = f"Personalvermittler | {notes}"

    payload = {
        "company": clean_company,
        "position": clean_position,
        "job_type": clean_job_type,
        "hourly_wage": eval_data.hourly_wage,
        "hours_per_week": str(eval_data.hours_per_week) if eval_data.hours_per_week else "15–20",
        "location": clean_location,
        "job_url": clean_url,
        "status": "Entwurf",
        "notes": notes
    }
    try:
        r = requests.post(f"{TRACKER_API_BASE}/api/applications", json=payload, timeout=5)
        if r.status_code in (200, 201):
            print(f"[SAVE] Gespeichert im Tracker: {clean_company} - {clean_position}")
            return True
        else:
            print(f"[WARN] Tracker API Antwort ({r.status_code}): {r.text[:120]}")
            return False
    except Exception as e:
        print(f"[WARN] Konnte Stelle nicht im Tracker speichern: {e}")
        return False

def notify(title: str, message: str):
    import shutil
    if not (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
        return
    if shutil.which("notify-send"):
        try:
            subprocess.run(
                ["notify-send", title, message],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3,
            )
        except Exception:
            pass

# 6. Plattform-spezifische Worker

def fetch_worker_stepstone(platform_cfg: dict) -> List[dict]:
    """Scrapt Stellen von StepStone mit Multi-Query- und Multi-Page-Support"""
    urls = platform_cfg.get("search_urls") or [platform_cfg.get("search_url", "https://www.stepstone.de/jobs/werkstudent-informatik/in-berlin")]
    pages = platform_cfg.get("pages", 4)
    max_items = platform_cfg.get("max_items", 100)
    items = []
    seen_hrefs = set()
    print(f"Worker StepStone scannt {len(urls)} Suche(n) à {pages} Seiten...")
    for base_url in urls:
      for p in range(1, pages + 1):
        url = f"{base_url}?page={p}"
        try:
            r = requests.get(url, headers=HEADERS, timeout=18)
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            articles = soup.find_all("article")
            for a in articles:
                link_tag = None
                for l in a.find_all("a", href=True):
                    if "/stellenangebote--" in l["href"]:
                        link_tag = l
                        break
                if not link_tag:
                    continue
                href = link_tag["href"]
                if href.startswith("/"):
                    href = "https://www.stepstone.de" + href
                if href in seen_hrefs:
                    continue
                seen_hrefs.add(href)
                title = link_tag.get_text(strip=True)
                snippet = a.get_text(separator=" | ", strip=True)

                # Vollständigen Inseratstext inkl. Vergütung & Arbeitszeit aus StepStones JSON-LD laden
                full_desc = snippet
                try:
                    dr = requests.get(href, headers=HEADERS, timeout=5)
                    if dr.status_code == 200:
                        dsoup = BeautifulSoup(dr.text, "html.parser")
                        for s in dsoup.find_all("script", type="application/ld+json"):
                            try:
                                jdata = json.loads(s.string)
                                if jdata.get("@type") == "JobPosting":
                                    raw_d = jdata.get("description", "")
                                    full_desc = BeautifulSoup(raw_d, "html.parser").get_text(separator=" ", strip=True)[:3500]
                                    break
                            except Exception:
                                pass
                except Exception:
                    pass

                items.append({
                    "title": title,
                    "link": href,
                    "description": full_desc,
                    "source": platform_cfg.get("name", "StepStone")
                })
                if len(items) >= max_items:
                    return items
        except Exception as e:
            print(f"Fehler bei StepStone Seite {p}: {e}")
    return items

def fetch_worker_xing(platform_cfg: dict) -> List[dict]:
    """Scrapt Stellen direkt von Xing (mit Multi-Query-Support)"""
    urls = platform_cfg.get("search_urls") or [platform_cfg.get("search_url", "https://www.xing.com/jobs/search?keywords=Werkstudent%20Informatik&location=Berlin")]
    max_items = platform_cfg.get("max_items", 60)
    items = []
    seen_hrefs = set()
    try:
      for url in urls:
        r = requests.get(url, headers=HEADERS, timeout=10)
        if r.status_code == 200:
            soup = BeautifulSoup(r.text, "html.parser")
            for a in soup.find_all("article"):
                l = a.find("a", href=True)
                if not l:
                    continue
                href = l["href"]
                if href.startswith("/"):
                    href = "https://www.xing.com" + href
                if href in seen_hrefs:
                    continue
                seen_hrefs.add(href)
                text = a.get_text(separator=" | ", strip=True)
                title = l.get_text(strip=True) or text.split("|")[0].strip()
                items.append({
                    "title": title,
                    "link": href,
                    "description": text,
                    "source": platform_cfg.get("name", "Xing")
                })
                if len(items) >= max_items:
                    return items
    except Exception as e:
        print(f"Fehler bei Xing Worker: {e}")
    return items

def fetch_worker_stellenwerk(platform_cfg: dict) -> List[dict]:
    """Scrapt studentische Stellen von Stellenwerk (bundesweite Hochschulportale) inkl. Detailseiten"""
    url = platform_cfg.get("url", "https://www.stellenwerk.de/berlin")
    city_slug = (platform_cfg.get("city_slug") or url.rstrip("/").split("/")[-1] or "berlin").strip("/")
    prefix = f"/{city_slug}/"
    max_items = platform_cfg.get("max_items", 25)
    fetch_details = platform_cfg.get("fetch_details", True)
    items = []
    try:
        r = requests.get(url, headers=HEADERS, timeout=10)
        if r.status_code == 200:
            soup = BeautifulSoup(r.text, "html.parser")
            candidate_links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if href.startswith(prefix) and not href.startswith(f"{prefix}events") and href != prefix:
                    candidate_links.append((href, a.get_text(separator=" | ", strip=True)))

            for href, summary_text in candidate_links[:max_items]:
                full_url = "https://www.stellenwerk.de" + href
                detail_text = summary_text
                # Detailseite laden, damit geforderte Studiengänge (z.B. Germanistik vs. Informatik) sichtbar sind
                if fetch_details:
                    try:
                        dr = requests.get(full_url, headers=HEADERS, timeout=5)
                        if dr.status_code == 200:
                            dsoup = BeautifulSoup(dr.text, "html.parser")
                            main_elem = dsoup.find("main") or dsoup.body
                            detail_text = main_elem.get_text(separator=" ", strip=True)[:2500]
                    except Exception:
                        pass

                title = summary_text.split("|")[0].strip()
                items.append({
                    "title": title,
                    "link": full_url,
                    "description": detail_text,
                    "source": platform_cfg.get("name", "Stellenwerk Berlin")
                })
    except Exception as e:
        print(f"Fehler bei Stellenwerk Worker: {e}")
    return items[:max_items]

def fetch_worker_studentjob(platform_cfg: dict) -> List[dict]:
    """Scrapt Werkstudenten- und Nebenjobs von StudentJob Berlin"""
    url = platform_cfg.get("url", "https://www.studentjob.de/nebenjob/berlin")
    max_items = platform_cfg.get("max_items", 30)
    items = []
    try:
        r = requests.get(url, headers=HEADERS, timeout=10)
        if r.status_code == 200:
            soup = BeautifulSoup(r.text, "html.parser")
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "/stellenangebote/" in href:
                    full_url = "https://www.studentjob.de" + href if href.startswith("/") else href
                    text = a.get_text(separator=" | ", strip=True)
                    items.append({
                        "title": text.split("|")[0].strip(),
                        "link": full_url,
                        "description": text,
                        "source": platform_cfg.get("name", "StudentJob Berlin")
                    })
    except Exception as e:
        print(f"Fehler bei StudentJob Worker: {e}")
    return items[:max_items]

def fetch_worker_arbeitnow(platform_cfg: dict) -> List[dict]:
    """Fragt die offizielle JSON API von Arbeitnow ab mit Multi-Page & präzisem Vorfilter"""
    api_url = platform_cfg.get("api_url", "https://www.arbeitnow.com/api/job-board-api")
    pages = platform_cfg.get("pages", 5)
    max_items = platform_cfg.get("max_items", 60)
    keywords = [k.lower() for k in platform_cfg.get("keywords", ["werkstudent", "working student", "student", "software", "developer", "data", "python", "informatik"])]
    loc_filter = (platform_cfg.get("location_filter") or "").strip().lower()
    items = []
    try:
        for p in range(1, pages + 1):
            page_url = f"{api_url}?page={p}"
            r = requests.get(page_url, timeout=10)
            if r.status_code != 200:
                continue
            data = r.json().get("data", [])
            for j in data:
                loc = (j.get("location") or "").lower()
                title = (j.get("title") or "").lower()
                tags = [t.lower() for t in (j.get("tags") or [])]
                job_types = [jt.lower() for jt in (j.get("job_types") or [])]
                is_remote_job = bool(j.get("remote")) or "remote" in loc

                # Strikter Vorab-Filter: Senior/Vollzeit ohne Studentenbezug überspringen
                is_student_role = any(k in title for k in ["werkstudent", "student", "working student", "intern", "praktik", "junior", "trainee"]) or any("student" in jt for jt in job_types)
                is_senior_role = any(s in title for s in ["senior", "lead", "principal", "director", "head of", "medior"]) or "berufserfahren" in job_types
                if is_senior_role and not is_student_role:
                    continue
                if "full time" in job_types and not is_student_role:
                    continue

                matches_kw = any(k in title or any(k in t for t in tags) for k in keywords)
                matches_loc = (not loc_filter) or (loc_filter in loc) or is_remote_job

                if matches_kw and matches_loc:
                    company = j.get("company_name", "")
                    loc_val = j.get("location", "")
                    tags_str = ", ".join(j.get("tags") or [])
                    job_types_str = ", ".join(j.get("job_types") or [])

                    # Vollständigen Inseratstext sauber als Plaintext aufbereiten
                    raw_html = j.get("description", "")
                    clean_desc = BeautifulSoup(raw_html, "html.parser").get_text(separator=" ", strip=True)[:2500] if raw_html else ""

                    items.append({
                        "title": j.get("title", ""),
                        "link": j.get("url", ""),
                        "description": f"Firma: {company} | Ort: {loc_val} | Typen: {job_types_str} | Tags: {tags_str}\n\nInserats-Text:\n{clean_desc}",
                        "source": platform_cfg.get("name", "Arbeitnow")
                    })
                    if len(items) >= max_items:
                        return items
    except Exception as e:
        print(f"Fehler bei Arbeitnow Worker: {e}")
    return items[:max_items]

def fetch_worker_rss(platform_cfg: dict) -> List[dict]:
    """Generischer RSS-Worker für Standard-Feeds mit sauberer Textaufbereitung"""
    feed_url = platform_cfg.get("feed_url")
    max_items = platform_cfg.get("max_items", 20)
    items = []
    if not feed_url:
        return items
    try:
        feed = feedparser.parse(feed_url, request_headers=HEADERS)
        for entry in feed.entries[:max_items]:
            raw_desc = getattr(entry, "summary", "") or getattr(entry, "description", "")
            clean_desc = BeautifulSoup(raw_desc, "html.parser").get_text(separator=" ", strip=True)[:2000] if raw_desc else ""
            items.append({
                "title": getattr(entry, "title", ""),
                "link": getattr(entry, "link", ""),
                "description": clean_desc,
                "source": platform_cfg.get("name", "RSS Feed")
            })
    except Exception as e:
        print(f"Fehler bei RSS Feed {platform_cfg.get('name')}: {e}")
    return items

class WebBoardProfile(BaseModel):
    job_link_css: str
    href_regex: Optional[str] = None
    exclude_href_regex: Optional[str] = None
    item_container_css: Optional[str] = None
    notes: str = ""


_NAV_TEXT_SKIP_RX = re.compile(
    r"^(nach\s+branchen|nach\s+bundesl|jobs\s+per\s+e-?mail|jobs\s*&\s*more|suchagent|merkliste|"
    r"login|anmelden|registrieren|impressum|datenschutz|kontakt|agb|hilfe|faq|weiter|zurück|\d+)$",
    re.IGNORECASE,
)


def _load_web_profiles() -> dict:
    if os.path.exists(WEB_PROFILES_FILE):
        try:
            with open(WEB_PROFILES_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, dict) else {}
        except Exception:
            pass
    return {}


def _save_web_profiles(profiles: dict):
    with open(WEB_PROFILES_FILE, "w", encoding="utf-8") as f:
        json.dump(profiles, f, indent=2, ensure_ascii=False)


def _discover_web_profile(url: str, html_text: str) -> Optional[WebBoardProfile]:
    soup = BeautifulSoup(html_text, "html.parser")
    for tag in soup.find_all(["script", "style", "noscript", "svg", "header", "nav", "footer"]):
        tag.decompose()
    root = soup.find("main") or soup.body or soup

    samples = []
    seen_hrefs: Set[str] = set()
    for a in root.find_all("a", href=True):
        href = a["href"].strip()
        text = a.get_text(" ", strip=True)
        if not href or href.startswith("#") or href.startswith("javascript:") or len(text) < 4:
            continue
        if href in seen_hrefs:
            continue
        seen_hrefs.add(href)
        parent = a.parent
        p_cls = ".".join((parent.get("class") or [])[:2]) if parent else ""
        a_cls = ".".join((a.get("class") or [])[:2])
        p_tag = f"{parent.name}.{p_cls}" if (parent and p_cls) else (parent.name if parent else "")
        a_tag = f"a.{a_cls}" if a_cls else "a"
        samples.append(f"{p_tag} > {a_tag} | href={href[:110]} | text={text[:75]}")
        if len(samples) >= 70:
            break

    if not samples:
        return None

    prompt = (
        f"Analysiere die Link-Struktur der Jobbörse {url} und bestimme den exakten CSS-Selektor "
        f"und optionalen href-Regex, der AUSSCHLIESSLICH einzelne konkrete Stellenanzeigen erfasst "
        f"(KEINE Kategorien, Bundesländer, Branchen, Pagination, Suchagenten, Newsletter, Login oder Menüpunkte).\n\n"
        f"Links im Hauptbereich:\n" + "\n".join(samples)
    )
    try:
        return generate_json(
            prompt,
            WebBoardProfile,
            tier="fast",
            timeout=25,
            client=client,
            models=CANDIDATE_MODELS,
        )
    except Exception:
        return None


def _extract_with_profile(
    url: str, html_text: str, profile: WebBoardProfile, max_items: int, source_name: str
) -> List[dict]:
    from urllib.parse import urljoin
    soup = BeautifulSoup(html_text, "html.parser")
    for tag in soup.find_all(["script", "style", "noscript", "svg", "header", "nav", "footer"]):
        tag.decompose()
    root = soup.find("main") or soup.body or soup

    try:
        candidates = root.select(profile.job_link_css) if profile.job_link_css else root.find_all("a", href=True)
    except Exception:
        candidates = root.find_all("a", href=True)

    href_rx = re.compile(profile.href_regex, re.IGNORECASE) if profile.href_regex else None
    excl_rx = re.compile(profile.exclude_href_regex, re.IGNORECASE) if profile.exclude_href_regex else None

    items: List[dict] = []
    seen: Set[str] = set()
    for elem in candidates:
        a = elem if elem.name == "a" else elem.find("a", href=True)
        if not a or not a.get("href"):
            continue
        raw_href = a["href"].strip()
        href = urljoin(url, raw_href)
        if href in seen or not href.startswith("http"):
            continue
        if href_rx and not href_rx.search(raw_href) and not href_rx.search(href):
            continue
        if excl_rx and (excl_rx.search(raw_href) or excl_rx.search(href)):
            continue
        title = a.get_text(" ", strip=True)
        if len(title) < 6 or len(title) > 160 or _NAV_TEXT_SKIP_RX.search(title):
            continue
        seen.add(href)

        container = None
        if profile.item_container_css:
            try:
                container = a.find_parent(lambda t: t in root.select(profile.item_container_css))
            except Exception:
                container = None
        container = container or a.find_parent("article") or a.parent
        desc = container.get_text(" | ", strip=True)[:1500] if container else title

        # Detailseite kurz laden für echte Stellenbeschreibung statt nur Link-Titel
        try:
            dr = requests.get(href, headers=HEADERS, timeout=5)
            if dr.status_code == 200:
                dsoup = BeautifulSoup(dr.text, "html.parser")
                for t in dsoup.find_all(["script", "style", "nav", "header", "footer"]):
                    t.decompose()
                dmain = dsoup.find("main") or dsoup.body
                if dmain:
                    detail_txt = dmain.get_text(" ", strip=True)[:2500]
                    if len(detail_txt) > len(desc):
                        desc = detail_txt
        except Exception:
            pass

        items.append({"title": title, "link": href, "description": desc, "source": source_name})
        if len(items) >= max_items:
            break
    return items


def fetch_worker_web(platform_cfg: dict) -> List[dict]:
    url = (platform_cfg.get("url") or platform_cfg.get("search_url") or "").strip()
    max_items = platform_cfg.get("max_items", 25)
    source_name = platform_cfg.get("name", "Online-Jobbörse")
    if not url:
        return []

    low = url.lower()
    if "stepstone.de" in low:
        return fetch_worker_stepstone({**platform_cfg, "search_url": url})
    if "xing.com" in low:
        return fetch_worker_xing({**platform_cfg, "search_url": url})
    if "stellenwerk.de" in low:
        return fetch_worker_stellenwerk({**platform_cfg, "url": url})
    if "studentjob.de" in low:
        return fetch_worker_studentjob({**platform_cfg, "url": url})
    if "arbeitnow.com/api" in low:
        return fetch_worker_arbeitnow({**platform_cfg, "api_url": url})

    try:
        r = requests.get(url, headers=HEADERS, timeout=10)
        if r.status_code != 200:
            return []
        html_text = r.text
    except Exception as e:
        print(f"Fehler bei Online-Jobbörse {source_name}: {e}")
        return []

    profile_key = platform_cfg.get("id") or re.sub(r"[^a-z0-9]+", "_", low.split("#")[0])
    profiles = _load_web_profiles()
    profile: Optional[WebBoardProfile] = None

    if profile_key in profiles:
        try:
            profile = WebBoardProfile.model_validate(profiles[profile_key])
            print(f"[CACHE] Nutze gespeichertes Scraper-Profil für {source_name}: css='{profile.job_link_css}' href='{profile.href_regex}'")
        except Exception:
            profile = None

    if profile is not None:
        items = _extract_with_profile(url, html_text, profile, max_items, source_name)
        if items:
            return items
        print(f"[WARN] Gespeichertes Profil für {source_name} lieferte 0 Treffer - analysiere Struktur neu...")

    discovered = _discover_web_profile(url, html_text)
    if discovered:
        profiles[profile_key] = discovered.model_dump()
        _save_web_profiles(profiles)
        print(f"[AUTO] Neues Portal '{source_name}' analysiert & gespeichert: css='{discovered.job_link_css}' | href='{discovered.href_regex}'")
        return _extract_with_profile(url, html_text, discovered, max_items, source_name)

    return []


def dispatch_worker(platform_cfg: dict) -> List[dict]:
    """Wählt den passenden Scraper basierend auf dem Typ"""
    ptype = platform_cfg.get("type", "rss").lower()
    name = platform_cfg.get("name", "Unbekannt")
    print(f"Worker gestartet: {name} ({ptype})...")

    if ptype == "stepstone":
        return fetch_worker_stepstone(platform_cfg)
    elif ptype == "xing":
        return fetch_worker_xing(platform_cfg)
    elif ptype == "stellenwerk":
        return fetch_worker_stellenwerk(platform_cfg)
    elif ptype == "studentjob":
        return fetch_worker_studentjob(platform_cfg)
    elif ptype == "arbeitnow":
        return fetch_worker_arbeitnow(platform_cfg)
    elif ptype == "rss":
        return fetch_worker_rss(platform_cfg)
    elif ptype == "web":
        return fetch_worker_web(platform_cfg)
    else:
        print(f"[WARN] Unbekannter Worker-Typ: {ptype} für {name}")
        return []

def run_multi_worker_scout(config: dict) -> List[dict]:
    platforms = [p for p in config.get("platforms", []) if p.get("enabled", True)]
    all_jobs = []

    print(f"Starte {len(platforms)} aktivierte Plattform-Worker parallel...")
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as executor:
        results = executor.map(dispatch_worker, platforms)
        for job_list in results:
            all_jobs.extend(job_list)

    print(f"Insgesamt {len(all_jobs)} Inserate aus allen Plattformen gesammelt.")
    return all_jobs

# 7. Orchestrator Main
def main():
    print("=" * 60)
    print("[SCOUT] Starte Autonomen Job-Scout")
    print("=" * 60)

    config = load_config()
    settings = config.get("settings", {})

    seen_cache = load_seen_cache()
    seen_urls: Set[str] = set(seen_cache.get("urls", []))
    seen_signatures: Set[str] = set(seen_cache.get("signatures", []))

    # Bekannte Stellen auch aus der lokalen Job-Tracker DB synchronisieren
    try:
        r = requests.get(f"{TRACKER_API_BASE}/api/applications", timeout=5)
        if r.status_code == 200:
            for app in r.json():
                if app.get("job_url"):
                    seen_urls.add(app["job_url"])
                if app.get("company") and app.get("position"):
                    seen_signatures.add(create_job_signature(app["company"], app["position"]))
    except Exception:
        print("Lokaler Job-Tracker nicht aktiv oder leer. Verwende lokalen Cache.")

    jobs = run_multi_worker_scout(config)
    new_matches = 0
    evaluated_count = 0
    prefiltered_count = 0
    new_job_snippets: List[str] = []
    pending_evals: List[dict] = []

    profile_for_filter = load_profile()
    target_roles_str = settings.get("target_roles") or ""
    student_mode = _is_student_search(settings, profile_for_filter)
    allow_dual = any(k in target_roles_str.lower() for k in ("dual", "ausbildung"))
    queued_sigs: Set[str] = set()
    for job in jobs:
        url = job.get("link", "").strip()
        title = job.get("title", "").strip()
        source = job.get("source", "Portal")

        # Stufe 1 Filter: URL bereits in der Vergangenheit gesehen?
        if url and url in seen_urls:
            continue

        # Stufe 1b Filter: Exakte Firma+Titel Signatur prüfen (keine blinden Titel-Substrings über fremde Firmen)
        raw_company = (job.get("company") or "").strip()
        raw_sig = create_job_signature(raw_company, title) if raw_company else ""
        if raw_sig and (raw_sig in seen_signatures or raw_sig in queued_sigs):
            print(f"Überspringe Portal-Duplikat: {raw_company} - {title[:50]}...")
            if url:
                seen_urls.add(url)
            continue

        # Stufe 1c Filter: Deterministischer Regex-Pre-Filter (0 ms, spart LLM-Quota)
        passed, reject_reason = pre_filter_job(
            title=title,
            description=job.get("description", ""),
            company=job.get("company", ""),
            allow_dual_study=allow_dual,
            target_roles=target_roles_str,
            is_student=student_mode,
        )
        if not passed:
            prefiltered_count += 1
            print(f"[FILTER] Pre-Filter [{source}]: '{title[:50]}' verworfen ({reject_reason})")
            if url:
                seen_urls.add(url)
            continue

        # url noch NICHT vor der Bewertung in seen_urls legen (verhindert Cache-Vergiftung bei API-/Save-Fehlern)
        if raw_sig:
            queued_sigs.add(raw_sig)

        raw_text = f"Titel: {title}\nQuelle: {source}\nLink: {url}\nBeschreibung:\n{job.get('description', '')}"
        pending_evals.append({"url": url, "title": title, "source": source, "raw_text": raw_text})

    BATCH_SIZE = 8
    for batch_start in range(0, len(pending_evals), BATCH_SIZE):
        batch = pending_evals[batch_start:batch_start + BATCH_SIZE]
        print(f"\n[BATCH] Bewerte {len(batch)} neue Stellen gleichzeitig mit Gemini ({batch_start + 1}-{batch_start + len(batch)}/{len(pending_evals)})...")
        try:
            evaluated_count += len(batch)
            evaluations = evaluate_jobs_batch([item["raw_text"] for item in batch], settings=settings)
        except Exception as e:
            print(f"[WARN] Unerwarteter Batch-Fehler bei Bewertung: {e}")
            continue

        for item, evaluation in zip(batch, evaluations):
            url = item["url"]
            source = item["source"]
            raw_text = item["raw_text"]
            if not evaluation:
                print(f"[WARN] Konnte Stelle nicht bewerten ({item['title'][:45]}). Überspringe.")
                continue

            sig = create_job_signature(evaluation.company, evaluation.position)
            if sig in seen_signatures:
                print(f"Portal-Duplikat erkannt für {evaluation.company} - {evaluation.position}.")
                if url:
                    seen_urls.add(url)
                continue

            if evaluation.is_match:
                print(f"[MATCH] [{source}] {evaluation.company} - {evaluation.position} ({evaluation.hourly_wage or '?'} EUR/h)")
                print(f"   Grund: {evaluation.reason}")
                saved = save_to_tracker(evaluation, job_url=url, raw_text=raw_text)
                if saved:
                    if url:
                        seen_urls.add(url)
                    if sig:
                        seen_signatures.add(sig)
                    new_job_snippets.append(f"{evaluation.position}: {evaluation.reason}\n{raw_text[:450]}")
                    new_matches += 1
            else:
                if url:
                    seen_urls.add(url)
                if sig:
                    seen_signatures.add(sig)
                print(f"[NO-MATCH] [{source}] {evaluation.position[:45]}: {evaluation.reason[:70]}...")

        if batch_start + BATCH_SIZE < len(pending_evals):
            time.sleep(2)

    # Cache dauerhaft speichern & fehlende Skills aus neuen Stellen per LLM-Batch ergänzen
    seen_cache["urls"] = list(seen_urls)
    seen_cache["signatures"] = list(seen_signatures)
    save_seen_cache(seen_cache)
    if new_job_snippets:
        added_skills = discover_missing_skills_from_jobs(new_job_snippets, list(SKILLS_CATALOG.keys()))
        if added_skills > 0:
            print(f"[SKILLS] {added_skills} neue Fach-Skills automatisch in den Skill-Katalog aufgenommen.")

    if os.getenv("CAAT_SKIP_DEAD_LINK_CHECK", "").strip().lower() not in ("1", "true", "yes", "on"):
        try:
            print("[LINKS] Starte automatischen Dead-Link-Check für Entwurf-Inserate...")
            link_res = cleanup_dead_drafts(dry_run=False)
            checked_links = link_res.get("checked", 0)
            removed_links = link_res.get("removed_count", 0)
            print(
                f"[LINKS] Dead-Link-Check abgeschlossen: {checked_links} Entwürfe geprüft, "
                f"{removed_links} tote Inserate entfernt."
            )
        except Exception as e:
            print(f"[WARN] Automatischer Dead-Link-Check fehlgeschlagen: {e}")

    print("=" * 60)
    print(
        f"[DONE] Scout-Durchlauf beendet: {len(jobs)} gescraped, {prefiltered_count} lokal verworfen, "
        f"{evaluated_count} mit Gemini geprüft, {new_matches} neue passende Stellen im Tracker."
    )
    print("=" * 60)
    notify(
        title="Job-Scout abgeschlossen",
        message=(
            f"Durchsucht: {len(jobs)} Stellen ({prefiltered_count} Pre-Filter, {evaluated_count} KI-Checks)\n"
            f"Neue Treffer: {new_matches}"
        ),
    )

if __name__ == "__main__":
    main()
