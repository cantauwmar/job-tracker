import json
import os
import re
from typing import Dict, List, Optional, Set, Tuple

try:
    from harness.paths import get_profile_path, get_state_file
except ImportError:
    from paths import get_profile_path, get_state_file

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------------------
# 1. Kuratiertes Skills-Wörterbuch (inspiriert von dach-data-job-market,
#    erweitert für Software Engineering, Web, Systems, AI & IT-Operations)
# ---------------------------------------------------------------------------
SKILLS_CATALOG: Dict[str, dict] = {
    # Sprachen
    "Python":       {"cat": "language", "aliases": [r"\bpython\b"]},
    "SQL":          {"cat": "language", "aliases": [r"\bsql\b"]},
    "C++":          {"cat": "language", "aliases": [r"(?<![a-z0-9])c\+\+(?![a-z0-9])", r"\bcpp\b"]},
    "C#":           {"cat": "language", "aliases": [r"(?<![a-z0-9])c#(?![a-z0-9])", r"\bcsharp\b", r"(?<![a-z0-9.-])\.net\b"]},
    "C":            {"cat": "language", "aliases": [r"(?<![a-z0-9.])c(?![a-z0-9+#.])"]},
    "Java":         {"cat": "language", "aliases": [r"\bjava\b(?!\s*script)"]},
    "JavaScript":   {"cat": "language", "aliases": [r"\bjavascript\b", r"\bjs\b"]},
    "TypeScript":   {"cat": "language", "aliases": [r"\btypescript\b"]},
    "Bash":         {"cat": "language", "aliases": [r"\bbash\b", r"\bshell[- ]?script\w*\b", r"\bzsh\b"]},
    "Go":           {"cat": "language", "aliases": [r"\bgolang\b"]},
    "Rust":         {"cat": "language", "aliases": [r"\brust\b"]},
    "PHP":          {"cat": "language", "aliases": [r"\bphp\b"]},
    "R":            {"cat": "language", "aliases": [r"(?<=[ ,/(])r(?=[ ,/)])"]},
    "Haskell":      {"cat": "language", "aliases": [r"\bhaskell\b"]},
    "Scala":        {"cat": "language", "aliases": [r"\bscala\b"]},
    "Kotlin":       {"cat": "language", "aliases": [r"\bkotlin\b"]},

    # Web, APIs & Frameworks
    "FastAPI":      {"cat": "web",      "aliases": [r"\bfastapi\b"]},
    "Django":       {"cat": "web",      "aliases": [r"\bdjango\b"]},
    "Flask":        {"cat": "web",      "aliases": [r"\bflask\b"]},
    "Node.js":      {"cat": "web",      "aliases": [r"\bnode\.?js\b"]},
    "React":        {"cat": "web",      "aliases": [r"\breact(?:\.js|js)?\b"]},
    "Vue.js":       {"cat": "web",      "aliases": [r"\bvue(?:\.js|js)?\b"]},
    "Angular":      {"cat": "web",      "aliases": [r"\bangular\b"]},
    "Next.js":      {"cat": "web",      "aliases": [r"\bnext\.?js\b"]},
    "Spring Boot":  {"cat": "web",      "aliases": [r"\bspring\s*boot\b", r"\bspring\s*framework\b"]},
    "REST API":     {"cat": "web",      "aliases": [r"\brest[- ]?apis?\b", r"\brestful\b", r"\bopenapi\b"]},
    "GraphQL":      {"cat": "web",      "aliases": [r"\bgraphql\b"]},
    "HTML/CSS":     {"cat": "web",      "aliases": [r"\bhtml5?\b", r"\bcss3?\b", r"\btailwind\b"]},

    # Data, ML & AI
    "LLM / GenAI":  {"cat": "ai",       "aliases": [
        r"\bllms?\b", r"\blarge language models?\b", r"\bgen[- ]?ai\b",
        r"\bgenerative (?:ai|ki)\b", r"\bopenai\b", r"\blangchain\b",
        r"\bagentic\b", r"\bai[- ]?agents?\b", r"\bki[- ]?agent\w*\b",
        r"\bprompt[- ]?engineering\b",
    ]},
    "RAG":          {"cat": "ai",       "aliases": [r"\brag\b", r"\bretrieval[- ]augmented\b"]},
    "Machine Learning": {"cat": "ai",   "aliases": [
        r"\bmachine learning\b", r"\bmaschinelles lernen\b",
        r"\bml[- ]?engineer\w*\b", r"\bdeep learning\b", r"\bnlp\b",
    ]},
    "Pandas":       {"cat": "data",     "aliases": [r"\bpandas\b"]},
    "NumPy":        {"cat": "data",     "aliases": [r"\bnumpy\b"]},
    "Scikit-Learn": {"cat": "data",     "aliases": [r"\bscikit[- ]?learn\b", r"\bsklearn\b"]},
    "PyTorch":      {"cat": "ai",       "aliases": [r"\bpytorch\b"]},
    "TensorFlow":   {"cat": "ai",       "aliases": [r"\btensorflow\b", r"\bkeras\b"]},
    "Spark":        {"cat": "data",     "aliases": [r"\bapache spark\b", r"\bpyspark\b", r"\bspark\b"]},
    "Kafka":        {"cat": "data",     "aliases": [r"\bapache kafka\b", r"\bkafka\b"]},
    "Airflow":      {"cat": "data",     "aliases": [r"\bapache airflow\b", r"\bairflow\b"]},
    "dbt":          {"cat": "data",     "aliases": [r"\bdbt\b"]},
    "Databricks":   {"cat": "data",     "aliases": [r"\bdatabricks\b"]},
    "Snowflake":    {"cat": "data",     "aliases": [r"\bsnowflake\b"]},
    "BigQuery":     {"cat": "data",     "aliases": [r"\bbigquery\b"]},
    "ETL / DWH":    {"cat": "data",     "aliases": [r"\betl\b", r"\bdata warehous\w*\b", r"\bdwh\b", r"\bdatenintegration\b"]},

    # Datenbanken
    "PostgreSQL":   {"cat": "database", "aliases": [r"\bpostgresql\b", r"\bpostgres\b"]},
    "MySQL":        {"cat": "database", "aliases": [r"\bmysql\b", r"\bmariadb\b"]},
    "SQLite":       {"cat": "database", "aliases": [r"\bsqlite\b"]},
    "MongoDB":      {"cat": "database", "aliases": [r"\bmongodb\b"]},
    "Redis":        {"cat": "database", "aliases": [r"\bredis\b"]},
    "Elasticsearch": {"cat": "database", "aliases": [r"\belasticsearch\b"]},
    "MS SQL":       {"cat": "database", "aliases": [r"\bsql server\b", r"\bt-sql\b", r"\bms sql\b"]},

    # Cloud, DevOps & Systeme
    "Linux":        {"cat": "devops",   "aliases": [r"\blinux\b", r"\bubuntu\b", r"\bdebian\b", r"\bposix\b", r"\bunix\b"]},
    "Docker":       {"cat": "devops",   "aliases": [r"\bdocker\b", r"\bcontainer\w*\b"]},
    "Kubernetes":   {"cat": "devops",   "aliases": [r"\bkubernetes\b", r"\bk8s\b"]},
    "Git":          {"cat": "devops",   "aliases": [r"\bgithub\b", r"\bgitlab\b", r"\bgit\b"]},
    "CI/CD":        {"cat": "devops",   "aliases": [r"\bci/cd\b", r"\bgithub actions\b", r"\bgitlab ci\b", r"\bjenkins\b"]},
    "AWS":          {"cat": "cloud",    "aliases": [r"\baws\b", r"\bamazon web services\b"]},
    "Azure":        {"cat": "cloud",    "aliases": [r"\bazure\b"]},
    "GCP":          {"cat": "cloud",    "aliases": [r"\bgcp\b", r"\bgoogle cloud\b"]},
    "Terraform":    {"cat": "devops",   "aliases": [r"\bterraform\b"]},

    # QA, BI & Enterprise
    "Pytest":       {"cat": "qa",       "aliases": [r"\bpytest\b", r"\bunit[- ]?test\w*\b"]},
    "Playwright":   {"cat": "qa",       "aliases": [r"\bplaywright\b", r"\bcypress\b", r"\bselenium\b"]},
    "Power BI":     {"cat": "bi",       "aliases": [r"\bpower\s*bi\b"]},
    "Tableau":      {"cat": "bi",       "aliases": [r"\btableau\b"]},
    "ITIL":         {"cat": "ops",      "aliases": [r"\bitil\b", r"\bservice[- ]?desk\b", r"\bhelpdesk\b"]},
    "IT-Security":  {"cat": "ops",      "aliases": [r"\bisms\b", r"\biso\s*27001\b", r"\bit[- ]?security\b", r"\bcyber[- ]?security\b", r"\bsplunk\b"]},
    "SAP":          {"cat": "ops",      "aliases": [r"\bsap\b"]},
    "Shopify":      {"cat": "ops",      "aliases": [r"\bshopify\b"]},
    "CRM":          {"cat": "ops",      "aliases": [r"\bcrm\b", r"\bsalesforce\b", r"\bhubspot\b", r"\bms dynamics\b"]},
}

# Längste Alias-Muster zuerst kompilieren (verhindert Teilwort-Kollisionen wie Java vs. JavaScript)
_SORTED_PATTERNS: List[Tuple[str, re.Pattern]] = [
    (skill, re.compile(alias, re.IGNORECASE))
    for skill, alias in sorted(
        (
            (s, a)
            for s, meta in SKILLS_CATALOG.items()
            for a in meta["aliases"]
        ),
        key=lambda item: -len(item[1]),
    )
]

_R_CONTEXT_RX = re.compile(
    r"(python|sql|statist|data|daten|analys|sprachen|languages|matlab|pandas)",
    re.IGNORECASE,
)
_C_CONTEXT_RX = re.compile(
    r"(python|java|c\+\+|rust|programmier\w*|coding|posix|linux|embedded|systemprogrammier\w*|kernel|pointer|speicher\w*)",
    re.IGNORECASE,
)

DEFAULT_CANDIDATE_SKILLS: Set[str] = {
    "Python", "SQL", "C", "Java", "JavaScript", "Bash", "Haskell",
    "FastAPI", "REST API", "HTML/CSS",
    "LLM / GenAI", "Machine Learning", "Pandas", "NumPy", "Scikit-Learn",
    "SQLite", "PostgreSQL",
    "Linux", "Git", "Pytest", "Playwright", "ITIL",
}


_DYNAMIC_CACHE: dict = {"path": "", "mtime": -1.0, "patterns": _SORTED_PATTERNS, "candidate_skills": []}


def _get_dynamic_skills_bundle() -> Tuple[List[Tuple[str, re.Pattern]], List[str]]:
    path = get_state_file("skills_catalog.json")
    try:
        mtime = os.path.getmtime(path) if os.path.exists(path) else -1.0
    except OSError:
        mtime = -1.0
    if _DYNAMIC_CACHE["path"] == path and _DYNAMIC_CACHE["mtime"] == mtime:
        return _DYNAMIC_CACHE["patterns"], _DYNAMIC_CACHE["candidate_skills"]

    extra_raw: List[Tuple[str, str]] = []
    cand_skills: List[str] = []
    if mtime >= 0:
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                cat = data.get("catalog") or {}
                if isinstance(cat, dict):
                    for s_name, aliases in cat.items():
                        if isinstance(aliases, list):
                            for a in aliases:
                                if isinstance(a, str) and a.strip():
                                    extra_raw.append((s_name, a))
                cs = data.get("candidate_skills") or []
                if isinstance(cs, list):
                    cand_skills = [str(x).strip() for x in cs if str(x).strip()]
        except Exception:
            pass

    if extra_raw:
        combined_raw = [
            *((s, a) for s, meta in SKILLS_CATALOG.items() for a in meta["aliases"]),
            *extra_raw,
        ]
        compiled: List[Tuple[str, re.Pattern]] = []
        for skill, alias in sorted(combined_raw, key=lambda item: -len(item[1])):
            try:
                compiled.append((skill, re.compile(alias, re.IGNORECASE)))
            except re.error:
                continue
    else:
        compiled = _SORTED_PATTERNS

    _DYNAMIC_CACHE.update({"path": path, "mtime": mtime, "patterns": compiled, "candidate_skills": cand_skills})
    return compiled, cand_skills


def extract_skills(text: str) -> List[str]:
    """Extrahiert erkannte Skills deterministisch mittels Longest-Match-Masking (Basis + dynamischer Katalog)."""
    if not text:
        return []

    patterns, _ = _get_dynamic_skills_bundle()
    remaining = text.lower()
    found: List[str] = []
    seen: Set[str] = set()

    for skill, rx in patterns:
        m = rx.search(remaining)
        if not m:
            continue
        if skill == "R" and not _R_CONTEXT_RX.search(text):
            continue
        if skill == "C" and not _C_CONTEXT_RX.search(text):
            continue

        if skill not in seen:
            found.append(skill)
            seen.add(skill)

        remaining = rx.sub(lambda match: " " * (match.end() - match.start()), remaining)

    return found


def _load_profile_skills() -> Set[str]:
    """Liest Kandidaten-Skills aus dynamischem Katalog & profile.json (mit Default-Fallback)."""
    _, dyn_cand = _get_dynamic_skills_bundle()
    skills: Set[str] = set(dyn_cand) if dyn_cand else set(DEFAULT_CANDIDATE_SKILLS)
    candidates = []
    if os.getenv("JOB_TRACKER_DATA_DIR"):
        candidates.append(get_profile_path())
    candidates.extend([os.path.join(BASE_DIR, "profile.json"), os.path.join(BASE_DIR, "profile.example.json")])
    for p in candidates:
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    prof = json.load(f)
                blob = " ".join(
                    str(prof.get(k, ""))
                    for k in ("skills_languages", "skills_tools", "study_focus", "internship", "prompt_bio")
                )
                skills.update(extract_skills(blob))
                break
            except Exception:
                pass
    return skills


# ---------------------------------------------------------------------------
# 2. Agency- & Personalvermittler-Erkennung (Hays, Univativ, Studitemps & Co.)
# ---------------------------------------------------------------------------
AGENCY_COMPANY_RX = re.compile(
    r"(\bhays\b|\brandstad\b|\bmichael\s+page\b|\bpagegroup\b|\brobert\s+half\b|"
    r"\bexperis\b|\bmanpower\w*\b|\badecco\b|\bferchau\b|\bgulp\b|\bsolcom\b|"
    r"\bamoria\b|\bdarwin\s+recruitment\b|\bhuzzle\b|\bunivativ\b|"
    r"\bacademic\s+work\b|\bstuditemps\b|\bjobvalley\b|\bzenjob\b|"
    r"\byoungcapital\b|\bbrunel\b|\bakkk?odis\b|\bmodis\b|\bdis\s+ag\b|"
    r"\btrenkwalder\b|\bhofmann\s+personal\b|\bpersona\s+service\b|"
    r"\btempo[- ]team\b|\bcomputer\s+futures\b|\bsthree\b|"
    r"\bprogressive\s+recruitment\b|\breal\s+staffing\b|\bharnham\b|"
    r"\bnigel\s+frank\b|\bmason\s+frank\b|\bjefferson\s+frank\b|"
    r"\bratbacher\b|\baustin\s+fraser\b|\bstudentjob\b|"
    r"personalvermittl\w*|personaldienstleist\w*|personalberat\w*|personalservice\w*|"
    r"\bzeitarbeit\w*|\barbeitnehmerüberlassung\b|\barbeitnehmerueberlassung\b|"
    r"\bstaffing\b|\brecruiting\b|\brecruitment\b|\bheadhunter\w*)",
    re.IGNORECASE,
)

AGENCY_TEXT_RX = re.compile(
    r"(im\s+auftrag\s+unseres\s+kunden|für\s+unseren\s+(?:kunden|mandanten)|"
    r"unser\s+mandant\s+ist|arbeitnehmerüberlassung|arbeitnehmerueberlassung|"
    r"im\s+rahmen\s+der\s+personalvermittlung)",
    re.IGNORECASE,
)


def is_agency_posting(
    company: str,
    position: str = "",
    notes: str = "",
    job_url: str = "",
) -> bool:
    """Erkennt Personalvermittler, Zeitarbeitsfirmen und anonyme Vermittlungsportale."""
    comp = (company or "").strip()
    if comp and AGENCY_COMPANY_RX.search(comp):
        return True
    combined = f"{position or ''} {notes or ''}"
    if combined.strip() and AGENCY_TEXT_RX.search(combined):
        return True
    return False


# ---------------------------------------------------------------------------
# 3. Deterministischer Regex-Pre-Filter für scout.py (0 ms, spart LLM-Quota)
# ---------------------------------------------------------------------------
PREFILTER_INITIATIV_RX = re.compile(
    r"(\binitiativbewerbung\b|\btalent\s*pool\b|\bspontanbewerbung\b|\bunsolicited\s+application\b)",
    re.IGNORECASE,
)

PREFILTER_STUDENT_RX = re.compile(
    r"(werkstudent\w*|werksstudent\w*|working\s+student\w*|student\w*|"
    r"\bpraktik\w*|\bintern\b|\binternship\b|\bjunior\b|\btrainee\b|\baushilf\w*|\bteilzeit\b|\bminijob\b)",
    re.IGNORECASE,
)

PREFILTER_SENIOR_RX = re.compile(
    r"(\bsenior\b|\bprincipal\b|\bstaff\s+engineer\b|\bhead\s+of\b|"
    r"\bdirector\b|\bvice\s+president\b|\bvp\s+of\b|\bteam\s*lead\w*\b|"
    r"\bteamleiter\w*\b|\babteilungsleiter\w*\b|\bgeschäftsführer\w*\b|"
    r"\bc-level\b|\bcto\b|\bcio\b|\blead\s+(?:engineer|developer|architect|data)\b)",
    re.IGNORECASE,
)

PREFILTER_APPRENTICE_RX = re.compile(
    r"(\bausbildung\s+(?:zum|zur|als)\b|\bauszubildende[rn]?\b|\bazubi\b|\bschülerpraktik\w*\b)",
    re.IGNORECASE,
)

PREFILTER_OFFTOPIC_TITLE_RX = re.compile(
    r"(\bpflegefachkraft\w*|\bkrankenpfleg\w*|\baltenpfleg\w*|\barzthelfer\w*|"
    r"medizinische[rn]?\s+fachangestellt\w*|\bzahnmedizin\w*|\bphysiotherap\w*|"
    r"\berzieher\w*|\bsozialpädagog\w*|\bhebamme\b|"
    r"\bkellner\w*|\bservicekraft\s+gastronomie\b|\bküchenhilfe\w*|\bbarkeeper\w*|\bbarista\b|"
    r"\breinigungskraft\w*|\bputzhilfe\w*|\bhaushaltshilfe\w*|"
    r"\blagerhelfer\w*|\bkommissionierer\w*|\blieferfahrer\w*|\bkurierfahrer\w*|\bregalauffüller\w*|"
    r"\bkassierer\w*|\beinzelhandelskauf\w*|"
    r"\bcall[- ]?center\b|\btelesales\b|\btelefonist\w*|\boutbound[- ]?telefon\w*|\bflyerverteiler\w*|"
    r"\bsteuerfachangestellt\w*|\brechtsanwaltsfachangestellt\w*|\bnotarfachangestellt\w*|"
    r"\blohnbuchhalt\w*|\bbilanzbuchhalt\w*|"
    r"\bverfahrenstechnik\w*|\belektrotechnik\w*|\bmaschinenbau\w*|\banlagenbau\w*|"
    r"\bautomatisierungstechnik\w*|leittechnik\w*|\bbauingenieur\w*|"
    r"\benergietechnik\w*|\bversorgungstechnik\w*|\bmechatronik\w*)",
    re.IGNORECASE,
)

_HYBRID_IT_TITLE_RX = re.compile(
    r"(software(?:[- ]?(?:entwickl\w*|engineer\w*|architect\w*)|\b)|\bentwickler\w*|"
    r"\b(?:web|app|system|datenbank|backend|frontend|full[- ]?stack|it|ki|ai|cloud)[- ]?entwickl\w*|"
    r"developer|programmier\w*|informatik\w*|computer\s*science|python|\bjava\b|c\+\+|typescript|javascript|"
    r"backend|frontend|full[- ]?stack|data\s*(?:scien\w*|engineer\w*|analy\w*)|"
    r"machine\s*learning|\bml\b|\bai\b|\bki\b|devops|cloud|linux|datenbank\w*|web[- ]?dev\w*|"
    r"\bit[- ]?(?:support|security|admin|system)\w*|\bembedded\b)",
    re.IGNORECASE,
)

PREFILTER_RATER_TRAP_RX = re.compile(
    r"(\bquality\s+assurance\s+rater\b|\bai\s+rater\b|\bsearch\s+quality\s+rater\b|\bki[- ]?texter\w*\b|\bki[- ]?lektor\w*\b)",
    re.IGNORECASE,
)

PREFILTER_DUAL_RX = re.compile(
    r"\b(duales?\s+studium|dual\s+studieren|ausbildungsplatz|auszubildende[rn]?|azubi)\b",
    re.IGNORECASE,
)


def pre_filter_job(
    title: str,
    description: str = "",
    company: str = "",
    allow_dual_study: bool = False,
    target_roles: str = "",
    is_student: bool = True,
) -> Tuple[bool, Optional[str]]:
    """
    Prüft Roh-Inserate lokal vor dem Gemini-Aufruf (branchenoffen anhand target_roles & is_student).
    Gibt (True, None) zurück wenn das Inserat geprüft werden soll,
    oder (False, Ablehnungsgrund) bei klaren Fehlalarmen.
    """
    clean_title = (title or "").strip()
    if not clean_title or len(clean_title) < 3:
        return False, "Leerer oder ungültiger Stellentitel"

    if PREFILTER_INITIATIV_RX.search(clean_title):
        return False, "Initiativbewerbung / Talentpool"

    roles_low = (target_roles or "").lower()
    if not allow_dual_study and PREFILTER_DUAL_RX.search(clean_title):
        return False, "Duales Studium / Ausbildung (nicht gesucht)"

    has_student_marker = bool(PREFILTER_STUDENT_RX.search(clean_title))

    # Bei Vollzeit-/Fachkraft-Suche (is_student=False) offensichtliche Werkstudenten-/Minijob-Stellen herausfiltern
    if not is_student and has_student_marker and not any(k in roles_low for k in ("werkstudent", "student", "praktik", "minijob", "hiwi")):
        return False, "Studenten-/Minijob-Stelle (Vollzeit/Fachkraft gesucht)"

    allow_senior = (not is_student) or any(k in roles_low for k in ("senior", "lead", "head", "director", "manager"))
    if not allow_senior and PREFILTER_SENIOR_RX.search(clean_title) and not has_student_marker:
        return False, "Senior-/Führungsposition ohne Studentenbezug"

    if not allow_dual_study and PREFILTER_APPRENTICE_RX.search(clean_title) and not has_student_marker:
        return False, "Klassische Berufsausbildung / Schülerpraktikum"

    # Branchen-Offtopic-Filter nur anwenden, wenn der Treffer nicht selbst in target_roles gesucht wird
    # und kein hybrider IT-/Software-Bezug im Titel steht (dieser wird vom LLM geprüft)
    offtopic_match = PREFILTER_OFFTOPIC_TITLE_RX.search(clean_title)
    if offtopic_match and not _HYBRID_IT_TITLE_RX.search(clean_title):
        matched_word = offtopic_match.group(0).lower()
        stem = matched_word[:5]
        if not roles_low or (matched_word not in roles_low and stem not in roles_low):
            if is_student or not roles_low:
                return False, "Fachfremde Tätigkeit / Disziplin (z.B. Pflege/Gastronomie/Callcenter/Ingenieurwesen)"

    if PREFILTER_RATER_TRAP_RX.search(clean_title) and not any(k in roles_low for k in ("texter", "lektor", "redaktion", "content")):
        return False, "Reines KI-Text-Rating / Lektorat ohne Fachbezug"

    return True, None


# ---------------------------------------------------------------------------
# 4. Eignungs-Scoring & Skill-Badge-Berechnung (0–99 Punkte)
# ---------------------------------------------------------------------------
_CORE_TECH_ROLE_RX = re.compile(
    r"(software|entwickl|developer|backend|frontend|full[- ]?stack|"
    r"python|data\s*(?:engineer|scien|analy)|machine\s*learning|\bml\b|"
    r"\bai\b|\bki\b|algorithm|datenbank|database|system|linux|cloud|devops|web\s*dev)",
    re.IGNORECASE,
)

_SUPPORT_QA_ROLE_RX = re.compile(
    r"(\bqa\b|quality\s*assurance|test\w*|it[- ]?support|helpdesk|client\s*services|"
    r"admin\w*|infrastruktur|security|isms|splunk|integration|automatisier\w*|it\s*&\s*ki|\bit\b)",
    re.IGNORECASE,
)


def _extract_estimated_mid_wage(notes: str) -> Optional[float]:
    if not notes:
        return None
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*[–-]\s*(\d+(?:[.,]\d+)?)\s*€", notes)
    if m:
        low = float(m.group(1).replace(",", "."))
        high = float(m.group(2).replace(",", "."))
        return (low + high) / 2.0
    return None


def analyze_application(
    company: str,
    position: str,
    job_type: str = "",
    hourly_wage: Optional[float] = None,
    location: str = "",
    notes: str = "",
    job_url: str = "",
    candidate_skills: Optional[Set[str]] = None,
) -> dict:
    """
    Berechnet Eignungsscore (10–99), Skill-Badges (eigene Treffer vs. weitere Job-Skills)
    sowie den Personalvermittler-Status (is_agency).
    """
    own_skills = candidate_skills if candidate_skills is not None else _load_profile_skills()
    full_text = f"{position or ''} {notes or ''}"
    detected_skills = extract_skills(full_text)

    matched_skills = [s for s in detected_skills if s in own_skills]
    extra_skills = [s for s in detected_skills if s not in own_skills]

    agency = is_agency_posting(company=company, position=position, notes=notes, job_url=job_url)

    # 1. Basis-Score nach Rollen-Fit
    pos_text = f"{position or ''} {job_type or ''}"
    jt_norm = str(job_type or "")
    if _CORE_TECH_ROLE_RX.search(position or ""):
        base_score = 64
        base_label = "Core Tech"
    elif _SUPPORT_QA_ROLE_RX.search(position or "") or "IT-Werkstudent" in jt_norm or "IT_STUDENT" in jt_norm:
        base_score = 55
        base_label = "IT / Support"
    elif "Werkstudent" in pos_text or "Working Student" in pos_text or "NON_IT_STUDENT" in jt_norm:
        base_score = 42
        base_label = "Werkstudent"
    else:
        base_score = 30
        base_label = "Sonstige"
    score = base_score
    breakdown = [f"Basis ({base_label}): {base_score}"]

    # 2. Skill-Overlap Bonus (bis zu +25 Punkte)
    skill_weights = [8, 6, 5, 3, 2, 1]
    skill_bonus = sum(skill_weights[i] for i in range(min(len(matched_skills), len(skill_weights))))
    score += skill_bonus
    if skill_bonus > 0:
        breakdown.append(f"Profil-Skills ({len(matched_skills)}): +{skill_bonus}")

    # Kleiner Bonus wenn überhaupt klarer moderner Tech-Stack benannt ist
    if extra_skills and len(matched_skills) > 0:
        stack_bonus = min(len(extra_skills), 3)
        score += stack_bonus
        breakdown.append(f"Tech-Stack: +{stack_bonus}")

    # 3. Gehalts-Signal (-12 bis +8 Punkte)
    effective_wage = hourly_wage if hourly_wage is not None else _extract_estimated_mid_wage(notes or "")
    if effective_wage is not None:
        wage_delta = 0
        if effective_wage >= 19.5:
            wage_delta = 8
        elif effective_wage >= 18.0:
            wage_delta = 5
        elif effective_wage >= 16.5:
            wage_delta = 2
        elif effective_wage < 16.0:
            wage_delta = -12
        if wage_delta != 0:
            score += wage_delta
            sign = "+" if wage_delta > 0 else ""
            breakdown.append(f"Vergütung ({effective_wage:.1f}€/h): {sign}{wage_delta}")

    # 4. Standort-Signal (Berlin / Remote bevorzugt)
    loc_lower = (location or "").lower()
    if "berlin" in loc_lower or "remote" in loc_lower:
        score += 4
        breakdown.append("Berlin/Remote: +4")

    # 5. Personalvermittler-Malus (-18 Punkte)
    if agency:
        score -= 18
        breakdown.append("Vermittler: -18")

    final_score = max(10, min(99, int(round(score))))
    if final_score >= 78:
        tier = "top"
    elif final_score >= 60:
        tier = "good"
    else:
        tier = "base"

    return {
        "is_agency": agency,
        "match_score": final_score,
        "match_tier": tier,
        "score_breakdown": " · ".join(breakdown) + f" = {final_score}%",
        "score_items": breakdown,
        "matched_skills": matched_skills,
        "extra_skills": extra_skills,
    }
