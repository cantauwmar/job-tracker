import os
import re
import json
import email
import socket
import sqlite3
import importlib.util
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Tuple

from dotenv import load_dotenv
from pydantic import BaseModel
from google import genai
from google.genai.types import HttpOptions, HttpRetryOptions

try:
    from harness.llm import generate_json, has_llm_configured
    from harness.paths import get_db_path, get_env_path, get_profile_path, get_state_file
    from harness.privacy_guard import PiiVault
except ImportError:
    from llm import generate_json, has_llm_configured
    from paths import get_db_path, get_env_path, get_profile_path, get_state_file
    from privacy_guard import PiiVault

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.abspath(os.path.join(BASE_DIR, ".."))
ENV_PATH = get_env_path()
DB_PATH = get_db_path()
SEEN_MAILS_PATH = get_state_file("seen_mails.json")

load_dotenv(ENV_PATH)

MAIL_BRIDGE_PATH = os.getenv("MAIL_BRIDGE_PATH", "").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()

STATUS_PRIORITY = {
    "Entwurf": 0,
    "Beworben": 1,
    "Follow-Up": 2,
    "Erstgespräch": 3,
    "Tech-Interview": 4,
    "Zusage": 5,
    "Absage": 5,
}

ENUM_STATUS_MAP = {
    "DRAFT": "Entwurf",
    "FOLLOW_UP": "Follow-Up",
    "APPLIED": "Beworben",
    "FIRST_ROUND": "Erstgespräch",
    "TECH_INTERVIEW": "Tech-Interview",
    "OFFER": "Zusage",
    "REJECTED": "Absage",
}

NON_TERMINAL_STATUSES = {
    "Entwurf",
    "Follow-Up",
    "Beworben",
    "Erstgespräch",
    "Tech-Interview",
}


def _normalize_status(status: Optional[str]) -> str:
    raw = (status or "").strip()
    return ENUM_STATUS_MAP.get(raw, raw)


class MailClassification(BaseModel):
    matched_app_id: Optional[int]
    new_status: Optional[str]  # "Follow-Up", "Beworben", "Erstgespräch", "Tech-Interview", "Zusage", "Absage"
    summary: str
    followup_url: Optional[str] = None


def _get_mail_bridge_path() -> str:
    return (os.getenv("MAIL_BRIDGE_PATH") or MAIL_BRIDGE_PATH or "").strip()


def _get_gemini_key() -> str:
    return (os.getenv("GEMINI_API_KEY") or GEMINI_API_KEY or "").strip()


def load_mail_bridge():
    path = _get_mail_bridge_path()
    if not path or not os.path.exists(path):
        return None
    spec = importlib.util.spec_from_file_location("mail_bridge", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore
    return mod


def _decode_mime(val: str) -> str:
    if not val:
        return ""
    from email.header import decode_header
    parts = []
    for chunk, enc in decode_header(val):
        if isinstance(chunk, bytes):
            parts.append(chunk.decode(enc or "utf-8", errors="replace"))
        else:
            parts.append(str(chunk))
    return "".join(parts)


def _extract_plain_body(msg) -> str:
    html_fallback = ""
    if msg.is_multipart():
        for part in msg.walk():
            if "attachment" in str(part.get("Content-Disposition") or ""):
                continue
            ctype = part.get_content_type()
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            decoded = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
            if ctype == "text/plain" and decoded.strip():
                return decoded
            if ctype == "text/html" and not html_fallback:
                html_fallback = decoded
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            decoded = payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
            if msg.get_content_type() == "text/html":
                html_fallback = decoded
            else:
                return decoded
    if html_fallback:
        text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html_fallback, flags=re.IGNORECASE | re.DOTALL)
        text = re.sub(r"<[^>]+>", " ", text)
        return re.sub(r"\s+", " ", text).strip()
    return ""


def _connect_direct_imap():
    import imaplib
    host = (os.getenv("IMAP_HOST") or "").strip()
    user = (os.getenv("IMAP_USER") or "").strip()
    pw = (os.getenv("IMAP_PASSWORD") or "").strip()
    port = int((os.getenv("IMAP_PORT") or "993").strip() or "993")
    if not host or not user or not pw:
        return None
    imap = imaplib.IMAP4_SSL(host, port)
    imap.login(user, pw)
    return imap


def load_seen_mails() -> set:
    if os.path.exists(SEEN_MAILS_PATH):
        try:
            with open(SEEN_MAILS_PATH, "r", encoding="utf-8") as f:
                return set(json.load(f))
        except Exception:
            pass
    return set()


def save_seen_mails(seen: set):
    with open(SEEN_MAILS_PATH, "w", encoding="utf-8") as f:
        json.dump(list(seen)[-500:], f, indent=2)


def fetch_tracked_apps() -> List[dict]:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute("SELECT id, company, position, status, notes FROM applications ORDER BY id DESC")
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    rows.sort(key=lambda r: 0 if _normalize_status(r.get("status")) in NON_TERMINAL_STATUSES else 1)
    return rows


GENERIC_STOPWORDS = {
    "gmbh", "ag", "se", "kg", "ohg", "ug", "inc", "ltd", "corp", "mbh", "co",
    "deutschland", "germany", "europe", "berlin", "service", "services", "solutions",
    "group", "digital", "media", "cloud", "data", "tech", "systems",
    "software", "holding", "international", "consulting", "partners", "studio",
    "labs", "works", "team", "mail", "info", "jobs", "career", "karriere", "online",
    "innovation", "technik", "engineering", "research", "institute", "institut",
    "center", "centre", "campus", "university", "universität", "nord", "west"
}
SHORT_ALLOWLIST = {"sap", "kfw", "bwi", "wwf", "vdi", "vde", "dhl", "db"}


def normalize_company_tokens(company: str) -> List[str]:
    tokens = []
    for raw in re.split(r"[\s,./()&+-]+", company.lower()):
        tok = raw.strip()
        if tok in GENERIC_STOPWORDS:
            continue
        if len(tok) >= 4 or tok in SHORT_ALLOWLIST:
            tokens.append(tok)
    return tokens


POSITION_SHORT_ALLOWLIST = {"ai", "ml", "bi", "qa", "it", "ui", "ux", "go"}
POSITION_STOPWORDS = {
    "und", "and", "for", "für", "bei", "mit", "der", "die", "das", "als",
    "zur", "zum", "the", "von", "vollzeit", "teilzeit", "remote", "hybrid",
}


def normalize_position_tokens(position: str) -> List[str]:
    tokens = []
    for raw in re.split(r"[\s,./()&+:;|–—-]+", (position or "").lower()):
        tok = raw.strip()
        if not tok or tok in POSITION_STOPWORDS:
            continue
        if len(tok) >= 3 or tok in POSITION_SHORT_ALLOWLIST:
            tokens.append(tok)
    return tokens


def _active_status_rank(status: Optional[str]) -> int:
    norm = _normalize_status(status)
    if norm in NON_TERMINAL_STATUSES:
        return 2
    if norm == "Zusage":
        return 1
    return 0


def match_company_local(frm: str, subject: str, body: str, apps: List[dict]) -> Optional[dict]:
    # Bereinige "no-reply" / "noreply" bevor Firmennamen wie "Reply" geprüft werden
    clean_frm = re.sub(r"\bno-?reply\b", "", frm.lower())
    subj_low = subject.lower()
    haystack = f"{clean_frm} {subj_low}"
    body_low = body[:1500].lower()

    best_match = None
    best_key = (-1, -1, -1)
    for app in apps:
        tokens = normalize_company_tokens(app["company"])
        if not tokens:
            continue
        company_score = 0
        for tok in tokens:
            # Ganze Wortgrenze prüfen, damit "reply" nicht "noreply" oder "sap" nicht "asap" matcht
            if re.search(rf"\b{re.escape(tok)}\b", haystack):
                company_score += 3
            elif body_low and re.search(rf"\b{re.escape(tok)}\b", body_low):
                company_score += 1
        if company_score < 3:
            continue

        position_score = 0
        for ptok in normalize_position_tokens(app.get("position") or ""):
            if re.search(rf"\b{re.escape(ptok)}\b", subj_low):
                position_score += 2
            elif body_low and re.search(rf"\b{re.escape(ptok)}\b", body_low):
                position_score += 1

        candidate_key = (company_score, position_score, _active_status_rank(app.get("status")))
        if candidate_key > best_key:
            best_key = candidate_key
            best_match = app

    return best_match


def extract_followup_url(body: str) -> Optional[str]:
    """Extrahiert den konkreten Follow-Up-/Formular-Link aus einer 2-Phasen-Bewerbungsmail."""
    urls = re.findall(r"https?://[^\s<>\"')]+", body or "")
    if not urls:
        return None
    skip_rx = re.compile(r"(unsubscribe|datenschutz|privacy|impressum|tracking|pixel|linkedin\.com|xing\.com|facebook|twitter|instagram|fonts\.|schema\.org|\.(?:png|jpg|jpeg|gif|svg|css|js)(?:\?|$))", re.IGNORECASE)
    prefer_rx = re.compile(r"(complete|finish|continue|follow[-_]?up|application|apply|bewerbung|form|fragebogen|questionnaire|survey|typeform|tally|join\.com|arbeitnow|personio|greenhouse|lever|ashby|token=)", re.IGNORECASE)
    candidates = [u.rstrip(".,;:!?") for u in urls if not skip_rx.search(u)]
    for u in candidates:
        if prefer_rx.search(u):
            return u
    return candidates[0] if candidates else None


def classify_deterministic(subject: str, body: str) -> Optional[str]:
    text = f"{subject}\n{body[:2500]}".lower()

    if (
        any(p in text for p in (
            "leider müssen wir ihnen mitteilen", "leider müssen wir dir mitteilen",
            "leider muss ich dir mitteilen", "leider muss ich ihnen mitteilen",
            "nicht berücksichtigen", "nicht weiter berücksichtigen",
            "nicht für die engere auswahl", "nicht in die engere auswahl",
            "eine absage", "absage erteilen", "leider absagen",
            "für andere bewerber", "für einen anderen bewerber", "für eine andere kandidatin",
            "anderweitig entschieden", "anderweitig vergeben", "stelle bereits besetzt",
            "position bereits besetzt", "position has been filled",
            "können wir deine bewerbung leider", "können wir ihre bewerbung leider",
            "leider nicht weiterverfolgen", "nicht weiterverfolgen",
            "keine positive rückmeldung", "nicht zu einem gespräch einladen",
            "wünschen dir für deinen weiteren", "wünschen ihnen für ihren weiteren",
            "wünschen dir weiterhin viel erfolg", "wünschen ihnen weiterhin viel erfolg",
            "für deine zukunft alles gute", "für ihre zukunft alles gute",
            "unfortunately", "not to move forward", "not be moving forward",
            "won't be moving forward", "decided not to proceed", "will not be proceeding",
            "other candidates", "regret to inform you", "regret to tell you",
            "cannot offer you", "not selected for", "absage",
        ))
        or re.search(r"nicht\s+(?:für\s+die\s+engere\s+auswahl|weiter|mehr)?\s*berücksichtigen", text)
        or re.search(r"können\s+wir\s+(?:dich|sie|deine\s+bewerbung|ihre\s+bewerbung)\s+leider", text)
    ):
        return "Absage"

    if any(p in text for p in (
        "arbeitsvertrag", "vertragsangebot", "möchten dir ein angebot", "möchten ihnen ein angebot",
        "job offer", "offer letter"
    )):
        return "Zusage"

    if any(p in text for p in (
        "tech-interview", "technisches interview", "coding challenge", "live coding",
        "technical interview", "case study", "fachgespräch", "fachinterview", "probearbeiten"
    )):
        return "Tech-Interview"

    if any(p in text for p in (
        "vorstellungsgespräch", "kennenlerngespräch", "erstgespräch", "interview invitation",
        "einladung zum gespräch", "terminvorschlag", "termin für ein gespräch", "videocall",
        "hospitation"
    )):
        return "Erstgespräch"

    if any(p in text for p in (
        "complete your application", "finish your application", "next step in your application",
        "additional questions", "fill out the form", "weitere angaben", "bewerbung vervollständigen",
        "bewerbungsformular ausfüllen", "fragebogen ausfüllen",
        "nächsten schritt deiner bewerbung", "nächster schritt ihrer bewerbung",
        "nächsten schritt ihrer bewerbung", "rückfragen zu ihrer bewerbung",
        "rückfragen zu deiner bewerbung", "zusätzliche informationen"
    )):
        return "Follow-Up"

    if any(p in text for p in (
        "eingangsbestätigung", "bewerbung ist bei uns eingegangen", "haben deine bewerbung erhalten",
        "haben ihre bewerbung erhalten", "application received", "successfully submitted"
    )):
        return "Beworben"

    return None


def classify_with_gemini(subject: str, body: str, apps: List[dict]) -> Optional[MailClassification]:
    if not has_llm_configured():
        return None
    prioritized_apps = sorted(
        apps,
        key=lambda a: 0 if _normalize_status(a.get("status")) in NON_TERMINAL_STATUSES else 1,
    )
    app_list = "\n".join(f"- ID {a['id']}: {a['company']} ({a['position']}) [Aktuell: {a['status']}]" for a in prioritized_apps[:80])
    prompt = f"""
Klassifiziere diese gefilterte Bewerbungs-E-Mail für unseren Job-Tracker.
Ordne sie einer der folgenden Bewerbungen zu und bestimme den neuen Status (falls erkennbar).

ERLAUBTE STATUS-WERTE: "Follow-Up" (falls ein 2-Phasen-Formular/Fragebogen zur Vervollständigung der Bewerbung geschickt wird), "Beworben", "Erstgespräch", "Tech-Interview", "Zusage", "Absage" (oder null falls unklar).
Falls "Follow-Up", extrahiere falls vorhanden den direkten Link zum Formular in `followup_url`.

BEWERBUNGEN IM TRACKER:
{app_list}

BETREFF: {subject}
TEXTAUSZUG:
{body[:1200]}
"""
    prof = {}
    p_path = get_profile_path()
    if os.path.exists(p_path):
        try:
            with open(p_path, "r", encoding="utf-8") as f:
                prof = json.load(f)
        except Exception:
            pass
    vault = PiiVault(prof)
    safe_prompt = vault.scrub(prompt)
    try:
        parsed = generate_json(
            safe_prompt,
            MailClassification,
            tier="fast",
            timeout=10,
            models=["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"],
        )
        parsed.summary = vault.unscrub(parsed.summary)
        return parsed
    except Exception:
        return None


def update_app_status(app_id: int, new_status: str, note: str, new_job_url: Optional[str] = None) -> bool:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute("SELECT status, notes, job_url FROM applications WHERE id = ?", (app_id,))
    row = cur.fetchone()
    if not row:
        conn.close()
        return False

    current_status = row["status"]
    cur_label = ENUM_STATUS_MAP.get(current_status, current_status)
    clean_new_url = new_job_url.strip() if new_job_url and new_job_url.strip() else ""

    if new_status == cur_label:
        # Identischer Status zählt nicht als Status-Update (außer neuer Follow-Up-Link)
        if clean_new_url and clean_new_url != (row["job_url"] or "").strip():
            cur.execute("UPDATE applications SET job_url = ? WHERE id = ?", (clean_new_url, app_id))
            conn.commit()
            conn.close()
            return True
        conn.close()
        return False

    if STATUS_PRIORITY.get(new_status, 0) <= STATUS_PRIORITY.get(cur_label, 0):
        # Kein Downgrade (z. B. späte Eingangsbestätigung überschreibt kein Erstgespräch)
        conn.close()
        return False

    date_tag = datetime.now().strftime("%d.%m.")
    existing_notes = (row["notes"] or "").strip()
    new_note_line = f"[Mail-Sync {date_tag}] {note}"
    updated_notes = f"{existing_notes}\n{new_note_line}".strip() if new_note_line not in existing_notes else existing_notes

    # SQLAlchemy speichert Enum-Names oder Values je nach Setup — wir schreiben den sauberen Wert über die API/DB-Konvention
    reverse_enum = {v: k for k, v in ENUM_STATUS_MAP.items()}
    db_status_val = reverse_enum.get(new_status, new_status) if current_status in ENUM_STATUS_MAP else new_status

    final_job_url = clean_new_url if clean_new_url else row["job_url"]
    cur.execute(
        "UPDATE applications SET status = ?, notes = ?, job_url = ? WHERE id = ?",
        (db_status_val, updated_notes, final_job_url, app_id),
    )
    conn.commit()
    conn.close()
    return True


def _select_imap_mailbox(imap, requested_folder: str) -> str:
    """Wählt den gewünschten IMAP-Ordner (Standard: INBOX) mit case-insensitivem/Unterordner-Match und sicherem INBOX-Fallback."""
    folder = (requested_folder or "").strip() or "INBOX"
    if folder.upper() == "INBOX":
        imap.select("INBOX", readonly=True)
        return "INBOX"

    for candidate in (f'"{folder}"', folder):
        try:
            typ, _ = imap.select(candidate, readonly=True)
            if typ == "OK":
                return folder
        except Exception:
            pass

    # Fallback: Ordnerliste durchsuchen (z.B. "Jobs", "INBOX.jobs", "INBOX/jobs")
    try:
        typ, mailboxes = imap.list()
        if typ == "OK" and mailboxes:
            target_low = folder.lower()
            for raw in mailboxes:
                line = raw.decode("utf-8", errors="ignore") if isinstance(raw, bytes) else str(raw)
                m = re.search(r'"([^"]+)"\s*$', line) or re.search(r'(\S+)\s*$', line)
                if not m:
                    continue
                mb_name = m.group(1).strip('"')
                mb_low = mb_name.lower()
                if mb_low == target_low or mb_low.endswith(f".{target_low}") or mb_low.endswith(f"/{target_low}"):
                    typ_s, _ = imap.select(f'"{mb_name}"', readonly=True)
                    if typ_s == "OK":
                        return mb_name
    except Exception:
        pass

    imap.select("INBOX", readonly=True)
    return "INBOX"


def run_privacy_mail_sync(limit_per_account: int = 40) -> dict:
    socket.setdefaulttimeout(8)
    bridge = load_mail_bridge()
    direct_imap_configured = all((os.getenv(k) or "").strip() for k in ("IMAP_HOST", "IMAP_USER", "IMAP_PASSWORD"))
    if bridge is None and not direct_imap_configured:
        raise RuntimeError("Weder MAIL_BRIDGE_PATH noch Direkt-IMAP (IMAP_HOST/USER/PASSWORD) konfiguriert (siehe /settings).")

    apps = fetch_tracked_apps()
    seen_mails = load_seen_mails()
    since_str = (datetime.now() - timedelta(days=30)).strftime("%d-%b-%Y")

    scanned_headers = 0
    matched_app_mails = 0
    llm_calls = 0
    updates: List[dict] = []

    accounts_iter = [("gmail", None), ("tu", None)] if bridge else [("imap", _connect_direct_imap)]
    for acc_key, direct_fn in accounts_iter:
        try:
            imap = direct_fn() if direct_fn else bridge.connect_imap(acc_key)
            if imap is None:
                continue
        except Exception as e:
            print(f"[Mail-Sync] Konto '{acc_key}' übersprungen: {e}")
            continue

        try:
            target_folder = (os.getenv("IMAP_FOLDER") or "").strip() or "INBOX"
            _select_imap_mailbox(imap, target_folder)
            typ, data = imap.uid("search", None, "SINCE", since_str)
            if typ != "OK" or not data or not data[0]:
                continue
            uids = data[0].split()[-limit_per_account:]
            uids.reverse()
            if not uids:
                continue

            # 1. Batch-Fetch NUR Header in einem einzigen IMAP-Request (100% Privacy-First & extrem schnell!)
            uid_seq = b",".join(uids)
            typ_h, h_data = imap.uid("fetch", uid_seq, "(BODY.PEEK[HEADER.FIELDS (FROM TO DELIVERED-TO SUBJECT DATE MESSAGE-ID)])")
            if typ_h != "OK" or not h_data:
                continue

            for item in h_data:
                if not isinstance(item, tuple) or len(item) < 2:
                    continue
                meta_str = item[0].decode("ascii", errors="ignore")
                m_uid = re.search(r"UID\s+(\d+)", meta_str)
                uid = m_uid.group(1).encode("ascii") if m_uid else None
                if not uid:
                    continue

                scanned_headers += 1
                msg_hdr = email.message_from_bytes(item[1])

                msg_id = (msg_hdr.get("Message-ID") or f"{acc_key}:{uid.decode()}").strip()
                if msg_id in seen_mails:
                    continue

                decode_hdr = bridge.decode_mime_header if bridge else _decode_mime
                frm = decode_hdr(msg_hdr.get("From", ""))
                to_hdr = decode_hdr(msg_hdr.get("To", "") + " " + msg_hdr.get("Delivered-To", ""))
                subj = decode_hdr(msg_hdr.get("Subject", ""))

                is_plus_addressed = bool(re.search(r"\+(jobs|bewerbung|career|apply)@", to_hdr.lower()))
                company_hint_match = match_company_local(frm, subj, "", apps)
                looks_like_application = bool(re.search(r"\b(bewerbung|application|interview|recruiting|talent|karriere|career|werkstudent|working student|eingangsbestätigung|absage|fachgespräch|fachinterview|hospitation|probearbeiten|rückfragen)\b", f"{frm} {subj}".lower()))

                if not is_plus_addressed and not (company_hint_match and looks_like_application):
                    continue

                typ_b, b_data = imap.uid("fetch", uid, "(BODY.PEEK[])")
                if typ_b != "OK" or not b_data or not b_data[0]:
                    continue
                full_msg = email.message_from_bytes(b_data[0][1])
                body = bridge.extract_body(full_msg) if bridge else _extract_plain_body(full_msg)
                matched_app_mails += 1

                matched_app = match_company_local(frm, subj, body, apps) or company_hint_match
                det_status = classify_deterministic(subj, body)

                target_app_id = matched_app["id"] if matched_app else None
                target_company = matched_app["company"] if matched_app else None
                final_status = det_status
                summary_note = f"{det_status}: {subj[:60]}" if det_status else subj[:60]
                followup_url = extract_followup_url(body) if final_status == "Follow-Up" else None

                # 4. Gemini NUR als Fallback (max. 3 Calls pro Lauf), wenn Firma oder Status trotz Bewerbungs-Match unklar sind
                ai_failed = False
                if (not target_app_id or not final_status) and llm_calls < 3:
                    llm_calls += 1
                    ai_res = classify_with_gemini(subj, body, apps)
                    if ai_res:
                        target_app_id = target_app_id or ai_res.matched_app_id
                        final_status = final_status or ai_res.new_status
                        summary_note = ai_res.summary or summary_note
                        if final_status == "Follow-Up" and not followup_url:
                            followup_url = ai_res.followup_url or extract_followup_url(body)
                    else:
                        ai_failed = True

                if not ai_failed:
                    seen_mails.add(msg_id)

                if target_app_id and final_status in STATUS_PRIORITY:
                    changed = update_app_status(target_app_id, final_status, summary_note, new_job_url=followup_url)
                    if changed:
                        comp_name = target_company or next((a["company"] for a in apps if a["id"] == target_app_id), f"ID {target_app_id}")
                        updates.append({
                            "app_id": target_app_id,
                            "company": comp_name,
                            "new_status": final_status,
                            "subject": subj[:80],
                        })
        finally:
            try:
                imap.logout()
            except Exception:
                pass

    save_seen_mails(seen_mails)
    return {
        "status": "ok",
        "scanned_headers": scanned_headers,
        "matched_app_mails": matched_app_mails,
        "llm_calls": llm_calls,
        "updated_count": len(updates),
        "updates": updates,
    }


if __name__ == "__main__":
    res = run_privacy_mail_sync()
    print(json.dumps(res, indent=2, ensure_ascii=False))
