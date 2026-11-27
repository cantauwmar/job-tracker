# Project: job-tracker

## Architecture
- **Backend (`main.py`, `database.py`, `schemas.py`)**: FastAPI + SQLAlchemy + SQLite (`applications.db`) + Jinja2 (`templates/index.html`). Serves application CRUD, dashboard UI, apply-kit payloads (`/api/apply-kit/*`) reading profile data from `harness/profile.json` (fallback `harness/profile.example.json`) via `harness/apply_copilot.py`, and triggers harness tools (`/api/applications/check-links`, `/api/mail-sync`, `/api/scout/start`).
- **Dead-Link Checker (`harness/check_links.py`)**: Queries `applications.db` for `DRAFT` / `Entwurf` rows only, probes job posting URLs (Hop 1) and outbound application links (Hop 2) concurrently via `requests` + `BeautifulSoup`, and deletes confirmed dead `DRAFT` rows while protecting `APPLIED`+ statuses, `mailto:`, auth walls, and rate-limited/bot-protected responses.
- **Chrome Extension (`chrome_extension/`)**: MV3 popup extension (`manifest.json`, `popup.html`, `popup.js`) communicating with `http://127.0.0.1:8000`. Lists active applications, auto-matches the current browser tab URL/title to the right application (for email-opened forms like `join.com`), fetches the selected application's full apply-kit payload, and injects self-contained `autofillInPage` into all frames to populate `<input>`, `<textarea>`, `<select>`, `input[type="radio"]`, `[role="combobox"]`, and `input[type="file"]` fields.
- **Privacy & Config Boundary**: All PII and secrets live exclusively in gitignored `harness/profile.json`, `.env`, `applications.db`, and runtime JSON files (`harness/.active_apply.json`, etc.). Source files and tests must contain zero hardcoded PII, secrets, API keys, or local home paths.

## Feature Inventory
Every feature from the Phase 0 Survey and `ORIGINAL_REQUEST.md` is assigned to a milestone below:

| # | Feature | Description | Milestone | Source |
|---|---------|-------------|-----------|--------|
| F1 | Extended Profile Payload Exposure | Expose all 14 new `harness/profile.json` fields (`salutation`, `gender`, `country`, `citizenship`, `place_of_birth`, `work_authorization`, `us_person_itar`, `willing_to_relocate`, `linkedin_url`, `expected_graduation`, `weekly_hours_num`, `university`, `degree`, `semester`) + `email` fallback in `main.py:_build_apply_kit_payload()` | M1 | ORIGINAL_REQUEST R3, Survey 1 |
| F2 | Per-ID Apply-Kit & Selection Endpoints | Add `GET /api/apply-kit/{app_id}` and `POST /api/apply-kit/select/{app_id}` (updating `harness/.active_apply.json`), sort `GET /api/applications` newest-first, and fix stale `.active_apply.json` 404 fallback in `GET /api/apply-kit/active` | M1 | ORIGINAL_REQUEST R1, Survey 1 & 2 |
| F3 | Privacy & PII Remediation | Remove hardcoded personal names, university names, and personal details from git-tracked `main.py` (`get_master_pdf` globbing) and `harness/scout.py` (load from `profile.json`), plus parameterize untracked `harness/tailor.py` | M1 | ORIGINAL_REQUEST R3, Survey 1 & 3 |
| F4 | 2-Hop Dead-Link Detection | Extract outbound apply links (`<a>`, `<form>`, JSON-LD, CTA patterns) from HTTP 200 Hop-1 job board pages and probe Hop-2 targets for `404`/`410` or expired/closed ATS messages | M2 | ORIGINAL_REQUEST R2, Survey 3 |
| F5 | Safe Guardrails (Auth/Bot/Mailto/Status) | Keep alive `mailto:` links, auth walls (StepStone/XING/LinkedIn login gates), bot protection (`401`/`403`/`429`/`503`), and timeouts; strictly restrict DB deletions to `DRAFT` / `Entwurf` rows (`APPLIED`, interview, offer, rejected never deleted) | M2 | ORIGINAL_REQUEST R2, Survey 3 |
| F6 | Extension Application Selector & Tab Auto-Match | Replace static `#jobTitle` in `chrome_extension/popup.html` with `#appSelect` dropdown + `#matchBadge`; implement `matchApplicationToTab(apps, tabUrl, tabTitle)` in `popup.js` using `chrome.tabs.query`; fetch `/api/apply-kit/{id}` on selection & Fill click | M3 | ORIGINAL_REQUEST R1, Survey 2 |
| F7 | Extended Autofill Matchers & Widget Support | Update self-contained `autofillInPage` in `chrome_extension/popup.js` to extract robust multi-ancestor/`aria-labelledby`/label hints, fix umlaut/compound regexes, unblock `linkedin_url`, fill all 14 R3 + existing fields across `<input>`, `<textarea>`, `<select>`, `input[type="radio"]` (with sponsorship inversion), `[role="combobox"]`, and `join.com` `other` file slots, with DE/EN synonym tables | M3 | ORIGINAL_REQUEST R3, Survey 2 |
| F8 | Programmatic Unit, API, DOM & Privacy Verification | Automated tests for R1/R2/R3 (mocked HTTP 2-hop tests, FastAPI TestClient API tests, headless Chrome Playwright JS/DOM tests including serialized `autofillInPage`, and privacy grep checks) + full E2E Tiers 1–4 & Tier 5 adversarial hardening | M1, M2, M3, M4, E2E | ORIGINAL_REQUEST Acceptance, Survey 1–3 |

## Milestones
| # | Name | Scope | Dependencies | Status |
|---|------|-------|-------------|--------|
| M1 | Backend Apply-Kit API & Privacy Remediation | `main.py`, `harness/scout.py`, `harness/tailor.py`, `requirements.txt`, `tests/test_api_apply_kit.py`, `tests/test_privacy.py` | none | IMPLEMENTED (12/12 unit tests pass) |
| M2 | 2-Hop Dead-Link Detection | `harness/check_links.py`, `tests/test_check_links.py` | none | IMPLEMENTED (21/21 unit tests pass; 1 E2E JSON-LD `applyUrl` fix pending) |
| M3 | Chrome Extension Selector & Extended Autofill | `chrome_extension/popup.html`, `chrome_extension/popup.js`, `chrome_extension/manifest.json`, `tests/test_extension_dom.py` | Interface Contracts (defined below) | IMPLEMENTED (7/7 DOM tests pass; 2 E2E fixes pending) |
| E2E | E2E Testing Track (Opaque-Box Tiers 1–4) | `TEST_INFRA.md`, `tests/e2e/*`, `TEST_READY.md` | Interface Contracts (defined below) | DONE (114 tests, TEST_READY.md published) |
| M4 | Final Milestone: Full E2E Pass & Tier 5 Adversarial Hardening | Pass 100% E2E Tiers 1–4 + Tier 5 Challenger white-box coverage hardening + final privacy & integrity audit | M1, M2, M3, E2E | IN_PROGRESS |

## Interface Contracts

### 1. Backend (`main.py`) ↔ Chrome Extension (`chrome_extension/popup.js`) & Tests
- **`GET /api/applications`**:
  - Returns JSON array of application objects ordered by `id DESC`, each containing at minimum: `id` (`int`), `company` (`str`), `position` (`str`), `status` (`str`, e.g. `"Entwurf"`, `"Beworben"`), `job_url` (`str | null`), `hourly_wage` (`float | null`), `notes` (`str | null`).
- **`GET /api/apply-kit/active`**:
  - Reads `harness/.active_apply.json`. If missing, invalid, or pointing to a non-existent/deleted `app_id`, falls back cleanly to the most recent `Application` (`id DESC`) instead of raising `404` (only returns `404` if DB has zero applications).
- **`GET /api/apply-kit/{app_id: int}`**:
  - Returns `_build_apply_kit_payload(db_app)` for the specified `app_id` (`404` if `app_id` does not exist). Does not require prior dashboard preparation.
- **`POST /api/apply-kit/select/{app_id: int}`**:
  - Validates `app_id` exists (`404` if not), persists `app_id` via `set_active_apply_id(app_id)`, and returns `_build_apply_kit_payload(db_app)`.
- **`_build_apply_kit_payload(db_app)` JSON Schema**:
  - Top-level keys (unchanged + existing): `status`, `app_id`, `company`, `position`, `job_url`, `tailoring_in_progress`, `has_tailored_pdfs`, `cover_letter_text`, `cv_url`, `cover_letter_url`, `transcript_url`, `cv_filename`, `cover_filename`, `transcript_filename`, `expected_wage_text`, `expected_wage_num`, `profile`.
  - `profile` object keys (existing + all 14 R3 fields, read from `load_profile()` with `""` fallback):
    - Existing: `name`, `first_name`, `last_name`, `apply_email`, `email`, `phone`, `street`, `zip`, `city`, `portfolio_url`, `github_url`, `availability`.
    - R3 Extended: `salutation`, `gender`, `country`, `citizenship`, `place_of_birth`, `work_authorization`, `us_person_itar`, `willing_to_relocate`, `linkedin_url`, `expected_graduation`, `weekly_hours_num`, `university`, `degree`, `semester`.
- **`GET /api/apply-kit/master/{doc_type}`** (`doc_type` in `{"cv", "cover"}`):
  - Resolves `cv_*.pdf` / `anschreiben_*.pdf` dynamically via `glob` in `{BEWERBUNG_DIR}/master_templates` (no hardcoded personal names).

### 2. Backend (`main.py`) ↔ `harness/check_links.py`
- **`check_single_url(row: dict) -> tuple[int, str, str, bool, str]`**:
  - Input `row` has `id`, `company`, `position`, `job_url`, `status`.
  - Returns `(app_id, company, position, is_dead, reason)`.
  - Uses `requests.get` cleanly so `unittest.mock.patch("harness.check_links.requests.get")` intercepts both Hop-1 and Hop-2 HTTP calls.
- **`cleanup_dead_drafts(dry_run: bool = False, db_path: str | None = None) -> dict`**:
  - Queries ONLY rows where `status = 'Entwurf' OR status = 'DRAFT'`. Never modifies or deletes `APPLIED` / `Beworben`, `FIRST_ROUND`, `TECH_INTERVIEW`, `OFFER`, `REJECTED`.
  - Optional `db_path` (default `DB_PATH` in `harness/check_links.py`) allows isolated test databases without touching live `applications.db`.
  - Returns `{"status": "ok", "checked": int, "removed_count": int, "removed": [{"id", "company", "position", "reason"}], "dry_run": bool}`.

### 3. `chrome_extension/popup.js` Testability & Serialization Contract
- `autofillInPage(kit, pdfs, fillText, fillFiles)` MUST remain **100% self-contained** (all helper functions, synonym maps, and regexes nested inside `autofillInPage`) so `chrome.scripting.executeScript({ func: autofillInPage, ... })` and `autofillInPage.toString()` execution in an isolated page work without external scope errors.
- `matchApplicationToTab(applications, tabUrl, tabTitle)` is a pure function exported alongside `autofillInPage` when `typeof module !== "undefined" && module.exports` is defined.
- Popup DOM initialization & `loadActiveKit()` are guarded by `typeof chrome !== "undefined" && chrome.tabs && chrome.scripting && typeof document !== "undefined" && document.getElementById("fillBtn")`.

### 4. Test Execution Environment
- `.venv/bin/python` (Python 3.11.2) provides `fastapi`, `sqlalchemy`, `pydantic`, `requests`, `beautifulsoup4`, `playwright` + `/usr/bin/google-chrome` (headless).
- All Python/API/DOM test files under `tests/` MUST be runnable via `.venv/bin/python -m unittest` AND `pytest` (standard `unittest.TestCase` classes or pytest-compatible, and check/install `pytest` into `.venv` if available).
- All Playwright Chrome tests MUST pass `executable_path="/usr/bin/google-chrome", headless=True`.
- Zero hardcoded `/home/<user>` paths in any test or source file — use `Path(__file__).resolve().parent.parent`.

## Code Layout
- `main.py` — FastAPI application & API endpoints
- `database.py` — SQLAlchemy models & enums (`Application`, `ApplicationStatus`, `JobType`)
- `schemas.py` — Pydantic request/response schemas
- `templates/index.html` — Dashboard Jinja2 HTML/JS
- `harness/check_links.py` — 2-hop dead-link checker (R2)
- `harness/apply_copilot.py` — Profile loader & PDF lookup helpers
- `harness/scout.py` — Job board scraper (privacy-cleaned)
- `harness/tailor.py` — CV/cover letter generator (privacy-cleaned)
- `harness/profile.example.json` — Sanitized profile schema template
- `chrome_extension/manifest.json` — Chrome MV3 extension manifest
- `chrome_extension/popup.html` — Extension popup UI (application selector + status + actions)
- `chrome_extension/popup.js` — Tab matching, API integration, and self-contained `autofillInPage`
- `tests/` — Unit, API, Playwright Chrome DOM, privacy, and E2E test suites (`tests/e2e/` for E2E track)
