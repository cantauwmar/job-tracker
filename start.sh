#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi

.venv/bin/python -m pip install -q -r requirements.txt

if [ ! -f ".env" ] && [ -f ".env.example" ]; then
  cp .env.example .env
fi

mkdir -p output uploads

DESKTOP_FILE="$HOME/Desktop/CAAT-Job-Tracker.desktop"
APP_DIR="$(pwd)"
ICON_DIR="$HOME/.local/share/icons/hicolor/256x256/apps"
APPS_DIR="$HOME/.local/share/applications"
if [ -f "$APP_DIR/static/brand/caat_app_icon.png" ]; then
  mkdir -p "$ICON_DIR" "$APPS_DIR"
  cp -f "$APP_DIR/static/brand/caat_app_icon.png" "$ICON_DIR/caat-job-tracker.png"
fi
if [ -d "$HOME/Desktop" ] && [ ! -e "$DESKTOP_FILE" ]; then
  cat > "$DESKTOP_FILE" <<EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=CAAT Job-Tracker
Comment=Centralized Application Automation & Tracking
Exec=$APP_DIR/start.sh
Path=$APP_DIR
Icon=caat-job-tracker
Terminal=true
StartupNotify=true
Categories=Office;
EOF
  python3 -c "import os; os.chmod('$DESKTOP_FILE', 0o755)" || true
  cp -f "$DESKTOP_FILE" "$APPS_DIR/caat-job-tracker.desktop" 2>/dev/null || true
  command -v gio >/dev/null 2>&1 && gio set "$DESKTOP_FILE" metadata::trusted true 2>/dev/null || true
fi
if command -v xdg-open >/dev/null 2>&1 && { [ -n "${DISPLAY:-}" ] || [ -n "${WAYLAND_DISPLAY:-}" ]; }; then
  (sleep 2 && xdg-open "http://127.0.0.1:8000") >/dev/null 2>&1 &
fi

echo "Starte Job-Tracker auf http://127.0.0.1:8000"
exec .venv/bin/uvicorn main:app --host 127.0.0.1 --port 8000
