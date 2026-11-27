# TEST_READY — E2E Opaque-Box Test Suite (`job-tracker`)

**Status**: READY (Verified runnable; 110/114 passing, 0 errors, 4 genuine implementation gaps escalated for M2/M3/M4)  
**Timestamp**: 2026-11-22T13:52:08Z  
**Track**: E2E Testing Track (`teamwork_preview_test_writer_e2e`)  
**Architecture Reference**: `TEST_INFRA.md`, `PROJECT.md § Interface Contracts`, `.agents/teamwork/ORIGINAL_REQUEST.md`

---

## 1. Suite Inventory & Counts

| Tier | File | Purpose | Count | Target |
|---|---|---|---|---|
| **Helpers** | `tests/e2e/helpers.py` | `IsolatedBackendEnv`, `IsolatedLinksEnv`, `PlaywrightChromeRunner`, `scan_text_for_privacy_violations` | — | — |
| **Tier 1** | `tests/e2e/test_tier1_features.py` | Core Happy Paths (`F1`–`F8`, 6 tests each) | **48** | >= 40 (>= 5/feature) |
| **Tier 2** | `tests/e2e/test_tier2_boundaries.py` | Boundaries, Error Handling & Edge Cases (`F1`–`F8`, 6 tests each) | **48** | >= 40 (>= 5/feature) |
| **Tier 3** | `tests/e2e/test_tier3_cross_feature.py` | Pairwise Cross-Feature Integration | **12** | >= 10 |
| **Tier 4** | `tests/e2e/test_tier4_scenarios.py` | Full End-to-End Real-World Scenarios | **6** | >= 5 |
| **Total** | **`tests/e2e/`** | **4-Tier Opaque-Box E2E Suite** | **114** | **>= 95** |

---

## 2. How to Run

```bash
# Run full 4-tier E2E suite
.venv/bin/python -m unittest discover -s tests/e2e -v

# Run individual tiers
.venv/bin/python -m unittest tests/e2e/test_tier1_features.py -v
.venv/bin/python -m unittest tests/e2e/test_tier2_boundaries.py -v
.venv/bin/python -m unittest tests/e2e/test_tier3_cross_feature.py -v
.venv/bin/python -m unittest tests/e2e/test_tier4_scenarios.py -v
```

---

## 3. Baseline Run Summary (`2026-11-22T13:52:08Z`)

- **Total Run**: 114 tests in `18.212s`
- **Passed**: 110
- **Errors**: 0
- **Failures**: 4 (all 4 are genuine implementation bugs/gaps escalated to M2/M3/M4; zero test-harness/fixture defects):
  1. `test_hop1_extracts_apply_link_from_form_action_or_jsonld` (`harness/check_links.py` `_extract_json_ld_candidates` misses `applyUrl` property in `JobPosting` JSON-LD).
  2. `test_match_application_to_tab_chrome_internal_or_blank_urls_returns_null` (`chrome_extension/popup.js` `matchApplicationToTab` does not ignore non-`http(s)://` URLs such as `chrome://extensions`).
  3. `test_expected_graduation_month_input_and_weekly_hours_number_input` (`chrome_extension/popup.js` `resolveFieldTarget` misses German label `"Wöchentliche Arbeitszeit (Stunden)"` for `weekly_hours_num`).
  4. `test_scenario_3_personio_mittelstand_german_form_with_umlauts_and_stale_recovery` (same `weekly_hours_num` matcher gap on `"Wöchentliche Arbeitszeit (Stunden)"`).

---

## 4. Isolation & Privacy Guarantees
- Live `applications.db`, `harness/profile.json`, and `harness/.active_apply.json` are untouched (verified by `test_live_db_and_active_apply_untouched_by_test_helpers`).
- Zero hardcoded `/home/<user>` paths or real PII in `tests/e2e/` or `git ls-files` (verified by `test_e2e_test_files_have_no_hardcoded_home_paths` and `test_scenario_5_full_repository_privacy_and_hygiene_audit`).
