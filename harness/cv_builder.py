"""Branchenübergreifender Master-CV Builder (Presets, PDF/DOCX-Import mit PII-Schutz, HTML-A4-Vorschau)."""

from __future__ import annotations

import base64
import html
import io
import json
import os
import re
import zipfile
from typing import Any, Dict, List, Optional
from xml.etree import ElementTree

from pydantic import BaseModel, Field

from harness.llm import generate_json
from harness.privacy_guard import PiiVault

CV_PRESETS: Dict[str, Dict[str, Any]] = {
    "general": {
        "label": "Allgemein / Büro & Verwaltung",
        "description": "Klassischer, klar strukturierter Lebenslauf für Büro, Verwaltung, Sachbearbeitung, Projektmanagement & Quereinstieg.",
        "headings": {
            "summary": "Kurzprofil",
            "experience": "Berufserfahrung",
            "education": "Aus- & Weiterbildung",
            "projects": "Projekte & Engagement",
            "skills": "Kenntnisse & Kompetenzen",
            "certificates": "Zertifikate & Weiterbildungen",
        },
        "skill_labels": {
            "core": "Fachkenntnisse",
            "tools": "Software & Office-Tools",
            "focus": "Schwerpunkte",
            "languages": "Sprachen",
        },
        "placeholders": {
            "summary": "Zuverlässige Sachbearbeiterin mit 10+ Jahren Erfahrung in Kundenbetreuung, Terminplanung und digitaler Aktenführung.",
            "exp_role": "z.B. Kaufmännische Angestellte / Sachbearbeitung",
            "exp_org": "z.B. Muster GmbH",
            "exp_bullets": "Auftragsbearbeitung und Termin-Koordination\nKundenkorrespondenz telefonisch und schriftlich\nPflege von Stammdaten in MS Office / SAP",
            "edu_title": "z.B. Kauffrau für Büromanagement (IHK)",
            "edu_inst": "z.B. Oberstufenzentrum / IHK Berlin",
            "skills_core": "Kundenbetreuung, Sachbearbeitung, Buchhaltung, Organisation",
            "skills_tools": "MS Office (Word, Excel, Outlook), SAP, DATEV",
            "drivers_license": "z.B. Führerschein Klasse B",
        },
        "show_github": False,
        "show_drivers_license": True,
    },
    "care_social": {
        "label": "Pflege, Gesundheit & Soziales",
        "description": "Fokus auf Praxisstationen, Zielgruppen, Pflegedokumentation, Fortbildungen und Führerschein.",
        "headings": {
            "summary": "Kurzprofil",
            "experience": "Berufliche Praxis & Stationen",
            "education": "Ausbildung & Qualifizierung",
            "projects": "Ehrenamt & Besondere Projekte",
            "skills": "Fachkompetenzen & Dokumentation",
            "certificates": "Fortbildungen & Nachweise",
        },
        "skill_labels": {
            "core": "Fach- & Betreuungskompetenzen",
            "tools": "Dokumentation & Systeme",
            "focus": "Schwerpunkte",
            "languages": "Sprachen",
        },
        "placeholders": {
            "summary": "Empathische Pflegefachkraft mit Erfahrung in der ambulanten und stationären Versorgung sowie strukturierter Pflegedokumentation.",
            "exp_role": "z.B. Pflegefachkraft / Sozialpädagogische Fachkraft",
            "exp_org": "z.B. Diakonie / Klinikum Berlin",
            "exp_bullets": "Grund- und Behandlungspflege nach aktuellen Standards\nDigitale Pflegedokumentation und Dienstübergaben\nAngehörigenberatung und interdisziplinäre Zusammenarbeit",
            "edu_title": "z.B. Examen Gesundheits- und Krankenpflege",
            "edu_inst": "z.B. Pflegeschule Berlin",
            "skills_core": "Grundpflege, Wundversorgung, Angehörigenarbeit, Krisenintervention",
            "skills_tools": "Medifox, Vivendi, MS Office",
            "drivers_license": "z.B. Führerschein Klasse B (eigener PKW)",
        },
        "show_github": False,
        "show_drivers_license": True,
    },
    "trades_logistics": {
        "label": "Handwerk, Technik & Logistik",
        "description": "Übersichtlich für gewerbliche Berufe, Produktion, Lager/Logistik, Wartung und technische Ausbildung.",
        "headings": {
            "summary": "Kurzprofil",
            "experience": "Berufserfahrung",
            "education": "Ausbildung & Qualifizierung",
            "projects": "Arbeitsproben & Projekte",
            "skills": "Technische Kenntnisse",
            "certificates": "Führerscheine & Berechtigungen",
        },
        "skill_labels": {
            "core": "Fach- & Handwerkskenntnisse",
            "tools": "Maschinen, Werkzeuge & EDV",
            "focus": "Einsatzbereiche",
            "languages": "Sprachen",
        },
        "placeholders": {
            "summary": "Erfahrener Fachlagerist mit Staplerschein, hoher Sorgfalt bei Wareneingang/-ausgang und sicherem Umgang mit Scanner-Systemen.",
            "exp_role": "z.B. Fachlagerist / Elektroniker für Betriebstechnik",
            "exp_org": "z.B. Spedition Nord GmbH",
            "exp_bullets": "Wareneingangsprüfung, Kommissionierung und Versandvorbereitung\nBedienung von Gabelstaplern und Handscannern\nEinhaltung von Sicherheits- und Qualitätsstandards",
            "edu_title": "z.B. Ausbildung zum Fachlageristen (IHK)",
            "edu_inst": "z.B. Berufsschule / Ausbildungsbetrieb",
            "skills_core": "Kommissionierung, Inventur, Ladungssicherung, Wartung",
            "skills_tools": "SAP EWM, Handscanner, Gabelstapler, MS Excel",
            "drivers_license": "z.B. Klasse B, CE, Flurfördermittelschein (Stapler)",
        },
        "show_github": False,
        "show_drivers_license": True,
    },
    "it_engineering": {
        "label": "IT, Software & Engineering",
        "description": "Optimiert für Entwickler:innen, Data, Werkstudierende und technische Studiengänge inkl. Projekten & GitHub.",
        "headings": {
            "summary": "Kurzprofil",
            "experience": "Praktische Erfahrung",
            "education": "Ausbildung",
            "projects": "Ausgewählte Projekte",
            "skills": "Kenntnisse & Technologien",
            "certificates": "Zertifikate",
        },
        "skill_labels": {
            "core": "Programmiersprachen & Frameworks",
            "tools": "Systeme & Tools",
            "focus": "Konzepte & Methoden",
            "languages": "Sprachen",
        },
        "placeholders": {
            "summary": "Informatikstudent im 5. Semester mit Fokus auf Python-Backends, Datenpipelines und saubere Web-Interfaces.",
            "exp_role": "z.B. Werkstudent Softwareentwicklung",
            "exp_org": "z.B. Tech GmbH",
            "exp_bullets": "Entwicklung von REST-APIs mit Python und FastAPI\nAutomatisierte Tests und CI/CD-Pipelines\nZusammenarbeit im agilen Team (Scrum, Code Reviews)",
            "edu_title": "z.B. B.Sc. Informatik",
            "edu_inst": "z.B. Technische Universität Berlin",
            "skills_core": "Python, TypeScript, SQL, FastAPI, React",
            "skills_tools": "Linux, Git / GitHub, Docker, PostgreSQL",
            "drivers_license": "Optional",
        },
        "show_github": True,
        "show_drivers_license": False,
    },
    "creative_marketing": {
        "label": "Kreativ, Medien & Marketing",
        "description": "Fokus auf Kampagnen, Portfolio, Content, Design-Tools und messbare Erfolge.",
        "headings": {
            "summary": "Kurzprofil",
            "experience": "Berufserfahrung",
            "education": "Ausbildung & Studium",
            "projects": "Ausgewählte Kampagnen & Projekte",
            "skills": "Kompetenzen & Tools",
            "certificates": "Zertifikate & Auszeichnungen",
        },
        "skill_labels": {
            "core": "Fach- & Kreativkompetenzen",
            "tools": "Tools & Plattformen",
            "focus": "Schwerpunkte",
            "languages": "Sprachen",
        },
        "placeholders": {
            "summary": "Online-Marketing-Managerin mit Fokus auf Content-Strategie, Social Media und datengetriebene Kampagnenoptimierung.",
            "exp_role": "z.B. Junior Online Marketing Manager",
            "exp_org": "z.B. Kreativagentur Berlin",
            "exp_bullets": "Konzeption und Umsetzung von Social-Media-Kampagnen\nRedaktionsplanung, Copywriting und Performance-Reporting\nGestaltung von Visuals in Figma und Adobe Creative Cloud",
            "edu_title": "z.B. B.A. Medien- und Kommunikationswissenschaften",
            "edu_inst": "z.B. Universität der Künste / Hochschule",
            "skills_core": "Content-Strategie, SEO/SEA, Copywriting, Branding",
            "skills_tools": "Figma, Adobe CC, Google Analytics, Canva, Meta Ads",
            "drivers_license": "Optional",
        },
        "show_github": False,
        "show_drivers_license": False,
    },
}


def get_preset(preset_key: Optional[str]) -> Dict[str, Any]:
    key = (preset_key or "general").strip().lower()
    return CV_PRESETS.get(key, CV_PRESETS["general"])


_IT_PRESET_HINT_RE = re.compile(
    r"\b(informatik|computer\s*science|software|developer|entwickl\w*|data\s*science|machine\s*learning|python|java|javascript|typescript|c\+\+|devops|cyber)\b",
    re.IGNORECASE,
)


def get_profile_preset(profile: Optional[dict]) -> Dict[str, Any]:
    """Liest das gesetzte Preset oder leitet bei fehlendem Feld automatisch IT/Engineering aus dem Profil ab."""
    prof = profile if isinstance(profile, dict) else {}
    explicit = (prof.get("cv_preset") or "").strip().lower()
    if explicit in CV_PRESETS:
        return CV_PRESETS[explicit]
    probe = " ".join(
        str(prof.get(k) or "")
        for k in ("degree", "study_focus", "skills_languages", "skills_tools", "github_url")
    )
    if (prof.get("github_url") or "").strip() or _IT_PRESET_HINT_RE.search(probe):
        return CV_PRESETS["it_engineering"]
    return CV_PRESETS["general"]


def extract_cv_text_from_bytes(filename: str, content_bytes: bytes) -> str:
    """Extrahiert Klartext lokal aus PDF (pypdf) oder DOCX (stdlib zipfile+XML)."""
    ext = os.path.splitext(filename or "")[1].lower()
    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(content_bytes))
        parts = []
        for page in reader.pages:
            txt = page.extract_text() or ""
            if txt.strip():
                parts.append(txt.strip())
        return "\n\n".join(parts).strip()

    if ext == ".docx":
        with zipfile.ZipFile(io.BytesIO(content_bytes)) as zf:
            if "word/document.xml" not in zf.namelist():
                raise ValueError("Ungültige DOCX-Datei (word/document.xml fehlt).")
            xml_bytes = zf.read("word/document.xml")
        root = ElementTree.fromstring(xml_bytes)
        paragraphs: List[str] = []
        for p in root.iter():
            if p.tag.endswith("}p") or p.tag == "p":
                texts = [t.text for t in p.iter() if (t.tag.endswith("}t") or t.tag == "t") and t.text]
                line = "".join(texts).strip()
                if line:
                    paragraphs.append(line)
        return "\n".join(paragraphs).strip()

    raise ValueError("Nur PDF- oder DOCX-Dateien werden unterstützt.")


class ImportedExperience(BaseModel):
    role: str = ""
    organization: str = ""
    period: str = ""
    location: str = ""
    bullets: List[str] = Field(default_factory=list)


class ImportedEducation(BaseModel):
    title: str = ""
    institution: str = ""
    period: str = ""
    details: str = ""


class ImportedProject(BaseModel):
    title: str = ""
    tech: str = ""
    year: str = ""
    bullets: List[str] = Field(default_factory=list)


class ImportedCertificate(BaseModel):
    title: str = ""
    issuer: str = ""
    year: str = ""


class ImportedCVSchema(BaseModel):
    cv_preset: str = Field(
        default="general",
        description="Passendste Branche: general, care_social, trades_logistics, it_engineering oder creative_marketing",
    )
    summary: str = Field(default="", description="Kompaktes 2-3-zeiliges Kurzprofil")
    experience: List[ImportedExperience] = Field(default_factory=list)
    education: List[ImportedEducation] = Field(default_factory=list)
    projects: List[ImportedProject] = Field(default_factory=list)
    certificates: List[ImportedCertificate] = Field(default_factory=list)
    skills_languages: str = Field(default="", description="Kommagetrennte Kern-/Fachkenntnisse")
    skills_tools: str = Field(default="", description="Kommagetrennte Software, Systeme oder Werkzeuge")
    languages: str = Field(default="", description="Kommagetrennte Sprachkenntnisse inkl. Niveau")
    drivers_license: str = Field(default="", description="Führerschein / Mobilität falls erwähnt")


def import_cv_with_llm(
    filename: str,
    content_bytes: bytes,
    current_profile: Optional[Dict[str, Any]] = None,
    api_key: Optional[str] = None,
) -> Dict[str, Any]:
    """Extrahiert Lebenslauf-Stationen aus PDF/DOCX mit lokalem PiiVault-Schutz vor dem Gemini-Aufruf."""
    raw_text = extract_cv_text_from_bytes(filename, content_bytes)
    if not raw_text or len(raw_text) < 30:
        raise ValueError("Die Datei enthält keinen auslesbaren Text (evtl. ein reiner Bild-Scan?).")

    vault = PiiVault(current_profile or {})
    vault.seed_from_cv_header(raw_text)
    safe_text = vault.scrub(raw_text[:18000])

    prompt = f"""Du bist ein präziser Lebenslauf-Parser für deutschsprachige Bewerbungsunterlagen.
Analysiere den folgenden (lokal pseudonymisierten) Lebenslauf-Text und extrahiere alle fachlichen Stationen, Ausbildungen, Projekte, Zertifikate und Kenntnisse strukturiert.

WICHTIGE REGELN:
- Behalte Platzhalter wie [KANDIDAT_NAME], [EMAIL], [TELEFON], [ADRESSE] unverändert bei, falls sie vorkommen.
- Erfinde KEINE Stationen, Jahreszahlen oder Kenntnisse.
- Wähle als `cv_preset` genau einen der Werte: `general`, `care_social`, `trades_logistics`, `it_engineering`, `creative_marketing`.
- Fasse Aufgaben pro Berufserfahrung als 2-4 präzise Stichpunkte (`bullets`) zusammen.
- Ordne Berufserfahrung und Ausbildung umgekehrt chronologisch (neueste zuerst).

LEBENSLAUF-TEXT:
{safe_text}
"""
    try:
        parsed_model = generate_json(
            prompt,
            ImportedCVSchema,
            tier="fast",
            temperature=0.1,
            timeout=25,
            api_key=api_key,
            models=["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"],
        )
    except ValueError:
        raise
    except Exception as e:
        raise RuntimeError(f"CV-Import über KI fehlgeschlagen: {e}")
    parsed = parsed_model.model_dump()

    def _unscrub_any(obj: Any) -> Any:
        if isinstance(obj, str):
            return vault.unscrub(obj)
        if isinstance(obj, list):
            return [_unscrub_any(x) for x in obj]
        if isinstance(obj, dict):
            return {k: _unscrub_any(v) for k, v in obj.items()}
        return obj

    restored = _unscrub_any(parsed)

    # Preset-Key absichern
    if restored.get("cv_preset") not in CV_PRESETS:
        restored["cv_preset"] = "general"

    # Projekt-Keys ergänzen, damit Tailoring sie referenzieren kann
    for idx, proj in enumerate(restored.get("projects") or [], 1):
        if isinstance(proj, dict) and not proj.get("key"):
            slug = re.sub(r"[^a-z0-9]+", "_", (proj.get("title") or f"projekt_{idx}").lower()).strip("_")
            proj["key"] = slug[:32] or f"projekt_{idx}"

    return restored


_EXAMPLE_TEMPLATE_FIELDS: Dict[str, str] = {
    "address": "Musterstraße 1, 10115 Berlin",
    "zip_city": "10115 Berlin",
    "study_focus": "Datensysteme, Systemprogrammierung, Relationale Datenbanken, Algorithmen & Datenstrukturen",
    "prior_education": "B.Sc. Informatik an der Universität Potsdam (10/2023–09/2024)",
    "school": "Abitur (Note 2,0)",
    "school_details": "Leistungskurs Informatik",
    "internship": "Praktikant im IT-Bereich (Prozessmanagement, Systemdokumentation)",
}


def _is_example_template_profile(profile: Dict[str, Any]) -> bool:
    if profile.get("custom_cv_pdf"):
        return False
    name = (profile.get("name") or "").strip()
    first = (profile.get("first_name") or "").strip()
    last = (profile.get("last_name") or "").strip()
    email = (profile.get("email") or "").strip()
    has_structured = bool(profile.get("experience") or profile.get("education"))
    if has_structured and (profile.get("cv_preset") or "general") != "it_engineering":
        return False
    return (
        name == "Max Mustermann"
        and first in ("", "Max")
        and last in ("", "Mustermann")
        and email in ("", "max.mustermann@example.com")
    )


def sanitize_profile(profile: Dict[str, Any]) -> Dict[str, Any]:
    """Entfernt geleakte Max-Mustermann-Beispieldaten und leitet zip_city/address sauber ab."""
    if not isinstance(profile, dict):
        return {}
    cleaned = dict(profile)
    is_template = _is_example_template_profile(cleaned)
    if not is_template:
        for field, sample_val in _EXAMPLE_TEMPLATE_FIELDS.items():
            if (cleaned.get(field) or "").strip() == sample_val:
                cleaned[field] = ""

    street = (cleaned.get("street") or "").strip()
    zip_code = (cleaned.get("zip") or "").strip()
    city = (cleaned.get("city") or "").strip()
    derived_zip_city = f"{zip_code} {city}".strip()
    derived_address = ", ".join(p for p in (street, derived_zip_city) if p)

    cur_zip_city = (cleaned.get("zip_city") or "").strip()
    if not cur_zip_city or (
        not is_template
        and cur_zip_city == _EXAMPLE_TEMPLATE_FIELDS["zip_city"]
        and (zip_code, city) != ("10115", "Berlin")
    ):
        cleaned["zip_city"] = derived_zip_city

    cur_address = (cleaned.get("address") or "").strip()
    if not cur_address or (
        not is_template
        and cur_address == _EXAMPLE_TEMPLATE_FIELDS["address"]
        and (street, zip_code, city) != ("Musterstraße 1", "10115", "Berlin")
    ):
        cleaned["address"] = derived_address

    return cleaned


def _encode_photo_data_uri(photo_path: Optional[str]) -> str:
    if not photo_path or not os.path.isfile(photo_path):
        return ""
    ext = os.path.splitext(photo_path)[1].lower()
    mime = "image/png" if ext == ".png" else "image/jpeg"
    try:
        b64 = base64.b64encode(open(photo_path, "rb").read()).decode("ascii")
        return f"data:{mime};base64,{b64}"
    except OSError:
        return ""


def _esc(val: Any) -> str:
    return html.escape(str(val or "").strip())


def _normalize_education_list(profile: Dict[str, Any]) -> List[Dict[str, str]]:
    items = profile.get("education")
    if isinstance(items, list) and any(isinstance(x, dict) and (x.get("title") or x.get("institution")) for x in items):
        return [
            {
                "title": str(x.get("title") or "").strip(),
                "institution": str(x.get("institution") or "").strip(),
                "period": str(x.get("period") or "").strip(),
                "details": str(x.get("details") or "").strip(),
            }
            for x in items
            if isinstance(x, dict) and (x.get("title") or x.get("institution"))
        ]
    # Abwärtskompatibler Fallback auf Alt-Felder
    out: List[Dict[str, str]] = []
    if profile.get("degree") or profile.get("university"):
        out.append({
            "title": str(profile.get("degree") or "").strip(),
            "institution": str(profile.get("university") or "").strip(),
            "period": str(profile.get("study_period") or "").strip(),
            "details": f"Schwerpunkte: {profile.get('study_focus')}" if profile.get("study_focus") else "",
        })
    if profile.get("prior_education_title") or profile.get("prior_education_uni"):
        out.append({
            "title": str(profile.get("prior_education_title") or "").strip(),
            "institution": str(profile.get("prior_education_uni") or "").strip(),
            "period": str(profile.get("prior_education_period") or "").strip(),
            "details": str(profile.get("prior_education_details") or "").strip(),
        })
    elif profile.get("prior_education"):
        out.append({
            "title": str(profile.get("prior_education") or "").strip(),
            "institution": "",
            "period": "",
            "details": "",
        })
    if profile.get("school_title") or profile.get("school"):
        out.append({
            "title": str(profile.get("school_title") or profile.get("school") or "").strip(),
            "institution": str(profile.get("school_name") or "").strip(),
            "period": str(profile.get("school_period") or "").strip(),
            "details": str(profile.get("school_details") or "").strip(),
        })
    return out


def _normalize_experience_list(profile: Dict[str, Any]) -> List[Dict[str, Any]]:
    items = profile.get("experience")
    if isinstance(items, list) and any(isinstance(x, dict) and (x.get("role") or x.get("organization")) for x in items):
        result = []
        for x in items:
            if not isinstance(x, dict) or not (x.get("role") or x.get("organization")):
                continue
            bullets = x.get("bullets") or []
            if isinstance(bullets, str):
                bullets = [b.strip() for b in bullets.splitlines() if b.strip()]
            else:
                bullets = [str(b).strip() for b in bullets if str(b).strip()]
            result.append({
                "role": str(x.get("role") or "").strip(),
                "organization": str(x.get("organization") or "").strip(),
                "period": str(x.get("period") or "").strip(),
                "location": str(x.get("location") or "").strip(),
                "bullets": bullets,
            })
        return result

    # Abwärtskompatibler Fallback auf Alt-Feld `internship`
    internship = str(profile.get("internship") or "").strip()
    if not internship:
        return []
    parts = [p.strip() for p in internship.split("|") if p.strip()]
    if len(parts) >= 2:
        return [{
            "role": parts[0],
            "organization": parts[1],
            "period": "",
            "location": parts[2] if len(parts) > 2 else str(profile.get("city") or "").strip(),
            "bullets": parts[3:],
        }]
    return [{"role": internship, "organization": "", "period": "", "location": "", "bullets": []}]


def _normalize_certificates_list(profile: Dict[str, Any]) -> List[Dict[str, str]]:
    items = profile.get("certificates")
    if not isinstance(items, list):
        return []
    return [
        {
            "title": str(x.get("title") or "").strip(),
            "issuer": str(x.get("issuer") or "").strip(),
            "year": str(x.get("year") or "").strip(),
        }
        for x in items
        if isinstance(x, dict) and x.get("title")
    ]


def render_master_cv_html(
    profile: Dict[str, Any],
    photo_abs_path: Optional[str] = None,
    focus_line: str = "",
) -> str:
    """Rendert einen sauberen, druckoptimierten A4-Lebenslauf als HTML (Fallback ohne pdflatex)."""
    preset = get_preset(profile.get("cv_preset"))
    headings = preset["headings"]
    skill_labels = preset["skill_labels"]

    name = _esc(profile.get("name") or f"{profile.get('first_name', '')} {profile.get('last_name', '')}".strip() or "Lebenslauf")
    subtitle_parts = [x for x in (profile.get("degree"), profile.get("university")) if str(x or "").strip()]
    subtitle = " · ".join(_esc(x) for x in subtitle_parts)

    addr = str(profile.get("address_short") or "").strip()
    if not addr:
        zip_city = str(profile.get("zip_city") or f"{profile.get('zip', '')} {profile.get('city', '')}".strip()).strip()
        addr = ", ".join(x for x in (str(profile.get("street") or "").strip(), zip_city) if x)
    phone = str(profile.get("phone") or "").strip()
    email = str(profile.get("email") or profile.get("apply_email") or "").strip()
    github = str(profile.get("github_url") or "").strip()
    portfolio = str(profile.get("portfolio_url") or profile.get("linkedin_url") or "").strip()
    drivers = str(profile.get("drivers_license") or "").strip()

    contact_line_1 = " · ".join(_esc(x) for x in (addr, phone) if x)
    link_parts = []
    if email:
        link_parts.append(f"E-Mail: <a href=\"mailto:{_esc(email)}\">{_esc(email)}</a>")
    if portfolio:
        link_parts.append(f"Profil: <a href=\"{_esc(portfolio)}\">{_esc(portfolio)}</a>")
    if github and (preset.get("show_github") or not portfolio):
        link_parts.append(f"GitHub: <a href=\"{_esc(github)}\">{_esc(github)}</a>")
    if drivers:
        link_parts.append(f"Mobilität: {_esc(drivers)}")
    contact_line_2 = " · ".join(link_parts)

    photo_uri = _encode_photo_data_uri(photo_abs_path)
    photo_html = f'<img src="{photo_uri}" alt="Bewerbungsfoto" class="cv-photo">' if photo_uri else ""

    sections_html: List[str] = []

    # Kurzprofil
    summary = str(profile.get("summary") or "").strip()
    if summary:
        sections_html.append(f"""
        <section class="cv-section">
          <h2>{_esc(headings['summary'])}</h2>
          <p class="cv-summary">{_esc(summary)}</p>
        </section>""")

    # Berufserfahrung
    exp_list = _normalize_experience_list(profile)
    if exp_list:
        entries = []
        for item in exp_list:
            meta_right = " · ".join(x for x in (item["location"], item["period"]) if x)
            org_part = f' <span class="sep">|</span> <em>{_esc(item["organization"])}</em>' if item["organization"] else ""
            bullets_html = ""
            if item["bullets"]:
                li = "".join(f"<li>{_esc(b)}</li>" for b in item["bullets"])
                bullets_html = f"<ul>{li}</ul>"
            entries.append(f"""
            <div class="cv-entry">
              <div class="cv-entry-head">
                <div><strong>{_esc(item['role'])}</strong>{org_part}</div>
                <div class="cv-period">{_esc(meta_right)}</div>
              </div>
              {bullets_html}
            </div>""")
        sections_html.append(f"""
        <section class="cv-section">
          <h2>{_esc(headings['experience'])}</h2>
          {"".join(entries)}
        </section>""")

    # Aus- & Weiterbildung
    edu_list = _normalize_education_list(profile)
    if edu_list:
        entries = []
        for item in edu_list:
            inst_part = f' <span class="sep">|</span> <em>{_esc(item["institution"])}</em>' if item["institution"] else ""
            details_html = f'<div class="cv-details">{_esc(item["details"])}</div>' if item["details"] else ""
            entries.append(f"""
            <div class="cv-entry">
              <div class="cv-entry-head">
                <div><strong>{_esc(item['title'])}</strong>{inst_part}</div>
                <div class="cv-period">{_esc(item['period'])}</div>
              </div>
              {details_html}
            </div>""")
        sections_html.append(f"""
        <section class="cv-section">
          <h2>{_esc(headings['education'])}</h2>
          {"".join(entries)}
        </section>""")

    # Projekte
    projects = [p for p in (profile.get("projects") or []) if isinstance(p, dict) and p.get("title")]
    if projects:
        entries = []
        for p in projects[:4]:
            tech_part = f' <span class="sep">|</span> <em>{_esc(p.get("tech"))}</em>' if p.get("tech") else ""
            bullets = p.get("bullets") or []
            if isinstance(bullets, str):
                bullets = [b.strip() for b in bullets.splitlines() if b.strip()]
            li = "".join(f"<li>{_esc(b)}</li>" for b in bullets if str(b).strip())
            bullets_html = f"<ul>{li}</ul>" if li else ""
            entries.append(f"""
            <div class="cv-entry">
              <div class="cv-entry-head">
                <div><strong>{_esc(p.get('title'))}</strong>{tech_part}</div>
                <div class="cv-period">{_esc(p.get('year'))}</div>
              </div>
              {bullets_html}
            </div>""")
        sections_html.append(f"""
        <section class="cv-section">
          <h2>{_esc(headings['projects'])}</h2>
          {"".join(entries)}
        </section>""")

    # Zertifikate
    certs = _normalize_certificates_list(profile)
    if certs:
        entries = []
        for c in certs:
            issuer_part = f' <span class="sep">|</span> <em>{_esc(c["issuer"])}</em>' if c["issuer"] else ""
            entries.append(f"""
            <div class="cv-entry compact">
              <div class="cv-entry-head">
                <div><strong>{_esc(c['title'])}</strong>{issuer_part}</div>
                <div class="cv-period">{_esc(c['year'])}</div>
              </div>
            </div>""")
        sections_html.append(f"""
        <section class="cv-section">
          <h2>{_esc(headings['certificates'])}</h2>
          {"".join(entries)}
        </section>""")

    # Kenntnisse & Kompetenzen
    skill_rows = []
    if str(profile.get("skills_languages") or "").strip():
        skill_rows.append((skill_labels["core"], str(profile["skills_languages"]).strip()))
    if str(profile.get("skills_tools") or "").strip():
        skill_rows.append((skill_labels["tools"], str(profile["skills_tools"]).strip()))
    if focus_line.strip():
        skill_rows.append((skill_labels["focus"], focus_line.strip()))
    if str(profile.get("languages") or "").strip():
        skill_rows.append((skill_labels["languages"], str(profile["languages"]).strip()))
    if skill_rows:
        rows_html = "".join(
            f'<div class="cv-skill-row"><strong>{_esc(lbl)}:</strong> {_esc(val)}</div>'
            for lbl, val in skill_rows
        )
        sections_html.append(f"""
        <section class="cv-section">
          <h2>{_esc(headings['skills'])}</h2>
          {rows_html}
        </section>""")

    return f"""<!DOCTYPE html>
<html lang="de">
<head>
  <meta charset="UTF-8">
  <title>Lebenslauf — {name}</title>
  <style>
    @page {{ size: A4; margin: 14mm 16mm; }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      background: #EFE9DC;
      color: #1B1A19;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif;
      font-size: 10.5pt;
      line-height: 1.45;
      padding: 24px 16px 48px;
    }}
    .print-bar {{
      max-width: 210mm;
      margin: 0 auto 16px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      padding: 10px 14px;
      background: #FFFDF7;
      border: 1.5px solid #1B1A19;
      border-radius: 8px;
      box-shadow: 2px 2px 0 rgba(27,26,25,0.16);
      font-size: 13px;
    }}
    .print-btn {{
      background: #F2A900;
      color: #1B1A19;
      border: 1.5px solid #1B1A19;
      border-radius: 6px;
      padding: 7px 14px;
      font-weight: 700;
      cursor: pointer;
    }}
    .page {{
      max-width: 210mm;
      min-height: 297mm;
      margin: 0 auto;
      background: #FFFFFF;
      padding: 16mm 18mm;
      box-shadow: 0 4px 24px rgba(0,0,0,0.10);
    }}
    .cv-header {{
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 18px;
      margin-bottom: 14px;
    }}
    .cv-name {{
      font-size: 22pt;
      font-weight: 700;
      color: #16446D;
      line-height: 1.15;
      margin-bottom: 4px;
    }}
    .cv-sub {{ font-size: 10.5pt; color: #333; margin-bottom: 6px; }}
    .cv-contact {{ font-size: 9.2pt; color: #4A4A4A; line-height: 1.45; }}
    .cv-contact a {{ color: #16446D; text-decoration: none; }}
    .cv-photo {{
      width: 30mm;
      height: 38mm;
      object-fit: cover;
      border: 1px solid #C8C8C8;
      border-radius: 2px;
      flex-shrink: 0;
    }}
    .cv-section {{ margin-top: 13px; }}
    .cv-section h2 {{
      font-size: 10.5pt;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: #16446D;
      border-bottom: 1px solid #B7C7D6;
      padding-bottom: 3px;
      margin-bottom: 7px;
    }}
    .cv-summary {{ font-size: 9.8pt; color: #262626; }}
    .cv-entry {{ margin-bottom: 8px; }}
    .cv-entry.compact {{ margin-bottom: 4px; }}
    .cv-entry-head {{
      display: flex;
      justify-content: space-between;
      align-items: baseline;
      gap: 12px;
      font-size: 10pt;
    }}
    .cv-period {{ font-size: 9.2pt; font-weight: 600; color: #444; white-space: nowrap; }}
    .sep {{ color: #888; margin: 0 3px; }}
    .cv-details {{ font-size: 9.3pt; color: #444; margin-top: 2px; }}
    .cv-entry ul {{ margin: 3px 0 0 16px; font-size: 9.5pt; color: #262626; }}
    .cv-entry li {{ margin-bottom: 2px; }}
    .cv-skill-row {{ font-size: 9.6pt; margin-bottom: 3px; }}
    @media print {{
      body {{ background: #FFFFFF; padding: 0; }}
      .print-bar {{ display: none !important; }}
      .page {{ box-shadow: none; padding: 0; max-width: none; min-height: auto; }}
    }}
  </style>
</head>
<body>
  <div class="print-bar">
    <span><strong>Master-CV Vorschau</strong> — Vorlage: {_esc(preset['label'])}</span>
    <button type="button" class="print-btn" onclick="window.print()">Als PDF drucken / speichern</button>
  </div>
  <main class="page">
    <header class="cv-header">
      <div>
        <div class="cv-name">{name}</div>
        {f'<div class="cv-sub">{subtitle}</div>' if subtitle else ''}
        <div class="cv-contact">
          {f'<div>{contact_line_1}</div>' if contact_line_1 else ''}
          {f'<div>{contact_line_2}</div>' if contact_line_2 else ''}
        </div>
      </div>
      {photo_html}
    </header>
    {"".join(sections_html)}
  </main>
</body>
</html>
"""
