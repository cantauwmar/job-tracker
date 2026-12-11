import os
from typing import Dict, List, Optional

from google import genai
from google.genai.types import HttpOptions, HttpRetryOptions
from pydantic import BaseModel

try:
    from harness.privacy_guard import PiiVault
except ImportError:
    from privacy_guard import PiiVault


CANDIDATE_MODELS = ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite")


class FormAnswerItem(BaseModel):
    id: str
    answer: str


class FormAnswersResponse(BaseModel):
    answers: List[FormAnswerItem]


def _build_profile_summary(profile: dict) -> str:
    """Erstellt eine kompakte, fachliche Profilzusammenfassung (wird vor API-Call per PiiVault gescrubbt)."""
    lines: List[str] = []
    if profile.get("degree") or profile.get("university") or profile.get("semester"):
        lines.append(
            f"Studium/Ausbildung: {profile.get('degree', '')} | {profile.get('university', '')} | {profile.get('semester', '')}"
        )
    if profile.get("availability"):
        lines.append(f"Verfügbarkeit: {profile.get('availability')}")
    if profile.get("summary"):
        lines.append(f"Kurzprofil: {profile.get('summary')}")
    if profile.get("skills"):
        lines.append(f"Skills/Kenntnisse: {profile.get('skills')}")

    exp = profile.get("experience") or []
    if isinstance(exp, list) and exp:
        lines.append("Berufserfahrung:")
        for item in exp[:6]:
            if isinstance(item, dict):
                role = item.get("role") or item.get("title") or ""
                org = item.get("company") or item.get("organization") or ""
                period = item.get("period") or ""
                bullets = item.get("bullets") or item.get("description") or ""
                if isinstance(bullets, list):
                    bullets = "; ".join(str(b) for b in bullets[:4])
                lines.append(f"- {role} bei {org} ({period}): {bullets}")

    projects = profile.get("projects") or []
    if isinstance(projects, list) and projects:
        lines.append("Projekte:")
        for proj in projects[:6]:
            if isinstance(proj, dict):
                title = proj.get("title") or proj.get("name") or ""
                tech = proj.get("tech") or proj.get("stack") or ""
                desc = proj.get("description") or ""
                if isinstance(desc, list):
                    desc = "; ".join(str(d) for d in desc[:3])
                lines.append(f"- {title} ({tech}): {desc}")

    certs = profile.get("certificates") or []
    if isinstance(certs, list) and certs:
        lines.append("Zertifikate: " + ", ".join(str(c) for c in certs[:6]))

    return "\n".join(lines).strip() or "Kein detailliertes Profil hinterlegt."


def answer_form_questions(
    questions: List[Dict[str, object]],
    profile: dict,
    app_context: Optional[dict] = None,
    cover_letter: str = "",
    client=None,
) -> List[Dict[str, str]]:
    """Beantwortet offene Bewerbungsformular-Fragen strikt pseudonymisiert via PiiVault."""
    clean_questions = [
        {
            "id": str(q.get("id") or f"q{i}"),
            "question": str(q.get("question") or "").strip(),
            "max_length": int(q.get("max_length") or 0),
        }
        for i, q in enumerate(questions or [])
        if str(q.get("question") or "").strip()
    ]
    if not clean_questions:
        return []

    if client is None:
        api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
        if not api_key:
            raise ValueError("GEMINI_API_KEY ist nicht gesetzt (siehe Einstellungen).")
        client = genai.Client(
            api_key=api_key,
            http_options=HttpOptions(timeout=15000, retry_options=HttpRetryOptions(attempts=1)),
        )

    app_ctx = app_context or {}
    company = str(app_ctx.get("company") or "").strip()
    position = str(app_ctx.get("position") or "").strip()
    notes = str(app_ctx.get("notes") or "").strip()

    q_block = "\n".join(
        f"- ID={q['id']}"
        + (f" (max. {q['max_length']} Zeichen)" if q["max_length"] > 0 else "")
        + f": {q['question']}"
        for q in clean_questions
    )

    profile_summary = _build_profile_summary(profile or {})
    cover_excerpt = (cover_letter or "").strip()[:1200]

    prompt = (
        "Du hilfst einem Bewerber, offene Freitext-Fragen in einem Online-Bewerbungsformular "
        "authentisch, präzise und überzeugend aus der Ich-Perspektive zu beantworten.\n\n"
        "STRIKTE REGELN:\n"
        "1. Antworte in derselben Sprache wie die jeweilige Frage (Deutsch oder Englisch).\n"
        "2. Halte explizite Längenvorgaben in der Frage exakt ein (z. B. '3-5 Sätze'). "
        "Ohne Vorgabe schreibe 3-4 prägnante Sätze.\n"
        "3. Nutze ausschließlich echte Fakten, Projekte, Erfahrungen und Skills aus dem Bewerberprofil. "
        "Erfinde niemals Stationen, Tools oder Abschlüsse.\n"
        "4. Beginne direkt mit der Antwort (keine Anrede, keine Grußformel, kein Markdown).\n"
        "5. Gib zu jeder übergebenen ID exakt eine Antwort zurück.\n\n"
        f"ZIELSTELLE:\nFirma: {company or 'Unbekannt'}\nPosition: {position or 'Unbekannt'}\n"
        + (f"Stellenkontext/Notizen: {notes[:1000]}\n" if notes else "")
        + f"\nBEWERBERPROFIL:\n{profile_summary}\n"
        + (f"\nANSCHREIBEN-AUSZUG (zur inhaltlichen Konsistenz):\n{cover_excerpt}\n" if cover_excerpt else "")
        + f"\nOFFENE FORMULARFRAGEN:\n{q_block}\n"
    )

    # PFLICHT: Strikte Pseudonymisierung aller Nutzerdaten vor jedem externen API-Call
    vault = PiiVault(profile or {})
    safe_prompt = vault.scrub(prompt)

    last_err: Optional[Exception] = None
    for model_name in CANDIDATE_MODELS:
        try:
            res = client.models.generate_content(
                model=model_name,
                contents=safe_prompt,
                config={
                    "response_mime_type": "application/json",
                    "response_schema": FormAnswersResponse,
                },
            )
            parsed = FormAnswersResponse.model_validate_json(res.text)
            out: List[Dict[str, str]] = []
            q_limits = {q["id"]: q["max_length"] for q in clean_questions}
            valid_ids = {q["id"] for q in clean_questions}
            for idx, item in enumerate(parsed.answers):
                raw_id = vault.unscrub((item.id or "").strip())
                resolved_id = raw_id if raw_id in valid_ids else (
                    clean_questions[idx]["id"] if idx < len(clean_questions) else raw_id
                )
                ans_text = vault.unscrub((item.answer or "").strip())
                limit = q_limits.get(resolved_id, 0)
                if limit > 0 and len(ans_text) > limit:
                    ans_text = ans_text[:limit].rsplit(" ", 1)[0].strip()
                out.append({"id": resolved_id, "answer": ans_text})
            return out
        except Exception as e:
            last_err = e
            continue

    raise RuntimeError(f"KI-Beantwortung fehlgeschlagen: {last_err}")
