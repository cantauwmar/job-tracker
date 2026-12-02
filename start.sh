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
if [ -d "$HOME/Desktop" ] && [ ! -e "$DESKTOP_FILE" ]; then
  APP_DIR="$(pwd)"
  cat > "$DESKTOP_FILE" <<EOF
[Desktop Entry]
Type=Application
Name=CAAT Job-Tracker
Comment=Centralized Application Automation & Tracking
Exec="$APP_DIR/start.sh"
Path=$APP_DIR
Icon=$APP_DIR/static/brand/caat_app_icon.png
Terminal=true
Categories=Office;Utility;
EOF
  python3 -c "import os; os.chmod('$DESKTOP_FILE', 0o755)" || true
fi
if command -v xdg-open >/dev/null 2>&1 && { [ -n "${DISPLAY:-}" ] || [ -n "${WAYLAND_DISPLAY:-}" ]; }; then
  (sleep 2 && xdg-open "http://127.0.0.1:8000") >/dev/null 2>&1 &
fi

echo "Starte Job-Tracker auf http://127.0.0.1:8000"
exec .venv/bin/uvicorn main:app --host 127.0.0.1 --port 8000
