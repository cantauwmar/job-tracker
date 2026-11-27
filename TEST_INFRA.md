# E2E Test Infrastructure — `job-tracker`

## 1. Test Philosophy
This repository follows the **Dual-Track Opaque-Box E2E Testing Architecture**:
- **Opaque-box contract verification**: All assertions in `tests/e2e/` are derived exclusively from `PROJECT.md § Interface Contracts` and `.agents/teamwork/ORIGINAL_REQUEST.md` (`R1`, `R2`, `R3`, and Acceptance Criteria), never from internal implementation shortcuts.
- **Strict workspace & PII isolation**: Every test runs against temporary SQLite databases (`tempfile.TemporaryDirectory`), isolated `.active_apply.json` paths, synthetic profile data (`harness/profile.example.json` or test-only synthetic fixtures), mocked HTTP responses (`unittest.mock.patch("harness.check_links.requests.get")`), and temporary PDF directories. Tests **never** read or mutate live `applications.db`, `harness/profile.json`, `harness/.active_apply.json`, or `.env`.
- **Zero hardcoded local paths or PII**: All path resolution uses `Path(__file__).resolve().parents[2]`. Synthetic fixtures use placeholder names (`Max Mustermann`, `Erika Musterfrau`) and `@example.com` / `@example.org` domains.
- **Real browser DOM & extension verification**: Because `node`/`jsdom` are not installed in this environment, Chrome Extension popup logic (`chrome_extension/popup.html` + `chrome_extension/popup.js`) and `autofillInPage` execution (including `autofillInPage.toString()` serialization isolation) are verified in real headless Chromium (`/usr/bin/google-chrome`) via `.venv` Playwright.

---

## 2. Feature Inventory (`F1`–`F8`) & Tier Mapping

| ID | Feature | Requirement Source | Tier 1 (Happy Path) | Tier 2 (Boundaries) | Tier 3 (Cross-Feature) | Tier 4 (Scenarios) |
|---|---|---|---|---|---|---|
| **F1** | Extended Profile Payload Exposure (14 R3 fields + `email` fallback) | `ORIGINAL_REQUEST.md` R3, `PROJECT.md` §1 | `TestF1ExtendedProfilePayload` (6) | `TestF1Boundaries` (6) | F1+F2, F1+F7, F1+F3 | Scenarios 1, 2, 3 |
| **F2** | Per-ID Apply-Kit, Selection Endpoints, Newest-First Sort & Stale Fallback | `ORIGINAL_REQUEST.md` R1, `PROJECT.md` §1 | `TestF2PerIdApplyKitAndSelection` (6) | `TestF2Boundaries` (6) | F1+F2, F2+F5, F2+F6 | Scenarios 1, 3, 4 |
| **F3** | Privacy & PII Remediation (Master PDF globbing, no hardcoded PII) | `ORIGINAL_REQUEST.md` R3 & AC4, `PROJECT.md` §1 | `TestF3PrivacyAndPiiRemediation` (6) | `TestF3Boundaries` (6) | F3+F1, F3+F8 | Scenario 5 |
| **F4** | 2-Hop Dead-Link Detection (Apply link extraction + Hop-2 404/410/expired) | `ORIGINAL_REQUEST.md` R2 & AC1, `PROJECT.md` §2 | `TestF4TwoHopDeadLinkDetection` (6) | `TestF4Boundaries` (6) | F4+F5, F4+F2 | Scenario 4 |
| **F5** | Safe Guardrails (`mailto:`, auth walls, `401`/`403`/`429`/`503`, `DRAFT`-only delete) | `ORIGINAL_REQUEST.md` R2 & AC1, `PROJECT.md` §2 | `TestF5SafeGuardrails` (6) | `TestF5Boundaries` (6) | F2+F5, F4+F5 | Scenario 4 |
| **F6** | Extension Application Selector (`#appSelect`) & Tab Auto-Match | `ORIGINAL_REQUEST.md` R1, `PROJECT.md` §3 | `TestF6ExtensionSelectorAndTabMatch` (6) | `TestF6Boundaries` (6) | F2+F6, F6+F7, F6+F2 | Scenarios 1, 4, 6 |
| **F7** | Extended Autofill Matchers & Widgets (`select`, `radio`, `combobox`, umlauts, `other` files) | `ORIGINAL_REQUEST.md` R3 & AC3, `PROJECT.md` §3 | `TestF7ExtendedAutofillAndWidgets` (6) | `TestF7Boundaries` (6) | F1+F7, F6+F7, F7+F1 | Scenarios 1, 2, 3, 6 |
| **F8** | Programmatic Unit, API, DOM & Privacy Verification Contracts | `ORIGINAL_REQUEST.md` AC1–4, `PROJECT.md` §1–4 | `TestF8ProgrammaticVerificationContract` (6) | `TestF8Boundaries` (6) | F3+F8 | Scenarios 1–6 |

---

## 3. Test Architecture (`tests/e2e/`)

```
tests/
└── e2e/
    ├── __init__.py
    ├── helpers.py                  # IsolatedBackendEnv, IsolatedLinksEnv, PlaywrightChromeRunner, PrivacyScanner
    ├── test_tier1_features.py      # Tier 1: 48 core happy-path tests (6 per F1–F8)
    ├── test_tier2_boundaries.py    # Tier 2: 48 boundary, error-handling & adversarial tests (6 per F1–F8)
    ├── test_tier3_cross_feature.py # Tier 3: 12 pairwise cross-feature integration tests
    └── test_tier4_scenarios.py     # Tier 4: 6 full end-to-end real-world workflow scenarios
```

### Isolation Mechanisms (`tests/e2e/helpers.py`)
1. **`IsolatedBackendEnv` (context manager)**:
   - Creates a temporary directory with an isolated SQLite database (`test_applications.db`), temporary `output/`, temporary `master_templates/`, and temporary `.active_apply.json`.
   - Overrides `main.app.dependency_overrides[database.get_db]`, patches `main.ACTIVE_APPLY_FILE`, `main.OUTPUT_DIR`, `main.load_profile`, `harness.apply_copilot.load_profile`, `harness.apply_copilot.OUTPUT_BASE_DIR`, `harness.apply_copilot.MASTER_DIR`, `harness.check_links.DB_PATH`, and `os.environ["BEWERBUNG_DIR"]`.
   - Provides a FastAPI `TestClient(main.app)` bound strictly to the isolated environment.
2. **`IsolatedLinksEnv` (context manager)**:
   - Creates a temporary SQLite database with the `applications` table and seeds `DRAFT`/`Entwurf`, `APPLIED`/`Beworben`, `FIRST_ROUND`, `TECH_INTERVIEW`, `OFFER`, and `REJECTED` rows.
   - Patches `harness.check_links.DB_PATH` and supports passing `db_path` directly to `cleanup_dead_drafts(dry_run=..., db_path=...)`.
   - Provides deterministic mock HTTP response builders (`mock_http_router`) for `unittest.mock.patch("harness.check_links.requests.get")`.
3. **`PlaywrightChromeRunner`**:
   - Launches headless `/usr/bin/google-chrome` via `playwright.sync_api.sync_playwright` (shared browser instance per test class for speed, fresh `BrowserContext`/`Page` per test).
   - Supports three test modes:
     - **Standalone `popup.js` load**: injects `chrome_extension/popup.js` via `page.add_script_tag` to verify top-level guard and test `matchApplicationToTab` + `autofillInPage`.
     - **Isolated serialization test**: evaluates `autofillInPage.toString()` inside a fresh blank page *without* loading `popup.js` (mirroring `chrome.scripting.executeScript({ func: autofillInPage })`).
     - **Full popup UI + backend bridge**: loads `chrome_extension/popup.html` + `chrome_extension/popup.js` with mocked `window.chrome` (`tabs.query`, `scripting.executeScript`) and `page.route("http://127.0.0.1:8000/**", ...)` forwarding requests to `IsolatedBackendEnv.client` (or mocked routes).

---

## 4. Tier 4 Real-World Scenarios
1. **Scenario 1 — Email-Opened `join.com` German Working Student Application**: Stale `.active_apply.json` + existing `APPLIED` entry for same company + matching `DRAFT` entry; user opens `join.com` URL from email, popup auto-matches the `DRAFT`, fills all core + R3 German fields across nested React `div` wrappers, `<select>`, `input[type="radio"]`, and `cv` + `other` file slots, and marks the application as `Beworben`.
2. **Scenario 2 — Greenhouse English Internship with Visa Sponsorship Inversion & Comboboxes**: FastAPI `/api/apply-kit/{id}` feeds `autofillInPage` on an English Greenhouse-style form with async `[role="combobox"]`/`[role="listbox"]`/`[role="option"]` portals and sponsorship inversion (`work_authorization="Ja"` -> `"Do you require visa sponsorship?"` selects `"No"`).
3. **Scenario 3 — Personio / German Mittelstand Form with Umlauts & Stale Active Recovery**: Deleted `.active_apply.json` target gracefully falls back to newest application with wage derived from `notes`; fills umlaut/compound German fields (`Straße`, `Wohnort`, `Geburtsort`, `Frühestmöglicher Eintrittstermin`, `Über mich`) and `multiple` bundle file input while leaving GDPR checkbox untouched.
4. **Scenario 4 — Mixed Job-Board 2-Hop Cleanup + Subsequent Extension Autofill**: Batch cleanup over 7 mixed rows (Hop-2 404, Hop-2 expired phrase, `mailto:`, XING login gate, `403` bot protection, active Join link, and `404` `APPLIED` row) deletes only the 2 confirmed dead drafts, recovers stale active pointer, and autofills the surviving Join draft.
5. **Scenario 5 — Full Repository Privacy & Hygiene Audit**: Verifies zero real PII, API keys, or local home paths across all `git ls-files`, `chrome_extension/*`, `harness/*`, and `tests/e2e/*`, plus `.gitignore` coverage.
6. **Scenario 6 — Async Tailoring Polling & Delayed PDF Attachment**: Popup opens while `tailoring_in_progress=True`, immediately fills text/select/radio fields on `#fillBtn` click, polls until `tailoring_in_progress=False`, and automatically attaches tailored PDFs.

---

## 5. Coverage Thresholds & Execution
| Metric | Minimum Target | Implemented |
|---|---|---|
| Tier 1 (`test_tier1_features.py`) | >= 40 (>= 5 per F1–F8) | 48 (6 per F1–F8) |
| Tier 2 (`test_tier2_boundaries.py`) | >= 40 (>= 5 per F1–F8) | 48 (6 per F1–F8) |
| Tier 3 (`test_tier3_cross_feature.py`) | >= 10 pairwise combinations | 12 |
| Tier 4 (`test_tier4_scenarios.py`) | >= 5 full E2E scenarios | 6 |
| **Total E2E Test Cases** | **>= 95** | **114** |

### Runner Commands
```bash
# Primary runner (.venv unittest)
.venv/bin/python -m unittest discover -s tests/e2e -v

# Individual tier execution
.venv/bin/python -m unittest tests/e2e/test_tier1_features.py -v
.venv/bin/python -m unittest tests/e2e/test_tier2_boundaries.py -v
.venv/bin/python -m unittest tests/e2e/test_tier3_cross_feature.py -v
.venv/bin/python -m unittest tests/e2e/test_tier4_scenarios.py -v
```
