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

# Desktop-Starter anlegen (Ordner bleibt am Entpack-Ort, damit chrome_extension leicht auffindbar bleibt)
DESKTOP_LINK="$HOME/Desktop/CAAT Job-Tracker.command"
if [ -d "$HOME/Desktop" ] && [ ! -e "$DESKTOP_LINK" ]; then
  APP_DIR="$(pwd)"
  printf '#!/usr/bin/env bash\ncd "%s" && exec ./"Job-Tracker starten.command"\n' "$APP_DIR" > "$DESKTOP_LINK"
  chmod +x "$DESKTOP_LINK" || true
fi
(sleep 2 && open "http://127.0.0.1:8000") >/dev/null 2>&1 &

echo ""
echo "Job-Tracker laeuft unter http://127.0.0.1:8000"
echo "Bitte dieses Fenster OFFEN lassen, solange du den Job-Tracker nutzt."
echo ""
exec .venv/bin/uvicorn main:app --host 127.0.0.1 --port 8000
