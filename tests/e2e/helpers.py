import base64
import inspect
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple
from unittest.mock import patch

from fastapi.testclient import TestClient
from playwright.sync_api import Browser, BrowserContext, Page, Playwright, sync_playwright
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import database as db_mod
import main as main_mod
import harness.apply_copilot as copilot_mod
import harness.check_links as check_links_mod

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CHROME_EXECUTABLE = "/usr/bin/google-chrome"
POPUP_HTML_PATH = PROJECT_ROOT / "chrome_extension" / "popup.html"
POPUP_JS_PATH = PROJECT_ROOT / "chrome_extension" / "popup.js"
PROFILE_EXAMPLE_PATH = PROJECT_ROOT / "harness" / "profile.example.json"

ALL_R3_PROFILE_KEYS = [
    "salutation",
    "gender",
    "country",
    "citizenship",
    "place_of_birth",
    "work_authorization",
    "us_person_itar",
    "willing_to_relocate",
    "linkedin_url",
    "expected_graduation",
    "weekly_hours_num",
    "university",
    "degree",
    "semester",
]

CORE_PROFILE_KEYS = [
    "name",
    "first_name",
    "last_name",
    "apply_email",
    "email",
    "phone",
    "street",
    "zip",
    "city",
    "portfolio_url",
    "github_url",
    "availability",
]

APPLY_KIT_TOP_LEVEL_KEYS = [
    "status",
    "app_id",
    "company",
    "position",
    "job_url",
    "tailoring_in_progress",
    "has_tailored_pdfs",
    "cover_letter_text",
    "cv_url",
    "cover_letter_url",
    "transcript_url",
    "cv_filename",
    "cover_filename",
    "transcript_filename",
    "expected_wage_text",
    "expected_wage_num",
    "profile",
]

MINIMAL_PDF_BYTES = (
    b"%PDF-1.4\n"
    b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
    b"2 0 obj << /Type /Pages /Kids [] /Count 0 >> endobj\n"
    b"xref\n0 3\n0000000000 65535 f \n"
    b"0000000009 00000 n \n0000000058 00000 n \n"
    b"trailer << /Size 3 /Root 1 0 R >>\nstartxref\n109\n%%EOF\n"
)
MINIMAL_PDF_B64 = base64.b64encode(MINIMAL_PDF_BYTES).decode("ascii")


def load_synthetic_profile(overrides: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Load synthetic placeholder profile from harness/profile.example.json."""
    with open(PROFILE_EXAMPLE_PATH, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    # Use distinct synthetic linkedin_url if example matches portfolio_url so tests can detect cross-contamination
    if data.get("linkedin_url") == data.get("portfolio_url"):
        data["linkedin_url"] = "https://www.linkedin.com/in/max-mustermann-example"
    if overrides:
        data.update(overrides)
    return data


def make_mock_response(
    url: str,
    status_code: int = 200,
    text: str = "",
    final_url: Optional[str] = None,
    headers: Optional[Dict[str, str]] = None,
):
    """Build a minimal requests.Response-like object for opaque HTTP mocking."""
    class _MockResp:
        def __init__(self):
            self.status_code = status_code
            self.text = text
            self.content = text.encode("utf-8")
            self.url = final_url or url
            self.headers = headers or {"Content-Type": "text/html; charset=utf-8"}

    return _MockResp()


class IsolatedBackendEnv:
    """Context manager isolating FastAPI main.app from live DB, profile.json, .active_apply.json, and PDFs."""

    def __init__(self, profile_overrides: Optional[Dict[str, Any]] = None, create_master_pdfs: bool = True):
        self.profile_overrides = profile_overrides
        self.create_master_pdfs = create_master_pdfs
        self._tmpdir: Optional[tempfile.TemporaryDirectory] = None
        self.root: Path = Path(".")
        self.db_path: Path = Path(".")
        self.active_apply_file: Path = Path(".")
        self.output_dir: Path = Path(".")
        self.bewerbung_dir: Path = Path(".")
        self.master_dir: Path = Path(".")
        self.profile: Dict[str, Any] = {}
        self.engine = None
        self.SessionLocal = None
        self.client: Optional[TestClient] = None
        self._patches: List[Any] = []
        self._prev_overrides: Dict[Any, Any] = {}

    def __enter__(self) -> "IsolatedBackendEnv":
        self._tmpdir = tempfile.TemporaryDirectory(prefix="jt_e2e_api_")
        self.root = Path(self._tmpdir.name)
        self.db_path = self.root / "test_applications.db"
        self.active_apply_file = self.root / ".active_apply.json"
        self.output_dir = self.root / "output"
        self.bewerbung_dir = self.root / "bewerbung"
        self.master_dir = self.bewerbung_dir / "master_templates"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.master_dir.mkdir(parents=True, exist_ok=True)

        self.profile = load_synthetic_profile(self.profile_overrides)

        if self.create_master_pdfs:
            (self.master_dir / "cv_synthetic_master.pdf").write_bytes(MINIMAL_PDF_BYTES)
            (self.master_dir / "anschreiben_synthetic_master.pdf").write_bytes(MINIMAL_PDF_BYTES)

        self.engine = create_engine(
            f"sqlite:///{self.db_path}",
            connect_args={"check_same_thread": False},
        )
        self.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=self.engine)
        db_mod.Base.metadata.create_all(bind=self.engine)

        def _override_get_db():
            session = self.SessionLocal()
            try:
                yield session
            finally:
                session.close()

        self._prev_overrides = dict(main_mod.app.dependency_overrides)
        main_mod.app.dependency_overrides[db_mod.get_db] = _override_get_db

        def _fake_load_profile() -> Dict[str, Any]:
            return dict(self.profile)

        self._patches = [
            patch.object(main_mod, "ACTIVE_APPLY_FILE", str(self.active_apply_file)),
            patch.object(main_mod, "OUTPUT_DIR", str(self.output_dir)),
            patch.object(main_mod, "load_profile", side_effect=_fake_load_profile),
            patch.object(copilot_mod, "load_profile", side_effect=_fake_load_profile),
            patch.object(copilot_mod, "OUTPUT_BASE_DIR", str(self.output_dir)),
            patch.object(copilot_mod, "MASTER_DIR", str(self.master_dir)),
            patch.object(copilot_mod, "DB_PATH", str(self.db_path)),
            patch.object(check_links_mod, "DB_PATH", str(self.db_path)),
            patch.dict(os.environ, {"BEWERBUNG_DIR": str(self.bewerbung_dir)}),
        ]
        for p in self._patches:
            p.start()

        self._orig_output_static = None
        for route in main_mod.app.routes:
            if getattr(route, "name", None) == "output" and hasattr(route, "app") and hasattr(route.app, "directory"):
                self._orig_output_static = (route.app.directory, list(getattr(route.app, "all_directories", [])))
                route.app.directory = str(self.output_dir)
                if hasattr(route.app, "all_directories"):
                    route.app.all_directories = [str(self.output_dir)]
                break

        main_mod.TAILORING_IN_PROGRESS.clear()
        self.client = TestClient(main_mod.app)
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.client is not None:
            self.client.close()
        main_mod.TAILORING_IN_PROGRESS.clear()
        if getattr(self, "_orig_output_static", None) is not None:
            orig_dir, orig_all_dirs = self._orig_output_static
            for route in main_mod.app.routes:
                if getattr(route, "name", None) == "output" and hasattr(route, "app") and hasattr(route.app, "directory"):
                    route.app.directory = orig_dir
                    if hasattr(route.app, "all_directories"):
                        route.app.all_directories = orig_all_dirs
                    break
        main_mod.app.dependency_overrides = self._prev_overrides
        for p in reversed(self._patches):
            p.stop()
        if self.engine is not None:
            self.engine.dispose()
        if self._tmpdir is not None:
            self._tmpdir.cleanup()

    def seed_application(
        self,
        company: str = "Acme GmbH",
        position: str = "Werkstudent Softwareentwicklung",
        status: str = "Entwurf",
        job_url: Optional[str] = "https://jobs.example.com/acme/1",
        hourly_wage: Optional[float] = 19.0,
        notes: Optional[str] = None,
    ) -> Dict[str, Any]:
        payload = {
            "company": company,
            "position": position,
            "job_type": "IT-Werkstudent",
            "status": status,
            "hourly_wage": hourly_wage,
            "job_url": job_url,
            "notes": notes,
        }
        resp = self.client.post("/api/applications", json=payload)
        assert resp.status_code == 201, f"Seed failed: {resp.status_code} {resp.text}"
        return resp.json()

    def create_tailored_artifacts(
        self,
        app_id: int,
        company_slug: str = "Acme",
        cover_text: str = "Sehr geehrte Damen und Herren,\n\nhiermit bewerbe ich mich.",
    ) -> Path:
        app_dir = self.output_dir / f"{app_id}_{company_slug}"
        app_dir.mkdir(parents=True, exist_ok=True)
        (app_dir / f"Max_Mustermann_CV_{company_slug}.pdf").write_bytes(MINIMAL_PDF_BYTES)
        (app_dir / f"Max_Mustermann_Anschreiben_{company_slug}.pdf").write_bytes(MINIMAL_PDF_BYTES)
        (app_dir / "cover_letter.txt").write_text(cover_text, encoding="utf-8")
        return app_dir

    def create_transcript_pdf(self, rel_path: str = "docs/transcript_sample.pdf") -> Path:
        full_path = self.bewerbung_dir / rel_path
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_bytes(MINIMAL_PDF_BYTES)
        self.profile["transcript_pdf"] = rel_path
        return full_path


class IsolatedLinksEnv:
    """Context manager creating an isolated SQLite DB for harness.check_links tests."""

    def __init__(self):
        self._tmpdir: Optional[tempfile.TemporaryDirectory] = None
        self.db_path: Path = Path(".")
        self.engine = None
        self._patch = None

    def __enter__(self) -> "IsolatedLinksEnv":
        self._tmpdir = tempfile.TemporaryDirectory(prefix="jt_e2e_links_")
        self.db_path = Path(self._tmpdir.name) / "links_test.db"
        self.engine = create_engine(
            f"sqlite:///{self.db_path}",
            connect_args={"check_same_thread": False},
        )
        db_mod.Base.metadata.create_all(bind=self.engine)
        self._patch = patch.object(check_links_mod, "DB_PATH", str(self.db_path))
        self._patch.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        if self._patch is not None:
            self._patch.stop()
        if self.engine is not None:
            self.engine.dispose()
        if self._tmpdir is not None:
            self._tmpdir.cleanup()

    def insert_row(
        self,
        company: str,
        position: str,
        job_url: Optional[str],
        status: str = "DRAFT",
        job_type: str = "IT_STUDENT",
    ) -> int:
        conn = sqlite3.connect(str(self.db_path))
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO applications (company, position, job_type, status, job_url)
            VALUES (?, ?, ?, ?, ?)
            """,
            (company, position, job_type, status, job_url),
        )
        row_id = cur.lastrowid
        conn.commit()
        conn.close()
        return int(row_id)

    def fetch_all_rows(self) -> List[Dict[str, Any]]:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        rows = [dict(r) for r in conn.execute("SELECT id, company, position, job_url, status FROM applications ORDER BY id ASC").fetchall()]
        conn.close()
        return rows

    def run_cleanup(self, dry_run: bool = False, pass_db_path: bool = True) -> Dict[str, Any]:
        if pass_db_path:
            return check_links_mod.cleanup_dead_drafts(dry_run=dry_run, db_path=str(self.db_path))
        return check_links_mod.cleanup_dead_drafts(dry_run=dry_run)


class PlaywrightChromeRunner:
    """Shared headless Google Chrome runner for popup UI & autofillInPage DOM tests."""

    def __init__(self):
        self._pw: Optional[Playwright] = None
        self.browser: Optional[Browser] = None

    def start(self) -> "PlaywrightChromeRunner":
        self._pw = sync_playwright().start()
        self.browser = self._pw.chromium.launch(
            executable_path=CHROME_EXECUTABLE,
            headless=True,
        )
        return self

    def stop(self):
        if self.browser is not None:
            self.browser.close()
            self.browser = None
        if self._pw is not None:
            self._pw.stop()
            self._pw = None

    @contextmanager
    def new_page(self) -> Iterable[Tuple[Page, List[str]]]:
        assert self.browser is not None, "PlaywrightChromeRunner not started"
        context: BrowserContext = self.browser.new_context()
        page = context.new_page()
        errors: List[str] = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        try:
            yield page, errors
        finally:
            context.close()

    def load_popup_js(self, page: Page) -> None:
        page.add_script_tag(path=str(POPUP_JS_PATH))

    @contextmanager
    def autofill_session(
        self,
        html: str,
        kit: Dict[str, Any],
        pdfs: Optional[Dict[str, Optional[str]]] = None,
        fill_text: bool = True,
        fill_files: bool = True,
        serialized_only: bool = False,
    ):
        """Run autofillInPage against HTML in headless Chrome and yield (result, page, page_errors)."""
        assert self.browser is not None, "PlaywrightChromeRunner not started"

        # Extract serialized autofillInPage source from a helper page if serialized_only=True
        if serialized_only:
            with self.new_page() as (loader_page, loader_errors):
                loader_page.set_content("<html><body></body></html>")
                loader_page.add_script_tag(path=str(POPUP_JS_PATH))
                if loader_errors:
                    raise AssertionError(f"popup.js threw pageerror on load: {loader_errors}")
                fn_str = loader_page.evaluate("autofillInPage.toString()")

            with self.new_page() as (target_page, target_errors):
                target_page.set_content(html)
                result = target_page.evaluate(
                    """async ({fnStr, kit, pdfs, fillText, fillFiles}) => {
                        const fn = eval('(' + fnStr + ')');
                        return await fn(kit, pdfs, fillText, fillFiles);
                    }""",
                    {
                        "fnStr": fn_str,
                        "kit": kit,
                        "pdfs": pdfs,
                        "fillText": fill_text,
                        "fillFiles": fill_files,
                    },
                )
                yield result, target_page, target_errors
            return

        with self.new_page() as (page, errors):
            page.set_content(html)
            page.add_script_tag(path=str(POPUP_JS_PATH))
            if errors:
                raise AssertionError(f"popup.js threw pageerror on load: {errors}")
            result = page.evaluate(
                """async ({kit, pdfs, fillText, fillFiles}) => {
                    return await autofillInPage(kit, pdfs, fillText, fillFiles);
                }""",
                {
                    "kit": kit,
                    "pdfs": pdfs,
                    "fillText": fill_text,
                    "fillFiles": fill_files,
                },
            )
            yield result, page, errors

    @contextmanager
    def popup_ui_session(
        self,
        backend_client: TestClient,
        tab_url: str,
        tab_title: str,
        target_html: Optional[str] = None,
    ):
        """
        Mount chrome_extension/popup.html + popup.js in Playwright with:
        - mocked window.chrome (tabs.query, scripting.executeScript)
        - intercepted http://127.0.0.1:8000/** routed directly to backend_client
        - optional target_page receiving executeScript(autofillInPage, args)
        """
        assert self.browser is not None, "PlaywrightChromeRunner not started"
        ext_context = self.browser.new_context()
        popup_page = ext_context.new_page()
        popup_errors: List[str] = []
        popup_page.on("pageerror", lambda err: popup_errors.append(str(err)))

        target_context = self.browser.new_context() if target_html is not None else None
        target_page = target_context.new_page() if target_context is not None else None
        if target_page is not None and target_html is not None:
            target_page.set_content(target_html)

        captured_scripts: List[Dict[str, Any]] = []

        def _exec_bridge(payload_json: str) -> List[Dict[str, Any]]:
            payload = json.loads(payload_json)
            captured_scripts.append(payload)
            if target_page is not None:
                res = target_page.evaluate(
                    """async ({fnStr, args}) => {
                        const fn = eval('(' + fnStr + ')');
                        return await fn(...args);
                    }""",
                    {"fnStr": payload["fnStr"], "args": payload["args"]},
                )
                return [{"result": res}]
            return [{"result": {"filled": 0, "filesAttached": 0}}]

        popup_page.expose_function("__e2eExecuteScript", _exec_bridge)

        popup_page.add_init_script(
            f"""
            window.__e2eClipboard = [];
            Object.defineProperty(navigator, 'clipboard', {{
                value: {{
                    writeText: async (txt) => {{ window.__e2eClipboard.push(txt); }}
                }},
                configurable: true
            }});
            window.chrome = {{
                tabs: {{
                    query: async () => [{{ id: 101, url: {json.dumps(tab_url)}, title: {json.dumps(tab_title)} }}]
                }},
                scripting: {{
                    executeScript: async (spec) => {{
                        const payload = JSON.stringify({{
                            target: spec.target,
                            fnName: spec.func ? spec.func.name : '',
                            fnStr: spec.func ? spec.func.toString() : '',
                            args: spec.args || []
                        }});
                        const resJson = await window.__e2eExecuteScript(payload);
                        return resJson;
                    }}
                }}
            }};
            """
        )

        def _handle_route(route):
            url = route.request.url
            if url == "http://ext.local/popup.html":
                route.fulfill(
                    status=200,
                    content_type="text/html; charset=utf-8",
                    body=POPUP_HTML_PATH.read_text(encoding="utf-8"),
                )
                return
            if url == "http://ext.local/popup.js":
                route.fulfill(
                    status=200,
                    content_type="application/javascript; charset=utf-8",
                    body=POPUP_JS_PATH.read_text(encoding="utf-8"),
                )
                return
            if url.startswith("http://127.0.0.1:8000"):
                path_and_query = url[len("http://127.0.0.1:8000"):] or "/"
                method = route.request.method
                body = route.request.post_data_buffer
                headers = {
                    k: v for k, v in route.request.headers.items()
                    if k.lower() not in ("host", "content-length")
                }
                resp = backend_client.request(method, path_and_query, content=body, headers=headers)
                resp_headers = {
                    k: v for k, v in resp.headers.items()
                    if k.lower() not in ("content-length", "transfer-encoding", "content-encoding")
                }
                route.fulfill(
                    status=resp.status_code,
                    headers=resp_headers,
                    body=resp.content,
                )
                return
            route.abort()

        popup_page.route("**/*", _handle_route)
        popup_page.goto("http://ext.local/popup.html", wait_until="domcontentloaded")
        # Allow async loadActiveKit / initialization fetches to settle
        popup_page.wait_for_timeout(300)

        try:
            yield popup_page, target_page, captured_scripts, popup_errors
        finally:
            ext_context.close()
            if target_context is not None:
                target_context.close()


def git_tracked_files() -> List[Path]:
    out = subprocess.check_output(["git", "ls-files"], cwd=str(PROJECT_ROOT), text=True)
    return [PROJECT_ROOT / line.strip() for line in out.splitlines() if line.strip()]


def scan_text_for_privacy_violations(
    text: str,
    rel_path: str,
    allow_example_phone: bool = False,
) -> List[str]:
    """Scan source text for PII, secrets, or local home paths without hardcoding real PII."""
    violations: List[str] = []

    home_match = re.search(r"/(?:home|Users)/[a-zA-Z0-9._-]+", text)
    if home_match:
        violations.append(f"{rel_path}: local home path detected ({home_match.group(0)})")

    if re.search(r"AIza[0-9A-Za-z\-_]{20,}", text):
        violations.append(f"{rel_path}: Google/Gemini API key pattern detected")
    if re.search(r"\bsk-[0-9A-Za-z]{20,}\b", text):
        violations.append(f"{rel_path}: sk-* secret token pattern detected")
    if re.search(r"\bghp_[0-9A-Za-z]{20,}\b", text):
        violations.append(f"{rel_path}: GitHub token pattern detected")

    for email_match in re.finditer(r"[A-Za-z0-9_.+-]+@([A-Za-z0-9-]+\.[A-Za-z0-9-.]+)", text):
        domain = email_match.group(1).lower()
        if domain not in {"example.com", "example.org", "example.net", "test.local"}:
            violations.append(f"{rel_path}: non-example email domain detected ({domain})")

    for phone_match in re.finditer(r"(?:\+49|0049)[\s\-/0-9]{7,}", text):
        matched = phone_match.group(0).strip()
        if allow_example_phone and matched == "+49 170 1234567":
            continue
        violations.append(f"{rel_path}: phone number pattern detected ({matched})")

    return violations


def build_kit_from_profile(
    profile: Optional[Dict[str, Any]] = None,
    app_id: int = 1,
    company: str = "Acme GmbH",
    position: str = "Werkstudent Softwareentwicklung",
    cover_letter_text: str = "Sehr geehrte Damen und Herren, ich bewerbe mich um die Stelle.",
    expected_wage_num: str = "19",
    expected_wage_text: str = "19 €/h",
) -> Dict[str, Any]:
    prof = load_synthetic_profile() if profile is None else dict(profile)
    return {
        "status": "ok",
        "app_id": app_id,
        "company": company,
        "position": position,
        "job_url": "https://join.com/companies/acme/jobs/1",
        "tailoring_in_progress": False,
        "has_tailored_pdfs": True,
        "cover_letter_text": cover_letter_text,
        "cv_url": f"/output/{app_id}_Acme/CV.pdf",
        "cover_letter_url": f"/output/{app_id}_Acme/Anschreiben.pdf",
        "transcript_url": "/api/apply-kit/transcript",
        "cv_filename": "Lebenslauf_Max_Mustermann.pdf",
        "cover_filename": "Anschreiben_Max_Mustermann.pdf",
        "transcript_filename": "Studienzeugnis_Max_Mustermann.pdf",
        "expected_wage_text": expected_wage_text,
        "expected_wage_num": expected_wage_num,
        "profile": prof,
    }
