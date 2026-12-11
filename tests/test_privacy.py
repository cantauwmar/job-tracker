import json
import re
import subprocess
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

HOME_PATH_RE = re.compile(r"/(?:home|Users)/[A-Za-z0-9._-]+")
API_KEY_RE = re.compile(r"(?:AIza[0-9A-Za-z_-]{20,}|\bsk-[A-Za-z0-9_-]{20,}\b|ghp_[A-Za-z0-9]{20,})")
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
SAFE_EMAIL_DOMAINS = {"example.com", "example.org", "example.net", "localhost", "test.local"}
PHONE_RE = re.compile(r"\+49[\s()/0-9-]{7,}")
SAFE_PHONE_SUBSTRINGS = ("1234567", "0000000", "1111111")

IDENTIFYING_PROFILE_KEYS = (
    "name",
    "first_name",
    "last_name",
    "street",
    "zip",
    "phone",
    "email",
    "apply_email",
    "github_url",
    "portfolio_url",
    "linkedin_url",
    "school_name",
    "prior_education_uni",
    "school_details",
)


def _collect_scanned_files() -> list[Path]:
    tracked = subprocess.check_output(
        ["git", "ls-files"], cwd=PROJECT_ROOT, text=True
    ).splitlines()
    files: dict[Path, None] = {}
    binary_exts = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".zip", ".pdf"}
    for rel in tracked:
        p = PROJECT_ROOT / rel
        if p.is_file() and p.suffix.lower() not in binary_exts:
            files[p] = None

    # Include non-ignored source/test/extension files not yet staged in git
    extra_globs = [
        "harness/*.py",
        "harness/profile.example.json",
        "harness/sources_config.json",
        "chrome_extension/*",
        "templates/*.html",
        "scripts/*.py",
        "tests/*.py",
        ".env.example",
        "Dockerfile",
        "docker-compose.yml",
        "start.sh",
        "start.ps1",
        "start.bat",
        "README.md",
    ]
    for pattern in extra_globs:
        for p in sorted(PROJECT_ROOT.glob(pattern)):
            if p.is_file() and p.name != "test_client.py":
                files[p] = None

    return list(files.keys())


class TestPrivacyCompliance(unittest.TestCase):
    def test_no_home_paths_secrets_emails_or_phones_in_source_files(self):
        scanned = _collect_scanned_files()
        self.assertGreater(len(scanned), 0, "Expected at least one tracked file to scan")

        for path in scanned:
            rel = path.relative_to(PROJECT_ROOT)
            content = path.read_text(encoding="utf-8", errors="ignore")

            self.assertIsNone(
                HOME_PATH_RE.search(content),
                f"Hardcoded local home path found in {rel}",
            )
            self.assertIsNone(
                API_KEY_RE.search(content),
                f"Potential API key/secret found in {rel}",
            )

            for match in EMAIL_RE.finditer(content):
                domain = match.group(1).lower()
                self.assertTrue(
                    domain in SAFE_EMAIL_DOMAINS or domain.endswith(".example"),
                    f"Non-placeholder email '{match.group(0)}' found in {rel}",
                )

            for match in PHONE_RE.finditer(content):
                phone_str = match.group(0)
                self.assertTrue(
                    any(safe in phone_str for safe in SAFE_PHONE_SUBSTRINGS),
                    f"Potential real phone number '{phone_str}' found in {rel}",
                )

    def test_no_runtime_profile_pii_leaked_into_tracked_or_source_files(self):
        profile_path = PROJECT_ROOT / "harness" / "profile.json"
        if not profile_path.exists():
            self.skipTest("Local harness/profile.json not present; skipping runtime PII cross-check")

        with open(profile_path, "r", encoding="utf-8") as f:
            live_profile = json.load(f)

        example_text = ""
        example_path = PROJECT_ROOT / "harness" / "profile.example.json"
        if example_path.exists():
            example_text = example_path.read_text(encoding="utf-8").lower()

        forbidden_tokens: list[tuple[str, str]] = []
        for key in IDENTIFYING_PROFILE_KEYS:
            val = live_profile.get(key)
            if isinstance(val, str):
                token = val.strip()
                if len(token) >= 4 and token.lower() not in example_text:
                    forbidden_tokens.append((key, token))

        scanned = _collect_scanned_files()
        for path in scanned:
            rel = path.relative_to(PROJECT_ROOT)
            raw_lower = path.read_text(encoding="utf-8", errors="ignore").lower()
            # Exclude technical "round <algorithm>" phrase (e.g. CPU scheduling)
            sanitized_lower = re.sub(r"\bround\s+[a-z]+\b", "", raw_lower)
            for key, token in forbidden_tokens:
                pattern = re.compile(rf"(?<![a-z0-9]){re.escape(token.lower())}(?![a-z0-9])")
                self.assertIsNone(
                    pattern.search(sanitized_lower),
                    f"Personal profile value ({key}) leaked into {rel}",
                )

    def test_tailor_and_scout_and_main_have_no_hardcoded_personal_institutions(self):
        targets = [
            PROJECT_ROOT / "main.py",
            PROJECT_ROOT / "harness" / "scout.py",
            PROJECT_ROOT / "harness" / "tailor.py",
        ]
        disallowed_literals = (
            "TU Berlin",
            "Technische Universität Berlin",
            "Universität Potsdam",
            "Bundesverwaltungsamt",
            "Gymnasium",
        )
        for path in targets:
            content = path.read_text(encoding="utf-8")
            for literal in disallowed_literals:
                self.assertNotIn(
                    literal,
                    content,
                    f"Hardcoded personal institution/detail '{literal}' found in {path.relative_to(PROJECT_ROOT)}",
                )

    def test_pii_vault_scrubs_and_unscrubs_sensitive_client_data(self):
        import sys
        if str(PROJECT_ROOT) not in sys.path:
            sys.path.insert(0, str(PROJECT_ROOT))
        from harness.privacy_guard import PiiVault

        profile = {
            "name": "Erika Mustermann",
            "first_name": "Erika",
            "last_name": "Mustermann",
            "email": "erika.mustermann@example.com",
            "phone": "+49 170 1234567",
            "street": "Beispielweg 42",
            "zip_city": "10115 Berlin",
            "github_url": "https://github.com/erikamuster",
        }
        vault = PiiVault(profile)
        raw = (
            "Kandidatin: Erika Mustermann, Beispielweg 42, 10115 Berlin. "
            "Geboren am 14.05.1966. Kontakt: erika.mustermann@example.com, Tel. +49 170 1234567, "
            "IBAN DE89370400440532013000, Profil https://github.com/erikamuster."
        )
        scrubbed = vault.scrub(raw)
        for secret in (
            "Erika Mustermann", "Erika", "Mustermann", "Beispielweg 42",
            "erika.mustermann@example.com", "+49 170 1234567",
            "14.05.1966", "DE89370400440532013000", "erikamuster",
        ):
            self.assertNotIn(secret, scrubbed)

        restored = vault.unscrub(f"Sehr geehrte Damen und Herren, {scrubbed}")
        self.assertIn("Erika Mustermann", restored)
        self.assertIn("erika.mustermann@example.com", restored)
        self.assertIn("+49 170 1234567", restored)
        self.assertIn("14.05.1966", restored)
        self.assertIn("DE89370400440532013000", restored)

    def test_pii_vault_scrubs_first_run_cv_header_and_split_zip_city(self):
        import sys
        if str(PROJECT_ROOT) not in sys.path:
            sys.path.insert(0, str(PROJECT_ROOT))
        from harness.privacy_guard import PiiVault

        # Fall 1: Frisches System (leeres Profil), Adress-/Namensdaten nur im CV-Text (US-001)
        raw_cv = (
            "Sabine Hartmann\n"
            "Sendlinger Straße 42, 80331 München\n"
            "sabine.hartmann@example.com | +49 170 1234567\n\n"
            "Berufserfahrung:\nExam. Pflegekraft seit 2019 in München."
        )
        v_empty = PiiVault({})
        v_empty.seed_from_cv_header(raw_cv)
        scrubbed_first_run = v_empty.scrub(raw_cv)
        for leak in ("Sabine Hartmann", "Sabine", "Hartmann", "Sendlinger Straße 42", "80331", "80331 München"):
            self.assertNotIn(leak, scrubbed_first_run)

        # Fall 2: Gespeichertes Profil mit separatem zip + city (ohne zip_city)
        v_split = PiiVault({"name": "Jonas Lindner", "street": "Ehrenstraße 68", "zip": "50667", "city": "Köln"})
        scrubbed_post = v_split.scrub("Kandidat Jonas Lindner, Ehrenstraße 68, 50667 Köln (50667)")
        for leak in ("Jonas Lindner", "Ehrenstraße 68", "50667", "50667 Köln"):
            self.assertNotIn(leak, scrubbed_post)

    def test_pii_vault_does_not_overscrub_xing_job_ids_or_future_dates(self):
        import sys
        if str(PROJECT_ROOT) not in sys.path:
            sys.path.insert(0, str(PROJECT_ROOT))
        from harness.privacy_guard import PiiVault

        v = PiiVault({})
        raw = "Link: https://www.xing.com/jobs/berlin-werkstudent-data-159583207 | Start ab 01.01.2027"
        scrubbed = v.scrub(raw)
        self.assertIn("159583207", scrubbed)
        self.assertIn("01.01.2027", scrubbed)
        self.assertNotIn("[TELEFON", scrubbed)
        self.assertNotIn("[GEBURTSDATUM", scrubbed)


if __name__ == "__main__":
    unittest.main()
