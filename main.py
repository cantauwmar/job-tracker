from typing import List, Optional
from fastapi import FastAPI, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import func

import database as db
import schemas

import os
import sys
import subprocess
import threading


class _SafeStream:
    """Verhindert OSError [Errno 5] (EIO) und Windows-cp1252-Encoding-Crashes."""
    def __init__(self, stream):
        self._stream = stream

    def write(self, data):
        try:
            return self._stream.write(data)
        except UnicodeEncodeError:
            if isinstance(data, str):
                enc = getattr(self._stream, "encoding", None) or "utf-8"
                safe = data.encode(enc, errors="replace").decode(enc, errors="replace")
                try:
                    return self._stream.write(safe)
                except OSError:
                    return len(data)
            return 0
        except OSError:
            return len(data) if isinstance(data, str) else 0

    def flush(self):
        try:
            self._stream.flush()
        except OSError:
            pass

    def __getattr__(self, name):
        return getattr(self._stream, name)


for _name in ("stdout", "stderr"):
    _s = getattr(sys, _name, None)
    if _s is not None:
        if hasattr(_s, "reconfigure"):
            try:
                _s.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
        setattr(sys, _name, _SafeStream(_s))
from datetime import date
from pathlib import Path
from fastapi import Request, Form, Body, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, RedirectResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from dotenv import load_dotenv
from harness.paths import (
    get_data_dir, get_env_path, get_profile_path, get_sources_path,
    get_uploads_dir, has_real_api_key, is_docker_or_headless, resolve_safe_user_file,
)
from harness.tailor import tailor_application, get_portfolio_projects
from harness.apply_copilot import load_profile, find_application_pdfs, load_cover_letter_text
from harness.check_links import cleanup_dead_drafts
from harness.mail_sync import run_privacy_mail_sync

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(get_env_path())
TEMPLATES_DIR = os.path.join(BASE_DIR, "templates")
STATIC_DIR = os.path.join(BASE_DIR, "static")
OUTPUT_DIR = os.getenv("TAILOR_OUTPUT_DIR", os.path.join(BASE_DIR, "output"))
UPLOADS_DIR = get_uploads_dir()
os.makedirs(OUTPUT_DIR, exist_ok=True)
os.makedirs(STATIC_DIR, exist_ok=True)

templates = Jinja2Templates(directory=TEMPLATES_DIR)


def _load_inline_brand_svg(filename: str, aria_label: str, css_class: str) -> str:
    path = os.path.join(STATIC_DIR, "brand", filename)
    if not os.path.isfile(path):
        return ""
    raw = open(path, "r", encoding="utf-8").read().strip()
    return raw.replace(
        "<svg ",
        f'<svg class="{css_class}" role="img" aria-label="{aria_label}" ',
        1,
    )


templates.env.globals["caat_lockup_svg"] = _load_inline_brand_svg(
    "caat_lockup_pixel.svg",
    "CAAT – centralized application automation & tracking",
    "caat-logo caat-logo-full",
)
templates.env.globals["caat_lockup_compact_svg"] = _load_inline_brand_svg(
    "caat_lockup_fine.svg",
    "CAAT – centralized application automation & tracking",
    "caat-logo caat-logo-compact",
)
templates.env.globals["caat_cat_svg"] = _load_inline_brand_svg(
    "caat_cat_pixel.svg",
    "CAAT Katze",
    "caat-cat-mascot",
)

app = FastAPI(title="CAAT – Job Tracker API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.mount("/output", StaticFiles(directory=OUTPUT_DIR), name="output")

ACTIVE_APPLY_FILE = os.path.join(get_data_dir() if os.getenv("JOB_TRACKER_DATA_DIR") else os.path.join(BASE_DIR, "harness"), ".active_apply.json")
SCOUT_PROCESS: Optional[subprocess.Popen] = None
SCOUT_LOG_PATH = os.path.join(get_data_dir() if os.getenv("JOB_TRACKER_DATA_DIR") else os.path.join(BASE_DIR, "harness"), "scout_live.log")
TAILORING_IN_PROGRESS: set[int] = set()


def get_active_apply_id() -> Optional[int]:
    if os.path.exists(ACTIVE_APPLY_FILE):
        try:
            import json
            with open(ACTIVE_APPLY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                return None
            val = data.get("app_id")
            if val is None or isinstance(val, bool):
                return None
            return int(val)
        except Exception:
            pass
    return None


def set_active_apply_id(app_id: int):
    import json
    with open(ACTIVE_APPLY_FILE, "w", encoding="utf-8") as f:
        json.dump({"app_id": app_id}, f)

# Erstellt Tabellen beim Serverstart, falls noch nicht vorhanden
db.init_db()

@app.post("/api/applications", response_model=schemas.ApplicationOut, status_code=status.HTTP_201_CREATED)
def create_application(app_in: schemas.ApplicationCreate, session: Session = Depends(db.get_db)):
    data = app_in.model_dump()
    if data.get("hours_per_week") is not None:
        data["hours_per_week"] = str(data["hours_per_week"])
    db_app = db.Application(**data)
    session.add(db_app)
    session.commit()
    session.refresh(db_app)
    return db_app

@app.get("/api/applications", response_model=List[schemas.ApplicationOut])
def get_all_applications(session: Session = Depends(db.get_db)):
    applications = session.query(db.Application).order_by(db.Application.id.desc()).all()
    return applications

@app.get("/api/applications/{app_id}", response_model=schemas.ApplicationOut)
def get_application(app_id: int, session: Session = Depends(db.get_db)):
    db_app = session.query(db.Application).filter(db.Application.id == app_id).first()

    if not db_app:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Bewerbung mit ID {app_id} nicht gefunden")

    return db_app

@app.delete("/api/applications/{app_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_application(app_id: int, session: Session = Depends(db.get_db)):
    db_app = session.query(db.Application).filter(db.Application.id == app_id).first()
    

    if not db_app:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Bewerbung mit ID {app_id} nicht gefunden")

    session.delete(db_app)
    session.commit()
    if get_active_apply_id() == app_id and os.path.exists(ACTIVE_APPLY_FILE):
        try:
            os.remove(ACTIVE_APPLY_FILE)
        except OSError:
            pass

    return None

@app.patch("/api/applications/{app_id}", response_model=schemas.ApplicationOut)
def patch_application(app_id: int, app_update: schemas.ApplicationUpdate ,session: Session = Depends(db.get_db)):
    db_app = session.query(db.Application).filter(db.Application.id == app_id).first()
    
    if not db_app:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Bewerbung mit ID {app_id} nicht gefunden")
    
    update_data = app_update.model_dump(exclude_unset=True)

    for field, value in update_data.items():
        setattr(db_app, field, value)


    session.commit()
    session.refresh(db_app)
    return db_app

@app.get("/", response_class=HTMLResponse)
def get_dashboard(request: Request, session: Session = Depends(db.get_db)):
    # 1. Alle Bewerbungen holen (Personalvermittler standardmäßig nachrangig sortieren)
    applications = session.query(db.Application).order_by(db.Application.id.desc()).all()
    applications.sort(key=lambda a: (1 if a.is_agency else 0, -a.id))

    # 2. Statistiken & Skill-Ranking berechnen (Absagen aus aktiven KPI-Metriken ausschließen)
    from collections import Counter
    total_count = len(applications)
    applied_count = session.query(db.Application).filter(
        ~db.Application.status.in_([
            db.ApplicationStatus.DRAFT,
            db.ApplicationStatus.FOLLOW_UP,
            db.ApplicationStatus.REJECTED,
        ])
    ).count()
    avg_wage = (
        session.query(func.avg(db.Application.hourly_wage))
        .filter(db.Application.status != db.ApplicationStatus.REJECTED)
        .scalar()
    )
    max_wage = (
        session.query(func.max(db.Application.hourly_wage))
        .filter(db.Application.status != db.ApplicationStatus.REJECTED)
        .scalar()
    )

    matched_counter = Counter()
    missing_counter = Counter()
    for a in applications:
        for sk in a.matched_skills:
            matched_counter[sk] += 1
        for sk in a.extra_skills:
            missing_counter[sk] += 1

    skill_ranking = {
        "matched": matched_counter.most_common(20),
        "missing": missing_counter.most_common(20),
    }

    stats = {
        "total": total_count,
        "applied": applied_count,
        "avg_wage": f"{avg_wage:.2f} €" if avg_wage else "–",
        "max_wage": f"{max_wage:.2f} €" if max_wage else "–",
    }

    # 3. HTML-Template mit Daten füttern
    from harness.llm import has_llm_configured
    profile_configured = os.path.exists(get_profile_path())
    gemini_configured = has_llm_configured()
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "applications": applications,
            "stats": stats,
            "skill_ranking": skill_ranking,
            "profile_configured": profile_configured,
            "gemini_configured": gemini_configured,
            "job_types": [t.value for t in db.JobType],
            "statuses": [s.value for s in db.ApplicationStatus],
        }
    )

@app.post("/applications/add")
def add_application_form(
    company: str = Form(...),
    position: str = Form(...),
    job_type: str = Form(...),
    hourly_wage: Optional[float] = Form(None),
    hours_per_week: Optional[str] = Form(None),
    location: Optional[str] = Form(None),
    session: Session = Depends(db.get_db)
):
    # Den String aus dem Dropdown wieder dem passenden Enum zuordnen
    type_enum = next((t for t in db.JobType if t.value == job_type), db.JobType.NA)

    new_app = db.Application(
        company=company.strip(),
        position=position.strip(),
        job_type=type_enum,
        hourly_wage=hourly_wage,
        hours_per_week = hours_per_week,
        location=location.strip() if location else None
    )
    session.add(new_app)
    session.commit()

    # Nach dem Speichern Browser neu laden (HTTP 303 See Other)
    return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)

@app.post("/applications/{app_id}/delete")
def delete_application_form(app_id: int, session: Session = Depends(db.get_db)):
    db_app = session.query(db.Application).filter(db.Application.id == app_id).first()
    if db_app:
        session.delete(db_app)
        session.commit()
    # Leitet den Browser wieder zurück zum Dashboard:
    return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)

@app.post("/applications/{app_id}/update-status")
def update_status_form(app_id: int, new_status: str = Form(...), session: Session = Depends(db.get_db)):
    db_app = session.query(db.Application).filter(db.Application.id == app_id).first()
    if db_app:
        db_app.status = db.ApplicationStatus(new_status)
        session.commit()
    return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)

@app.post("/applications/{app_id}/edit")
def edit_application_form(
    app_id: int,
    location: Optional[str] = Form(None),
    distance: Optional[str] = Form(None),
    contact: Optional[str] = Form(None),
    job_url: Optional[str] = Form(None),
    notes: Optional[str] = Form(None),
    session: Session = Depends(db.get_db)
):
    db_app = session.query(db.Application).filter(db.Application.id == app_id).first()
    if db_app:
        db_app.location = location.strip() if location else None
        db_app.distance = distance.strip() if distance else None
        db_app.contact = contact.strip() if contact else None
        db_app.job_url = job_url.strip() if job_url else None
        db_app.notes = notes.strip() if notes else None
        session.commit()
    return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)


class TailorRequest(BaseModel):
    web_search: bool = True
    focus_ml: bool = True
    focus_os: bool = True
    selected_projects: Optional[List[str]] = None


@app.get("/api/portfolio/projects")
def list_portfolio_projects(refresh: bool = False):
    return {"projects": get_portfolio_projects(force_refresh=refresh)}


@app.post("/api/applications/{app_id}/tailor")
def tailor_application_endpoint(app_id: int, req: TailorRequest, session: Session = Depends(db.get_db)):
    db_app = session.query(db.Application).filter(db.Application.id == app_id).first()
    if not db_app:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Bewerbung mit ID {app_id} nicht gefunden")
    TAILORING_IN_PROGRESS.add(app_id)
    set_active_apply_id(app_id)
    try:
        result = tailor_application(
            app_id=app_id,
            web_search=req.web_search,
            focus_ml=req.focus_ml,
            focus_os=req.focus_os,
            selected_projects=req.selected_projects,
        )
        return result
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Tailoring-Fehler: {str(e)}")
    finally:
        TAILORING_IN_PROGRESS.discard(app_id)


@app.post("/api/applications/{app_id}/apply-copilot")
def launch_apply_copilot_endpoint(app_id: int, session: Session = Depends(db.get_db)):
    db_app = session.query(db.Application).filter(db.Application.id == app_id).first()
    if not db_app:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bewerbung nicht gefunden")
    if not db_app.job_url:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Für diese Stelle ist kein Inserat-Link hinterlegt.")

    script_path = os.path.join(BASE_DIR, "harness", "apply_copilot.py")
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    subprocess.Popen(
        [sys.executable, script_path, "--id", str(app_id)],
        cwd=BASE_DIR,
        env=env,
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return {"status": "launched", "company": db_app.company, "job_url": db_app.job_url}


@app.post("/api/applications/{app_id}/prepare-apply")
def prepare_apply_endpoint(
    app_id: int,
    req: Optional[TailorRequest] = Body(default=None),
    session: Session = Depends(db.get_db)
):
    import glob
    db_app = session.query(db.Application).filter(db.Application.id == app_id).first()
    if not db_app:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bewerbung nicht gefunden")

    # Prüfe, ob bereits maßgeschneiderte Unterlagen existieren — falls nicht, automatisch generieren!
    existing_dirs = glob.glob(os.path.join(OUTPUT_DIR, f"{app_id}_*"))
    has_tailored = False
    if existing_dirs:
        has_cv = bool(glob.glob(os.path.join(existing_dirs[0], "*CV*.pdf")))
        has_cl = bool(glob.glob(os.path.join(existing_dirs[0], "*Anschreiben*.pdf")))
        has_cl_txt = os.path.isfile(os.path.join(existing_dirs[0], "cover_letter.txt"))
        has_tailored = has_cv and (has_cl or has_cl_txt)

    generated_now = False
    set_active_apply_id(app_id)
    if not has_tailored:
        TAILORING_IN_PROGRESS.add(app_id)
        try:
            tailor_application(
                app_id=app_id,
                web_search=req.web_search if req else True,
                focus_ml=req.focus_ml if req else True,
                focus_os=req.focus_os if req else True,
                selected_projects=req.selected_projects if req else None,
            )
            generated_now = True
        except Exception as e:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Tailoring-Fehler: {str(e)}")
        finally:
            TAILORING_IN_PROGRESS.discard(app_id)

    payload = _build_apply_kit_payload(db_app)
    payload["generated_now"] = generated_now
    return payload


@app.get("/api/apply-kit/transcript")
def get_transcript_pdf():
    profile = load_profile()
    rel = profile.get("transcript_pdf")
    bewerbung_dir = os.getenv("BEWERBUNG_DIR", BASE_DIR)
    abs_full = resolve_safe_user_file(rel, bewerbung_dir, UPLOADS_DIR)
    if not abs_full:
        raise HTTPException(status_code=404, detail="Studienzeugnis-PDF nicht gefunden")
    return FileResponse(abs_full, media_type="application/pdf", filename=os.path.basename(abs_full))


@app.get("/api/theme")
def get_theme():
    theme_path = os.path.join(get_data_dir(), "theme.txt")
    if os.path.isfile(theme_path):
        val = open(theme_path, "r", encoding="utf-8").read().strip()
        if val in ("light", "dark"):
            return {"theme": val}
    return {"theme": "light"}


@app.post("/api/theme")
async def set_theme(request: Request):
    data = await request.json()
    val = str(data.get("theme", "light")).strip().lower()
    if val not in ("light", "dark"):
        val = "light"
    theme_path = os.path.join(get_data_dir(), "theme.txt")
    with open(theme_path, "w", encoding="utf-8") as f:
        f.write(val)
    return {"theme": val}


@app.get("/api/apply-kit/active")
def get_active_apply_kit(session: Session = Depends(db.get_db)):
    active_id = get_active_apply_id()
    db_app = None
    if active_id is not None:
        db_app = session.query(db.Application).filter(db.Application.id == active_id).first()
    if not db_app:
        db_app = session.query(db.Application).order_by(db.Application.id.desc()).first()
    if not db_app:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Keine aktive Bewerbung gefunden")
    return _build_apply_kit_payload(db_app)


@app.get("/api/apply-kit/master/{doc_type}")
def get_master_pdf(doc_type: str):
    import glob
    bewerbung_dir = os.getenv("BEWERBUNG_DIR", BASE_DIR)
    master_dir = os.path.join(bewerbung_dir, "master_templates")
    found_path = None
    if doc_type == "cv":
        profile = load_profile()
        found_path = resolve_safe_user_file(profile.get("custom_cv_pdf"), bewerbung_dir, UPLOADS_DIR)
        patterns = ("cv_*.pdf", "*cv*.pdf")
        fallback_name = "cv_master.pdf"
    elif doc_type == "cover":
        patterns = ("anschreiben_*.pdf", "*anschreiben*.pdf")
        fallback_name = "anschreiben_master.pdf"
    else:
        raise HTTPException(status_code=404, detail="Unbekannter Dokumenttyp")

    if not found_path:
        for pat in patterns:
            matches = sorted(glob.glob(os.path.join(master_dir, pat)))
            if matches:
                found_path = matches[0]
                break
    if not found_path and os.path.isdir(master_dir):
        needle = "cv" if doc_type == "cv" else "anschreiben"
        ci_matches = sorted(
            os.path.join(master_dir, f)
            for f in os.listdir(master_dir)
            if f.lower().endswith(".pdf") and needle in f.lower()
        )
        if ci_matches:
            found_path = ci_matches[0]

    if (not found_path or not os.path.exists(found_path)) and doc_type == "cv":
        profile = load_profile()
        is_custom_profile = bool(profile.get("name") and profile.get("name") != "Max Mustermann")
        has_structured_cv = any(
            profile.get(k) for k in ("experience", "education", "projects", "summary", "skills_languages")
        )
        if is_custom_profile and has_structured_cv:
            from harness.pdf_fallback import render_profile_cv_pdf
            fallback_pdf = os.path.join(OUTPUT_DIR, "master_cv_fallback.pdf")
            found_path = render_profile_cv_pdf(profile, fallback_pdf)

    if not found_path or not os.path.exists(found_path):
        raise HTTPException(status_code=404, detail="Master-PDF nicht gefunden")
    return FileResponse(
        found_path,
        media_type="application/pdf",
        filename=os.path.basename(found_path) or fallback_name,
    )


class FormQuestionIn(BaseModel):
    id: str
    question: str
    max_length: Optional[int] = 0


class AnswerQuestionsRequest(BaseModel):
    app_id: Optional[int] = None
    questions: List[FormQuestionIn]


@app.post("/api/apply-kit/answer-questions")
def answer_form_questions_endpoint(req: AnswerQuestionsRequest, session: Session = Depends(db.get_db)):
    from harness.question_answerer import answer_form_questions

    if not req.questions:
        return {"status": "ok", "answers": []}

    profile = load_profile()
    app_context: dict = {}
    cover_text = ""

    target_id = req.app_id or get_active_apply_id()
    if target_id:
        db_app = session.query(db.Application).filter(db.Application.id == target_id).first()
        if db_app:
            app_context = {
                "company": db_app.company or "",
                "position": db_app.position or "",
                "notes": db_app.notes or "",
            }
            cover_text = load_cover_letter_text(db_app.id) or ""

    try:
        answers = answer_form_questions(
            questions=[q.model_dump() for q in req.questions],
            profile=profile,
            app_context=app_context,
            cover_letter=cover_text,
        )
        return {"status": "ok", "answers": answers}
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"KI-Antwort Fehler: {e}")


@app.get("/api/apply-kit/{app_id}")
def get_apply_kit_by_id(app_id: int, session: Session = Depends(db.get_db)):
    db_app = session.query(db.Application).filter(db.Application.id == app_id).first()
    if not db_app:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bewerbung nicht gefunden")
    return _build_apply_kit_payload(db_app)


@app.post("/api/apply-kit/select/{app_id}")
def select_active_apply_kit(app_id: int, session: Session = Depends(db.get_db)):
    db_app = session.query(db.Application).filter(db.Application.id == app_id).first()
    if not db_app:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bewerbung nicht gefunden")
    set_active_apply_id(app_id)
    return _build_apply_kit_payload(db_app)


def _find_pdfs_for_app(app_id: int, company: Optional[str] = None):
    try:
        return find_application_pdfs(app_id, company=company)
    except TypeError:
        return find_application_pdfs(app_id)


def _load_cover_for_app(app_id: int, company: Optional[str] = None) -> str:
    try:
        return load_cover_letter_text(app_id, company=company)
    except TypeError:
        return load_cover_letter_text(app_id)


def _parse_de_number(raw: str) -> float:
    import re
    cleaned = re.sub(r"\.(?=\d{3}(?:\D|$))", "", raw.strip())
    cleaned = cleaned.replace(",", ".")
    return float(cleaned)


def _build_apply_kit_payload(db_app: db.Application) -> dict:
    import re
    profile = load_profile()
    cv_pdf, cover_pdf = _find_pdfs_for_app(db_app.id, db_app.company)
    cover_text = _load_cover_for_app(db_app.id, db_app.company)

    # Wochenstunden für Umrechnung zwischen Stundenlohn und Jahresgehalt
    try:
        weekly_hours = float(profile.get("weekly_hours_num") or 16)
        if weekly_hours <= 0:
            weekly_hours = 16.0
    except (ValueError, TypeError):
        weekly_hours = 16.0

    # Gehaltsvorstellung ableiten: konkreter Stundenlohn oder Schätzung aus notes, Fallback 18 €/h
    wage_num = 18.0
    annual_num: Optional[int] = None
    if db_app.hourly_wage:
        wage_num = float(db_app.hourly_wage)
    elif db_app.notes:
        unit_pat = r"(?:/\s*(?:h|std|stunde|monat|jahr)|p\.?\s*a\.?|p\.?\s*m\.?|pro\s+(?:stunde|monat|jahr)|im\s+(?:monat|jahr)|monatlich|jährlich)"
        range_rx = re.compile(rf"(\d+(?:[.,]\d+)*)\s*[–-]\s*(\d+(?:[.,]\d+)*)(?:\s*,\s*-)?\s*(?:€|Euro|EUR)(?:\s*({unit_pat}))?", re.IGNORECASE)
        single_rx = re.compile(rf"(\d+(?:[.,]\d+)*)(?:\s*,\s*-)?\s*(?:€|Euro|EUR)(?:\s*({unit_pat}))?", re.IGNORECASE)

        val: Optional[float] = None
        unit_ctx = ""
        m = range_rx.search(db_app.notes)
        if m:
            low = _parse_de_number(m.group(1))
            high = _parse_de_number(m.group(2))
            if high > 150:
                val = round((low + high) / 2.0, 2)
            else:
                val = max(low, min(high, round(high - 0.5, 1) if high - low >= 2 else high))
            unit_ctx = ((m.group(3) or "") + " " + db_app.notes[m.end():m.end() + 24]).lower()
        else:
            m2 = single_rx.search(db_app.notes)
            if m2:
                val = _parse_de_number(m2.group(1))
                unit_ctx = ((m2.group(2) or "") + " " + db_app.notes[m2.end():m2.end() + 24]).lower()

        if val is not None:
            is_hourly = bool(re.search(r"(/\s*(?:h|std|stunde)\b|pro\s+stunde|je\s+stunde|stündlich)", unit_ctx))
            is_monthly = bool(re.search(r"(/\s*monat\b|pro\s+monat|im\s+monat|monatlich|monatsgehalt|\bp\.?\s*m\.?\b)", unit_ctx))
            is_annual = bool(re.search(r"(p\.?\s*a\.?|/\s*jahr\b|pro\s+jahr|im\s+jahr|jährlich|jahresgehalt)", unit_ctx))

            if is_hourly:
                wage_num = val
            elif is_monthly:
                annual_num = int(round(val * 12))
                wage_num = round(annual_num / (weekly_hours * 52), 2)
            elif is_annual:
                annual_num = int(round(val))
                wage_num = round(annual_num / (weekly_hours * 52), 2)
            elif val > 150:
                if val < 12000:
                    annual_num = int(round(val * 12))
                else:
                    annual_num = int(round(val))
                wage_num = round(annual_num / (weekly_hours * 52), 2)
            else:
                wage_num = val

    wage_int_str = str(int(wage_num)) if float(wage_num).is_integer() else f"{wage_num:.2f}"
    expected_wage_text = f"{wage_int_str} €/h"

    if annual_num is None:
        annual_num = int(round(wage_num * weekly_hours * 52))
    expected_annual_wage_num = str(annual_num)
    expected_annual_wage_text = f"{annual_num:,} €".replace(",", ".")

    abs_out = os.path.abspath(OUTPUT_DIR)

    def _is_in_output_dir(path: Optional[str]) -> bool:
        if not path:
            return False
        abs_p = os.path.abspath(path)
        try:
            return os.path.commonpath([abs_out, abs_p]) == abs_out
        except ValueError:
            return False

    def to_url(path: Optional[str], fallback_type: str) -> Optional[str]:
        if not path:
            return None
        if _is_in_output_dir(path):
            rel = os.path.relpath(os.path.abspath(path), abs_out).replace("\\", "/")
            return f"/output/{rel}"
        return f"/api/apply-kit/master/{fallback_type}"

    bewerbung_dir = os.getenv("BEWERBUNG_DIR", BASE_DIR)
    abs_transcript = resolve_safe_user_file(profile.get("transcript_pdf"), bewerbung_dir, UPLOADS_DIR)
    has_transcript = bool(abs_transcript)
    has_tailored_pdfs = _is_in_output_dir(cv_pdf)

    return {
        "status": "ok",
        "app_id": db_app.id,
        "company": db_app.company,
        "position": db_app.position,
        "job_url": db_app.job_url,
        "tailoring_in_progress": db_app.id in TAILORING_IN_PROGRESS,
        "has_tailored_pdfs": has_tailored_pdfs,
        "cover_letter_text": cover_text,
        "cv_url": to_url(cv_pdf, "cv"),
        "cover_letter_url": to_url(cover_pdf, "cover"),
        "transcript_url": "/api/apply-kit/transcript" if has_transcript else None,
        "cv_filename": os.path.basename(cv_pdf) if cv_pdf else "Lebenslauf.pdf",
        "cover_filename": os.path.basename(cover_pdf) if cover_pdf else "Anschreiben.pdf",
        "transcript_filename": os.path.basename(abs_transcript) if abs_transcript else None,
        "expected_wage_text": expected_wage_text,
        "expected_wage_num": wage_int_str,
        "expected_annual_wage_text": expected_annual_wage_text,
        "expected_annual_wage_num": expected_annual_wage_num,
        "profile": {
            "name": profile.get("name", ""),
            "first_name": profile.get("first_name", ""),
            "last_name": profile.get("last_name", ""),
            "apply_email": profile.get("apply_email") or profile.get("email", ""),
            "email": profile.get("email") or profile.get("apply_email", ""),
            "phone": profile.get("phone", ""),
            "street": profile.get("street", ""),
            "zip": profile.get("zip", ""),
            "city": profile.get("city", ""),
            "portfolio_url": profile.get("portfolio_url", ""),
            "github_url": profile.get("github_url", ""),
            "availability": profile.get("availability", "12 bis 18 Wochenstunden, ab sofort"),
            "salutation": profile.get("salutation", ""),
            "gender": profile.get("gender", ""),
            "country": profile.get("country", ""),
            "citizenship": profile.get("citizenship", ""),
            "place_of_birth": profile.get("place_of_birth", ""),
            "work_authorization": profile.get("work_authorization", ""),
            "us_person_itar": profile.get("us_person_itar", ""),
            "willing_to_relocate": profile.get("willing_to_relocate", ""),
            "linkedin_url": profile.get("linkedin_url", ""),
            "expected_graduation": profile.get("expected_graduation", ""),
            "weekly_hours_num": profile.get("weekly_hours_num", ""),
            "university": profile.get("university", ""),
            "degree": profile.get("degree", ""),
            "semester": profile.get("semester", ""),
        }
    }


@app.post("/api/applications/{app_id}/open-folder")
def open_folder_endpoint(app_id: int):
    import glob, shutil
    dirs = glob.glob(os.path.join(OUTPUT_DIR, f"{app_id}_*"))
    target = dirs[0] if dirs else OUTPUT_DIR
    abs_out = os.path.abspath(OUTPUT_DIR)
    files = []
    if os.path.isdir(target):
        for fname in sorted(os.listdir(target)):
            if fname.lower().endswith((".pdf", ".txt")):
                full = os.path.abspath(os.path.join(target, fname))
                try:
                    if os.path.commonpath([abs_out, full]) == abs_out:
                        rel = os.path.relpath(full, abs_out).replace("\\", "/")
                        files.append({"name": fname, "url": f"/output/{rel}"})
                except ValueError:
                    pass

    opened = False
    if not is_docker_or_headless():
        try:
            if sys.platform.startswith("win") and hasattr(os, "startfile"):
                os.startfile(target)
                opened = True
            elif sys.platform == "darwin" and shutil.which("open"):
                subprocess.Popen(["open", target], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                opened = True
            elif shutil.which("xdg-open"):
                subprocess.Popen(["xdg-open", target], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                opened = True
        except Exception:
            opened = False
    return {"status": "ok", "opened": opened, "folder": target, "files": files}


_LAST_CHECKED_SCOUT_PID: Optional[int] = None
_LINK_CHECK_LOCK = threading.Lock()
_LINK_CHECK_RUNNING = False


def _run_background_link_check():
    global _LINK_CHECK_RUNNING
    try:
        cleanup_dead_drafts(dry_run=False)
    except Exception:
        pass
    finally:
        with _LINK_CHECK_LOCK:
            _LINK_CHECK_RUNNING = False


def _trigger_auto_dead_link_check() -> bool:
    global _LINK_CHECK_RUNNING
    with _LINK_CHECK_LOCK:
        if _LINK_CHECK_RUNNING:
            return False
        _LINK_CHECK_RUNNING = True
    t = threading.Thread(target=_run_background_link_check, daemon=True)
    t.start()
    return True


@app.post("/api/applications/check-links")
def check_dead_links_endpoint(dry_run: bool = False):
    try:
        return cleanup_dead_drafts(dry_run=dry_run)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Link-Check fehlgeschlagen: {str(e)}",
        )


@app.post("/api/mail-sync")
def run_mail_sync_endpoint():
    try:
        return run_privacy_mail_sync(limit_per_account=40)
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Mail-Sync Fehler: {str(e)}")


@app.post("/api/scout/start")
def start_scout_endpoint(request: Request):
    global SCOUT_PROCESS
    if SCOUT_PROCESS is not None and SCOUT_PROCESS.poll() is None:
        return {"status": "already_running"}

    scout_script = os.path.join(BASE_DIR, "harness", "scout.py")
    log_f = open(SCOUT_LOG_PATH, "w", encoding="utf-8")
    api_url = str(request.base_url).rstrip("/")
    env = {
        **os.environ,
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "CAAT_API_URL": os.getenv("CAAT_API_URL") or api_url,
        "PYTHONPATH": BASE_DIR + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else ""),
    }
    SCOUT_PROCESS = subprocess.Popen(
        [sys.executable, "-u", scout_script],
        cwd=BASE_DIR,
        env=env,
        stdout=log_f,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    return {"status": "started"}


@app.post("/api/scout/stop")
def stop_scout_endpoint():
    global SCOUT_PROCESS
    if SCOUT_PROCESS is None or SCOUT_PROCESS.poll() is not None:
        SCOUT_PROCESS = None
        return {"status": "not_running"}
    try:
        SCOUT_PROCESS.terminate()
        try:
            SCOUT_PROCESS.wait(timeout=3)
        except Exception:
            SCOUT_PROCESS.kill()
    finally:
        SCOUT_PROCESS = None
    try:
        with open(SCOUT_LOG_PATH, "a", encoding="utf-8") as f:
            f.write("\n[Scout vom Nutzer gestoppt.]\n")
    except Exception:
        pass
    return {"status": "stopped"}


@app.get("/api/scout/status")
def get_scout_status_endpoint():
    global _LAST_CHECKED_SCOUT_PID
    running = SCOUT_PROCESS is not None and SCOUT_PROCESS.poll() is None
    if SCOUT_PROCESS is not None and not running:
        pid = getattr(SCOUT_PROCESS, "pid", None)
        if pid is not None:
            should_trigger = False
            with _LINK_CHECK_LOCK:
                if pid != _LAST_CHECKED_SCOUT_PID:
                    _LAST_CHECKED_SCOUT_PID = pid
                    should_trigger = True
            if should_trigger:
                _trigger_auto_dead_link_check()
    log_tail = ""
    if os.path.exists(SCOUT_LOG_PATH):
        try:
            with open(SCOUT_LOG_PATH, "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()[-12:]
                log_tail = "".join(lines).strip()
        except Exception:
            pass
    return {"running": running, "log_tail": log_tail}


@app.post("/api/applications/{app_id}/mark-applied")
def mark_applied_endpoint(app_id: int, session: Session = Depends(db.get_db)):
    db_app = session.query(db.Application).filter(db.Application.id == app_id).first()
    if not db_app:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bewerbung nicht gefunden")
    db_app.status = db.ApplicationStatus.APPLIED
    db_app.applied_date = date.today()
    session.commit()
    return {"status": "ok", "new_status": db.ApplicationStatus.APPLIED.value}


class MailDraftRequest(BaseModel):
    to: Optional[str] = None
    subject: Optional[str] = None
    account: str = "gmail"
    launch_window: bool = True


@app.post("/api/applications/{app_id}/mail-draft")
def create_mail_draft_endpoint(
    app_id: int,
    req: Optional[MailDraftRequest] = Body(default=None),
    session: Session = Depends(db.get_db),
):
    import shutil
    from urllib.parse import quote
    db_app = session.query(db.Application).filter(db.Application.id == app_id).first()
    if not db_app:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bewerbung nicht gefunden")

    profile = load_profile()
    to_addr = (req.to if req and req.to else "").strip()
    if not to_addr and db_app.job_url and db_app.job_url.startswith("mailto:"):
        to_addr = db_app.job_url[7:].split("?")[0].strip()
    if not to_addr and db_app.contact and "@" in db_app.contact:
        to_addr = db_app.contact.strip()

    sender_name = profile.get("name") or "Bewerbung"
    subject = (req.subject if req and req.subject else "").strip() or f"Bewerbung als {db_app.position} – {sender_name}"
    body = _load_cover_for_app(app_id, db_app.company)
    if not body:
        body = (
            f"Sehr geehrte Damen und Herren,\n\n"
            f"anbei übersende ich Ihnen meine Bewerbungsunterlagen für die Position „{db_app.position}“ bei {db_app.company}.\n\n"
            f"Mit freundlichen Grüßen\n{sender_name}"
        )

    cv_pdf, _ = _find_pdfs_for_app(app_id, db_app.company)
    attachments = [cv_pdf] if cv_pdf and os.path.isfile(cv_pdf) else []
    draft_created = False
    draft_id = None
    window_launched = False

    if to_addr and not to_addr.endswith(".example"):
        try:
            from harness.mail_sync import load_mail_bridge
            bridge = load_mail_bridge()
            if bridge is not None:
                res = bridge.create_draft(
                    account=req.account if req else "gmail",
                    to=to_addr,
                    subject=subject,
                    body=body,
                    attachments=attachments,
                )
                draft_created = True
                draft_id = res.get("draft_id")
        except Exception:
            pass

        should_launch = (req.launch_window if req is not None else True) and not is_docker_or_headless()
        tb_candidates = [
            shutil.which("thunderbird"),
            "/Applications/Thunderbird.app/Contents/MacOS/thunderbird",
            r"C:\Program Files\Mozilla Thunderbird\thunderbird.exe",
            r"C:\Program Files (x86)\Mozilla Thunderbird\thunderbird.exe",
        ]
        tb_bin = next((c for c in tb_candidates if c and os.path.exists(c)), None)
        if should_launch and tb_bin:
            safe_subj = subject.replace("'", "’")
            safe_body = body.replace("'", "’")
            compose_parts = [f"to='{to_addr}'", f"subject='{safe_subj}'", f"body='{safe_body}'"]
            if attachments:
                att_uris = ",".join(Path(p).resolve().as_uri() for p in attachments)
                compose_parts.append(f"attachment='{att_uris}'")
            try:
                subprocess.Popen(
                    [tb_bin, "-compose", ",".join(compose_parts)],
                    start_new_session=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                window_launched = True
            except Exception:
                pass

    mailto_url = f"mailto:{quote(to_addr)}?subject={quote(subject)}&body={quote(body)}"
    abs_out = os.path.abspath(OUTPUT_DIR)
    cv_url = None
    if attachments:
        try:
            abs_cv = os.path.abspath(attachments[0])
            if os.path.commonpath([abs_out, abs_cv]) == abs_out:
                cv_url = f"/output/{os.path.relpath(abs_cv, abs_out).replace(os.sep, '/')}"
            else:
                cv_url = "/api/apply-kit/master/cv"
        except ValueError:
            cv_url = None
    return {
        "status": "ok",
        "to": to_addr,
        "subject": subject,
        "body": body,
        "mailto_url": mailto_url,
        "draft_created": draft_created,
        "window_launched": window_launched,
        "draft_id": draft_id,
        "has_cv": bool(attachments),
        "cv_filename": os.path.basename(attachments[0]) if attachments else None,
        "cv_url": cv_url,
    }


def _mask_secret(val: str) -> str:
    val = (val or "").strip()
    if not val:
        return ""
    if len(val) <= 8:
        return "••••••••"
    return f"{val[:4]}••••{val[-4:]}"


@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request):
    return templates.TemplateResponse(request=request, name="settings.html", context={})


@app.get("/api/settings")
def get_settings_api():
    import json, shutil
    profile = load_profile()
    sources_path = get_sources_path()
    sources = {"settings": {}, "platforms": []}
    if os.path.exists(sources_path):
        try:
            with open(sources_path, "r", encoding="utf-8") as f:
                sources = json.load(f)
        except Exception:
            pass

    from harness.llm import PROVIDER_PRESETS, get_provider, has_llm_configured

    bew_dir = os.getenv("BEWERBUNG_DIR", BASE_DIR)
    env_keys = {
        "LLM_PROVIDER": get_provider(),
        "LLM_API_KEY": _mask_secret(os.getenv("LLM_API_KEY", "")),
        "LLM_MODEL": os.getenv("LLM_MODEL", ""),
        "LLM_PRO_MODEL": os.getenv("LLM_PRO_MODEL", ""),
        "LLM_BASE_URL": os.getenv("LLM_BASE_URL", ""),
        "GEMINI_API_KEY": _mask_secret(os.getenv("GEMINI_API_KEY", "")),
        "GEMINI_PRO_API_KEY": _mask_secret(os.getenv("GEMINI_PRO_API_KEY", "")),
        "BEWERBUNG_DIR": bew_dir,
        "TAILOR_OUTPUT_DIR": os.getenv("TAILOR_OUTPUT_DIR", OUTPUT_DIR),
        "MAIL_BRIDGE_PATH": os.getenv("MAIL_BRIDGE_PATH", ""),
        "IMAP_HOST": os.getenv("IMAP_HOST", ""),
        "IMAP_PORT": os.getenv("IMAP_PORT", "993"),
        "IMAP_USER": os.getenv("IMAP_USER", ""),
        "IMAP_PASSWORD": _mask_secret(os.getenv("IMAP_PASSWORD", "")),
        "IMAP_FOLDER": os.getenv("IMAP_FOLDER", ""),
    }
    in_docker = is_docker_or_headless()
    native_picker = (not in_docker) and (
        bool(shutil.which("zenity") or shutil.which("kdialog"))
        or sys.platform == "darwin"
        or sys.platform.startswith("win")
    )
    custom_cv_ok = bool(resolve_safe_user_file(profile.get("custom_cv_pdf"), bew_dir, UPLOADS_DIR))
    photo_ok = bool(resolve_safe_user_file(profile.get("photo_path"), bew_dir, UPLOADS_DIR)) or any(
        os.path.isfile(os.path.join(bew_dir, "master_templates", fn))
        for fn in ("bewerbungsfoto.jpg", "bewerbungsfoto.png")
    )
    diagnostics = {
        "pdflatex_installed": bool(shutil.which("pdflatex")),
        "profile_exists": os.path.exists(get_profile_path()),
        "mail_bridge_exists": bool(env_keys["MAIL_BRIDGE_PATH"] and os.path.exists(env_keys["MAIL_BRIDGE_PATH"])),
        "gemini_configured": has_llm_configured(),
        "custom_cv_exists": custom_cv_ok,
        "photo_exists": photo_ok,
        "native_picker_available": native_picker,
        "in_docker": in_docker,
    }
    return {"profile": profile, "sources_config": sources, "env": env_keys, "diagnostics": diagnostics, "llm_presets": PROVIDER_PRESETS}


@app.post("/api/settings/profile")
def save_profile_settings(payload: dict = Body(...)):
    import json
    from harness.cv_builder import sanitize_profile
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Ungültiges Profil-Format.")
    cleaned = sanitize_profile(payload)
    profile_path = get_profile_path()
    with open(profile_path, "w", encoding="utf-8") as f:
        json.dump(cleaned, f, indent=2, ensure_ascii=False)
    return {"status": "ok"}


_CV_PREVIEW_CACHE: dict = {}


@app.get("/api/cv/presets")
def get_cv_presets():
    from harness.cv_builder import CV_PRESETS
    return {"presets": CV_PRESETS}


@app.post("/api/cv/import")
async def import_cv_document(file: UploadFile = File(...)):
    from harness.cv_builder import import_cv_with_llm

    orig_name = os.path.basename(file.filename or "lebenslauf.pdf")
    ext = os.path.splitext(orig_name)[1].lower()
    if ext not in {".pdf", ".docx"}:
        raise HTTPException(status_code=400, detail="Nur PDF- oder DOCX-Dateien werden unterstützt.")

    data = await file.read()
    if len(data) == 0 or len(data) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Datei ist leer oder größer als 10 MB.")

    current_profile = load_profile() or {}
    try:
        imported = import_cv_with_llm(orig_name, data, current_profile=current_profile)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        err_str = str(e)
        low = err_str.lower()
        if any(tok in low for tok in ("503", "unavailable", "overloaded", "rate limit", "rate_limit", "429", "resource exhausted", "quota")):
            raise HTTPException(
                status_code=503,
                detail="KI-Dienst aktuell überlastet oder Rate-Limit erreicht (503/429). Bitte in wenigen Sekunden erneut versuchen.",
            )
        raise HTTPException(status_code=500, detail=f"Import fehlgeschlagen: {err_str}")
    return {"status": "ok", "imported": imported}


@app.post("/api/cv/preview")
def generate_cv_preview(payload: dict = Body(default=None)):
    import shutil as _shutil
    from harness.cv_builder import sanitize_profile
    from harness.paths import resolve_safe_user_file
    from harness.tailor import compile_latex, render_cv_tex

    req_mode = "auto"
    profile = load_profile() or {}
    if isinstance(payload, dict):
        req_mode = str(payload.get("mode", "auto")).lower()
        if isinstance(payload.get("profile"), dict):
            profile = {**profile, **payload["profile"]}
    profile = sanitize_profile(profile)

    _CV_PREVIEW_CACHE["profile"] = profile
    photo_abs = resolve_safe_user_file(profile.get("photo_path"), os.getenv("BEWERBUNG_DIR", ""), get_uploads_dir())
    _CV_PREVIEW_CACHE["photo_abs"] = photo_abs

    fallback_reason: Optional[str] = None
    if req_mode != "html":
        if not _shutil.which("pdflatex"):
            fallback_reason = "pdflatex nicht installiert — HTML-Vorschau wird verwendet."
        else:
            preview_dir = os.path.join(get_data_dir(), "preview_cv")
            os.makedirs(preview_dir, exist_ok=True)
            photo_for_tex = None
            if photo_abs and os.path.isfile(photo_abs):
                photo_dest = os.path.join(preview_dir, os.path.basename(photo_abs))
                if os.path.abspath(photo_abs) != os.path.abspath(photo_dest):
                    _shutil.copy2(photo_abs, photo_dest)
                photo_for_tex = os.path.basename(photo_abs)
            try:
                tex = render_cv_tex(data=None, photo_filename=photo_for_tex, profile_override=profile)
                tex_path = os.path.join(preview_dir, "Master_CV_Vorschau.tex")
                with open(tex_path, "w", encoding="utf-8") as f:
                    f.write(tex)
                pdf_path = compile_latex(tex_path, preview_dir)
                _CV_PREVIEW_CACHE["pdf_path"] = pdf_path
                return {"mode": "pdf", "url": "/api/cv/preview-file"}
            except Exception as e:
                fallback_reason = f"pdflatex fehlgeschlagen: {str(e).strip()[:180]}"

    resp = {"mode": "html", "url": "/cv/preview"}
    if fallback_reason:
        resp["fallback_reason"] = fallback_reason
    return resp


@app.get("/api/cv/preview-file")
def serve_cv_preview_pdf():
    pdf_path = _CV_PREVIEW_CACHE.get("pdf_path") or os.path.join(get_data_dir(), "preview_cv", "Master_CV_Vorschau.pdf")
    if not pdf_path or not os.path.isfile(pdf_path):
        raise HTTPException(status_code=404, detail="Keine Master-CV-Vorschau vorhanden.")
    return FileResponse(
        pdf_path,
        media_type="application/pdf",
        headers={"Content-Disposition": 'inline; filename="Master_CV_Vorschau.pdf"'},
    )


@app.get("/cv/preview", response_class=HTMLResponse)
def serve_cv_preview_html():
    from harness.cv_builder import render_master_cv_html
    from harness.paths import resolve_safe_user_file

    profile = _CV_PREVIEW_CACHE.get("profile") or load_profile() or {}
    photo_abs = _CV_PREVIEW_CACHE.get("photo_abs") or resolve_safe_user_file(
        profile.get("photo_path"), os.getenv("BEWERBUNG_DIR", ""), get_uploads_dir()
    )
    return HTMLResponse(render_master_cv_html(profile, photo_abs_path=photo_abs))


@app.post("/api/settings/upload/{slot}")
async def upload_profile_document(slot: str, file: UploadFile = File(...)):
    import json, re as _re
    slot_rules = {
        "cv": {"exts": {".pdf"}, "magic": (b"%PDF-",), "field": "custom_cv_pdf", "default_name": "lebenslauf.pdf"},
        "transcript": {"exts": {".pdf"}, "magic": (b"%PDF-",), "field": "transcript_pdf", "default_name": "studienzeugnis.pdf"},
        "photo": {"exts": {".jpg", ".jpeg", ".png"}, "magic": (b"\xff\xd8\xff", b"\x89PNG"), "field": "photo_path", "default_name": "bewerbungsfoto.jpg"},
    }
    rule = slot_rules.get(slot)
    if not rule:
        raise HTTPException(status_code=400, detail="Ungültiger Upload-Slot (erlaubt: cv, transcript, photo).")

    orig_name = os.path.basename(file.filename or rule["default_name"])
    ext = os.path.splitext(orig_name)[1].lower()
    if ext not in rule["exts"]:
        raise HTTPException(status_code=400, detail=f"Ungültige Dateiendung '{ext}'. Erlaubt: {', '.join(sorted(rule['exts']))}")

    data = await file.read()
    if len(data) == 0 or len(data) > 15 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Datei ist leer oder größer als 15 MB.")
    if not any(data.startswith(sig) for sig in rule["magic"]):
        raise HTTPException(status_code=400, detail="Dateiinhalt passt nicht zum erwarteten Format.")

    if slot == "photo":
        safe_name = f"bewerbungsfoto{'.png' if ext == '.png' else '.jpg'}"
    else:
        stem = _re.sub(r"[^a-zA-Z0-9._-]+", "_", os.path.splitext(orig_name)[0]).strip("._") or slot
        safe_name = f"{slot}_{stem[:40]}.pdf"

    os.makedirs(UPLOADS_DIR, exist_ok=True)
    target_path = os.path.join(UPLOADS_DIR, safe_name)
    with open(target_path, "wb") as f:
        f.write(data)

    profile = load_profile()
    profile[rule["field"]] = safe_name
    if slot == "cv":
        profile["cv_mode"] = "hybrid"
    with open(get_profile_path(), "w", encoding="utf-8") as f:
        json.dump(profile, f, indent=2, ensure_ascii=False)

    from harness.llm import has_llm_configured
    discovered_skills = 0
    if slot == "cv" and has_llm_configured():
        try:
            from harness.skill_discovery import discover_skills_from_profile_and_cv
            disc = discover_skills_from_profile_and_cv(profile=profile, bew_dir=os.getenv("BEWERBUNG_DIR", BASE_DIR))
            discovered_skills = len(disc.get("candidate_skills") or [])
            if discovered_skills > 0 and not (profile.get("skills_languages") or "").strip():
                profile["skills_languages"] = ", ".join(disc["candidate_skills"][:18])
                with open(get_profile_path(), "w", encoding="utf-8") as f:
                    json.dump(profile, f, indent=2, ensure_ascii=False)
        except Exception:
            pass

    return {
        "status": "ok",
        "slot": slot,
        "field": rule["field"],
        "path": safe_name,
        "cv_mode": profile.get("cv_mode", "latex"),
        "discovered_skills": discovered_skills,
    }


@app.post("/api/settings/discover-skills")
def discover_skills_endpoint():
    import json
    from harness.skill_discovery import discover_skills_from_profile_and_cv
    try:
        profile = load_profile()
        res = discover_skills_from_profile_and_cv(profile=profile, bew_dir=os.getenv("BEWERBUNG_DIR", BASE_DIR))
        cand = res.get("candidate_skills") or []
        if cand:
            existing = [s.strip() for s in (profile.get("skills_languages") or "").split(",") if s.strip()]
            seen = {s.lower() for s in existing}
            merged = list(existing)
            for s in cand:
                if s.lower() not in seen:
                    merged.append(s)
                    seen.add(s.lower())
            profile["skills_languages"] = ", ".join(merged[:25])
            with open(get_profile_path(), "w", encoding="utf-8") as f:
                json.dump(profile, f, indent=2, ensure_ascii=False)
        return res
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Skill-Erkennung fehlgeschlagen: {e}")


@app.post("/api/settings/scout")
def save_scout_settings(payload: dict = Body(...)):
    import json
    if not isinstance(payload, dict) or "settings" not in payload or "platforms" not in payload:
        raise HTTPException(status_code=400, detail="Ungültige Scout-Konfiguration.")
    sources_path = get_sources_path()
    with open(sources_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
    return {"status": "ok"}


@app.post("/api/settings/scout/auto-configure")
def auto_configure_scout_portals(payload: dict = Body(default=None)):
    import json
    from harness.portal_discovery import discover_portals_with_gemini

    sources_path = get_sources_path()
    current = {}
    if os.path.isfile(sources_path):
        try:
            with open(sources_path, "r", encoding="utf-8") as f:
                current = json.load(f)
        except Exception:
            current = {}

    cur_settings = current.get("settings") or {}
    req_roles = (payload or {}).get("target_roles") if isinstance(payload, dict) else None
    req_loc = (payload or {}).get("location") if isinstance(payload, dict) else None
    req_wage = (payload or {}).get("min_hourly_wage") if isinstance(payload, dict) else None
    req_forbidden = (payload or {}).get("forbidden_fields") if isinstance(payload, dict) else None
    target_roles = str(req_roles if req_roles is not None else cur_settings.get("target_roles", "")).strip()
    location = str(req_loc if req_loc is not None else cur_settings.get("location", "Deutschlandweit")).strip()

    platforms = discover_portals_with_gemini(target_roles=target_roles, location=location)
    cur_settings["target_roles"] = target_roles
    cur_settings["location"] = location
    if req_wage is not None:
        try:
            cur_settings["min_hourly_wage"] = float(req_wage)
        except (ValueError, TypeError):
            pass
    if req_forbidden is not None:
        cur_settings["forbidden_fields"] = str(req_forbidden).strip()
    updated = {"settings": cur_settings, "platforms": platforms}
    with open(sources_path, "w", encoding="utf-8") as f:
        json.dump(updated, f, indent=2, ensure_ascii=False)
    return {"status": "ok", "platforms": platforms, "count": len(platforms)}


@app.post("/api/settings/scout/generate-keywords")
def generate_scout_keywords(payload: dict = Body(default=None)):
    import json
    from harness.portal_discovery import generate_search_keywords_and_banwords

    profile = load_profile() or {}
    sources_path = get_sources_path()
    current_settings = {}
    if os.path.isfile(sources_path):
        try:
            with open(sources_path, "r", encoding="utf-8") as f:
                current_settings = (json.load(f) or {}).get("settings") or {}
        except Exception:
            current_settings = {}

    if isinstance(payload, dict):
        merged_settings = {**current_settings, **{k: v for k, v in payload.items() if v is not None}}
    else:
        merged_settings = current_settings

    result = generate_search_keywords_and_banwords(profile, current_settings=merged_settings)
    return {
        "status": "ok",
        "target_roles": result.get("target_roles", ""),
        "forbidden_fields": result.get("forbidden_fields", ""),
        "source": result.get("source", "fallback"),
    }


@app.post("/api/settings/env")
def save_env_settings(payload: dict = Body(...)):
    import re as _re
    allowed_keys = {
        "LLM_PROVIDER", "LLM_API_KEY", "LLM_MODEL", "LLM_PRO_MODEL", "LLM_BASE_URL",
        "GEMINI_API_KEY", "GEMINI_PRO_API_KEY", "BEWERBUNG_DIR",
        "TAILOR_OUTPUT_DIR", "MAIL_BRIDGE_PATH",
        "IMAP_HOST", "IMAP_PORT", "IMAP_USER", "IMAP_PASSWORD", "IMAP_FOLDER",
    }
    env_path = get_env_path()
    existing = ""
    if os.path.exists(env_path):
        with open(env_path, "r", encoding="utf-8") as f:
            existing = f.read()

    for key, raw_val in payload.items():
        if key not in allowed_keys or raw_val is None:
            continue
        val = str(raw_val).strip()
        if "••••" in val:
            continue
        line = f'{key}="{val}"'
        pat = _re.compile(rf"^{_re.escape(key)}=.*$", _re.MULTILINE)
        if pat.search(existing):
            existing = pat.sub(line, existing)
        else:
            sep = "" if (not existing or existing.endswith("\n")) else "\n"
            existing = f"{existing}{sep}{line}\n"
        os.environ[key] = val

    with open(env_path, "w", encoding="utf-8") as f:
        f.write(existing)
    load_dotenv(env_path, override=True)
    return {"status": "ok"}


@app.post("/api/settings/test-gemini")
def test_gemini_settings():
    from harness.llm import generate_text, get_provider, PROVIDER_PRESETS
    provider = get_provider()
    label = PROVIDER_PRESETS[provider]["label"]
    try:
        reply = generate_text("Antworte nur mit OK", tier="fast", timeout=15)
        return {"status": "ok", "provider": label, "reply": (reply or "OK").strip()[:40]}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"{label}-Test fehlgeschlagen: {e}")


class BrowseRequest(BaseModel):
    mode: str = "file"
    title: str = "Auswählen"
    file_filter: Optional[str] = None
    relative_to_bewerbung: bool = False


@app.post("/api/settings/browse")
def browse_local_path(req: BrowseRequest):
    import shutil
    if is_docker_or_headless():
        raise HTTPException(status_code=501, detail="Nativer Datei-Dialog im Docker-/Headless-Modus nicht verfügbar — bitte Browser-Upload oder Pfadfeld nutzen.")
    selected = ""
    if shutil.which("zenity"):
        cmd = ["zenity", "--file-selection", f"--title={req.title}"]
        if req.mode == "dir":
            cmd.append("--directory")
        elif req.file_filter:
            cmd.append(f"--file-filter={req.file_filter}")
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode == 0:
            selected = proc.stdout.strip()
    elif shutil.which("kdialog"):
        cmd = ["kdialog", "--getexistingdirectory" if req.mode == "dir" else "--getopenfilename", os.path.expanduser("~")]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode == 0:
            selected = proc.stdout.strip()
    elif sys.platform == "darwin" and shutil.which("osascript"):
        verb = "choose folder" if req.mode == "dir" else "choose file"
        proc = subprocess.run(["osascript", "-e", f'POSIX path of ({verb} with prompt "{req.title}")'], capture_output=True, text=True)
        if proc.returncode == 0:
            selected = proc.stdout.strip()
    elif sys.platform.startswith("win") and shutil.which("powershell"):
        ps = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            + ("$d = New-Object System.Windows.Forms.FolderBrowserDialog; if($d.ShowDialog() -eq 'OK'){ $d.SelectedPath }"
               if req.mode == "dir" else
               "$d = New-Object System.Windows.Forms.OpenFileDialog; if($d.ShowDialog() -eq 'OK'){ $d.FileName }")
        )
        proc = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True)
        if proc.returncode == 0:
            selected = proc.stdout.strip()
    else:
        raise HTTPException(status_code=501, detail="Kein nativer Datei-Dialog verfügbar.")

    if selected and req.relative_to_bewerbung:
        bew_dir = os.path.abspath(os.getenv("BEWERBUNG_DIR", BASE_DIR))
        abs_sel = os.path.abspath(selected)
        try:
            if os.path.commonpath([bew_dir, abs_sel]) == bew_dir:
                selected = os.path.relpath(abs_sel, bew_dir)
        except ValueError:
            pass
    return {"status": "ok", "path": selected}


@app.post("/api/settings/test-mail")
def test_mail_settings():
    from harness.mail_sync import load_mail_bridge, _connect_direct_imap
    bridge = load_mail_bridge()
    if bridge is not None:
        try:
            imap = bridge.connect_imap("gmail")
            imap.logout()
            return {"status": "ok", "mode": "thunderbird_bridge"}
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Thunderbird-Bridge Fehler: {e}")
    try:
        imap = _connect_direct_imap()
        if imap is None:
            raise HTTPException(status_code=400, detail="Weder Thunderbird-Bridge noch Direkt-IMAP konfiguriert.")
        imap.logout()
        return {"status": "ok", "mode": "direct_imap"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"IMAP-Verbindung fehlgeschlagen: {e}")


@app.get("/api/update/check")
def check_update_endpoint():
    from harness.updater import check_for_updates
    return check_for_updates()


@app.post("/api/update/apply")
def apply_update_endpoint():
    from harness.updater import apply_update
    try:
        return apply_update()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Update fehlgeschlagen: {e}")
