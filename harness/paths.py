import os
import shutil
from typing import Optional

PROJECT_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
HARNESS_DIR = os.path.dirname(os.path.abspath(__file__))


def is_docker_or_headless() -> bool:
    if os.getenv("JOB_TRACKER_DOCKER", "").strip().lower() in ("1", "true", "yes"):
        return True
    if os.path.exists("/.dockerenv"):
        return True
    if os.name != "nt" and os.uname().sysname != "Darwin" and not os.getenv("DISPLAY") and not os.getenv("WAYLAND_DISPLAY"):
        return True
    return False


def get_data_dir() -> str:
    custom = (os.getenv("JOB_TRACKER_DATA_DIR") or "").strip()
    if custom:
        os.makedirs(custom, exist_ok=True)
        return os.path.abspath(custom)
    return PROJECT_DIR


def get_db_path() -> str:
    return os.path.join(get_data_dir(), "applications.db")


def get_env_path() -> str:
    return os.path.join(get_data_dir(), ".env")


def get_profile_path() -> str:
    custom = (os.getenv("JOB_TRACKER_DATA_DIR") or "").strip()
    if custom:
        os.makedirs(custom, exist_ok=True)
        return os.path.join(os.path.abspath(custom), "profile.json")
    return os.path.join(HARNESS_DIR, "profile.json")


def get_sources_path() -> str:
    custom = (os.getenv("JOB_TRACKER_DATA_DIR") or "").strip()
    if custom:
        os.makedirs(custom, exist_ok=True)
        target = os.path.join(os.path.abspath(custom), "sources_config.json")
        seed = os.path.join(HARNESS_DIR, "sources_config.json")
        if not os.path.exists(target) and os.path.exists(seed):
            shutil.copy2(seed, target)
        return target
    return os.path.join(HARNESS_DIR, "sources_config.json")


def get_uploads_dir() -> str:
    up = (os.getenv("JOB_TRACKER_UPLOADS_DIR") or "").strip() or os.path.join(PROJECT_DIR, "uploads")
    os.makedirs(up, exist_ok=True)
    return os.path.abspath(up)


def get_state_file(filename: str) -> str:
    custom = (os.getenv("JOB_TRACKER_DATA_DIR") or "").strip()
    if custom:
        os.makedirs(custom, exist_ok=True)
        return os.path.join(os.path.abspath(custom), filename)
    return os.path.join(HARNESS_DIR, filename)


def has_real_api_key(val: Optional[str]) -> bool:
    v = (val or "").strip()
    return bool(v) and not v.startswith("your-gemini-")


def resolve_safe_user_file(rel_or_path: Optional[str], bew_dir: str, uploads_dir: Optional[str] = None) -> Optional[str]:
    """Löst einen Dateipfad sicher innerhalb von BEWERBUNG_DIR oder UPLOADS_DIR auf."""
    if not rel_or_path or not isinstance(rel_or_path, str):
        return None
    rel_clean = rel_or_path.strip()
    if not rel_clean:
        return None
    roots = [os.path.abspath(bew_dir)]
    up_abs = os.path.abspath(uploads_dir or get_uploads_dir())
    if up_abs not in roots:
        roots.append(up_abs)

    candidates = [os.path.abspath(rel_clean)] if os.path.isabs(rel_clean) else [
        os.path.abspath(os.path.join(r, rel_clean)) for r in roots
    ]
    if not os.path.isabs(rel_clean):
        candidates.append(os.path.abspath(os.path.join(PROJECT_DIR, rel_clean)))

    for cand in candidates:
        for root in roots:
            try:
                if os.path.commonpath([root, cand]) == root and os.path.isfile(cand):
                    return cand
            except ValueError:
                continue
    return None
