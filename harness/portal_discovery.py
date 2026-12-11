"""Deutschlandweite, branchenübergreifende Portal-Auswahl & Priorisierung für den Job-Scout via Gemini API."""

from __future__ import annotations

import json
import os
import re
import urllib.parse
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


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
    """Wählt per Gemini API die Top 5-7 deutschen Jobportale inkl. Priorität & Limits für hohe Trefferquote."""
    key = (api_key or os.getenv("GEMINI_API_KEY") or "").strip()
    if not key:
        return build_fallback_platforms(target_roles, location)

    city = _extract_city(location)
    city_slug = _slugify_de(city)

    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=key)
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

        response = None
        for model_name in ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite"):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=PortalPlanSchema,
                        temperature=0.15,
                    ),
                )
                break
            except Exception:
                continue
        if response is None:
            return build_fallback_platforms(target_roles, location)
        plan = PortalPlanSchema.model_validate_json(response.text)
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
