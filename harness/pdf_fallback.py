"""Leichtgewichtiger, plattformunabhängiger A4-PDF-Generator (Pure Python Stdlib, ohne LaTeX)."""

from __future__ import annotations

import os
import textwrap
from typing import Iterable, List, Optional, Tuple


A4_WIDTH = 595.0
A4_HEIGHT = 842.0
MARGIN_X = 50.0
TOP_Y = 792.0
BOTTOM_Y = 52.0


def _to_winansi_hex(text: str) -> str:
    """Konvertiert Unicode-Text (inkl. äöüß, €) sicher in PDF-WinAnsi-Hex-String."""
    clean = (
        (text or "")
        .replace("–", "-")
        .replace("—", "-")
        .replace("„", '"')
        .replace("“", '"')
        .replace("‚", "'")
        .replace("’", "'")
        .replace("•", "-")
        .replace("\u00a0", " ")
    )
    raw = clean.encode("cp1252", errors="replace")
    return "<" + raw.hex() + ">"


def _build_pdf_bytes(pages_ops: List[List[str]]) -> bytes:
    """Baut ein gültiges PDF-1.4-Dokument mit Helvetica & Helvetica-Bold (WinAnsiEncoding)."""
    objects: List[bytes] = []

    def add_obj(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    # 1: Catalog, 2: Pages (Platzhalter, werden unten befüllt), 3: Font Regular, 4: Font Bold
    add_obj(b"<< /Type /Catalog /Pages 2 0 R >>")
    add_obj(b"")  # Placeholder Pages
    add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")

    page_ids: List[int] = []
    for ops in pages_ops:
        stream_bytes = ("\n".join(ops) + "\n").encode("ascii", errors="ignore")
        content_id = add_obj(
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"endstream"
        )
        page_id = add_obj(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
            f"/Contents {content_id} 0 R >>".encode("ascii")
        )
        page_ids.append(page_id)

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[1] = f"<< /Type /Pages /Count {len(page_ids)} /Kids [{kids}] >>".encode("ascii")

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: List[int] = [0]
    for idx, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("ascii"))
        out.extend(obj)
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def render_structured_pdf(
    out_path: str,
    header_title: str,
    header_subtitle: str = "",
    sections: Optional[Iterable[Tuple[str, List[str]]]] = None,
) -> str:
    """Rendert ein mehrseitiges A4-PDF (ohne externe Tools/LaTeX) und gibt den Pfad zurück."""
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    pages: List[List[str]] = [[]]
    y = TOP_Y

    def new_page():
        nonlocal y
        pages.append([])
        y = TOP_Y

    def emit_line(text: str, font: str = "F1", size: float = 10.5, leading: float = 14.5, indent: float = 0.0):
        nonlocal y
        if y - leading < BOTTOM_Y:
            new_page()
        x = MARGIN_X + indent
        pages[-1].append(f"BT /{font} {size:.1f} Tf 1 0 0 1 {x:.1f} {y:.1f} Tm {_to_winansi_hex(text)} Tj ET")
        y -= leading

    def emit_rule():
        nonlocal y
        if y < BOTTOM_Y + 20:
            new_page()
        pages[-1].append(f"0.75 w {MARGIN_X:.1f} {y:.1f} m {A4_WIDTH - MARGIN_X:.1f} {y:.1f} l S")
        y -= 12.0

    if header_title:
        for line in textwrap.wrap(header_title, width=62):
            emit_line(line, font="F2", size=16.0, leading=20.0)
    if header_subtitle:
        for line in textwrap.wrap(header_subtitle, width=88):
            emit_line(line, font="F1", size=9.5, leading=13.0)
    y -= 4.0
    emit_rule()

    for heading, lines in (sections or []):
        if heading:
            y -= 4.0
            if y < BOTTOM_Y + 35:
                new_page()
            emit_line(heading.upper(), font="F2", size=11.0, leading=16.0)
        for raw_line in lines:
            txt = (raw_line or "").strip()
            if not txt:
                y -= 6.0
                continue
            is_bullet = txt.startswith("- ") or txt.startswith("* ")
            wrap_w = 84 if is_bullet else 88
            wrapped = textwrap.wrap(txt, width=wrap_w) or [txt]
            for i, wline in enumerate(wrapped):
                emit_line(wline, font="F1", size=10.0, leading=13.8, indent=(10.0 if (is_bullet and i > 0) else 0.0))
        y -= 4.0

    pdf_bytes = _build_pdf_bytes(pages)
    with open(out_path, "wb") as f:
        f.write(pdf_bytes)
    return out_path


def render_profile_cv_pdf(profile: dict, out_path: str) -> str:
    """Erstellt ein sauberes Master-/Fallback-CV-PDF direkt aus profile.json."""
    from harness.cv_builder import (
        _normalize_certificates_list,
        _normalize_education_list,
        _normalize_experience_list,
        get_preset,
    )

    preset = get_preset(profile.get("cv_preset"))
    headings = preset["headings"]
    skill_labels = preset["skill_labels"]

    name = (profile.get("name") or f"{profile.get('first_name', '')} {profile.get('last_name', '')}".strip() or "Lebenslauf").strip()
    degree = (profile.get("degree") or "").strip()
    uni = (profile.get("university") or "").strip()
    zip_city = (profile.get("zip_city") or f"{profile.get('zip', '')} {profile.get('city', '')}".strip()).strip()
    contact_parts = [p for p in (profile.get("email") or profile.get("apply_email"), profile.get("phone"), zip_city) if p]
    subtitle = " | ".join([p for p in (" - ".join([x for x in (degree, uni) if x]), " | ".join(contact_parts)) if p])

    sections: List[Tuple[str, List[str]]] = []
    if profile.get("summary"):
        sections.append((headings["summary"], [str(profile["summary"])]))

    exp = _normalize_experience_list(profile)
    if exp:
        lines: List[str] = []
        for item in exp:
            head = " | ".join(
                x for x in (item.get("role"), item.get("organization") or item.get("company"), item.get("period")) if x
            )
            lines.append(head)
            for b in item["bullets"]:
                lines.append(f"- {b}")
            lines.append("")
        sections.append((headings["experience"], lines))

    edu = _normalize_education_list(profile)
    if edu:
        lines = []
        for item in edu:
            head = " | ".join(x for x in (item["title"], item["institution"], item["period"]) if x)
            lines.append(head)
            if item["details"]:
                lines.append(item["details"])
        sections.append((headings["education"], lines))

    projs = profile.get("projects") or []
    if isinstance(projs, list) and projs:
        lines = []
        for p in projs[:4]:
            if not isinstance(p, dict):
                continue
            t = p.get("name") or p.get("title") or ""
            tech = p.get("tech") or ""
            if t:
                lines.append(f"{t} ({tech})" if tech else t)
            for b in (p.get("bullets") or []):
                lines.append(f"- {b}")
            if p.get("summary"):
                lines.append(f"- {p['summary']}")
        if lines:
            sections.append((headings["projects"], lines))

    certs = _normalize_certificates_list(profile)
    if certs:
        lines = [" | ".join(x for x in (c["title"], c["issuer"], c["year"]) if x) for c in certs]
        sections.append((headings["certificates"], lines))

    skill_lines = [
        f"{lbl}: {profile[k]}"
        for k, lbl in (
            ("skills_languages", skill_labels["core"]),
            ("skills_tools", skill_labels["tools"]),
            ("languages", skill_labels["languages"]),
            ("drivers_license", "Führerschein / Mobilität"),
        )
        if profile.get(k)
    ]
    if skill_lines:
        sections.append((headings["skills"], skill_lines))

    return render_structured_pdf(out_path, header_title=name, header_subtitle=subtitle, sections=sections)


def render_cover_letter_pdf(profile: dict, company: str, position: str, plain_cover: str, out_path: str) -> str:
    """Erstellt ein sauberes A4-Anschreiben-PDF ohne pdflatex."""
    name = (profile.get("name") or f"{profile.get('first_name', '')} {profile.get('last_name', '')}".strip() or "Bewerber").strip()
    contact_parts = [p for p in (profile.get("email") or profile.get("apply_email"), profile.get("phone"), profile.get("city")) if p]
    subtitle = " | ".join(contact_parts)
    paragraphs = [p.strip() for p in (plain_cover or "").split("\n\n") if p.strip()]
    lines: List[str] = []
    for p in paragraphs:
        lines.extend(p.splitlines())
        lines.append("")
    subject = f"Bewerbung: {position} ({company})" if (position or company) else "Anschreiben"
    return render_structured_pdf(out_path, header_title=name, header_subtitle=subtitle, sections=[(subject, lines)])
