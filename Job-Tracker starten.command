#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

echo "==============================================="
echo "  Job-Tracker wird vorbereitet & gestartet..."
echo "==============================================="

if ! command -v python3 >/dev/null 2>&1; then
  if command -v brew >/dev/null 2>&1; then
    echo "Installiere Python 3.12 ueber Homebrew..."
    brew install python@3.12
  else
    echo "Bitte installiere einmalig Python 3 von python.org und starte diese Datei danach erneut."
    open "https://www.python.org/downloads/macos/" || true
    read -r -p "Druecke Enter zum Beenden..."
    exit 1
  fi
fi

if [ ! -d ".venv" ]; then
  echo "Erstelle lokale Umgebung (einmalig, ca. 20 Sekunden)..."
  python3 -m venv .venv
fi

.venv/bin/python -m pip install -q -r requirements.txt

if [ ! -f ".env" ] && [ -f ".env.example" ]; then
  cp .env.example .env
fi

mkdir -p output uploads
(sleep 2 && open "http://127.0.0.1:8000") >/dev/null 2>&1 &

echo ""
echo "Job-Tracker laeuft unter http://127.0.0.1:8000"
echo "Bitte dieses Fenster OFFEN lassen, solange du den Job-Tracker nutzt."
echo ""
exec .venv/bin/uvicorn main:app --host 127.0.0.1 --port 8000
