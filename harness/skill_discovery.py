import json
import os
import re
from typing import Dict, List, Optional

from google import genai
from google.genai import types
from pydantic import BaseModel

try:
    from harness.paths import (
        get_profile_path,
        get_sources_path,
        get_state_file,
        get_uploads_dir,
        has_real_api_key,
        resolve_safe_user_file,
    )
    from harness.privacy_guard import PiiVault, extract_text_from_pdf_local
except ImportError:
    from paths import (
        get_profile_path,
        get_sources_path,
        get_state_file,
        get_uploads_dir,
        has_real_api_key,
        resolve_safe_user_file,
    )
    from privacy_guard import PiiVault, extract_text_from_pdf_local


class SkillEntry(BaseModel):
    name: str
    aliases: List[str]


class InitialSkillDiscovery(BaseModel):
    candidate_skills: List[str]
    domain_catalog: List[SkillEntry]


class MissingSkillsDiscovery(BaseModel):
    new_skills: List[SkillEntry]


def get_skills_catalog_path() -> str:
    return get_state_file("skills_catalog.json")


def load_dynamic_skills_state() -> dict:
    path = get_skills_catalog_path()
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return {
                    "catalog": data.get("catalog") if isinstance(data.get("catalog"), dict) else {},
                    "candidate_skills": data.get("candidate_skills") if isinstance(data.get("candidate_skills"), list) else [],
                }
        except (OSError, json.JSONDecodeError):
            pass
    return {"catalog": {}, "candidate_skills": []}


def save_dynamic_skills_state(state: dict) -> str:
    path = get_skills_catalog_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)
    return path


def _safe_alias_regex(raw: str) -> Optional[str]:
    clean = (raw or "").strip().lower()
    if len(clean) < 2 or len(clean) > 48:
        return None
    escaped = re.escape(clean)
    return rf"(?<![a-z0-9äöüß]){escaped}(?![a-z0-9äöüß])"


def _merge_entries(state: dict, entries: List[SkillEntry], candidate_skills: Optional[List[str]] = None) -> int:
    catalog: Dict[str, List[str]] = state.setdefault("catalog", {})
    added = 0
    for entry in entries:
        name = (entry.name or "").strip()
        if not name or len(name) > 40:
            continue
        aliases = []
        for raw_a in [name, *(entry.aliases or [])]:
            rx = _safe_alias_regex(raw_a)
            if rx and rx not in aliases:
                aliases.append(rx)
        if not aliases:
            continue
        if name not in catalog:
            catalog[name] = aliases
            added += 1
        else:
            for rx in aliases:
                if rx not in catalog[name]:
                    catalog[name].append(rx)
    if candidate_skills is not None:
        cleaned = []
        seen = set()
        for s in candidate_skills:
            n = (s or "").strip()
            if n and n.lower() not in seen:
                seen.add(n.lower())
                cleaned.append(n)
                if n not in catalog:
                    rx = _safe_alias_regex(n)
                    if rx:
                        catalog[n] = [rx]
                        added += 1
        state["candidate_skills"] = cleaned
    return added


def _get_genai_client():
    key = (os.getenv("GEMINI_API_KEY") or os.getenv("GEMINI_PRO_API_KEY") or "").strip()
    if not has_real_api_key(key):
        return None
    return genai.Client(
        api_key=key,
        http_options=types.HttpOptions(timeout=20000, retry_options=types.HttpRetryOptions(attempts=1)),
    )


def discover_skills_from_profile_and_cv(
    profile: Optional[dict] = None,
    sources_config: Optional[dict] = None,
    bew_dir: Optional[str] = None,
) -> dict:
    """Extrahiert einmalig branchenunabhängige Kandidaten- & Zielrollen-Skills aus Lebenslauf-PDF + Konfiguration."""
    client = _get_genai_client()
    if client is None:
        raise RuntimeError("Kein gültiger Gemini API-Key hinterlegt (siehe /settings#keys).")

    if profile is None:
        p_path = get_profile_path()
        if os.path.exists(p_path):
            with open(p_path, "r", encoding="utf-8") as f:
                profile = json.load(f)
        else:
            profile = {}

    if sources_config is None:
        s_path = get_sources_path()
        if os.path.exists(s_path):
            with open(s_path, "r", encoding="utf-8") as f:
                sources_config = json.load(f)
        else:
            sources_config = {}

    target_roles = (sources_config.get("settings") or {}).get("target_roles", "")
    profile_summary = "\n".join(
        f"{k}: {profile.get(k)}"
        for k in ("degree", "study_focus", "internship", "skills_languages", "skills_tools", "languages", "prompt_bio")
        if profile.get(k)
    )

    cv_text = ""
    cv_rel = profile.get("custom_cv_pdf")
    cv_abs = resolve_safe_user_file(cv_rel, bew_dir or os.getenv("BEWERBUNG_DIR", "."), get_uploads_dir())
    if cv_abs and cv_abs.lower().endswith(".pdf"):
        try:
            cv_text = extract_text_from_pdf_local(cv_abs)
        except Exception:
            cv_text = ""

    prompt = (
        "Du bist ein branchenübergreifender Recruiting- & Skill-Analyst (für IT, Finanzen, Verwaltung, Marketing, Pädagogik, Gesundheit, Handwerk, Management usw.).\n"
        "Analysiere das Profil, den lokal pseudonymisierten Lebenslauf-Text und die gesuchten Zielrollen.\n"
        "1. candidate_skills: Liste alle konkreten fachlichen Fähigkeiten, Tools, Zertifikate und Methoden auf, die der Kandidat beherrscht (max. 25, kurze klare Namen wie 'DATEV', 'MS Excel', 'Projektmanagement', 'Python', 'Buchhaltung').\n"
        "2. domain_catalog: Liste 15–30 der wichtigsten fachlichen Skills für das gesuchte Stellenspektrum (inkl. der Kandidaten-Skills) mit 1–4 üblichen deutschen/englischen Schreibweisen als aliases (reine Wörter/Phrasen, kein Regex).\n"
        f"\nGESUCHTE ZIELROLLEN:\n{target_roles or 'Allgemeine Stellen'}\n"
        f"\nPROFIL-ANGABEN:\n{profile_summary or '(Keine Profil-Texte.)'}\n"
        + (f"\nLEBENSLAUF-TEXT (PSEUDONYMISIERT):\n{cv_text}\n" if cv_text else "")
    )

    # Niemals Original-PDF oder Klartext-PII an externe APIs übertragen
    vault = PiiVault(profile)
    if cv_text:
        vault.seed_from_cv_header(cv_text)
    safe_prompt = vault.scrub(prompt)

    last_err = None
    parsed: Optional[InitialSkillDiscovery] = None
    for model_name in ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite"):
        try:
            res = client.models.generate_content(
                model=model_name,
                contents=safe_prompt,
                config={
                    "response_mime_type": "application/json",
                    "response_schema": InitialSkillDiscovery,
                    "temperature": 0.2,
                },
            )
            parsed = InitialSkillDiscovery.model_validate_json(res.text)
            break
        except Exception as e:
            last_err = e
    if parsed is None:
        raise RuntimeError(f"Skill-Erkennung fehlgeschlagen: {last_err}")

    state = load_dynamic_skills_state()
    added = _merge_entries(state, parsed.domain_catalog, candidate_skills=parsed.candidate_skills)
    save_dynamic_skills_state(state)
    return {
        "status": "ok",
        "added_to_catalog": added,
        "total_catalog": len(state["catalog"]),
        "candidate_skills": state["candidate_skills"],
        "used_cv_pdf": bool(cv_abs),
    }


def discover_missing_skills_from_jobs(job_snippets: List[str], existing_skill_names: List[str]) -> int:
    """Ergänzt nach einem Scout-Durchlauf fehlende Fach-Skills aus neu gefundenen Stellen per einmaligem LLM-Batch."""
    if not job_snippets:
        return 0
    client = _get_genai_client()
    if client is None:
        return 0

    state = load_dynamic_skills_state()
    known = sorted(set(existing_skill_names) | set(state["catalog"].keys()))
    joined = "\n---\n".join(s[:600] for s in job_snippets[:20])
    prompt = (
        "Extrahiere aus den folgenden neu gefundenen Stellenanzeigen nur die wichtigsten wiederkehrenden fachlichen Skills, Tools oder Methoden, "
        "die noch NICHT in der bekannten Skill-Liste enthalten sind (max. 15 neue Einträge, keine generischen Soft-Skills wie 'Teamfähigkeit').\n"
        f"BEREITS BEKANNTE SKILLS: {', '.join(known[:120])}\n\n"
        f"STELLENANZEIGEN:\n{joined}"
    )

    prof = {}
    try:
        p_path = get_profile_path()
        if os.path.exists(p_path):
            with open(p_path, "r", encoding="utf-8") as f:
                prof = json.load(f)
    except Exception:
        pass
    safe_prompt = PiiVault(prof).scrub(prompt)
    for model_name in ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite"):
        try:
            res = client.models.generate_content(
                model=model_name,
                contents=safe_prompt,
                config={
                    "response_mime_type": "application/json",
                    "response_schema": MissingSkillsDiscovery,
                    "temperature": 0.2,
                },
            )
            parsed = MissingSkillsDiscovery.model_validate_json(res.text)
            added = _merge_entries(state, parsed.new_skills)
            if added > 0:
                save_dynamic_skills_state(state)
            return added
        except Exception:
            continue
    return 0
