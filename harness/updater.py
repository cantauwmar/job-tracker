"""Sicherer 1-Klick In-App-Updater für CAAT (ohne Git, ohne Überschreiben von Nutzerdaten)."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import urllib.request
import zipfile
from typing import Any, Dict, List

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERSION_FILE = os.path.join(BASE_DIR, ".caat_version")
DEFAULT_REPO = os.getenv("CAAT_UPDATE_REPO", "cantauwmar/job-tracker")
GITHUB_COMMIT_API = f"https://api.github.com/repos/{DEFAULT_REPO}/commits/main"
GITHUB_ARCHIVE_ZIP = f"https://github.com/{DEFAULT_REPO}/archive/refs/heads/main.zip"

# Pfade, die niemals überschrieben werden dürfen (Nutzerdaten, Secrets, lokale Configs & Laufzeit)
PROTECTED_EXACT = {
    ".env",
    "applications.db",
    "theme.txt",
    "harness/profile.json",
    "harness/sources_config.json",
    "harness/seen_jobs.json",
    "harness/seen_mails.json",
    "harness/skills_catalog.json",
    "harness/scout_live.log",
}
PROTECTED_PREFIXES = (
    "uploads/",
    "output/",
    "preview_cv/",
    ".venv/",
    ".python/",
    ".git/",
)

# Nur Programm- und Doku-Dateien werden beim Update aktualisiert
ALLOWED_EXACT = {
    "main.py",
    "db.py",
    "schemas.py",
    "requirements.txt",
    "README.md",
    "start.ps1",
    "start.sh",
    "Job-Tracker starten.bat",
    "Job-Tracker starten.command",
    ".env.example",
}
ALLOWED_PREFIXES = (
    "harness/",
    "templates/",
    "static/",
    "chrome_extension/",
    "docs/",
    "scripts/",
    "tests/",
)


def _is_updatable_path(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/").lstrip("/")
    if not norm or norm.endswith("/"):
        return False
    if norm in PROTECTED_EXACT or any(norm.startswith(p) for p in PROTECTED_PREFIXES):
        return False
    return norm in ALLOWED_EXACT or any(norm.startswith(p) for p in ALLOWED_PREFIXES)


def _get_target_branch() -> str:
    env_branch = (os.getenv("CAAT_UPDATE_BRANCH") or "").strip()
    if env_branch:
        return env_branch
    git_dir = os.path.join(BASE_DIR, ".git")
    if os.path.isdir(git_dir):
        try:
            br = subprocess.check_output(
                ["git", "rev-parse", "--abbrev-ref", "HEAD"],
                cwd=BASE_DIR,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=3,
            ).strip()
            if br and br != "HEAD":
                return br
        except Exception:
            pass
    return "main"


def get_local_version() -> str:
    git_dir = os.path.join(BASE_DIR, ".git")
    if os.path.isdir(git_dir):
        try:
            out = subprocess.check_output(
                ["git", "rev-parse", "HEAD"],
                cwd=BASE_DIR,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=3,
            ).strip()
            if out:
                return out
        except Exception:
            pass
    if os.path.isfile(VERSION_FILE):
        try:
            val = open(VERSION_FILE, "r", encoding="utf-8").read().strip()
            if val:
                return val
        except OSError:
            pass
    return "unknown"


def _is_git_ancestor(sha: str) -> bool:
    if not sha or not os.path.isdir(os.path.join(BASE_DIR, ".git")):
        return False
    try:
        res = subprocess.run(
            ["git", "merge-base", "--is-ancestor", sha, "HEAD"],
            cwd=BASE_DIR,
            stderr=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            timeout=3,
        )
        return res.returncode == 0
    except Exception:
        return False


def check_for_updates(timeout: int = 6) -> Dict[str, Any]:
    local_sha = get_local_version()
    branch = _get_target_branch()
    commit_api = f"https://api.github.com/repos/{DEFAULT_REPO}/commits/{branch}"
    req = urllib.request.Request(
        commit_api,
        headers={"User-Agent": "CAAT-Updater/1.0", "Accept": "application/vnd.github+json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        remote_sha = str(data.get("sha") or "").strip()
        msg = str((data.get("commit") or {}).get("message") or "").splitlines()[0].strip()
        already_has_remote = bool(remote_sha and (local_sha == remote_sha or _is_git_ancestor(remote_sha)))
        update_available = bool(remote_sha and not already_has_remote)
        return {
            "ok": True,
            "branch": branch,
            "update_available": update_available,
            "local_sha": local_sha,
            "local_short": local_sha[:7] if local_sha != "unknown" else "lokal",
            "remote_sha": remote_sha,
            "remote_short": remote_sha[:7],
            "remote_message": msg,
        }
    except Exception as e:
        return {
            "ok": False,
            "branch": branch,
            "update_available": False,
            "local_sha": local_sha,
            "local_short": local_sha[:7] if local_sha != "unknown" else "lokal",
            "error": str(e),
        }


def apply_update(timeout: int = 30) -> Dict[str, Any]:
    check = check_for_updates(timeout=10)
    remote_sha = check.get("remote_sha") or ""
    branch = check.get("branch") or _get_target_branch()
    if check.get("ok") and not check.get("update_available"):
        return {
            "status": "ok",
            "updated_files": 0,
            "new_version": check.get("local_short") or "aktuell",
            "restart_required": False,
        }
    archive_zip = f"https://github.com/{DEFAULT_REPO}/archive/refs/heads/{branch}.zip"

    req = urllib.request.Request(archive_zip, headers={"User-Agent": "CAAT-Updater/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        zip_bytes = resp.read()

    updated_files: List[str] = []
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            parts = info.filename.split("/", 1)
            if len(parts) < 2:
                continue
            rel = parts[1]
            if not _is_updatable_path(rel):
                continue
            dest = os.path.abspath(os.path.join(BASE_DIR, rel))
            if not dest.startswith(os.path.abspath(BASE_DIR) + os.sep):
                continue
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with zf.open(info, "r") as src, open(dest, "wb") as dst:
                dst.write(src.read())
            updated_files.append(rel)

    if remote_sha:
        with open(VERSION_FILE, "w", encoding="utf-8") as f:
            f.write(remote_sha)

    # Abhängigkeiten bei Bedarf leise nachziehen
    req_txt = os.path.join(BASE_DIR, "requirements.txt")
    if os.path.isfile(req_txt):
        try:
            subprocess.run(
                [sys.executable, "-m", "pip", "install", "-q", "--no-warn-script-location", "-r", req_txt],
                cwd=BASE_DIR,
                timeout=90,
                check=False,
            )
        except Exception:
            pass

    return {
        "status": "ok",
        "updated_files": len(updated_files),
        "new_version": remote_sha[:7] if remote_sha else "aktuell",
        "restart_required": True,
    }
