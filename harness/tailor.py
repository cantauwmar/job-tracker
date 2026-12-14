import os
import re
import sys
import json
import time
import shutil
import sqlite3
import argparse
import subprocess
from urllib.parse import urlparse, quote_plus
from typing import Optional, List, Dict

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from pydantic import BaseModel
from google import genai
from google.genai.types import HttpOptions, HttpRetryOptions
try:
    from harness.llm import generate_json
    from harness.paths import get_db_path, get_env_path, get_profile_path, get_uploads_dir, has_real_api_key, resolve_safe_user_file
    from harness.privacy_guard import PiiVault
except ImportError:
    from llm import generate_json
    from paths import get_db_path, get_env_path, get_profile_path, get_uploads_dir, has_real_api_key, resolve_safe_user_file
    from privacy_guard import PiiVault

# Pfade konfigurieren
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.abspath(os.path.join(BASE_DIR, ".."))
ENV_PATH = get_env_path()
DB_PATH = get_db_path()

load_dotenv(ENV_PATH)

BEWERBUNG_DIR = os.getenv("BEWERBUNG_DIR", PROJECT_DIR)
MASTER_DIR = os.path.join(BEWERBUNG_DIR, "master_templates")
OUTPUT_BASE_DIR = os.getenv("TAILOR_OUTPUT_DIR", os.path.join(PROJECT_DIR, "output"))


def _get_dirs() -> tuple:
    bew_dir = os.getenv("BEWERBUNG_DIR") or BEWERBUNG_DIR or PROJECT_DIR
    master_dir = os.path.join(bew_dir, "master_templates")
    out_dir = os.getenv("TAILOR_OUTPUT_DIR") or OUTPUT_BASE_DIR or os.path.join(PROJECT_DIR, "output")
    return bew_dir, master_dir, out_dir


def _get_api_keys() -> List[str]:
    pro = (os.getenv("GEMINI_PRO_API_KEY") or "").strip()
    std = (os.getenv("GEMINI_API_KEY") or "").strip()
    return [k for k in (pro, std) if has_real_api_key(k)]

def load_profile() -> dict:
    candidates = []
    if os.getenv("JOB_TRACKER_DATA_DIR"):
        candidates.append(get_profile_path())
    candidates.extend([os.path.join(BASE_DIR, "profile.json"), os.path.join(BASE_DIR, "profile.example.json")])
    for profile_path in candidates:
        if os.path.exists(profile_path):
            try:
                with open(profile_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    return data if isinstance(data, dict) else {}
            except (json.JSONDecodeError, OSError):
                return {}
    return {}

PROFILE = load_profile()

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:130.0) Gecko/20100101 Firefox/130.0",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "de,en-US;q=0.7,en;q=0.3"
}

TAILOR_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.7-flash",
]

KNOWN_PROJECT_META: Dict[str, Dict[str, str]] = {}

_PORTFOLIO_CACHE: Dict[str, object] = {"ts": 0.0, "data": []}


def _normalize_project_entry(p: dict, idx: int = 0, username: str = "") -> Optional[dict]:
    """Normalisiert Projekt-Einträge aus GitHub, CV-Builder (title/bullets) oder Legacy-Profilen (name/summary)."""
    if not isinstance(p, dict):
        return None
    title = (p.get("name") or p.get("title") or "").strip()
    raw_key = (p.get("key") or p.get("repo_name") or "").strip()
    if not raw_key and not title:
        return None
    key = raw_key or re.sub(r"[^a-z0-9_-]+", "-", title.lower()).strip("-") or f"project-{idx + 1}"
    bullets_raw = p.get("bullets")
    bullets: List[str] = []
    if isinstance(bullets_raw, list):
        bullets = [str(b).strip() for b in bullets_raw if str(b).strip()]
    elif isinstance(bullets_raw, str) and bullets_raw.strip():
        bullets = [bullets_raw.strip()]
    summary = (p.get("summary") or p.get("description") or "").strip()
    if not summary and bullets:
        summary = " ".join(bullets)
    if not summary:
        summary = title or key
    return {
        "key": key,
        "name": title or key,
        "repo_name": (p.get("repo_name") or key).strip(),
        "tech": (p.get("tech") or p.get("stack") or "Software").strip(),
        "year": (p.get("year") or p.get("period") or "Projekt").strip(),
        "summary": summary,
        "bullets": bullets,
        "has_custom_content": bool(title and (bullets or p.get("summary") or p.get("description"))),
        "url": (p.get("url") or (f"https://github.com/{username}/{key}" if username and raw_key else "")).strip(),
    }


def get_portfolio_projects(force_refresh: bool = False) -> List[dict]:
    """Lädt Projekt-Showcases: bevorzugt explizite Profil-Projekte, sonst GitHub-Repos oder Beispiel-Fallback."""
    profile = load_profile() or PROFILE
    github_url = profile.get("github_url", "")
    username = github_url.rstrip("/").split("/")[-1] if github_url else ""

    if isinstance(profile.get("projects"), list) and profile["projects"]:
        custom_projects: List[dict] = []
        for idx, raw_p in enumerate(profile["projects"]):
            norm = _normalize_project_entry(raw_p, idx=idx, username=username)
            if norm:
                custom_projects.append(norm)
        if custom_projects:
            return custom_projects

    now = time.time()
    if not force_refresh and _PORTFOLIO_CACHE["data"] and (now - float(_PORTFOLIO_CACHE["ts"]) < 600):
        return list(_PORTFOLIO_CACHE["data"])  # type: ignore

    projects: List[dict] = []

    if username and username != "username":
        try:
            r = requests.get(
                f"https://api.github.com/users/{username}/repos?sort=updated&per_page=30",
                headers={"Accept": "application/vnd.github+json", "User-Agent": "job-tracker-portfolio-sync"},
                timeout=5
            )
            if r.status_code == 200:
                for repo in r.json():
                    name = repo.get("name", "")
                    if not name or repo.get("fork") or name.lower() == f"{username.lower()}.github.io":
                        continue
                    meta = KNOWN_PROJECT_META.get(name, {})
                    desc = meta.get("summary") or repo.get("description") or f"{repo.get('language') or 'Software'} Projekt auf GitHub"
                    projects.append({
                        "key": name,
                        "name": meta.get("title") or name,
                        "repo_name": name,
                        "tech": meta.get("tech") or (repo.get("language") or "Software"),
                        "year": meta.get("year") or "GitHub",
                        "summary": desc,
                        "bullets": [],
                        "has_custom_content": False,
                        "url": repo.get("html_url", f"https://github.com/{username}/{name}")
                    })
        except Exception:
            pass

    if not projects:
        # Fallback auf bekannte Projekte
        for key, meta in KNOWN_PROJECT_META.items():
            projects.append({
                "key": key,
                "name": meta["title"],
                "repo_name": key,
                "tech": meta["tech"],
                "year": meta["year"],
                "summary": meta["summary"],
                "bullets": [],
                "has_custom_content": False,
                "url": f"https://github.com/{username}/{key}" if username else ""
            })

    _PORTFOLIO_CACHE["ts"] = now
    _PORTFOLIO_CACHE["data"] = projects
    return projects


class TailoredApplication(BaseModel):
    recipient_company: str
    recipient_contact: str
    recipient_city_line: str
    subject: str
    salutation: str
    paragraph_1_hook: str
    paragraph_2_tech: str
    paragraph_3_experience: str
    paragraph_4_closing: str
    project_order: List[str]  # Reihenfolge aus ["job_tracker", "ml_auditor", "virtual_fs"]
    cv_focus_line: str        # Angepasste Zeile für "Konzepte & Methoden" im CV
    research_summary: str     # Kurze Info für das Dashboard, was recherchiert wurde


_LATEX_ESCAPE_MAP = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
    "\u02da": r"\textdegree{}",   # U+02DA ˚ (z. B. 1KOMMA5˚)
    "\u00b0": r"\textdegree{}",   # U+00B0 °
    "\u2122": r"\texttrademark{}",
    "\u00ae": r"\textregistered{}",
    "\u00a9": r"\copyright{}",
    "\u2026": r"\dots{}",
    "\u2022": r"\textbullet{}",
    "\u2011": "-",
    "\u00a0": " ",
    "\u202f": " ",
}
_LATEX_ESCAPE_RE = re.compile(r"[\\&%$#_{}~^\u02da\u00b0\u2122\u00ae\u00a9\u2026\u2022\u2011\u00a0\u202f]")


def escape_latex(text: str) -> str:
    """Escaped Sonderzeichen für LaTeX und wandelt **fett** sauber in \\textbf{fett} um."""
    if not text:
        return ""
    # Altlasten wie bereits im Profil gespeichertes `\&` zuerst normalisieren, um Doppel-Escaping (`\textbackslash{}\&`) zu verhindern
    text = re.sub(r"\\([&%$#_])", r"\1", text)
    text = _LATEX_ESCAPE_RE.sub(lambda m: _LATEX_ESCAPE_MAP[m.group(0)], text)
    # Markdown **bold** -> LaTeX \textbf{bold}
    text = re.sub(r"\*\*(.+?)\*\*", r"\\textbf{\1}", text)
    return text.strip()


def sanitize_filename(name: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9äöüÄÖÜß_-]+", "_", name.strip())
    return clean.strip("_")[:40] or "Firma"


def fetch_job_text(url: str) -> str:
    if not url:
        return ""
    try:
        r = requests.get(url, headers=HEADERS, timeout=8)
        if r.status_code != 200:
            return ""
        soup = BeautifulSoup(r.text, "html.parser")
        for s in soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(s.string)
                if isinstance(data, dict) and data.get("@type") == "JobPosting" and data.get("description"):
                    return BeautifulSoup(data["description"], "html.parser").get_text(separator=" ", strip=True)[:5000]
            except Exception:
                pass
        main = soup.find("main") or soup.find("article") or soup.body
        if main:
            return main.get_text(separator=" ", strip=True)[:5000]
    except Exception:
        pass
    return ""


def research_company_web(company: str, job_url: Optional[str]) -> str:
    """Führt eine schnelle, fehlertolerante Web-Recherche zur Firma durch."""
    snippets = []
    # 1. Falls die Job-URL auf einer eigenen Firmendomain liegt (nicht stepstone/xing/stellenwerk/arbeitnow)
    aggregators = ("stepstone.", "xing.", "stellenwerk.", "arbeitnow.", "studentjob.", "indeed.", "linkedin.")
    if job_url:
        try:
            parsed = urlparse(job_url)
            host = parsed.netloc.lower()
            if host and not any(agg in host for agg in aggregators):
                root_url = f"{parsed.scheme}://{parsed.netloc}"
                r = requests.get(root_url, headers=HEADERS, timeout=6)
                if r.status_code == 200:
                    soup = BeautifulSoup(r.text, "html.parser")
                    title = soup.title.string.strip() if soup.title and soup.title.string else ""
                    meta_desc = ""
                    m = soup.find("meta", attrs={"name": "description"})
                    if m and m.get("content"):
                        meta_desc = m["content"].strip()
                    body_text = soup.get_text(separator=" ", strip=True)[:1500]
                    snippets.append(f"Firmenwebsite ({root_url}): Titel='{title}'. Beschreibung='{meta_desc}'. Auszug: {body_text}")
        except Exception:
            pass

    # 2. DuckDuckGo HTML-Suche für Firmen-Mission/Tech-Stack
    try:
        query = quote_plus(f"{company} Berlin Tech Produkte Über uns")
        ddg_url = f"https://html.duckduckgo.com/html/?q={query}"
        r = requests.get(ddg_url, headers=HEADERS, timeout=6)
        if r.status_code == 200:
            soup = BeautifulSoup(r.text, "html.parser")
            results = soup.select(".result__snippet")[:3]
            for res in results:
                txt = res.get_text(separator=" ", strip=True)
                if txt:
                    snippets.append(f"Web-Treffer: {txt}")
    except Exception:
        pass

    return "\n".join(snippets)[:3000]


def fetch_application_from_db(app_id: int) -> dict:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute("SELECT * FROM applications WHERE id = ?", (app_id,))
    row = cur.fetchone()
    conn.close()
    if not row:
        raise ValueError(f"Bewerbung mit ID {app_id} nicht in {DB_PATH} gefunden.")
    return dict(row)


def generate_tailored_content(
    app_data: dict,
    job_text: str,
    web_info: str,
    focus_ml: bool = True,
    focus_os: bool = True,
    selected_projects: Optional[List[str]] = None
) -> TailoredApplication:
    all_projects = get_portfolio_projects()
    if selected_projects is not None and len(selected_projects) > 0:
        chosen = [p for p in all_projects if p["key"] in selected_projects or p["repo_name"] in selected_projects]
        if not chosen:
            chosen = all_projects
    else:
        chosen = []
        for p in all_projects:
            if p["key"] == "ml-fairness-auditor" and not focus_ml:
                continue
            if p["key"] == "virtual-filesystem-schedulers" and not focus_os:
                continue
            chosen.append(p)

    enabled_projects = [
        f"{p.get('key', '')} — {p.get('name') or p.get('title') or p.get('key', '')} ({p.get('summary') or ''})"
        for p in chosen
    ]
    project_keys_str = ", ".join(f'"{p.get("key", "")}"' for p in chosen if p.get("key"))

    from harness.cv_builder import _normalize_education_list, _normalize_experience_list, get_profile_preset

    profile = load_profile() or PROFILE
    preset = get_profile_preset(profile)
    preset_label = preset.get("label", "Allgemein")
    projects_heading = preset["headings"]["projects"]
    focus_label = preset["skill_labels"]["focus"]

    projects_summary = ", ".join((p.get("name") or p.get("title") or p.get("key", "")) for p in chosen[:3]) or "relevante Fachkenntnisse & Arbeitsproben"
    enabled_projects_block = "\n  ".join("- " + p for p in enabled_projects) if enabled_projects else "- Keine separaten Projekte hinterlegt"

    edu_items = _normalize_education_list(profile)
    degree_info = (profile.get("degree") or (edu_items[0].get("title", "") if edu_items else "") or "").strip()
    uni_info = (profile.get("university") or (edu_items[0].get("institution", "") if edu_items else "") or "").strip()
    avail_info = (profile.get("availability") or "").strip()
    city_info = (profile.get("city") or "").strip()
    languages_info = (profile.get("languages") or "Deutsch, Englisch").strip()

    exp_items = _normalize_experience_list(profile)
    exp_parts: List[str] = []
    for item in exp_items[:3]:
        role = item.get("role", "")
        org = item.get("organization", "")
        if role and org:
            exp_parts.append(f"{role} ({org})")
        elif role or org:
            exp_parts.append(role or org)
    experience_info = ", ".join(exp_parts) if exp_parts else ((profile.get("internship") or "").strip() or "relevante Praxiserfahrung")

    qual_parts = [x for x in (degree_info, uni_info) if x]
    qual_summary = " / ".join(qual_parts) if qual_parts else experience_info
    if avail_info:
        qual_summary = f"{qual_summary}, {avail_info}" if qual_summary else avail_info

    location_display = app_data.get("location") or city_info or "Nicht angegeben"
    city_fallback = city_info or app_data.get("location") or "Standort des Unternehmens"
    bio_text = (profile.get("prompt_bio") or profile.get("study_focus") or profile.get("summary") or "").strip()

    prompt = f"""
Du bist ein erstklassiger deutscher Karriereberater (Branche: {preset_label}) und Bewerbungs-Texter.
Erstelle ein maßgeschneidertes, authentisches, überzeugendes deutsches Anschreiben und CV-Akzente für:

KANDIDAT:
- Name: {profile.get('name', 'Kandidat')}
- Profil & Hintergrund: {bio_text}
- Qualifikation / Schwerpunkt: {qual_summary}
- Bisherige Erfahrung: {experience_info}
- {projects_heading} (nur diese existieren wirklich, erfinde KEINE anderen Projekte oder Berufserfahrungen!):
  {enabled_projects_block}

ZIELSTELLE:
- Unternehmen: {app_data['company']}
- Position: {app_data['position']}
- Standort: {location_display}
- Kontakt im Tracker: {app_data.get('contact') or 'Nicht bekannt'}
- Notizen im Tracker: {app_data.get('notes') or 'Keine'}

INSERAT-TEXT:
{job_text or '(Kein Volltext abrufbar; nutze Position, Firma und Notizen.)'}

FIRMEN-WEB-RECHERCHE:
{web_info or '(Keine Web-Recherche durchgeführt/verfügbar.)'}

REGELN FÜR DEN OUTPUT (JSON):
1. Schreibe KEINE LaTeX-Befehle (wie \\textbf oder \\&). Nutze reinen deutschen Fließtext. Du darfst bis zu 3 wichtige Begriffe pro Absatz mit **fett** markieren.
2. Vermeide hohle KI-Floskeln ("mit großem Interesse habe ich gelesen", "als hochmotivierte Person brenne ich darauf", "dynamisches Team"). Schreibe direkt, präzise, fachlich fundiert und auf Augenhöhe.
3. Deutsche Rechtschreibung nach der Anrede: Beginne paragraph_1_hook kleingeschrieben (z. B. "mit meiner Erfahrung in..." oder "vielen Dank für..."), sofern das erste Wort kein Substantiv ist!
4. Nenne eventuelle Projekte im Fließtext mit ihren klaren, professionellen Namen (z. B. {projects_summary}) statt mit technischen Code-Slugs wie "job_tracker" oder "ml_auditor".
5. paragraph_1_hook (3-4 Sätze): Steige direkt mit deinem passenden Hintergrund ({qual_summary}) ein und schlage eine konkrete, glaubwürdige Brücke zum Aufgabenbereich und Fokus des Unternehmens (nutze Erkenntnisse aus der Firmen-Web-Recherche, falls vorhanden!).
6. paragraph_2_tech (4-5 Sätze): Verbinde die konkreten Anforderungen der Stelle mit deinen passenden Fachkenntnissen, Arbeitsproben bzw. Projekten ({projects_summary}).
7. paragraph_3_experience (3-4 Sätze): Betone relevante praktische Erfahrungen ({experience_info}) sowie deine Sprachkenntnisse ({languages_info}).
8. paragraph_4_closing (2 Sätze): Souveräner Abschluss ({avail_info or 'Verfügbarkeit / Einstiegstermin'}, Freude auf ein persönliches Gespräch).
9. recipient_city_line: Falls eine echte Straße/PLZ im Inserat steht, nutze sie; sonst einfach "{city_fallback}" (niemals "Musterstraße" erfinden!).
10. project_order: Sortiere die ausgewählten Projekt-Keys [{project_keys_str}] so, dass das für DIESE Stelle relevanteste Projekt an Position 1 steht.
11. cv_focus_line: Passe die Liste für "{focus_label}" im CV (max. 75 Zeichen) leicht an die Zielstelle an, bleibe aber 100% bei deinen wahren Kenntnissen.
12. research_summary: 1 kurzer deutscher Satz, welche Schwerpunkte/Web-Erkenntnisse ins Tailoring eingeflossen sind.
"""

    vault = PiiVault(profile)
    safe_prompt = vault.scrub(prompt)

    parsed = generate_json(
        safe_prompt,
        TailoredApplication,
        tier="pro",
        temperature=0.4,
        timeout=25,
        models=TAILOR_MODELS,
    )
    for field_name in (
        "recipient_company", "recipient_contact", "recipient_city_line",
        "subject", "salutation", "paragraph_1_hook", "paragraph_2_tech",
        "paragraph_3_experience", "paragraph_4_closing", "cv_focus_line",
        "research_summary",
    ):
        setattr(parsed, field_name, vault.unscrub(getattr(parsed, field_name)))
    return parsed


def render_cover_letter_tex(data: TailoredApplication) -> str:
    from harness.cv_builder import get_profile_preset

    profile = load_profile() or PROFILE
    preset = get_profile_preset(profile)
    company_tex = escape_latex(data.recipient_company)
    contact_tex = escape_latex(data.recipient_contact)
    city_tex = escape_latex(data.recipient_city_line)
    subject_tex = escape_latex(data.subject)
    salutation_tex = escape_latex(data.salutation)

    p1 = escape_latex(data.paragraph_1_hook)
    p2 = escape_latex(data.paragraph_2_tech)
    p3 = escape_latex(data.paragraph_3_experience)
    p4 = escape_latex(data.paragraph_4_closing)

    name_tex = escape_latex(profile.get("name") or f"{profile.get('first_name', '')} {profile.get('last_name', '')}".strip())
    street_tex = escape_latex(profile.get("street", ""))
    zip_city_tex = escape_latex(profile.get("zip_city") or f"{profile.get('zip', '')} {profile.get('city', '')}".strip())
    phone_tex = escape_latex(profile.get("phone", ""))
    email_raw = profile.get("email") or profile.get("apply_email", "")
    email_tex = escape_latex(email_raw)
    github_raw = (profile.get("github_url") or "").strip()
    github_disp_tex = escape_latex(profile.get("github_display") or github_raw)
    github_line = ""
    if github_raw and preset.get("show_github"):
        github_line = rf"\\" + "\n" + rf"GitHub: \href{{{github_raw}}}{{{github_disp_tex}}}"
    sender_city_tex = escape_latex((profile.get("city") or "").strip())
    date_line_tex = rf"{sender_city_tex}, den \today" if sender_city_tex else r"\today"

    return rf"""\documentclass[11pt,a4paper]{{article}}

\usepackage[utf8]{{inputenc}}
\usepackage[T1]{{fontenc}}
\usepackage{{lmodern}}
\usepackage[margin=2.0cm, top=2.0cm, bottom=2.0cm]{{geometry}}
\usepackage{{xcolor}}
\usepackage{{hyperref}}

\definecolor{{primary}}{{RGB}}{{20, 65, 105}}
\definecolor{{textdark}}{{RGB}}{{30, 30, 30}}
\definecolor{{grayline}}{{RGB}}{{180, 185, 190}}

\hypersetup{{
    colorlinks=true,
    linkcolor=primary,
    urlcolor=primary
}}

\pagestyle{{empty}}
\setlength{{\parindent}}{{0pt}}
\setlength{{\parskip}}{{6pt}}

\begin{{document}}
\color{{textdark}}

% --- ABSENDER HEADER ---
{{\bfseries\large\color{{primary}} {name_tex}}}\\[2pt]
{street_tex} $\cdot$ {zip_city_tex}\\
Tel.: {phone_tex} $\cdot$ E-Mail: \href{{mailto:{email_raw}}}{{{email_tex}}}{github_line}

\vspace{{10pt}}
{{\color{{grayline}}\rule{{\textwidth}}{{0.6pt}}}}
\vspace{{10pt}}

% --- EMPFÄNGER & METADATEN ---
\begin{{minipage}}[t]{{0.55\textwidth}}
    \textbf{{{company_tex}}}\\
    {contact_tex}\\
    {city_tex}
\end{{minipage}}
\hfill
\begin{{minipage}}[t]{{0.4\textwidth}}
    \raggedleft
    {date_line_tex}
\end{{minipage}}

\vspace{{18pt}}

% --- BETREFF ---
{{\large\textbf{{\color{{primary}}{subject_tex}}}}}

\vspace{{12pt}}

% --- TEXT ---
{salutation_tex}

{p1}

{p2}

{p3}

{p4}

\vspace{{14pt}}

Mit freundlichen Grüßen,\\[24pt]
{name_tex}

\end{{document}}
"""


PROJECT_BLOCKS = {
    "job-tracker": r"""\textbf{Werkstudent Job- \& Pipeline-Tracker} $\mid$ \textit{FastAPI, SQLite, SQLAlchemy, Pydantic, REST API} \hfill \textbf{2026}
\begin{cvitems}
    \item Konzeption und Fullstack-Implementierung einer schlanken Webanwendung zur Verwaltung und statistischen Auswertung von Bewerbungsprozessen (Conversion Rates, Gehaltsmetriken).
    \item Modulare Backend-Architektur mit FastAPI, Pydantic-Schemas und SQLite-Persistenz via SQLAlchemy ORM sowie interaktivem Dashboard.
\end{cvitems}""",
    "ml-fairness-auditor": r"""\textbf{ML Fairness Auditing Framework} $\mid$ \textit{Python, NumPy, Pandas, Pytest, Clean Code} \hfill \textbf{Studienprojekt}
\begin{cvitems}
    \item Implementierung eines modularen Auditing-Systems zur Messung algorithmischer Fairness auf US-Census-Einkommens\-daten (ACS Income).
    \item Eigenhändige mathematische Umsetzung zentraler Group-Fairness-Metriken (Disparate Impact, Equalized Odds) \textbf{from scratch} ohne Fremdbibliotheken inklusive Test-Suite.
\end{cvitems}""",
    "virtual-filesystem-schedulers": r"""\textbf{Virtuelles Dateisystem \& CPU-Scheduling-Suite} $\mid$ \textit{C, POSIX, Linux, Makefile} \hfill \textbf{Studienprojekt}
\begin{cvitems}
    \item Entwicklung eines dateibasierten In-Memory-Dateisystems mit Verzeichnisverwaltung und Block-Allokation in C.
    \item Implementierung klassischer CPU-Scheduling-Algorithmen (Round Robin, FCFS, Shortest Remaining Time First, Multilevel Feedback Queue).
\end{cvitems}""",
    "ubongo-online": r"""\textbf{Polyomino Online Duel (Web \& Android App)} $\mid$ \textit{JavaScript, WebRTC P2P, HTML5/CSS3, Capacitor} \hfill \textbf{2026}
\begin{cvitems}
    \item Entwicklung einer plattformübergreifenden Multiplayer-Puzzle-App (Ubongo-inspiriertes Fan-Projekt) als PWA und Android-APK.
    \item Implementierung eines deterministischen Seed-Generators sowie einer serverlosen Echtzeit-Direktverbindung über WebRTC DataChannels.
\end{cvitems}"""
}
# Alias-Mapping für Rückwärtskompatibilität
PROJECT_ALIASES = {
    "job_tracker": "job-tracker",
    "ml_auditor": "ml-fairness-auditor",
    "virtual_fs": "virtual-filesystem-schedulers",
}


def build_project_block(key: str, all_projects: List[dict]) -> str:
    canonical = PROJECT_ALIASES.get(key, key)
    for p in all_projects:
        p_key = p.get("key") or p.get("repo_name") or ""
        p_canonical = PROJECT_ALIASES.get(p_key, p_key)
        if p_key in (key, canonical) or p_canonical == canonical:
            # Benutzerdefinierte Projekte aus dem Profil niemals mit hardcoded PROJECT_BLOCKS überschreiben
            if p.get("has_custom_content") or canonical not in PROJECT_BLOCKS:
                title_tex = escape_latex(p.get("name") or p.get("title") or p_key)
                tech_tex = escape_latex(p.get("tech") or "Software")
                year_tex = escape_latex(p.get("year") or "Projekt")
                bullets = p.get("bullets") or []
                if isinstance(bullets, list) and bullets:
                    items_tex = "\n".join(f"    \\item {escape_latex(str(b))}" for b in bullets if str(b).strip())
                else:
                    items_tex = f"    \\item {escape_latex(p.get('summary') or title_tex)}"
                return rf"""\textbf{{{title_tex}}} $\mid$ \textit{{{tech_tex}}} \hfill \textbf{{{year_tex}}}
\begin{{cvitems}}
{items_tex}
\end{{cvitems}}"""
    if canonical in PROJECT_BLOCKS:
        return PROJECT_BLOCKS[canonical]
    return ""


def _build_education_tex(profile: dict) -> str:
    from harness.cv_builder import _normalize_education_list

    items = _normalize_education_list(profile)
    lines: List[str] = []
    for item in items:
        title = escape_latex(item["title"])
        inst = escape_latex(item["institution"])
        period = escape_latex(item["period"])
        details = escape_latex(item["details"])
        inst_part = rf" $\mid$ \textit{{{inst}}}" if inst else ""
        period_part = rf" \hfill \textbf{{{period}}}" if period else ""
        lines.append(rf"\textbf{{{title}}}{inst_part}{period_part}\\")
        if details:
            lines.append(rf"{{\small {details}}}\\[2.5pt]")
    return "\n".join(lines)


def _build_experience_tex(profile: dict) -> str:
    from harness.cv_builder import _normalize_experience_list

    items = _normalize_experience_list(profile)
    blocks: List[str] = []
    for item in items:
        role = escape_latex(item["role"])
        org = escape_latex(item["organization"])
        meta_right = " · ".join(x for x in (item["location"], item["period"]) if x)
        org_part = rf" $\mid$ \textit{{{org}}}" if org else ""
        right_part = rf" \hfill \textbf{{{escape_latex(meta_right)}}}" if meta_right else ""
        header = rf"\textbf{{{role}}}{org_part}{right_part}"
        bullets = "".join(f"\n    \\item {escape_latex(b)}" for b in item["bullets"])
        if bullets:
            blocks.append(f"{header}\n\\begin{{cvitems}}{bullets}\n\\end{{cvitems}}")
        else:
            blocks.append(f"{header}\\\\[2pt]")
    return "\n\n".join(blocks)


def _build_certificates_tex(profile: dict) -> str:
    from harness.cv_builder import _normalize_certificates_list

    items = _normalize_certificates_list(profile)
    lines: List[str] = []
    for c in items:
        title = escape_latex(c["title"])
        issuer = escape_latex(c["issuer"])
        year = escape_latex(c["year"])
        issuer_part = rf" $\mid$ \textit{{{issuer}}}" if issuer else ""
        year_part = rf" \hfill \textbf{{{year}}}" if year else ""
        lines.append(rf"\textbf{{{title}}}{issuer_part}{year_part}\\")
    return "\n".join(lines)


def render_cv_tex(
    data: Optional[TailoredApplication] = None,
    selected_projects: Optional[List[str]] = None,
    photo_filename: Optional[str] = None,
    profile_override: Optional[dict] = None,
) -> str:
    from harness.cv_builder import get_profile_preset

    profile = profile_override if profile_override is not None else (load_profile() or PROFILE)
    preset = get_profile_preset(profile)
    headings = preset["headings"]
    skill_labels = preset["skill_labels"]

    # Projekte aus profile.projects (oder Fallback get_portfolio_projects)
    raw_projects = profile.get("projects")
    if isinstance(raw_projects, list) and raw_projects:
        all_projects = []
        for idx, p in enumerate(raw_projects):
            norm = _normalize_project_entry(p, idx=idx)
            if norm:
                all_projects.append(norm)
    elif profile_override is None:
        all_projects = get_portfolio_projects()
    else:
        all_projects = []

    available_keys = [p["key"] for p in all_projects]
    canon_to_actual = {PROJECT_ALIASES.get(k, k): k for k in available_keys}
    if selected_projects:
        valid_keys: List[str] = []
        for k in selected_projects:
            if k in available_keys and k not in valid_keys:
                valid_keys.append(k)
            else:
                mapped = canon_to_actual.get(PROJECT_ALIASES.get(k, k))
                if mapped and mapped not in valid_keys:
                    valid_keys.append(mapped)
        if not valid_keys:
            valid_keys = available_keys
    else:
        valid_keys = available_keys

    proj_order = data.project_order if data is not None else []
    order: List[str] = []
    for k in proj_order:
        actual = k if k in valid_keys else canon_to_actual.get(PROJECT_ALIASES.get(k, k))
        if actual and actual in valid_keys and actual not in order:
            order.append(actual)
    for k in valid_keys:
        if k not in order:
            order.append(k)

    # Maximal 3 Projekte im CV darstellen, damit das Layout kompakt bleibt
    order = order[:3]
    projects_tex = "\n\n".join(b for b in (build_project_block(k, all_projects) for k in order) if b)
    focus_line_tex = escape_latex(data.cv_focus_line) if (data is not None and data.cv_focus_line) else ""

    name_tex = escape_latex(profile.get("name") or f"{profile.get('first_name', '')} {profile.get('last_name', '')}".strip())
    degree_tex = escape_latex(profile.get("degree", ""))
    uni_tex = escape_latex(profile.get("university", ""))
    subtitle_parts = [x for x in (degree_tex, uni_tex) if x]
    subtitle_joined = r" $\cdot$ ".join(subtitle_parts)
    subtitle_line = rf"{{\normalsize {subtitle_joined}}}\\[4pt]" if subtitle_joined else ""

    zip_city = profile.get("zip_city") or f"{profile.get('zip', '')} {profile.get('city', '')}".strip()
    default_addr = ", ".join(x for x in (profile.get("street", ""), zip_city) if x)
    addr_tex = escape_latex(profile.get("address_short") or default_addr)
    phone_tex = escape_latex(profile.get("phone", ""))
    email_raw = (profile.get("email") or profile.get("apply_email") or "").strip()
    email_tex = escape_latex(email_raw)
    portfolio_raw = (profile.get("portfolio_url") or profile.get("linkedin_url") or "").strip()
    github_raw = (profile.get("github_url") or "").strip()
    drivers_tex = escape_latex(profile.get("drivers_license", ""))

    contact_top = r" $\cdot$ ".join(x for x in (addr_tex, phone_tex) if x)
    contact_mid: List[str] = []
    if email_raw:
        contact_mid.append(rf"\mbox{{E-Mail:~\href{{mailto:{email_raw}}}{{{email_tex}}}}}")
    if drivers_tex:
        contact_mid.append(rf"\mbox{{Mobilität:~{drivers_tex}}}")

    contact_web: List[str] = []
    if portfolio_raw:
        disp = escape_latex(profile.get("portfolio_display") or portfolio_raw)
        contact_web.append(rf"\mbox{{Profil:~\href{{{portfolio_raw}}}{{{disp}}}}}")
    if github_raw and (preset.get("show_github") or not portfolio_raw):
        contact_web.append(rf"\mbox{{GitHub:~\href{{{github_raw}}}{{{escape_latex(github_raw)}}}}}")

    contact_lines = []
    if contact_top:
        contact_lines.append(contact_top)
    if contact_mid:
        contact_lines.append(r" $\cdot$ ".join(contact_mid))
    if contact_web:
        contact_lines.append(r" $\cdot$ ".join(contact_web))
    contact_block = r"\\[2pt]".join(contact_lines)

    header_body = rf"""    \raggedright
    {{\huge \textbf{{\color{{primary}}{name_tex}}}}}\\[4pt]
    {subtitle_line}
    \small
    {contact_block}"""

    if photo_filename:
        header_tex = rf"""% --- HEADER MIT FOTO ---
\begin{{minipage}}[c]{{0.78\textwidth}}
{header_body}
\end{{minipage}}
\hfill
\begin{{minipage}}[c]{{0.20\textwidth}}
    \raggedleft
    \fboxsep=0pt\fboxrule=0.6pt%
    \fcolorbox{{grayline}}{{white}}{{%
        \includegraphics[width=2.5cm,height=3.3cm]{{{photo_filename}}}%
    }}
\end{{minipage}}"""
    else:
        header_tex = rf"""% --- HEADER OHNE FOTO ---
\begin{{minipage}}[c]{{\textwidth}}
{header_body}
\end{{minipage}}"""

    body_sections: List[str] = []

    summary_tex = escape_latex(profile.get("summary", ""))
    if summary_tex:
        body_sections.append(rf"\cvsection{{{escape_latex(headings['summary'])}}}" + "\n" + summary_tex)

    experience_tex = _build_experience_tex(profile)
    if experience_tex:
        body_sections.append(rf"\cvsection{{{escape_latex(headings['experience'])}}}" + "\n" + experience_tex)

    education_tex = _build_education_tex(profile)
    if education_tex:
        body_sections.append(rf"\cvsection{{{escape_latex(headings['education'])}}}" + "\n" + education_tex)

    if projects_tex:
        body_sections.append(rf"\cvsection{{{escape_latex(headings['projects'])}}}" + "\n" + projects_tex)

    certs_tex = _build_certificates_tex(profile)
    if certs_tex:
        body_sections.append(rf"\cvsection{{{escape_latex(headings['certificates'])}}}" + "\n" + certs_tex)

    skill_lines: List[str] = []
    skills_langs_tex = escape_latex(profile.get("skills_languages", ""))
    skills_tools_tex = escape_latex(profile.get("skills_tools", ""))
    spoken_langs_tex = escape_latex(profile.get("languages", ""))
    if skills_langs_tex:
        skill_lines.append(rf"\textbf{{{escape_latex(skill_labels['core'])}:}} {skills_langs_tex}")
    if skills_tools_tex:
        skill_lines.append(rf"\textbf{{{escape_latex(skill_labels['tools'])}:}} {skills_tools_tex}")
    if focus_line_tex:
        skill_lines.append(rf"\textbf{{{escape_latex(skill_labels['focus'])}:}} {focus_line_tex}")
    if spoken_langs_tex:
        skill_lines.append(rf"\textbf{{{escape_latex(skill_labels['languages'])}:}} {spoken_langs_tex}")
    if skill_lines:
        body_sections.append(
            rf"\cvsection{{{escape_latex(headings['skills'])}}}" + "\n" + "\\\\\n".join(skill_lines)
        )

    sections_tex = "\n\n".join(body_sections)

    return rf"""\documentclass[10pt,a4paper]{{article}}

\usepackage[utf8]{{inputenc}}
\usepackage[T1]{{fontenc}}
\usepackage{{lmodern}}
\usepackage[margin=1.4cm, top=1.3cm, bottom=1.3cm]{{geometry}}
\usepackage{{xcolor}}
\usepackage{{graphicx}}
\usepackage{{hyperref}}

\definecolor{{primary}}{{RGB}}{{20, 65, 105}}
\definecolor{{textdark}}{{RGB}}{{30, 30, 30}}
\definecolor{{grayline}}{{RGB}}{{180, 185, 190}}

\hypersetup{{
    colorlinks=true,
    linkcolor=primary,
    urlcolor=primary
}}

\pagestyle{{empty}}
\setlength{{\parindent}}{{0pt}}
\setlength{{\parskip}}{{0pt}}

\newcommand{{\cvsection}}[1]{{%
  \vspace{{6pt}}%
  {{\color{{primary}}\large\textbf{{\MakeUppercase{{#1}}}}}}\\[-6pt]%
  {{\color{{grayline}}\rule{{\textwidth}}{{0.6pt}}}}\\[3pt]%
}}

\newenvironment{{cvitems}}{{%
  \begin{{list}}{{\labelitemi}}{{%
    \setlength{{\topsep}}{{2pt}}%
    \setlength{{\partopsep}}{{0pt}}%
    \setlength{{\itemsep}}{{1.2pt}}%
    \setlength{{\parsep}}{{0pt}}%
    \setlength{{\leftmargin}}{{14pt}}%
  }}%
}}{{%
  \end{{list}}%
  \vspace{{6pt}}%
}}

\begin{{document}}
\color{{textdark}}

{header_tex}
\vspace{{2pt}}

{sections_tex}

\end{{document}}
"""


def compile_latex(tex_path: str, work_dir: str) -> str:
    cmd = ["pdflatex", "-interaction=nonstopmode", "-halt-on-error", os.path.basename(tex_path)]
    proc = subprocess.run(cmd, cwd=work_dir, capture_output=True, timeout=30)
    if proc.returncode != 0:
        out_str = proc.stdout.decode("utf-8", errors="replace")[-800:]
        err_str = proc.stderr.decode("utf-8", errors="replace")
        raise RuntimeError(f"pdflatex Fehler für {tex_path}:\n{out_str}\n{err_str}")
    pdf_path = tex_path.replace(".tex", ".pdf")
    if not os.path.exists(pdf_path):
        raise RuntimeError(f"PDF wurde nicht erzeugt: {pdf_path}")
    return pdf_path


def tailor_application(
    app_id: int,
    web_search: bool = True,
    focus_ml: bool = True,
    focus_os: bool = True,
    selected_projects: Optional[List[str]] = None
) -> dict:
    global PROFILE
    PROFILE = load_profile()
    app_data = fetch_application_from_db(app_id)
    job_text = fetch_job_text(app_data.get("job_url") or "")
    web_info = research_company_web(app_data["company"], app_data.get("job_url")) if web_search else ""

    tailored = generate_tailored_content(
        app_data=app_data,
        job_text=job_text,
        web_info=web_info,
        focus_ml=focus_ml,
        focus_os=focus_os,
        selected_projects=selected_projects
    )

    bew_dir, master_dir, out_base_dir = _get_dirs()
    uploads_dir = get_uploads_dir()
    safe_company = sanitize_filename(app_data["company"])
    folder_name = f"{app_id}_{safe_company}"
    out_dir = os.path.join(out_base_dir, folder_name)
    os.makedirs(out_dir, exist_ok=True)

    photo_filename = None
    photo_candidates = []
    if PROFILE.get("photo_path"):
        resolved_photo = resolve_safe_user_file(PROFILE.get("photo_path"), bew_dir, uploads_dir)
        if resolved_photo:
            photo_candidates.append(resolved_photo)
    photo_candidates.extend([
        os.path.join(master_dir, "bewerbungsfoto.jpg"),
        os.path.join(master_dir, "bewerbungsfoto.png"),
    ])
    for photo_src in photo_candidates:
        if photo_src and os.path.isfile(photo_src):
            ext = os.path.splitext(photo_src)[1].lower() or ".jpg"
            photo_filename = f"bewerbungsfoto{ext}"
            photo_dst = os.path.join(out_dir, photo_filename)
            if os.path.abspath(photo_src) != os.path.abspath(photo_dst):
                shutil.copy2(photo_src, photo_dst)
            break

    safe_person = sanitize_filename(
        f"{PROFILE.get('first_name', '')}_{PROFILE.get('last_name', '')}".strip("_")
        or PROFILE.get("name", "Bewerbung")
    )
    cover_name = f"{safe_person}_Anschreiben_{safe_company}"
    cv_name = f"{safe_person}_CV_{safe_company}"

    cover_tex_path = os.path.join(out_dir, f"{cover_name}.tex")
    with open(cover_tex_path, "w", encoding="utf-8") as f:
        f.write(render_cover_letter_tex(tailored))

    plain_cover = "\n\n".join([
        tailored.salutation,
        tailored.paragraph_1_hook,
        tailored.paragraph_2_tech,
        tailored.paragraph_3_experience,
        tailored.paragraph_4_closing,
        f"Mit freundlichen Grüßen\n{PROFILE.get('name', '')}"
    ]).replace("**", "")
    with open(os.path.join(out_dir, "cover_letter.txt"), "w", encoding="utf-8") as f:
        f.write(plain_cover)

    pdflatex_ok = bool(shutil.which("pdflatex"))
    custom_cv_src = resolve_safe_user_file(PROFILE.get("custom_cv_pdf"), bew_dir, uploads_dir)
    use_hybrid = (PROFILE.get("cv_mode") == "hybrid" and custom_cv_src) or (custom_cv_src and not pdflatex_ok)

    if use_hybrid and custom_cv_src:
        cv_pdf = os.path.join(out_dir, f"{cv_name}.pdf")
        if os.path.abspath(custom_cv_src) != os.path.abspath(cv_pdf):
            shutil.copy2(custom_cv_src, cv_pdf)
        if pdflatex_ok:
            cover_pdf = compile_latex(cover_tex_path, out_dir)
        else:
            from harness.pdf_fallback import render_cover_letter_pdf
            cover_pdf = render_cover_letter_pdf(
                PROFILE,
                app_data.get("company", ""),
                app_data.get("position", ""),
                plain_cover,
                os.path.join(out_dir, f"{cover_name}.pdf"),
            )
        return {
            "status": "ok",
            "mode": "hybrid",
            "pdflatex_missing": not pdflatex_ok,
            "app_id": app_id,
            "company": app_data["company"],
            "folder": folder_name,
            "cover_letter_pdf": cover_pdf,
            "cv_pdf": cv_pdf,
            "cover_letter_url": f"/output/{folder_name}/{cover_name}.pdf" if cover_pdf else None,
            "cover_letter_text": plain_cover,
            "cv_url": f"/output/{folder_name}/{cv_name}.pdf",
            "research_summary": tailored.research_summary,
            "project_order": tailored.project_order,
        }

    if not pdflatex_ok:
        from harness.pdf_fallback import render_cover_letter_pdf, render_profile_cv_pdf
        cover_pdf = render_cover_letter_pdf(
            PROFILE,
            app_data.get("company", ""),
            app_data.get("position", ""),
            plain_cover,
            os.path.join(out_dir, f"{cover_name}.pdf"),
        )
        cv_pdf = render_profile_cv_pdf(PROFILE, os.path.join(out_dir, f"{cv_name}.pdf"))
        return {
            "status": "ok",
            "mode": "pdf_fallback",
            "pdflatex_missing": True,
            "app_id": app_id,
            "company": app_data["company"],
            "folder": folder_name,
            "cover_letter_pdf": cover_pdf,
            "cv_pdf": cv_pdf,
            "cover_letter_url": f"/output/{folder_name}/{cover_name}.pdf",
            "cover_letter_text": plain_cover,
            "cv_url": f"/output/{folder_name}/{cv_name}.pdf",
            "research_summary": tailored.research_summary,
            "project_order": tailored.project_order,
        }

    cv_tex_content = render_cv_tex(tailored, selected_projects=selected_projects, photo_filename=photo_filename)
    cv_tex_path = os.path.join(out_dir, f"{cv_name}.tex")
    with open(cv_tex_path, "w", encoding="utf-8") as f:
        f.write(cv_tex_content)

    cover_pdf = compile_latex(cover_tex_path, out_dir)
    cv_pdf = compile_latex(cv_tex_path, out_dir)

    return {
        "status": "ok",
        "mode": "latex",
        "pdflatex_missing": False,
        "app_id": app_id,
        "company": app_data["company"],
        "folder": folder_name,
        "cover_letter_pdf": cover_pdf,
        "cv_pdf": cv_pdf,
        "cover_letter_url": f"/output/{folder_name}/{cover_name}.pdf",
        "cover_letter_text": plain_cover,
        "cv_url": f"/output/{folder_name}/{cv_name}.pdf",
        "research_summary": tailored.research_summary,
        "project_order": tailored.project_order,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Tailoring Agent für Bewerbungsunterlagen")
    parser.add_argument("--id", type=int, required=True, help="Application ID aus applications.db")
    parser.add_argument("--no-web", action="store_true", help="Deaktiviert erweiterte Firmen-Web-Recherche")
    args = parser.parse_args()

    result = tailor_application(args.id, web_search=not args.no_web)
    print(json.dumps(result, indent=2, ensure_ascii=False))
