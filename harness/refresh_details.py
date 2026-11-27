import os
import sys
import json
import time
import requests
import sqlite3
from bs4 import BeautifulSoup
from typing import Optional
from dotenv import load_dotenv
from google import genai
from google.genai.types import HttpOptions, HttpRetryOptions
from pydantic import BaseModel

try:
    from harness.paths import get_db_path, get_env_path
except ImportError:
    from paths import get_db_path, get_env_path

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.join(BASE_DIR, "..")
ENV_PATH = get_env_path()
DB_PATH = get_db_path()

load_dotenv(ENV_PATH)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:130.0) Gecko/20100101 Firefox/130.0",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "de,en-US;q=0.7,en;q=0.3"
}

client = genai.Client(
    api_key=os.getenv("GEMINI_API_KEY"),
    http_options=HttpOptions(
        timeout=10000,
        retry_options=HttpRetryOptions(attempts=1)
    )
)
CANDIDATE_MODELS = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]

class DetailExtraction(BaseModel):
    hourly_wage: Optional[float]
    estimated_wage: Optional[str]
    hours_per_week: Optional[str]
    summary_notes: str

def get_text_from_url(url: str) -> str:
    if not url:
        return ""
    try:
        r = requests.get(url, headers=HEADERS, timeout=8)
        if r.status_code != 200:
            return ""
        soup = BeautifulSoup(r.text, "html.parser")
        
        # Stepstone JSON-LD mit ungeschnittenem Text
        for s in soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(s.string)
                if data.get("@type") == "JobPosting" and data.get("description"):
                    return BeautifulSoup(data["description"], "html.parser").get_text(separator=" ", strip=True)[:3500]
            except Exception:
                pass
        
        main = soup.find("main") or soup.find("article") or soup.body
        return main.get_text(separator=" ", strip=True)[:3500]
    except Exception:
        return ""

def analyze_with_gemini(company: str, position: str, raw_text: str) -> Optional[DetailExtraction]:
    prompt = f"""
    Du bist ein Datenextraktor für Stellenanzeigen.
    Lies das Inserat für die Position '{position}' bei '{company}' sorgfältig durch.

    Extrahiere folgende Daten:
    1. hourly_wage: Falls ein konkreter Stundenlohn im Text genannt wird (z.B. "17 Euro pro Stunde", "18,50 €/h", "16 - 20 €/h" -> untere Grenze als Float 16.0), gib die Zahl an. Falls KEIN Stundenlohn genannt ist (sondern z.B. nur "faire Vergütung" oder gar nichts), setze hourly_wage = None!
    2. estimated_wage: Falls kein konkreter Lohn genannt ist, gib eine realistische Berliner Marktspanne für diese Tech-Werkstudentenstelle an (z.B. "17–20 €/h").
    3. hours_per_week: Die geforderten Wochenstunden präzise als Text (z.B. "10–20", "15–20", "20", "15"). Falls nichts Konkretes genannt ist, schreibe "15–20".
    4. summary_notes: Eine knappe, prägnante 1-2 Satz Zusammenfassung der Aufgaben und des Tech-Stacks.

    Stellenanzeigentext:
    {raw_text}
    """
    for model_name in CANDIDATE_MODELS:
        try:
            res = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config={
                    "response_mime_type": "application/json",
                    "response_schema": DetailExtraction
                }
            )
            return DetailExtraction.model_validate_json(res.text)
        except Exception as e:
            err_msg = str(e)
            if "429" in err_msg or "RESOURCE_EXHAUSTED" in err_msg:
                print("⏳ 429 Rate Limit. Pausiere 10s...")
                time.sleep(10)
            elif "503" in err_msg or "UNAVAILABLE" in err_msg:
                print(f"⚠️ {model_name} ausgelastet (503). Fallback...")
            continue
    return None

def main():
    print("=" * 65)
    print("🔄 Starte automatische Detail-Aktualisierung für alle Inserate")
    print("=" * 65)

    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    # URL für Navaris reparieren falls leer
    c.execute("""
        UPDATE applications 
        SET job_url = 'https://www.stellenwerk.de/berlin/werkstudent-mwd-operations-261116-280084' 
        WHERE id = 1 AND (job_url IS NULL OR job_url = '')
    """)
    conn.commit()

    rows = c.execute("SELECT id, company, position, hourly_wage, hours_per_week, job_url, notes FROM applications ORDER BY id ASC").fetchall()
    total = len(rows)
    print(f"Gefundene Stellen in der Datenbank: {total}\n")

    updated_count = 0

    for idx, (app_id, company, position, current_wage, current_hours, job_url, current_notes) in enumerate(rows, 1):
        # VDI/VDE (ID 25) wurde bereits manuell perfekt aktualisiert
        if app_id == 25:
            print(f"[{idx}/{total}] Überspringe ID 25 (VDI/VDE bereits aktuell).")
            continue

        if not job_url:
            print(f"[{idx}/{total}] Überspringe ID {app_id} ({company}): Keine URL hinterlegt.")
            continue

        print(f"[{idx}/{total}] Lade Details für ID {app_id}: {company} - {position[:35]}...")
        text = get_text_from_url(job_url)
        if not text or len(text) < 100:
            print(f"   ⚠️ Konnte Text nicht laden von {job_url[:50]}...")
            continue

        extraction = analyze_with_gemini(company, position, text)
        if not extraction:
            print(f"   ⚠️ Konnte keine Daten von Gemini extrahieren.")
            continue

        # Notiz formatieren
        new_wage = extraction.hourly_wage
        new_hours = extraction.hours_per_week or "15–20"
        
        if new_wage:
            notes = f"Vergütung: {new_wage:.2f} €/h laut Inserat. | {extraction.summary_notes}"
        elif extraction.estimated_wage:
            notes = f"💡 Marktschätzung: {extraction.estimated_wage} | {extraction.summary_notes}"
        else:
            notes = extraction.summary_notes

        c.execute("""
            UPDATE applications 
            SET hourly_wage = ?, hours_per_week = ?, notes = ?
            WHERE id = ?
        """, (new_wage, new_hours, notes, app_id))
        conn.commit()

        wage_display = f"{new_wage:.2f} €/h" if new_wage else f"n.a. ({extraction.estimated_wage or 'n.V.'})"
        print(f"   ✅ Aktualisiert: {wage_display} | {new_hours} h/W")
        updated_count += 1

        # Rate Limit Pacing
        time.sleep(3)

    conn.close()
    print("\n" + "=" * 65)
    print(f"🎉 Fertig! {updated_count} von {total} Inseraten wurden mit exakten Details aktualisiert.")
    print("=" * 65)

if __name__ == "__main__":
    main()
