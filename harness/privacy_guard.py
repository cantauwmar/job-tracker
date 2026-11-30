import re
from typing import Dict, List, Optional, Tuple


_EMAIL_RX = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RX = re.compile(r"(?:\+\d{1,3}[\s./-]?)?(?:\(0\)|0)?(?:\d[\s./-]?){8,14}\d")
_IBAN_RX = re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){3,7}(?:\s?[A-Z0-9]{1,4})?\b")
_BIRTHDATE_RX = re.compile(r"\b(?:0?[1-9]|[12]\d|3[01])\.(?:0?[1-9]|1[0-2])\.(?:19\d{2}|20[01]\d)\b")
_URL_PROFILE_RX = re.compile(r"https?://(?:www\.)?(?:linkedin\.com/in|xing\.com/profile|github\.com)/[A-Za-z0-9._-]+/?", re.IGNORECASE)


class PiiVault:
    """Lokale, reversible Pseudonymisierung (Privacy by Design) vor externen LLM-Aufrufen."""

    def __init__(self, profile: Optional[dict] = None):
        self._forward: Dict[str, str] = {}
        self._reverse: Dict[str, str] = {}
        self._counters: Dict[str, int] = {}
        self._profile_literals: List[Tuple[str, str]] = []
        if isinstance(profile, dict):
            self._seed_from_profile(profile)

    def _next_token(self, label: str, original: str) -> str:
        norm = original.strip()
        if norm in self._forward:
            return self._forward[norm]
        idx = self._counters.get(label, 0) + 1
        self._counters[label] = idx
        token = f"[{label}_{idx}]" if idx > 1 else f"[{label}]"
        self._forward[norm] = token
        self._reverse[token] = norm
        return token

    def _seed_from_profile(self, profile: dict):
        field_labels = [
            ("name", "KANDIDAT_NAME"),
            ("first_name", "KANDIDAT_VORNAME"),
            ("last_name", "KANDIDAT_NACHNAME"),
            ("apply_email", "EMAIL"),
            ("email", "EMAIL"),
            ("phone", "TELEFON"),
            ("address", "ADRESSE"),
            ("street", "STRASSE"),
            ("zip_city", "PLZ_ORT"),
            ("place_of_birth", "GEBURTSORT"),
            ("github_url", "PROFIL_LINK"),
            ("portfolio_url", "PROFIL_LINK"),
            ("linkedin_url", "PROFIL_LINK"),
        ]
        city_low = (profile.get("city") or "").strip().lower()
        entries: List[Tuple[str, str]] = []
        for key, label in field_labels:
            val = profile.get(key)
            if isinstance(val, str):
                clean = val.strip()
                if key == "place_of_birth" and clean.lower() == city_low:
                    continue
                if len(clean) >= 3:
                    entries.append((clean, label))
        # Längste Strings zuerst, damit "Max Mustermann" vor "Max" ersetzt wird
        entries.sort(key=lambda item: -len(item[0]))
        self._profile_literals = entries

    def scrub(self, text: str) -> str:
        if not text:
            return text
        out = text

        for literal, label in self._profile_literals:
            tok = self._next_token(label, literal)
            pat = rf"(?<![a-zA-Z0-9äöüÄÖÜß]){re.escape(literal)}(?![a-zA-Z0-9äöüÄÖÜß])"
            out = re.compile(pat, re.IGNORECASE).sub(tok, out)

        for rx, label in (
            (_EMAIL_RX, "EMAIL"),
            (_IBAN_RX, "IBAN"),
            (_URL_PROFILE_RX, "PROFIL_LINK"),
            (_BIRTHDATE_RX, "GEBURTSDATUM"),
        ):
            out = rx.sub(lambda m, lbl=label: self._next_token(lbl, m.group(0)), out)

        def _phone_sub(m: re.Match) -> str:
            raw = m.group(0).strip()
            digits = re.sub(r"\D", "", raw)
            # Verhindert Fehl-Treffer auf Jahreszahlen oder kurze IDs
            if len(digits) < 9 or len(digits) > 15:
                return raw
            return self._next_token("TELEFON", raw)

        out = _PHONE_RX.sub(_phone_sub, out)
        return out

    def unscrub(self, text: str) -> str:
        if not text or not self._reverse:
            return text
        out = text
        for token in sorted(self._reverse.keys(), key=len, reverse=True):
            out = out.replace(token, self._reverse[token])
        return out


def extract_text_from_pdf_local(pdf_path: str, max_chars: int = 12000) -> str:
    """Extrahiert Text vollständig lokal aus einem PDF (keine Datei-Übertragung an externe APIs)."""
    from pypdf import PdfReader

    reader = PdfReader(pdf_path)
    chunks: List[str] = []
    total = 0
    for page in reader.pages:
        txt = (page.extract_text() or "").strip()
        if txt:
            chunks.append(txt)
            total += len(txt)
            if total >= max_chars:
                break
    return "\n\n".join(chunks)[:max_chars]
