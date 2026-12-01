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


def _extract_primary_role(target_roles: str) -> str:
    raw = (target_roles or "").strip()
    if not raw:
        return "Fachkraft"
    first = re.split(r"[,;\n]+", raw)[0].strip()
    # Klammerzusätze entfernen, damit Such-URLs sauber bleiben
    first = re.sub(r"\([^)]*\)", "", first).strip()
    return first[:60] or "Fachkraft"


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
        return 65, 3
    if priority == 2:
        return 35, 2
    return 20, 1


def _build_platform_entry(rec: PortalRecommendation, city: str) -> Optional[Dict[str, Any]]:
    fam = (rec.platform_family or "").strip().lower()
    role = (rec.role_query or "Fachkraft").strip()
    role_slug = _slugify_de(role) or "jobs"
    city_clean = (city or "").strip()
    city_slug = _slugify_de(city_clean)
    max_items, pages = _priority_limits(int(rec.priority or 2))
    loc_label = city_clean or "Deutschlandweit"

    if fam == "stepstone":
        search_url = (
            f"https://www.stepstone.de/jobs/{role_slug}/in-{city_slug}"
            if city_slug
            else f"https://www.stepstone.de/jobs/{role_slug}"
        )
        return {
            "id": f"stepstone_{city_slug or 'de'}",
            "name": f"StepStone ({role} · {loc_label})",
            "enabled": True,
            "type": "stepstone",
            "search_url": search_url,
            "pages": pages,
            "max_items": max_items,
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
    """Deterministischer Deutschlandweiter Fallback ohne API-Aufruf."""
    role = _extract_primary_role(target_roles)
    city = _extract_city(location)
    city_slug = _slugify_de(city)
    low_role = (target_roles or "").lower()
    is_student = any(k in low_role for k in ("werkstudent", "student", "praktik", "nebenjob", "bachelor"))
    is_remote = "remote" in (location or "").lower()

    recs = [
        PortalRecommendation(platform_family="stepstone", role_query=role, priority=1, reason="Größtes deutsches Jobportal mit breiter Abdeckung für alle Branchen."),
        PortalRecommendation(platform_family="xing", role_query=role, priority=1, reason="Starkes DACH-Netzwerk für Fach-, Büro- und Werkstudierendenstellen."),
        PortalRecommendation(platform_family="arbeitnow", role_query=role, priority=2, reason="Strukturierte deutsche & Remote-Stellen-API ohne Anti-Bot-Blockade."),
    ]
    if is_student and (not city_slug or city_slug in STELLENWERK_CITIES):
        recs.append(PortalRecommendation(platform_family="stellenwerk", role_query=role, priority=2, reason="Offizielles Hochschul-Jobportal für studentische Positionen."))
    if is_student:
        recs.append(PortalRecommendation(platform_family="studentjob", role_query=role, priority=3, reason="Ergänzendes Portal für Werkstudierenden- und Nebenjobs."))
    if is_remote:
        recs.append(PortalRecommendation(platform_family="weworkremotely", role_query=role, priority=3, reason="Passender Remote-Feed für ortsunabhängige Tätigkeiten."))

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
    """Wählt per Gemini API die Top 5-8 deutschen Jobportale inkl. Priorität & Limits für Position & Standort."""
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
Wähle die Top 5 bis 7 besten Jobportale für folgende Suche aus und priorisiere sie (1 = höchste Priorität / 65 Stellen, 2 = mittel / 35 Stellen, 3 = ergänzend / 20 Stellen):

- Gesuchte Positionen / Arbeitsfelder: {target_roles or 'Allgemeine Fachkraft'}
- Standort / Region: {location or 'Deutschlandweit'} (erkannter Stadt-Slug: '{city_slug or 'keiner'}')

Verfügbare Portal-Familien (wähle NUR aus diesen exakten Namen):
- `stepstone`: Deutschlandweit für alle Branchen (Pflege, Handwerk, Büro, IT, Management, Werkstudenten) — höchste Trefferdichte in DE.
- `xing`: Deutschlandweit / DACH für Fachkräfte, Büro, Marketing, IT, Werkstudenten.
- `arbeitnow`: Deutschlandweite API, besonders gut für Office, Marketing, IT, Engineering & Remote.
- `stellenwerk`: Nur sinnvoll bei studentischen / Hochschul-nahen Rollen in deutschen Unistädten (Berlin, Hamburg, München, Köln, Frankfurt, Bochum, Dresden, Leipzig, Hannover, Stuttgart etc.).
- `studentjob`: Nur sinnvoll bei studentischen Stellen, Teilzeit oder Nebenjobs.
- `weworkremotely`: Nur sinnvoll bei Remote-Tech/Digital-Rollen.
- `berlinstartupjobs`: Nur sinnvoll wenn Standort Berlin ist UND Startup/IT/Marketing gesucht wird.

Gib für jedes gewählte Portal einen kurzen, treffenden deutschen `role_query` an (ohne Sonderzeichen, z.B. "Pflegefachkraft" oder "Sachbearbeiter Buchhaltung" oder "Werkstudent Marketing")."""

        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=PortalPlanSchema,
                temperature=0.1,
            ),
        )
        plan = PortalPlanSchema.model_validate_json(response.text)
        seen_ids = set()
        built: List[Dict[str, Any]] = []
        for rec in plan.platforms:
            entry = _build_platform_entry(rec, city)
            if entry and entry["id"] not in seen_ids:
                seen_ids.add(entry["id"])
                built.append(entry)
        return built or build_fallback_platforms(target_roles, location)
    except Exception:
        return build_fallback_platforms(target_roles, location)
