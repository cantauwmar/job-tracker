#!/usr/bin/env python3
"""Erstellt ein sofort startbares Beta-Tester-ZIP (dist/Job-Tracker-Beta.zip) ohne PII, Tests oder .git."""
import os
import zipfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DIST_DIR = os.path.join(ROOT, "dist")
OUT_ZIP = os.path.join(DIST_DIR, "Job-Tracker-Beta.zip")

INCLUDE_FILES = [
    "Job-Tracker starten.bat",
    "Job-Tracker starten.command",
    "start.bat",
    "start.ps1",
    "start.sh",
    "main.py",
    "database.py",
    "schemas.py",
    "requirements.txt",
    ".env.example",
    "README.md",
    "docs/EINWILLIGUNG_COACHING.md",
    "Dockerfile",
    "docker-compose.yml",
    ".dockerignore",
    "chrome_extension/manifest.json",
    "chrome_extension/popup.html",
    "chrome_extension/popup.js",
    "templates/index.html",
    "templates/settings.html",
    "harness/apply_copilot.py",
    "harness/check_links.py",
    "harness/mail_sync.py",
    "harness/matcher.py",
    "harness/paths.py",
    "harness/privacy_guard.py",
    "harness/profile.example.json",
    "harness/refresh_details.py",
    "harness/scout.py",
    "harness/skill_discovery.py",
    "harness/sources_config.json",
    "harness/tailor.py",
]


def main() -> str:
    os.makedirs(DIST_DIR, exist_ok=True)
    with zipfile.ZipFile(OUT_ZIP, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel in INCLUDE_FILES:
            src = os.path.join(ROOT, rel)
            if os.path.isfile(src):
                zf.write(src, arcname=os.path.join("Job-Tracker", rel))
        docs_dir = os.path.join(ROOT, "docs", "screenshots")
        if os.path.isdir(docs_dir):
            for fname in sorted(os.listdir(docs_dir)):
                if fname.endswith(".png"):
                    zf.write(
                        os.path.join(docs_dir, fname),
                        arcname=os.path.join("Job-Tracker", "docs", "screenshots", fname),
                    )
    print(f"Beta-Paket erstellt: {OUT_ZIP}")
    return OUT_ZIP


if __name__ == "__main__":
    main()
