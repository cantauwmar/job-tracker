#!/usr/bin/env python3
"""Packt chrome_extension/ sauber ohne Test- oder Cache-Artefakte in dist/job-tracker-extension.zip."""
import os
import zipfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
EXT_DIR = os.path.join(ROOT, "chrome_extension")
DIST_DIR = os.path.join(ROOT, "dist")
OUT_ZIP = os.path.join(DIST_DIR, "job-tracker-extension.zip")
INCLUDE_FILES = ("manifest.json", "popup.html", "popup.js")


def main() -> str:
    os.makedirs(DIST_DIR, exist_ok=True)
    with zipfile.ZipFile(OUT_ZIP, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fname in INCLUDE_FILES:
            src = os.path.join(EXT_DIR, fname)
            if not os.path.isfile(src):
                raise FileNotFoundError(f"Fehlende Extension-Datei: {src}")
            zf.write(src, arcname=fname)
    print(f"Extension gepackt: {OUT_ZIP}")
    return OUT_ZIP


if __name__ == "__main__":
    main()
