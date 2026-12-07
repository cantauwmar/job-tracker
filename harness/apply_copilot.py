from __future__ import annotations

import os
import re
import glob
import json
import shutil
import sqlite3
import argparse
from typing import List, Optional, Tuple, TYPE_CHECKING
from dotenv import load_dotenv

if TYPE_CHECKING:
    from playwright.sync_api import Page

try:
    from harness.paths import get_db_path, get_env_path, get_profile_path, get_uploads_dir, resolve_safe_user_file
except ImportError:
    from paths import get_db_path, get_env_path, get_profile_path, get_uploads_dir, resolve_safe_user_file

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.abspath(os.path.join(BASE_DIR, ".."))
ENV_PATH = get_env_path()
DB_PATH = get_db_path()

load_dotenv(ENV_PATH)

BEWERBUNG_DIR = os.getenv("BEWERBUNG_DIR", PROJECT_DIR)
MASTER_DIR = os.path.join(BEWERBUNG_DIR, "master_templates")
OUTPUT_BASE_DIR = os.getenv("TAILOR_OUTPUT_DIR", os.path.join(PROJECT_DIR, "output"))


def load_profile() -> dict:
    candidates = []
    if os.getenv("JOB_TRACKER_DATA_DIR"):
        candidates.append(get_profile_path())
    candidates.extend([os.path.join(BASE_DIR, "profile.json"), os.path.join(BASE_DIR, "profile.example.json")])
    for profile_path in candidates:
        if os.path.exists(profile_path):
            try:
                with open(profile_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    return data if isinstance(data, dict) else {}
            except (json.JSONDecodeError, OSError):
                return {}
    return {}


def fetch_application(app_id: int) -> dict:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute("SELECT * FROM applications WHERE id = ?", (app_id,))
    row = cur.fetchone()
    conn.close()
    if not row:
        raise ValueError(f"Bewerbung mit ID {app_id} nicht gefunden.")
    return dict(row)


_DEFAULT_BEWERBUNG_DIR = BEWERBUNG_DIR
_DEFAULT_MASTER_DIR = MASTER_DIR
_DEFAULT_OUTPUT_BASE_DIR = OUTPUT_BASE_DIR


def _get_apply_dirs() -> Tuple[str, str]:
    # Respect test monkeypatches on MASTER_DIR / OUTPUT_BASE_DIR, otherwise read live env
    if MASTER_DIR != _DEFAULT_MASTER_DIR:
        master_dir = MASTER_DIR
    else:
        bew_dir = os.getenv("BEWERBUNG_DIR") or BEWERBUNG_DIR or PROJECT_DIR
        master_dir = os.path.join(bew_dir, "master_templates")
    out_dir = OUTPUT_BASE_DIR if OUTPUT_BASE_DIR != _DEFAULT_OUTPUT_BASE_DIR else (os.getenv("TAILOR_OUTPUT_DIR") or OUTPUT_BASE_DIR or os.path.join(PROJECT_DIR, "output"))
    return master_dir, out_dir


def _company_slug_tokens(text: str) -> List[str]:
    norm = (text or "").lower()
    for src, dst in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        norm = norm.replace(src, dst)
    tokens = [t for t in re.split(r"[^a-z0-9]+", norm) if t]
    stop = {"gmbh", "ag", "se", "kg", "ug", "inc", "ltd", "co", "mbh", "deutschland", "germany", "group", "holding"}
    sig = [t for t in tokens if len(t) >= 3 and t not in stop]
    return sig or tokens


def _find_output_dir(app_id: int, out_base_dir: str, company: Optional[str] = None) -> Optional[str]:
    """Findet den passenden Output-Ordner für app_id und verhindert ID-Kollisionen durch verwaiste Ordner."""
    dirs = sorted(d for d in glob.glob(os.path.join(out_base_dir, f"{app_id}_*")) if os.path.isdir(d))
    if not dirs:
        return None
    if not company or not company.strip():
        return dirs[0]

    comp_tokens = _company_slug_tokens(company)
    if not comp_tokens:
        return dirs[0]

    prefix = f"{app_id}_"
    for d in dirs:
        base = os.path.basename(d)
        slug_part = base[len(prefix):] if base.startswith(prefix) else base
        dir_tokens = _company_slug_tokens(slug_part)
        if not dir_tokens:
            continue
        if comp_tokens[0] == dir_tokens[0] or any(t in dir_tokens for t in comp_tokens[:2]):
            return d
    return None


def find_application_pdfs(app_id: int, company: Optional[str] = None) -> Tuple[Optional[str], Optional[str]]:
    """Findet die maßgeschneiderten PDFs für diese ID oder nutzt die Master-PDFs als Fallback."""
    master_dir, out_base_dir = _get_apply_dirs()
    cv_pdf = None
    cover_pdf = None

    target_dir = _find_output_dir(app_id, out_base_dir, company=company)
    if target_dir:
        cvs = glob.glob(os.path.join(target_dir, "*CV*.pdf"))
        covers = glob.glob(os.path.join(target_dir, "*Anschreiben*.pdf"))
        if cvs:
            cv_pdf = cvs[0]
        if covers:
            cover_pdf = covers[0]

    if not cv_pdf:
        prof = load_profile()
        bew_dir = os.getenv("BEWERBUNG_DIR") or BEWERBUNG_DIR or PROJECT_DIR
        custom_cv = resolve_safe_user_file(prof.get("custom_cv_pdf"), bew_dir, get_uploads_dir())
        if custom_cv:
            cv_pdf = custom_cv

    if not cv_pdf:
        for pat in ("cv_*.pdf", "*cv*.pdf"):
            matches = sorted(glob.glob(os.path.join(master_dir, pat)))
            if matches:
                cv_pdf = matches[0]
                break
        if not cv_pdf and os.path.isdir(master_dir):
            ci_matches = sorted(
                os.path.join(master_dir, f)
                for f in os.listdir(master_dir)
                if f.lower().endswith(".pdf") and "cv" in f.lower()
            )
            if ci_matches:
                cv_pdf = ci_matches[0]
    if not cover_pdf:
        for pat in ("anschreiben_*.pdf", "*anschreiben*.pdf"):
            matches = sorted(glob.glob(os.path.join(master_dir, pat)))
            if matches:
                cover_pdf = matches[0]
                break
        if not cover_pdf and os.path.isdir(master_dir):
            ci_matches = sorted(
                os.path.join(master_dir, f)
                for f in os.listdir(master_dir)
                if f.lower().endswith(".pdf") and "anschreiben" in f.lower()
            )
            if ci_matches:
                cover_pdf = ci_matches[0]

    return cv_pdf, cover_pdf


def load_cover_letter_text(app_id: int, company: Optional[str] = None) -> str:
    """Lädt den Klartext des Anschreibens (aus cover_letter.txt oder extrahiert aus der .tex-Datei)."""
    _, out_base_dir = _get_apply_dirs()
    target_dir = _find_output_dir(app_id, out_base_dir, company=company)
    if not target_dir:
        return ""

    txt_path = os.path.join(target_dir, "cover_letter.txt")
    if os.path.exists(txt_path):
        with open(txt_path, "r", encoding="utf-8") as f:
            return f.read().strip()

    tex_files = glob.glob(os.path.join(target_dir, "*Anschreiben*.tex"))
    if not tex_files:
        return ""
    with open(tex_files[0], "r", encoding="utf-8") as f:
        raw = f.read()

    # Extrahiere Text zwischen % --- TEXT --- und \end{document}
    m = re.search(r"% --- TEXT ---\s*(.*?)\s*\\end\{document\}", raw, re.DOTALL)
    body = m.group(1) if m else raw
    body = re.sub(r"\\vspace\{[^}]*\}", "", body)
    body = re.sub(r"\\textbf\{([^}]*)\}", r"\1", body)
    body = body.replace(r"\\", "\n").replace("[24pt]", "")
    body = body.replace(r"\&", "&").replace(r"\%", "%").replace(r"\_", "_")
    body = re.sub(r"\n{3,}", "\n\n", body)
    return body.strip()


PREFILL_JS = r"""
(profile) => {
  let filled = 0;

  function setNativeValue(el, value) {
    if (!value || (el.value && el.value.trim().length > 0)) return false;
    const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
    if (setter) {
      setter.call(el, value);
    } else {
      el.value = value;
    }
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
    el.style.outline = '2px solid #38bdf8';
    return true;
  }

  function getFieldHint(el) {
    const id = el.id || '';
    const label = id ? document.querySelector(`label[for="${CSS.escape(id)}"]`) : el.closest('label');
    const container = el.closest('div, td, li, section, fieldset');
    const containerText = (!label && container) ? (container.innerText || '').slice(0, 120) : '';
    const parts = [
      el.name || '',
      id,
      el.placeholder || '',
      el.getAttribute('aria-label') || '',
      el.getAttribute('autocomplete') || '',
      label ? label.innerText : '',
      containerText
    ];
    return parts.join(' ').toLowerCase();
  }

  const inputs = Array.from(document.querySelectorAll('input:not([type="hidden"]):not([type="file"]):not([type="checkbox"]):not([type="radio"]):not([type="submit"]):not([type="button"]), textarea'));

  for (const el of inputs) {
    if (el.disabled || el.readOnly) continue;
    const hint = getFieldHint(el);
    const type = (el.type || 'text').toLowerCase();
    const isTextarea = el.tagName === 'TEXTAREA';

    if (isTextarea && /\b(anschreiben|cover|motivation|begleitschreiben|nachricht|message|about|über mich)\b/.test(hint)) {
      if (profile.cover_letter_text && setNativeValue(el, profile.cover_letter_text)) filled++;
    } else if (type === 'email' || /\b(e-?mail|mailadresse)\b/.test(hint)) {
      if (setNativeValue(el, profile.apply_email || profile.email)) filled++;
    } else if (type === 'tel' || /\b(phone|telefon|mobil|handy|tel)\b/.test(hint)) {
      if (setNativeValue(el, profile.phone)) filled++;
    } else if (/\b(first[_ -]?name|vorname|given[_ -]?name)\b/.test(hint)) {
      if (setNativeValue(el, profile.first_name)) filled++;
    } else if (/\b(last[_ -]?name|nachname|familienname|surname|family[_ -]?name)\b/.test(hint)) {
      if (setNativeValue(el, profile.last_name)) filled++;
    } else if (/\b(full[_ -]?name|vollst(ä|a)ndiger name|your name|ihr name)\b/.test(hint)) {
      if (setNativeValue(el, profile.name)) filled++;
    } else if (/\bgithub\b/.test(hint)) {
      if (setNativeValue(el, profile.github_url)) filled++;
    } else if (type === 'url' || /\b(portfolio|website|webseite|internetseite|homepage|persönliche\s*web|personal\s*(web)?site|url|web)\b/.test(hint)) {
      if (!/linkedin|xing|facebook|twitter/.test(hint)) {
        if (setNativeValue(el, profile.portfolio_url || profile.github_url)) filled++;
      }
    } else if (/\b(street|stra(ß|ss)e|address|adresse|anschrift)\b/.test(hint) && !/email/.test(hint)) {
      if (setNativeValue(el, profile.street)) filled++;
    } else if (/\b(zip|plz|postleitzahl|postal)\b/.test(hint)) {
      if (setNativeValue(el, profile.zip)) filled++;
    } else if (/\b(city|stadt|ort|wohnort)\b/.test(hint) && !/arbeitsort|standort/.test(hint)) {
      if (setNativeValue(el, profile.city)) filled++;
    }
  }
  return filled;
}
"""


def attach_pdfs_to_file_inputs(page: Page, cv_pdf: Optional[str], cover_pdf: Optional[str]) -> int:
    attached = 0
    for frame in page.frames:
        try:
            file_inputs = frame.locator('input[type="file"]')
            count = file_inputs.count()
            for i in range(count):
                inp = file_inputs.nth(i)
                try:
                    hint = (
                        (inp.get_attribute("name") or "") + " " +
                        (inp.get_attribute("id") or "") + " " +
                        (inp.get_attribute("aria-label") or "")
                    ).lower()
                    # Prüfe zusätzlich das umliegende Element
                    parent_text = inp.evaluate("el => (el.closest('div, section, label, tr')?.innerText || '').slice(0, 250).toLowerCase()")
                    full_hint = f"{hint} {parent_text}"

                    if any(w in full_hint for w in ("anschreiben", "cover", "motivation", "begleitschreiben")):
                        if cover_pdf and os.path.exists(cover_pdf):
                            inp.set_input_files(cover_pdf)
                            attached += 1
                    elif any(w in full_hint for w in ("cv", "lebenslauf", "resume", "unterlagen", "dokument")):
                        if cv_pdf and os.path.exists(cv_pdf):
                            inp.set_input_files(cv_pdf)
                            attached += 1
                    elif count == 1 and cv_pdf and os.path.exists(cv_pdf):
                        inp.set_input_files(cv_pdf)
                        attached += 1
                except Exception:
                    continue
        except Exception:
            continue
    return attached


def run_prefill(page: Page, profile: dict, cv_pdf: Optional[str], cover_pdf: Optional[str]) -> Tuple[int, int]:
    total_fields = 0
    for frame in page.frames:
        try:
            total_fields += frame.evaluate(PREFILL_JS, profile) or 0
        except Exception:
            pass
    total_files = attach_pdfs_to_file_inputs(page, cv_pdf, cover_pdf)
    return total_fields, total_files


def inject_copilot_overlay(page: Page, company: str, position: str, profile: dict, fields_count: int, files_count: int):
    apply_email = profile.get("apply_email") or profile.get("email") or ""
    js = """
    (info) => {
      if (document.getElementById('apply-copilot-bar')) {
        const st = document.getElementById('copilot-status');
        if (st) st.textContent = `Vorbefüllt: ${info.fields} Felder · ${info.files} PDFs`;
        return;
      }
      const bar = document.createElement('div');
      bar.id = 'apply-copilot-bar';
      bar.style.cssText = `
        position: fixed; bottom: 16px; right: 16px; z-index: 2147483647;
        background: #0f172a; color: #f8fafc; border: 1px solid #38bdf8;
        border-radius: 10px; padding: 12px 14px; width: 320px;
        font-family: system-ui, -apple-system, sans-serif; font-size: 12px;
        box-shadow: 0 10px 30px rgba(0,0,0,0.55);
      `;
      bar.innerHTML = `
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:6px;">
          <strong style="color:#38bdf8; font-size:13px;">🚀 Apply-Copilot</strong>
          <button id="copilot-close" style="background:none;border:none;color:#94a3b8;cursor:pointer;font-size:14px;">✕</button>
        </div>
        <div style="color:#cbd5e1; margin-bottom:6px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">
          ${info.company} — ${info.position}
        </div>
        <div id="copilot-status" style="color:#34d399; font-weight:600; margin-bottom:8px;">
          Vorbefüllt: ${info.fields} Felder · ${info.files} PDFs
        </div>
        <button id="copilot-refill-btn" style="width:100%; padding:6px 10px; background:#38bdf8; color:#090d16; font-weight:700; border:none; border-radius:6px; cursor:pointer; margin-bottom:8px;">
          ⚡ Formular jetzt vorbefüllen
        </button>
        <div style="display:flex; flex-wrap:wrap; gap:4px;">
          <button class="cp-snip" data-val="${info.apply_email}" style="flex:1 1 45%; padding:4px 6px; background:#1e293b; color:#e2e8f0; border:1px solid #334155; border-radius:4px; cursor:pointer; font-size:11px;">📋 E-Mail (+jobs)</button>
          <button class="cp-snip" data-val="${info.phone}" style="flex:1 1 45%; padding:4px 6px; background:#1e293b; color:#e2e8f0; border:1px solid #334155; border-radius:4px; cursor:pointer; font-size:11px;">📋 Telefon</button>
          <button class="cp-snip" data-val="${info.portfolio_url}" style="flex:1 1 45%; padding:4px 6px; background:#1e293b; color:#e2e8f0; border:1px solid #334155; border-radius:4px; cursor:pointer; font-size:11px;">📋 Website (GitPages)</button>
          <button class="cp-snip" data-val="${info.availability}" style="flex:1 1 45%; padding:4px 6px; background:#1e293b; color:#e2e8f0; border:1px solid #334155; border-radius:4px; cursor:pointer; font-size:11px;">📋 12–18 h/W</button>
          <button id="copilot-copy-cover" style="flex:1 1 100%; padding:5px 8px; background:#1e293b; color:#38bdf8; border:1px solid #38bdf8; border-radius:4px; cursor:pointer; font-size:11px; font-weight:600; margin-top:2px;">📄 Anschreiben als Klartext kopieren</button>
        </div>
        <div style="color:#94a3b8; font-size:10px; margin-top:8px;">
          Human-in-the-Loop: Prüfe alle Felder & klicke selbst auf Absenden.
        </div>
      `;
      document.body.appendChild(bar);
      document.getElementById('copilot-close').onclick = () => bar.remove();
      document.getElementById('copilot-refill-btn').onclick = () => {
        if (window.__copilotRefill) window.__copilotRefill();
      };
      bar.querySelectorAll('.cp-snip').forEach(btn => {
        btn.onclick = () => {
          navigator.clipboard?.writeText(btn.getAttribute('data-val'));
          const old = btn.textContent;
          btn.textContent = '✓ Kopiert';
          setTimeout(() => { btn.textContent = old; }, 1200);
        };
      });
      const coverBtn = document.getElementById('copilot-copy-cover');
      if (coverBtn) {
        if (!info.cover_letter_text) {
          coverBtn.style.display = 'none';
        } else {
          coverBtn.onclick = () => {
            navigator.clipboard?.writeText(info.cover_letter_text);
            const old = coverBtn.textContent;
            coverBtn.textContent = '✓ Anschreiben kopiert!';
            setTimeout(() => { coverBtn.textContent = old; }, 1500);
          };
        }
      }
    }
    """
    try:
        page.evaluate(js, {
            "company": company,
            "position": position,
            "fields": fields_count,
            "files": files_count,
            "apply_email": apply_email,
            "phone": profile.get("phone", ""),
            "github_url": profile.get("github_url", ""),
            "portfolio_url": profile.get("portfolio_url", profile.get("github_url", "")),
            "availability": profile.get("availability", "12 bis 18 Wochenstunden, ab sofort"),
            "cover_letter_text": profile.get("cover_letter_text", ""),
        })
    except Exception:
        pass


def launch_apply_copilot(app_id: int):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError(
            "Playwright ist nicht installiert. Optional installieren mit: pip install -r requirements-dev.txt && playwright install chromium"
        ) from exc

    profile = load_profile()
    profile["cover_letter_text"] = load_cover_letter_text(app_id)
    app_data = fetch_application(app_id)
    url = app_data.get("job_url")
    if not url:
        raise ValueError(f"Für Bewerbung #{app_id} ({app_data['company']}) ist keine job_url hinterlegt.")

    cv_pdf, cover_pdf = find_application_pdfs(app_id)
    print(f"[Apply-Copilot] Starte für: {app_data['company']} — {app_data['position']}")
    print(f"[Apply-Copilot] URL: {url}")
    print(f"[Apply-Copilot] CV PDF: {cv_pdf}")
    print(f"[Apply-Copilot] Anschreiben PDF: {cover_pdf}")

    chrome_candidates = [
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        "/usr/bin/google-chrome",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    launch_kwargs = {
        "headless": False,
        "args": ["--start-maximized", "--disable-blink-features=AutomationControlled"]
    }
    for cand in chrome_candidates:
        if cand and os.path.exists(cand):
            launch_kwargs["executable_path"] = cand
            break

    with sync_playwright() as p:
        browser = p.chromium.launch(**launch_kwargs)
        context = browser.new_context(no_viewport=True)

        def attach_to_page(target_page: Page):
            def handle_refill():
                try:
                    f_cnt, pdf_cnt = run_prefill(target_page, profile, cv_pdf, cover_pdf)
                    inject_copilot_overlay(target_page, app_data["company"], app_data["position"], profile, f_cnt, pdf_cnt)
                except Exception:
                    pass

            try:
                target_page.expose_function("__copilotRefill", handle_refill)
            except Exception:
                pass
            target_page.on("domcontentloaded", lambda: handle_refill())
            target_page.on("load", lambda: handle_refill())

        # Alle neuen Tabs (z.B. StepStone "Jetzt bewerben" -> externer Tab) automatisch mit dem Copilot ausstatten!
        context.on("page", attach_to_page)

        page = context.new_page()
        attach_to_page(page)

        page.goto(url, wait_until="domcontentloaded", timeout=25000)

        # Warte, bis alle Browser-Tabs geschlossen wurden
        try:
            while len(context.pages) > 0:
                context.pages[0].wait_for_timeout(500)
        except Exception:
            pass
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Human-in-the-Loop Apply-Copilot (Playwright Prefill)")
    parser.add_argument("--id", type=int, required=True, help="Application ID aus applications.db")
    args = parser.parse_args()
    launch_apply_copilot(args.id)
