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
if command -v xdg-open >/dev/null 2>&1 && { [ -n "${DISPLAY:-}" ] || [ -n "${WAYLAND_DISPLAY:-}" ]; }; then
  (sleep 2 && xdg-open "http://127.0.0.1:8000") >/dev/null 2>&1 &
fi

echo "Starte Job-Tracker auf http://127.0.0.1:8000"
exec .venv/bin/uvicorn main:app --host 127.0.0.1 --port 8000
