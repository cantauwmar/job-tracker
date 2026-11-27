import concurrent.futures
import json
import os
import re
import sqlite3
from typing import Any, List, Optional, Tuple
from urllib.parse import urljoin, urlparse, urlunparse

import requests
from bs4 import BeautifulSoup

try:
    from harness.paths import get_db_path
except ImportError:
    from paths import get_db_path

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.abspath(os.path.join(BASE_DIR, ".."))
DB_PATH = get_db_path()

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:130.0) Gecko/20100101 Firefox/130.0",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "de,en-US;q=0.7,en;q=0.3",
}

ALLOWED_DELETE_STATUSES = {"Entwurf", "DRAFT"}

DEAD_PHRASES = [
    # German
    "diese stellenanzeige ist leider nicht mehr aktuell",
    "diese stellenanzeige ist nicht mehr verfügbar",
    "diese stelle ist nicht mehr verfügbar",
    "dieses jobangebot ist leider nicht mehr verfügbar",
    "dieses stellenangebot existiert nicht mehr",
    "anzeige nicht mehr online",
    "anzeige ist nicht mehr aktiv",
    "anzeige wurde deaktiviert",
    "stellenangebot wurde entfernt",
    "stellenangebot ist nicht mehr verfügbar",
    "stellenangebot nicht mehr verfügbar",
    "stellenanzeige ist abgelaufen",
    "stelle wurde bereits besetzt",
    "stelle ist bereits besetzt",
    "nicht mehr online",
    "nicht mehr verfügbar",
    "dieser job ist leider abgelaufen",
    "leider abgelaufen",
    "bewerbungsfrist abgelaufen",
    "bewerbungsphase beendet",
    # English
    "no longer available",
    "this position is no longer available",
    "position is no longer available",
    "job posting is no longer available",
    "job you are looking for is no longer available",
    "no longer accepting applications",
    "not accepting applications at this time",
    "not accepting further applications",
    "not accepting new applications",
    "no longer open",
    "position has been filled",
    "this role has been filled",
    "position has closed",
    "job is closed",
    "job has been closed",
    "application is closed",
    "applications are closed",
    "this job has expired",
    "job posting has expired",
    "job not found",
    "job does not exist",
    "couldn't find that job",
    "could not find that job",
    "we couldn't find the job",
]

ATS_DOMAINS = (
    "greenhouse.io",
    "lever.co",
    "join.com",
    "personio.de",
    "personio.com",
    "myworkdayjobs.com",
    "ashbyhq.com",
    "smartrecruiters.com",
    "recruitee.com",
    "bamboohr.com",
    "workable.com",
    "softgarden.io",
    "softgarden.de",
    "softgarden",
    "d.vinci",
    "dvinci",
    "icims.com",
    "taleo.net",
    "jobvite.com",
    "breezy.hr",
    "pinpointhq.com",
)

STRONG_APPLY_PHRASES = (
    "jetzt bewerben",
    "online bewerben",
    "direkt bewerben",
    "zur bewerbung",
    "extern bewerben",
    "auf unternehmenswebsite bewerben",
    "apply now",
    "apply on company site",
    "apply on employer",
    "apply for this job",
    "apply for this position",
    "apply externally",
    "easy apply",
)

APPLY_PATH_HINTS = (
    "/apply",
    "/bewerben",
    "/bewerbung",
    "/job-application",
)

NON_APPLY_KEYWORDS = (
    "datenschutz",
    "privacy",
    "impressum",
    "imprint",
    "cookie",
    "nutzungsbedingungen",
    "terms",
    "agb",
    "hilfe",
    "help",
    "faq",
    "merkzettel",
    "saved",
    "job-alert",
    "jobalert",
    "melden",
    "report",
    "teilen",
    "share",
    "filter",
    "suche",
    "search",
    "newsletter",
    "gehalt",
    "salary",
    "karriere-tipps",
    "bewerbungstipps",
    "feedback",
)

SOCIAL_SHARE_DOMAINS = (
    "facebook.com",
    "twitter.com",
    "x.com",
    "instagram.com",
    "youtube.com",
    "whatsapp.com",
    "t.me",
    "pinterest.com",
)

AUTH_WALL_CONTENT_PHRASES = (
    "verify you are human",
    "checking your browser",
    "enable javascript and cookies",
    "attention required! | cloudflare",
    "bitte bestätigen sie, dass sie kein roboter sind",
    "bitte melden sie sich an",
    "anmelden, um sich zu bewerben",
    "anmelden um fortzufahren",
    "registrieren oder anmelden",
    "please sign in",
    "please log in",
    "sign in to apply",
    "log in to apply",
    "sign in to continue",
    "log in to continue",
    "you must be logged in",
    "login required",
    "authentication required",
    "access denied",
)


def _normalize_url_for_compare(url: str) -> str:
    parsed = urlparse(url.strip())
    path = parsed.path.rstrip("/") or "/"
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), path, parsed.params, parsed.query, ""))


def _is_auth_wall_url(url: str) -> bool:
    if not url:
        return False
    lower = url.strip().lower()
    if lower.startswith("mailto:"):
        return False
    parsed = urlparse(lower)
    host = parsed.netloc
    path = parsed.path
    query = parsed.query

    if host.startswith(("accounts.", "login.", "auth.", "sso.")):
        return True

    auth_path_markers = (
        "/login",
        "/signin",
        "/sign-in",
        "/anmelden",
        "/auth/",
        "/uas/login",
        "/authwall",
        "/oauth/",
        "/sso/",
        "/checkpoint/",
    )
    if any(marker in path for marker in auth_path_markers):
        return True

    if ("stepstone." in host or "xing." in host or "linkedin." in host) and (
        "login" in path or "event=login" in query or "authwall" in path
    ):
        return True

    return False


def _is_auth_wall_content(visible_text: str) -> bool:
    if not visible_text:
        return False
    return any(phrase in visible_text for phrase in AUTH_WALL_CONTENT_PHRASES)


def _is_ats_url(url: str) -> bool:
    lower = url.lower()
    parsed = urlparse(lower)
    host = parsed.netloc
    path = parsed.path
    if any(domain in host for domain in ATS_DOMAINS):
        return True
    if any(hint in path for hint in APPLY_PATH_HINTS):
        return True
    return False


def _resolve_candidate_url(raw_url: str, base_url: str) -> Optional[str]:
    if not raw_url:
        return None
    candidate = raw_url.strip()
    lower = candidate.lower()
    if not candidate or lower.startswith(("#", "javascript:", "tel:", "data:")):
        return None
    if lower.startswith("mailto:"):
        return candidate

    resolved = urljoin(base_url, candidate)
    parsed = urlparse(resolved)
    if parsed.scheme.lower() not in ("http", "https", "mailto"):
        return None

    # Ignore self-referential or fragment-only links to the same Hop-1 page
    if _normalize_url_for_compare(resolved) == _normalize_url_for_compare(base_url):
        return None

    return resolved


def _has_non_apply_signal(text: str, href: str) -> bool:
    text_lower = text.lower()
    href_lower = href.lower()
    parsed = urlparse(href_lower)
    if any(domain in parsed.netloc for domain in SOCIAL_SHARE_DOMAINS):
        return True
    if "linkedin.com/share" in href_lower or "xing.com/share" in href_lower:
        return True

    has_strong_cta = any(phrase in text_lower for phrase in STRONG_APPLY_PHRASES)
    if has_strong_cta:
        return False

    if any(re.search(rf"\b{re.escape(kw)}\b", text_lower) for kw in NON_APPLY_KEYWORDS):
        return True

    if not _is_ats_url(href_lower):
        path_lower = parsed.path
        non_apply_path_segments = (
            "/datenschutz",
            "/privacy",
            "/impressum",
            "/imprint",
            "/cookie",
            "/terms",
            "/agb",
            "/faq",
            "/suche",
            "/search",
            "/newsletter",
            "/karriere-tipps",
            "/bewerbungstipps",
        )
        if any(seg in path_lower for seg in non_apply_path_segments):
            return True

    return False


def _iter_json_ld_objects(data: Any):
    if isinstance(data, dict):
        yield data
        graph = data.get("@graph")
        if isinstance(graph, list):
            for item in graph:
                yield from _iter_json_ld_objects(item)
    elif isinstance(data, list):
        for item in data:
            yield from _iter_json_ld_objects(item)


def _extract_json_ld_candidates(soup: BeautifulSoup, base_url: str) -> List[Tuple[int, str]]:
    candidates: List[Tuple[int, str]] = []
    for script in soup.find_all("script", attrs={"type": re.compile(r"ld\+json", re.I)}):
        raw_json = script.string or script.get_text()
        if not raw_json or not raw_json.strip():
            continue
        try:
            parsed_json = json.loads(raw_json)
        except (ValueError, TypeError):
            continue

        for obj in _iter_json_ld_objects(parsed_json):
            obj_type = obj.get("@type")
            types = obj_type if isinstance(obj_type, list) else [obj_type]
            if not any(isinstance(t, str) and t.lower() == "jobposting" for t in types):
                continue

            raw_entries: List[Tuple[str, int]] = []

            def _collect_url_values(val: Any, bonus: int, require_url_prefix: bool = False):
                if isinstance(val, str):
                    s = val.strip()
                    if s and (
                        not require_url_prefix
                        or s.lower().startswith(("http://", "https://", "mailto:", "/"))
                    ):
                        raw_entries.append((s, bonus))
                elif isinstance(val, dict):
                    for nested_key in ("url", "@id", "urlTemplate"):
                        nested_val = val.get(nested_key)
                        if isinstance(nested_val, str) and nested_val.strip():
                            raw_entries.append((nested_val.strip(), bonus))
                elif isinstance(val, list):
                    for item in val:
                        _collect_url_values(item, bonus, require_url_prefix=require_url_prefix)

            _collect_url_values(obj.get("applyUrl"), bonus=20)
            _collect_url_values(obj.get("directApply"), bonus=20, require_url_prefix=True)
            _collect_url_values(obj.get("sameAs"), bonus=0)
            _collect_url_values(obj.get("url"), bonus=0)

            potential_action = obj.get("potentialAction")
            actions = potential_action if isinstance(potential_action, list) else [potential_action]
            for action in actions:
                if isinstance(action, dict):
                    _collect_url_values(action.get("target"), bonus=15)

            for raw_u, key_bonus in raw_entries:
                resolved = _resolve_candidate_url(raw_u, base_url)
                if not resolved or _has_non_apply_signal("", resolved):
                    continue
                score = (65 if _is_ats_url(resolved) else 35) + key_bonus
                # Prefer cross-domain external apply URLs over generic same-domain links
                if urlparse(resolved).netloc.lower() != urlparse(base_url).netloc.lower():
                    score += 15
                candidates.append((score, resolved))

    return candidates


def extract_apply_url(soup: BeautifulSoup, base_url: str) -> Optional[str]:
    """Extrahiert die primäre Bewerbungs-URL (Hop 2) aus dem HTML einer Job-Seite."""
    if soup is None:
        return None

    scored_candidates: List[Tuple[int, int, str]] = []
    order_idx = 0

    # 1. Inspect <a> tags
    for tag in soup.find_all("a"):
        raw_href = tag.get("href") or ""
        if not raw_href or raw_href.strip().lower().startswith(("#", "javascript:")):
            raw_href = tag.get("data-href") or raw_href
        resolved = _resolve_candidate_url(raw_href, base_url)
        if not resolved:
            continue

        text = tag.get_text(" ", strip=True).lower()
        aria = str(tag.get("aria-label") or "").lower()
        title = str(tag.get("title") or "").lower()
        cls = " ".join(tag.get("class") or []).lower() if isinstance(tag.get("class"), list) else str(tag.get("class") or "").lower()
        tag_id = str(tag.get("id") or "").lower()
        data_qa = f"{tag.get('data-testid') or ''} {tag.get('data-qa') or ''}".lower()

        label_text = f"{text} {aria} {title}".strip()
        attr_text = f"{cls} {tag_id} {data_qa}".strip()

        if _has_non_apply_signal(label_text, resolved):
            continue

        score = 0
        if any(phrase in label_text for phrase in STRONG_APPLY_PHRASES):
            score += 60
        elif re.search(r"\b(bewerben|bewerbung|apply)\b", label_text):
            score += 35

        if re.search(r"(apply|bewerb)", attr_text):
            score += 20

        if resolved.lower().startswith("mailto:"):
            # Only treat mailto as apply CTA if it has explicit apply/career context
            mailto_addr = resolved[7:].lower()
            has_mailto_apply_ctx = (
                score > 0
                or any(k in mailto_addr for k in ("jobs@", "career", "bewerb", "recruiting", "talent", "hr@"))
            )
            if not has_mailto_apply_ctx:
                continue
            if tag.find_parent("footer") and score == 0:
                continue
            score += 25
        else:
            if _is_ats_url(resolved):
                score += 45
            if urlparse(resolved).netloc.lower() != urlparse(base_url).netloc.lower() and score > 0:
                score += 10

        if score <= 0:
            continue

        # Penalize links inside generic nav/footer unless they carry strong apply intent
        if tag.find_parent(["nav", "footer"]):
            score -= 25

        if score > 0:
            scored_candidates.append((score, -order_idx, resolved))
            order_idx += 1

    # 2. Inspect <form action="...">
    for form in soup.find_all("form"):
        action = form.get("action") or ""
        resolved = _resolve_candidate_url(action, base_url)
        if not resolved or resolved.lower().startswith("mailto:"):
            continue

        form_attrs = " ".join(
            [
                " ".join(form.get("class") or []) if isinstance(form.get("class"), list) else str(form.get("class") or ""),
                str(form.get("id") or ""),
                action,
            ]
        ).lower()

        if any(bad in form_attrs for bad in ("search", "suche", "filter", "newsletter", "cookie")):
            continue

        submit_texts: List[str] = []
        for btn in form.find_all(["button", "input"]):
            btype = str(btn.get("type") or "").lower()
            if btn.name == "input" and btype not in ("submit", "button", ""):
                continue
            submit_texts.append(btn.get_text(" ", strip=True).lower())
            submit_texts.append(str(btn.get("value") or "").lower())
            submit_texts.append(str(btn.get("aria-label") or "").lower())
        submit_label = " ".join(submit_texts).strip()

        score = 0
        if any(phrase in submit_label for phrase in STRONG_APPLY_PHRASES):
            score += 55
        elif re.search(r"\b(bewerben|bewerbung|apply)\b", submit_label):
            score += 35

        if re.search(r"(apply|bewerb)", form_attrs):
            score += 20

        if _is_ats_url(resolved):
            score += 40

        if score > 0:
            scored_candidates.append((score, -order_idx, resolved))
            order_idx += 1

    # 3. Inspect JSON-LD <script type="application/ld+json">
    for score, resolved in _extract_json_ld_candidates(soup, base_url):
        scored_candidates.append((score, -order_idx, resolved))
        order_idx += 1

    if not scored_candidates:
        return None

    scored_candidates.sort(reverse=True)
    return scored_candidates[0][2]


def _extract_visible_text(soup: BeautifulSoup, limit: int = 12000) -> str:
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    return soup.get_text(separator=" ", strip=True).lower()[:limit]


def check_single_url(row: dict) -> Tuple[int, str, str, bool, str]:
    """Prüft ob eine URL (inkl. Hop-2 Bewerbungslink) tot ist. Gibt (id, company, position, is_dead, reason) zurück."""
    app_id = row["id"]
    company = row["company"]
    position = row["position"]
    url = (row.get("job_url") or "").strip()

    if not url:
        return (app_id, company, position, False, "Keine URL")

    if url.lower().startswith("mailto:"):
        return (app_id, company, position, False, "Aktiv (mailto)")

    # Hop 1: Check job board / posting URL
    try:
        r1 = requests.get(url, headers=HEADERS, timeout=7, allow_redirects=True)
    except Exception as e:
        return (app_id, company, position, False, f"Timeout/Fehler ({type(e).__name__})")

    if r1.status_code in (404, 410):
        return (app_id, company, position, True, f"HTTP {r1.status_code}")
    if r1.status_code in (401, 403, 429, 503):
        return (app_id, company, position, False, f"Geschützt (HTTP {r1.status_code})")
    if r1.status_code >= 400:
        return (app_id, company, position, False, f"HTTP {r1.status_code}")

    final_url_1 = (r1.url or url).lower()
    # Spezialfall: StepStone leitet bei toten Anzeigen manchmal auf /jobs/ Suchseite ohne konkretes Angebot weiter
    if "stepstone.de/jobs/" in final_url_1 and "stellenangebote--" not in final_url_1:
        return (app_id, company, position, True, "Redirect auf allgemeine Suchseite")

    soup1 = BeautifulSoup(r1.text or "", "html.parser")
    # Extract Hop-2 URL BEFORE stripping <script> tags so JSON-LD remains intact
    apply_url = extract_apply_url(soup1, r1.url or url)
    text1 = _extract_visible_text(soup1)

    for phrase in DEAD_PHRASES:
        if phrase in text1:
            return (app_id, company, position, True, f"Abgelaufen ('{phrase}')")

    if _is_auth_wall_url(r1.url or url) or (not apply_url and _is_auth_wall_content(text1)):
        return (app_id, company, position, False, "Geschützt (Auth-Wall)")

    if not apply_url:
        return (app_id, company, position, False, "Aktiv")

    # Hop 2: Validate extracted application / ATS URL
    if apply_url.lower().startswith("mailto:"):
        return (app_id, company, position, False, "Aktiv (mailto)")

    if _is_auth_wall_url(apply_url):
        return (app_id, company, position, False, "Geschützt (Auth-Wall)")

    try:
        r2 = requests.get(apply_url, headers=HEADERS, timeout=7, allow_redirects=True)
    except Exception as e:
        return (app_id, company, position, False, f"Hop-2 Timeout/Fehler ({type(e).__name__})")

    if r2.status_code in (404, 410):
        return (app_id, company, position, True, f"Hop-2 HTTP {r2.status_code}")
    if r2.status_code in (401, 403, 429, 503):
        return (app_id, company, position, False, f"Hop-2 Geschützt (HTTP {r2.status_code})")
    if r2.status_code >= 400:
        return (app_id, company, position, False, f"Hop-2 HTTP {r2.status_code}")

    final_url_2 = (r2.url or apply_url).lower()
    if "stepstone.de/jobs/" in final_url_2 and "stellenangebote--" not in final_url_2:
        return (app_id, company, position, True, "Hop-2 Redirect auf allgemeine Suchseite")

    soup2 = BeautifulSoup(r2.text or "", "html.parser")
    text2 = _extract_visible_text(soup2)

    for phrase in DEAD_PHRASES:
        if phrase in text2:
            return (app_id, company, position, True, f"Hop-2 Abgelaufen ('{phrase}')")

    if _is_auth_wall_url(r2.url or apply_url) or _is_auth_wall_content(text2):
        return (app_id, company, position, False, "Hop-2 Geschützt (Auth-Wall)")

    return (app_id, company, position, False, "Aktiv")


def cleanup_dead_drafts(dry_run: bool = False, db_path: Optional[str] = None) -> dict:
    """Prüft alle Stellen mit Status 'Entwurf'/'DRAFT' und entfernt eindeutig tote/abgelaufene Inserate."""
    target_db = db_path or DB_PATH
    conn = sqlite3.connect(target_db)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    # WICHTIG: Niemals Stellen löschen, auf die man sich schon beworben hat! Nur 'Entwurf' / 'DRAFT' prüfen.
    cur.execute(
        "SELECT id, company, position, job_url, status FROM applications "
        "WHERE status = 'Entwurf' OR status = 'DRAFT'"
    )
    rows = [dict(r) for r in cur.fetchall()]
    status_by_id = {r["id"]: r.get("status") for r in rows}

    dead_items: List[dict] = []
    checked_count = len(rows)

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(check_single_url, rows))

    for app_id, company, position, is_dead, reason in results:
        if not is_dead:
            continue
        if status_by_id.get(app_id) not in ALLOWED_DELETE_STATUSES:
            continue
        dead_items.append({
            "id": app_id,
            "company": company,
            "position": position,
            "reason": reason,
        })
        if not dry_run:
            cur.execute(
                "DELETE FROM applications WHERE id = ? AND status IN ('Entwurf', 'DRAFT')",
                (app_id,),
            )

    if not dry_run and dead_items:
        conn.commit()
    conn.close()

    return {
        "status": "ok",
        "checked": checked_count,
        "removed_count": len(dead_items),
        "removed": dead_items,
        "dry_run": dry_run,
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Prüft Entwurf-Inserate auf tote/abgelaufene Links")
    parser.add_argument("--dry-run", action="store_true", help="Nur melden, nichts löschen")
    args = parser.parse_args()
    res = cleanup_dead_drafts(dry_run=args.dry_run)
    print(json.dumps(res, indent=2, ensure_ascii=False))
