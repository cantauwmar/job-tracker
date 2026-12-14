"""Deutschlandweite, branchenübergreifende Portal-Auswahl & Priorisierung für den Job-Scout via Gemini API."""

from __future__ import annotations

import json
import os
import re
import urllib.parse
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

try:
    from harness.llm import generate_json, has_llm_configured
except ImportError:
    from llm import generate_json, has_llm_configured

try:
    from harness.privacy_guard import PiiVault
except ImportError:
    from privacy_guard import PiiVault


def _slugify_de(text: str) -> str:
    s = (text or "").strip().lower()
    for src, dst in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        s = s.replace(src, dst)
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s


GENERIC_DEGREE_TOKENS = {"bachelor", "master", "studium", "student", "diplom"}


def _extract_role_queries(target_roles: str, max_queries: int = 3) -> List[str]:
    raw = (target_roles or "").strip()
    if not raw:
        return ["Fachkraft"]
    cleaned = re.sub(r"\([^)]*\)", "", raw)
    parts = [p.strip() for p in re.split(r"[,;\n]+", cleaned)]
    queries: List[str] = []
    is_student_ctx = any(k in raw.lower() for k in ("werkstudent", "bachelor", "student", "informatik"))
    for p in parts:
        if not p or p.lower() in GENERIC_DEGREE_TOKENS:
            continue
        q = p.split("/")[0].strip()[:50]
        if not q or q.lower() in GENERIC_DEGREE_TOKENS:
            continue
        if is_student_ctx and "werkstudent" not in q.lower() and len(q.split()) <= 2:
            q = f"Werkstudent {q}"
        if q not in queries:
            queries.append(q)
        if len(queries) >= max_queries:
            break
    return queries or ["Fachkraft"]


def _extract_primary_role(target_roles: str) -> str:
    return _extract_role_queries(target_roles, max_queries=1)[0]


def _extract_city(location: str) -> str:
    raw = (location or "").strip()
    if not raw:
        return ""
    low = raw.lower()
    if any(k in low for k in ("deutschlandweit", "bundesweit", "alle", "remote")):
        # Falls z. B. "Hamburg oder Remote" angegeben wurde, Stadt trotzdem extrahieren
        parts = [p.strip() for p in re.split(r"[,;/]|oder", raw, flags=re.I) if p.strip()]
        for p in parts:
            if not any(x in p.lower() for x in ("deutschlandweit", "bundesweit", "remote", "alle")):
                return p
        return ""
    return re.split(r"[,;/]|oder", raw, flags=re.I)[0].strip()


STELLENWERK_CITIES = {
    "berlin", "hamburg", "bochum", "bonn", "bremen", "dortmund", "dresden",
    "duesseldorf", "duisburg", "essen", "frankfurt", "goettingen", "halle",
    "hannover", "kiel", "koeln", "leipzig", "luebeck", "mainz", "marburg",
    "muenchen", "stuttgart", "wuppertal",
}


class PortalRecommendation(BaseModel):
    platform_family: str = Field(
        description="Einer von: stepstone, xing, arbeitnow, stellenwerk, studentjob, weworkremotely, berlinstartupjobs"
    )
    role_query: str = Field(description="Kurzer, präziser deutscher Suchbegriff für dieses Portal, z.B. 'Pflegefachkraft' oder 'Werkstudent Marketing'")
    priority: int = Field(ge=1, le=3, description="1 = höchste Priorität (viele Treffer), 2 = mittel, 3 = ergänzend")
    reason: str = Field(description="Kurze Begründung (1 Satz)")


class PortalPlanSchema(BaseModel):
    platforms: List[PortalRecommendation] = Field(min_length=4, max_length=8)


def _priority_limits(priority: int) -> tuple[int, int]:
    if priority == 1:
        return 80, 3
    if priority == 2:
        return 50, 2
    return 30, 2


def _build_platform_entry(rec: PortalRecommendation, city: str) -> Optional[Dict[str, Any]]:
    fam = (rec.platform_family or "").strip().lower()
    role = (rec.role_query or "Fachkraft").strip()
    role_slug = _slugify_de(role) or "jobs"
    city_clean = (city or "").strip()
    city_slug = _slugify_de(city_clean)
    max_items, pages = _priority_limits(int(rec.priority or 2))
    loc_label = city_clean or "Deutschlandweit"

    if fam == "stepstone":
        queries = [role]
        extra = getattr(rec, "extra_queries", None) or []
        for q in extra:
            if q not in queries:
                queries.append(q)
        search_urls = [
            f"https://www.stepstone.de/jobs/{_slugify_de(q) or 'jobs'}/in-{city_slug}"
            if city_slug
            else f"https://www.stepstone.de/jobs/{_slugify_de(q) or 'jobs'}"
            for q in queries[:3]
        ]
        return {
            "id": f"stepstone_{city_slug or 'de'}",
            "name": f"StepStone ({role} · {loc_label})",
            "enabled": True,
            "type": "stepstone",
            "search_url": search_urls[0],
            "search_urls": search_urls,
            "pages": max(pages, 4),
            "max_items": max(max_items, 100),
            "priority": rec.priority,
            "reason": rec.reason,
        }

    if fam == "xing":
        params = {"keywords": role}
        if city_clean:
            params["location"] = city_clean
        return {
            "id": f"xing_{city_slug or 'de'}",
            "name": f"XING ({role} · {loc_label})",
            "enabled": True,
            "type": "xing",
            "search_url": f"https://www.xing.com/jobs/search?{urllib.parse.urlencode(params)}",
            "max_items": max_items,
            "priority": rec.priority,
            "reason": rec.reason,
        }

    if fam == "arbeitnow":
        return {
            "id": "arbeitnow_de",
            "name": f"Arbeitnow API ({loc_label})",
            "enabled": True,
            "type": "arbeitnow",
            "api_url": "https://www.arbeitnow.com/api/job-board-api",
            "location_filter": city_clean,
            "pages": pages,
            "max_items": max_items,
            "priority": rec.priority,
            "reason": rec.reason,
        }

    if fam == "stellenwerk":
        sw_city = city_slug if city_slug in STELLENWERK_CITIES else "berlin"
        return {
            "id": f"stellenwerk_{sw_city}",
            "name": f"Stellenwerk {sw_city.capitalize()} (Hochschul-Jobportal)",
            "enabled": True,
            "type": "stellenwerk",
            "url": f"https://www.stellenwerk.de/{sw_city}",
            "city_slug": sw_city,
            "fetch_details": True,
            "max_items": min(max_items, 35),
            "priority": rec.priority,
            "reason": rec.reason,
        }

    if fam == "studentjob":
        sj_url = (
            f"https://www.studentjob.de/nebenjob/{city_slug}"
            if city_slug
            else "https://www.studentjob.de/stellenangebote"
        )
        return {
            "id": f"studentjob_{city_slug or 'de'}",
            "name": f"StudentJob ({loc_label})",
            "enabled": True,
            "type": "studentjob",
            "url": sj_url,
            "max_items": min(max_items, 35),
            "priority": rec.priority,
            "reason": rec.reason,
        }

    if fam == "weworkremotely":
        return {
            "id": "weworkremotely",
            "name": "We Work Remotely (Remote Tech & Digital)",
            "enabled": True,
            "type": "rss",
            "feed_url": "https://weworkremotely.com/categories/remote-programming-jobs.rss",
            "max_items": min(max_items, 25),
            "priority": rec.priority,
            "reason": rec.reason,
        }

    if fam == "berlinstartupjobs":
        return {
            "id": "berlinstartupjobs",
            "name": "Berlin Startup Jobs",
            "enabled": True,
            "type": "rss",
            "feed_url": "https://berlinstartupjobs.com/engineering/feed/",
            "max_items": min(max_items, 25),
            "priority": rec.priority,
            "reason": rec.reason,
        }

    return None


def build_fallback_platforms(target_roles: str, location: str) -> List[Dict[str, Any]]:
    """Breiter, deutschlandweiter Fallback (5-6 Portale) für hohe Trefferquote."""
    role = _extract_primary_role(target_roles)
    city = _extract_city(location)
    city_slug = _slugify_de(city)
    low_role = (target_roles or "").lower()
    low_loc = (location or "").lower()
    is_tech = any(k in low_role for k in ("it", "soft", "dev", "data", "informatik", "tech", "web", "ki", "qa"))
    is_student_or_entry = any(
        k in low_role for k in ("werkstudent", "student", "praktik", "hiwi", "nebenjob", "minijob", "absolvent", "berufseinsteiger", "junior")
    )

    recs = [
        PortalRecommendation(platform_family="stepstone", role_query=role, priority=1, reason="Größtes deutsches Jobportal mit breiter Abdeckung."),
        PortalRecommendation(platform_family="xing", role_query=role, priority=1, reason="Starkes DACH-Netzwerk für Fach-, Büro- und Werkstudierendenstellen."),
        PortalRecommendation(platform_family="arbeitnow", role_query=role, priority=1, reason="Strukturierte deutsche & Remote-Stellen-API ohne Anti-Bot-Blockade."),
    ]
    if is_student_or_entry:
        recs.append(PortalRecommendation(platform_family="stellenwerk", role_query=role, priority=2, reason="Offizielles Hochschul-Jobportal für Einstiegs- und Werkstudierendenstellen."))
        recs.append(PortalRecommendation(platform_family="studentjob", role_query=role, priority=2, reason="Breites Portal für Teilzeit-, Werkstudierenden- und Einstiegsjobs."))
    if is_tech and ("remote" in low_loc or not city_slug):
        recs.append(PortalRecommendation(platform_family="weworkremotely", role_query=role, priority=3, reason="Ergänzender Remote-Feed für IT-/Entwicklungsrollen."))
    if city_slug == "berlin" and is_tech:
        recs.append(PortalRecommendation(platform_family="berlinstartupjobs", role_query=role, priority=3, reason="Lokaler Startup-Feed für Tech-Rollen in Berlin."))

    seen_ids = set()
    out: List[Dict[str, Any]] = []
    for r in recs:
        entry = _build_platform_entry(r, city)
        if entry and entry["id"] not in seen_ids:
            seen_ids.add(entry["id"])
            out.append(entry)
    return out


def discover_portals_with_gemini(
    target_roles: str,
    location: str,
    api_key: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Wählt per KI-API die Top 5-7 deutschen Jobportale inkl. Priorität & Limits für hohe Trefferquote."""
    if not (api_key and api_key.strip()) and not has_llm_configured():
        return build_fallback_platforms(target_roles, location)

    city = _extract_city(location)
    city_slug = _slugify_de(city)

    try:
        prompt = f"""Du bist ein Experte für den deutschen Arbeitsmarkt und Jobportale.
Wähle mindestens 5 bis 7 passende Jobportale aus, um eine möglichst HOHE Trefferquote beim Job-Scouting zu erzielen!
Setze die Priorität bewusst breit (1 = höchste Priorität / 80 Stellen, 2 = mittel / 50 Stellen, 3 = ergänzend / 30 Stellen):

- Gesuchte Positionen / Arbeitsfelder: {target_roles or 'Allgemeine Fachkraft'}
- Standort / Region: {location or 'Deutschlandweit'} (erkannter Stadt-Slug: '{city_slug or 'keiner'}')

Verfügbare Portal-Familien (wähle 5 bis 7 verschiedene aus diesen exakten Namen):
- `stepstone`: Deutschlandweit für alle Branchen — immer mit Priorität 1 aufnehmen.
- `xing`: Deutschlandweit / DACH — immer mit Priorität 1 oder 2 aufnehmen.
- `arbeitnow`: Deutschlandweite Stellen-API (sehr zuverlässig, viele Treffer für Büro, Marketing, IT, Remote) — immer mit Priorität 1 oder 2 aufnehmen.
- `stellenwerk`: Hochschul-Jobportal für deutsche Städte (Berlin, Hamburg, München, Köln, Frankfurt, Bochum, Dresden, Leipzig etc.) — breit aufnehmen für Einstiegs-/Werkstudierenden-/Fachstellen.
- `studentjob`: Deutschlandweites Portal für Werkstudierende, Teilzeit & Einstiegsrollen — gern ergänzend aufnehmen.
- `weworkremotely`: Sinnvoll bei Remote- oder IT/Digital-Rollen.
- `berlinstartupjobs`: Sinnvoll wenn Standort Berlin/Remote oder Startup/IT/Marketing gesucht wird.

Gib pro Portal einen breiten, treffenden deutschen `role_query` an (z.B. "Werkstudent Informatik" oder "Pflegefachkraft" oder "Sachbearbeiter"), damit möglichst viele relevante Treffer gefunden werden."""

        plan = generate_json(
            prompt,
            PortalPlanSchema,
            tier="fast",
            temperature=0.15,
            timeout=20,
            api_key=api_key,
            models=["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"],
        )
        seen_ids = set()
        built: List[Dict[str, Any]] = []
        for rec in plan.platforms:
            entry = _build_platform_entry(rec, city)
            if entry and entry["id"] not in seen_ids:
                seen_ids.add(entry["id"])
                built.append(entry)
        # Falls Gemini weniger als 5 Portale geliefert hat, mit breitem Fallback auffüllen
        if len(built) < 5:
            for fb in build_fallback_platforms(target_roles, location):
                if fb["id"] not in seen_ids:
                    seen_ids.add(fb["id"])
                    built.append(fb)
                if len(built) >= 5:
                    break
        return built or build_fallback_platforms(target_roles, location)
    except Exception:
        return build_fallback_platforms(target_roles, location)


class SearchKeywordsSchema(BaseModel):
    target_roles: str = Field(
        description="Kommagetrennte Liste passender deutscher/englischer Suchbegriffe & Zielrollen für Jobportale (5-10 Begriffe)"
    )
    forbidden_fields: str = Field(
        description="Kommagetrennte Liste auszuschließender Jobtypen, Branchen oder Begriffe"
    )


def _split_csv_unique(raw: str) -> List[str]:
    out: List[str] = []
    seen = set()
    for part in re.split(r"[,;\n]+", raw or ""):
        clean = part.strip()
        if not clean:
            continue
        low = clean.lower()
        if low not in seen:
            seen.add(low)
            out.append(clean)
    return out


def _as_str(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, str):
        return val.strip()
    return str(val).strip()


def _resolve_is_student(profile: Dict[str, Any], current_settings: Optional[Dict[str, Any]] = None) -> bool:
    for src in (profile, current_settings or {}):
        raw_flag = src.get("is_student")
        if isinstance(raw_flag, bool):
            return raw_flag
        if isinstance(raw_flag, str):
            low_flag = raw_flag.strip().lower()
            if low_flag in ("true", "1", "ja", "yes"):
                return True
            if low_flag in ("false", "0", "nein", "no"):
                return False
    if _as_str(profile.get("semester")):
        return True
    avail = _as_str(profile.get("availability")).lower()
    if any(k in avail for k in ("wochenstunden", "semester", "werkstudent")):
        return True
    return False


def _extract_profile_keywords(profile: Dict[str, Any]) -> tuple[str, List[str]]:
    degree_raw = _as_str(profile.get("degree"))
    if not degree_raw and isinstance(profile.get("education"), list):
        for edu in profile["education"]:
            if isinstance(edu, dict) and _as_str(edu.get("degree")):
                degree_raw = _as_str(edu.get("degree"))
                break
    field = re.sub(
        r"\b(?:b\.?sc\.?|m\.?sc\.?|b\.?a\.?|m\.?a\.?|b\.?eng\.?|m\.?eng\.?|bachelor|master|diplom|of science|of arts)\b",
        "",
        degree_raw,
        flags=re.IGNORECASE,
    ).strip(" .,-–/")

    skill_sources = [
        _as_str(profile.get("skills_languages")),
        _as_str(profile.get("skills_tools")),
        _as_str(profile.get("study_focus")),
    ]
    if isinstance(profile.get("projects"), list):
        for proj in profile["projects"][:5]:
            if isinstance(proj, dict) and _as_str(proj.get("tech")):
                skill_sources.append(_as_str(proj.get("tech")))
    if isinstance(profile.get("experience"), list):
        for exp in profile["experience"][:5]:
            if isinstance(exp, dict) and _as_str(exp.get("role")):
                skill_sources.append(_as_str(exp.get("role")))

    skills: List[str] = []
    seen = set()
    for src in skill_sources:
        for item in re.split(r"[,;/\n]+", str(src)):
            tok = item.strip()
            if not tok or len(tok) > 35:
                continue
            low = tok.lower()
            if low not in seen:
                seen.add(low)
                skills.append(tok)

    if not field and not skills:
        bio = f"{_as_str(profile.get('summary'))} {_as_str(profile.get('prompt_bio'))} {_as_str(profile.get('cv_text'))}".lower()
        for kw, label in (
            ("informatik", "Informatik"),
            ("software", "Softwareentwicklung"),
            ("python", "Python"),
            ("java", "Java"),
            ("data", "Data Science"),
            ("marketing", "Marketing"),
            ("pflege", "Pflegefachkraft"),
            ("bwl", "BWL"),
            ("wirtschaft", "Wirtschaftswissenschaften"),
        ):
            if kw in bio and label.lower() not in seen:
                seen.add(label.lower())
                skills.append(label)

    return field, skills


def _apply_keyword_guardrails(
    target_roles: str,
    forbidden_fields: str,
    has_semester: bool,
    is_student: bool,
) -> tuple[str, str]:
    roles = _split_csv_unique(target_roles)
    bans = _split_csv_unique(forbidden_fields)
    bans_low = {b.lower() for b in bans}

    if has_semester:
        for req_ban in ("Duales Studium", "Ausbildung"):
            if req_ban.lower() not in bans_low:
                bans.append(req_ban)
                bans_low.add(req_ban.lower())

    if not is_student:
        roles = [r for r in roles if "werkstud" not in r.lower()]
        if "werkstudent" not in bans_low:
            bans.append("Werkstudent")
            bans_low.add("werkstudent")

    return ", ".join(roles), ", ".join(bans)


def _fallback_keywords_and_banwords(
    profile: Optional[Dict[str, Any]],
    current_settings: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    prof = profile if isinstance(profile, dict) else {}
    settings = current_settings if isinstance(current_settings, dict) else {}
    has_semester = bool(_as_str(prof.get("semester")))
    is_student = _resolve_is_student(prof, settings)
    field, skills = _extract_profile_keywords(prof)

    roles: List[str] = []
    if is_student:
        if field:
            roles.append(f"Werkstudent {field}")
            roles.append(f"Praktikum {field}")
        for sk in skills[:4]:
            roles.append(sk if "werkstud" in sk.lower() else f"Werkstudent {sk}")
        if field:
            roles.append(f"Studentische Hilfskraft {field}")
        if not roles:
            roles.extend(["Werkstudent", "Praktikum", "Studentische Hilfskraft"])
    else:
        if field:
            roles.append(field)
            roles.append(f"Junior {field}")
        for sk in skills[:4]:
            if "werkstud" not in sk.lower():
                roles.append(sk)
        if not roles:
            existing = _as_str(settings.get("target_roles"))
            if existing:
                roles.extend(r for r in _split_csv_unique(existing) if "werkstud" not in r.lower())
            if not roles:
                roles.extend(["Fachkraft", "Sachbearbeitung", "Einstiegsposition"])

    bans: List[str] = ["Call Center", "Telesales", "Unbezahlte Praktika"]
    if has_semester:
        bans.extend(["Duales Studium", "Ausbildung", "Schülerpraktikum"])
    if not is_student:
        bans.extend(["Werkstudent", "Werkstudententätigkeit", "Duales Studium", "Ausbildung"])
    else:
        bans.extend(["Senior", "Lead", "Vollzeit-Festanstellung (40h)"])

    target_str, ban_str = _apply_keyword_guardrails(
        ", ".join(_split_csv_unique(", ".join(roles))[:8]),
        ", ".join(_split_csv_unique(", ".join(bans))),
        has_semester=has_semester,
        is_student=is_student,
    )
    if not target_str:
        target_str = "Werkstudent, Praktikum" if is_student else "Fachkraft, Sachbearbeitung, Einstiegsposition"
    return {
        "target_roles": target_str,
        "forbidden_fields": ban_str,
        "source": "fallback",
    }


def generate_search_keywords_and_banwords(
    profile: Optional[Dict[str, Any]],
    current_settings: Optional[Dict[str, Any]] = None,
    api_key: Optional[str] = None,
) -> Dict[str, Any]:
    """Leitet passende target_roles und forbidden_fields aus dem Profil ab (mit PiiVault-Pseudonymisierung)."""
    prof = profile if isinstance(profile, dict) else {}
    settings = current_settings if isinstance(current_settings, dict) else {}

    if not (api_key and api_key.strip()) and not has_llm_configured():
        return _fallback_keywords_and_banwords(prof, settings)

    has_semester = bool(_as_str(prof.get("semester")))
    is_student = _resolve_is_student(prof, settings)

    profile_lines = [
        f"- Studiengang / Abschluss: {_as_str(prof.get('degree')) or 'nicht angegeben'}",
        f"- Hochschule: {_as_str(prof.get('university')) or 'nicht angegeben'}",
        f"- Fachsemester: {_as_str(prof.get('semester')) or 'nicht angegeben'}",
        f"- Studentenstatus (is_student): {'Ja' if is_student else 'Nein'}",
        f"- Verfügbarkeit: {_as_str(prof.get('availability')) or 'nicht angegeben'}",
        f"- Studienschwerpunkte: {_as_str(prof.get('study_focus')) or 'nicht angegeben'}",
        f"- Programmiersprachen / Kernkompetenzen: {_as_str(prof.get('skills_languages')) or 'nicht angegeben'}",
        f"- Tools / Frameworks: {_as_str(prof.get('skills_tools')) or 'nicht angegeben'}",
        f"- Praxiserfahrung / Praktikum: {_as_str(prof.get('internship')) or 'nicht angegeben'}",
        f"- Vorbildung: {_as_str(prof.get('prior_education')) or 'nicht angegeben'}",
    ]
    if _as_str(prof.get("summary")):
        profile_lines.append(f"- Zusammenfassung: {_as_str(prof.get('summary'))[:600]}")
    if isinstance(prof.get("experience"), list) and prof["experience"]:
        exp_items = [
            f"{_as_str(e.get('role'))} ({_as_str(e.get('organization'))})".strip(" ()")
            for e in prof["experience"][:4]
            if isinstance(e, dict) and (_as_str(e.get("role")) or _as_str(e.get("organization")))
        ]
        if exp_items:
            profile_lines.append(f"- Berufserfahrung: {', '.join(exp_items)}")
    if isinstance(prof.get("projects"), list) and prof["projects"]:
        proj_items = [
            f"{_as_str(p.get('title'))} [{_as_str(p.get('tech'))}]".strip()
            for p in prof["projects"][:4]
            if isinstance(p, dict) and _as_str(p.get("title"))
        ]
        if proj_items:
            profile_lines.append(f"- Projekte: {', '.join(proj_items)}")

    bio_snippet = (_as_str(prof.get("prompt_bio")) or _as_str(prof.get("cv_text"))).strip()
    if bio_snippet:
        profile_lines.append(f"- Kurzprofil / CV-Auszug: {bio_snippet[:1500]}")

    location = _as_str(settings.get("location")) or "Deutschlandweit"
    rules = [
        "1. Leite 5 bis 9 konkrete, praxisnahe Suchbegriffe (`target_roles`) für deutsche Jobportale ab, passend zu Abschluss, Schwerpunkten und Skills.",
        "2. Leite passende Ausschluss-Begriffe (`forbidden_fields`) ab, um unpassende Stellen zuverlässig herauszufiltern.",
    ]
    if has_semester:
        rules.append("3. Da ein Fachsemester angegeben ist (bereits immatrikuliert), schließe 'Duales Studium' und 'Ausbildung' zwingend in `forbidden_fields` aus.")
    if is_student:
        rules.append("4. Fokus auf Werkstudenten-, Praktikums- oder studentische Einstiegsstellen; Senior-/Lead-Positionen in `forbidden_fields` ausschließen.")
    else:
        rules.append("4. Da `is_student=False` ist, KEINE Werkstudenten-Rollen vorschlagen und 'Werkstudent' zwingend in `forbidden_fields` ausschließen.")

    raw_prompt = (
        "Du bist ein Experte für Job-Scouting auf dem deutschen Arbeitsmarkt.\n"
        "Analysiere das folgende Kandidatenprofil und erstelle optimale Suchbegriffe und Ausschluss-Kriterien.\n\n"
        f"Standort-Fokus: {location}\n"
        "Kandidatenprofil:\n"
        + "\n".join(profile_lines)
        + "\n\nRegeln:\n"
        + "\n".join(rules)
    )

    vault = PiiVault(prof)
    if bio_snippet:
        vault.seed_from_cv_header(bio_snippet)
    scrubbed_prompt = vault.scrub(raw_prompt)

    try:
        res = generate_json(
            scrubbed_prompt,
            SearchKeywordsSchema,
            tier="fast",
            temperature=0.2,
            timeout=20,
            api_key=api_key,
        )
        roles_unscrubbed = vault.unscrub(res.target_roles or "")
        bans_unscrubbed = vault.unscrub(res.forbidden_fields or "")
        target_str, ban_str = _apply_keyword_guardrails(
            roles_unscrubbed,
            bans_unscrubbed,
            has_semester=has_semester,
            is_student=is_student,
        )
        if not target_str:
            return _fallback_keywords_and_banwords(prof, settings)
        return {
            "target_roles": target_str,
            "forbidden_fields": ban_str,
            "source": "llm",
        }
    except Exception:
        return _fallback_keywords_and_banwords(prof, settings)
