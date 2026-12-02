# CAAT — Centralized Application Automation & Tracking (Open Beta)

Dein persönlicher, lokaler Bewerbungs-Assistent (**deutschlandweit** & **für alle Branchen**): automatische Stellensuche, branchenübergreifende Skill-Erkennung aus deinem Lebenslauf, Master-CV Baukasten, KI-Anschreiben, Chrome-Ausfüllhilfe und optionaler Mail-Sync.

> **Neu — 1-Klick In-App-Updater (kein Datenverlust mehr bei Updates):**
> Ab dieser Version besitzt CAAT einen eingebauten **1-Klick-Updater** unter **Einstellungen** (*„Update verfügbar → Jetzt updaten“*), der künftig automatisch nur die Programmdateien aktualisiert und deine Bewerbungen, Einstellungen und API-Keys unberührt lässt.
>
> **Falls du bereits eine ältere Beta-Version nutzt (einmaliger Umstieg ohne Datenverlust):**
> 1. Beende das laufende Startfenster (schwarzes Terminal-Fenster schließen).
> 2. Lade hier das aktuelle ZIP herunter (`<> Code` → `Download ZIP`) und entpacke es in einen **neuen Ordner**.
> 3. Kopiere diese Dateien/Ordner aus deinem **alten** Ordner in den **neuen** Ordner (vorhandene gleichnamige Dateien einfach überschreiben):
>    - `applications.db` *(deine komplette Bewerbungs-Datenbank)*
>    - `.env` *(dein Gemini-API-Key & ggf. Mail-Zugangsdaten)*
>    - `harness/profile.json` und `harness/sources_config.json` *(dein Profil, Lebenslauf & Portal-Einstellungen)*
>    - die Ordner `uploads/` und `output/` *(falls vorhanden: hochgeladene PDFs, Foto & generierte Anschreiben)*
> 4. Starte CAAT im neuen Ordner per Doppelklick auf **`Job-Tracker starten.bat`** (bzw. `.command`). Alle zukünftigen Updates installierst du danach direkt mit 1 Klick in den **Einstellungen**!

![Dashboard mit Beispiel-Stellen, Eignungs-Scores und Skill-Badges](docs/screenshots/06_dashboard_filled.png)

> **Datenschutz & kommerzieller Einsatz:**
> - Alle Daten (Lebenslauf, Profil, Bewerbungen, API-Key) bleiben **ausschließlich lokal auf deinem Computer**.
> - **Automatische lokale Pseudonymisierung vor jedem KI-Aufruf:** Namen, E-Mail-Adressen, Telefonnummern, Wohnadressen, Geburtsdaten, Profil-Links und IBANs werden vor der Übertragung an die Gemini-API lokal durch Platzhalter (`[KANDIDAT_NAME]`, `[EMAIL]`, `[TELEFON]`, …) ersetzt und erst nach der Antwort lokal auf deinem Rechner wieder eingesetzt.

```text
[Klardaten]                    [Pseudonyme]                      [LLM-API]                     [Ergebnis lokal]
Max Mustermann  ──(lokal)──▶ [KANDIDAT_NAME]  ──(Upload)──▶   Entwurf mit   ──(Rück-Swap)─▶ Fertiges Dokument
Musterstr. 1                    [ADRESSE]                     [KANDIDAT_NAME]                  für Max Mustermann
```
> - **Lebenslauf-PDFs werden niemals als Datei hochgeladen:** Der Text wird lokal extrahiert und vor der Skill-Erkennung pseudonymisiert — kein Foto und kein Original-PDF verlässt den PC.
> - *Hinweis für Job-Coaches & Bildungsträger:* Nutze für Klientendaten die vorbereitete **[Muster-Einwilligungserklärung & Nutzungshinweise](docs/EINWILLIGUNG_COACHING.md)**, stelle in Google AI Studio auf den **Pay-as-you-go-Tarif** um (schließt Modell-Training auf API-Daten vertraglich aus) und trage niemals Gesundheits- oder Sozialdaten (Art. 9 DSGVO) ein.
>
> **Haftungsausschluss (Beta-Software):** Dieses Programm befindet sich in der Open-Beta-Phase und wird ohne Gewährleistung (*„as is“*) bereitgestellt. KI-generierte Texte und Formular-Vorbefüllungen müssen vor dem Absenden stets eigenverantwortlich geprüft werden. Die bereitgestellten Datenschutz- und Einwilligungsvorlagen stellen **keine Rechtsberatung** dar; bei Einsatz in öffentlichen Behörden/Agenturen ist vorab die Freigabe durch IT-Leitung und Datenschutzbeauftragte (DSB) einzuholen.

---

## Schnellstart in 3 einfachen Schritten 

### Schritt 1: Herunterladen & per Doppelklick starten

1. Klicke hier auf GitHub oben rechts auf den grünen Button **`<> Code`** → **`Download ZIP`** *(oder öffne die `Job-Tracker-Beta.zip`, falls du sie direkt erhalten hast)*.
2. Entpacke die ZIP-Datei (Rechtsklick → *Alle extrahieren* unter Windows bzw. Doppelklick auf dem Mac).
3. Öffne den entpackten Ordner und starte den Tracker per **Doppelklick**:
   - **Windows:** Doppelklick auf **`Job-Tracker starten.bat`**
   - **macOS:** Doppelklick auf **`Job-Tracker starten.command`** *(beim ersten Mal ggf. Rechtsklick → Öffnen)*
   - **Linux:** `./start.sh` ausführen

> **Was passiert dabei automatisch?**
> Beim allerersten Start richtet der Starter alles selbstständig ein — unter Windows wird bei Bedarf automatisch ein **portables Python 3.12** lokal in den Ordner entpackt (**funktioniert auch auf Firmen-PCs komplett ohne Admin-Rechte und ohne Windows-Installer!**). Gleichzeitig wird eine **Desktop-Verknüpfung „CAAT Job-Tracker“** (mit dem Katzen-Icon) angelegt, während dein entpackter Ordner (inkl. `chrome_extension/`) genau dort bleibt, wo du ihn entpackt hast. Danach **öffnet sich dein Browser von selbst** unter `http://127.0.0.1:8000`.
> *Wichtig:* Lass das kleine schwarze Startfenster einfach im Hintergrund offen, solange du den Job-Tracker nutzt.

Beim ersten Start siehst du die **Schnellstart-Checkliste**:

![Erster Start mit Schnellstart-Checkliste und leerem Dashboard](docs/screenshots/01_first_run_dashboard.png)

---

### Schritt 2: Kostenlosen Gemini API-Key holen & eintragen 

Der Job-Scout und das KI-Anschreiben nutzen Google Gemini. Das kostenlose Kontingent reicht für die tägliche Jobsuche völlig aus — du brauchst **keine Kreditkarte**.

1. Öffne **[Google AI Studio (aistudio.google.com/apikey)](https://aistudio.google.com/apikey)** und melde dich mit deinem normalen Google-Konto an.
2. Klicke auf **„Create API key“** *(API-Schlüssel erstellen)* und kopiere den angezeigten Schlüssel (beginnt mit `AIza...`).
3. Klicke im Job-Tracker auf **Einstellungen** → Tab **„🔑 API-Keys & Pfade“** (`http://127.0.0.1:8000/settings#keys`).
4. Füge den Schlüssel in das oberste Feld **„Gemini API-Key“** ein *(mit dem **👁-Symbol** kannst du prüfen, dass keine Leerzeichen davor/dahinter stehen; das zweite Feld „Pro“ kannst du einfach leer lassen)*.
5. Klicke auf **„Speichern“** und danach auf **„Gemini-Key testen“** — erscheint **`✓ Gemini verbunden`**, bist du startklar!

![Einstellungen: Tab API-Keys und Pfade mit Diagnose-Pills](docs/screenshots/02_settings_api_keys.png)

---

### Schritt 3: Profil & branchenübergreifenden Master-CV einrichten *(1-Klick-Import & Vorschau)*

Wechsle in den Tab **„Profil & CV“** (`http://127.0.0.1:8000/settings#profile`):

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/03_settings_profile_uploads.png" alt="Einstellungen: Persönliches Profil & Stammdaten"/></td>
    <td width="50%"><img src="docs/screenshots/03b_settings_cv_builder.png" alt="Einstellungen: Branchenübergreifender Master-CV Baukasten"/></td>
  </tr>
</table>

Du hast zwei komfortable Wege, deinen Lebenslauf einzurichten:

1. **Option A (Empfohlen) — Master-CV Baukasten (branchenübergreifend + 1-Klick-Import):**
   - **Branchen-Vorlage (Preset) wählen:** *Allgemein / Büro & Verwaltung*, *Pflege, Gesundheit & Soziales*, *Handwerk, Technik & Logistik*, *IT, Software & Engineering* oder *Kreativ, Medien & Marketing*. Überschriften, Beispieltexte und optionale Felder (z. B. Führerschein vs. GitHub) passen sich automatisch an; leere Blöcke werden im fertigen Lebenslauf komplett ausgeblendet.
   - **1-Klick-Import (PDF oder DOCX):** Klicke im Master-CV Baukasten auf **„Lebenslauf importieren“**. Deine Datei wird lokal ausgelesen, vor dem KI-Import per **PiiVault pseudonymisiert** und direkt in übersichtliche Stationen-Karten (*Berufserfahrung*, *Aus- & Weiterbildung*, *Projekte/Engagement*, *Zertifikate*) übertragen. Bestehende Kontaktdaten bleiben unberührt; du prüfst alles vor dem Speichern.
   - **Sofortige Vorschau & PDF-Export:** Klicke auf **„Master-CV Vorschau / PDF“** — ist `pdflatex` installiert, wird direkt das fertige LaTeX-PDF geöffnet; auf Rechnern ohne LaTeX (z. B. Windows-Tester) öffnet sich eine druckoptimierte **A4-HTML-Vorschau** mit **„Als PDF drucken / speichern“**.
2. **Option B — Eigenen Lebenslauf (PDF) unverändert nutzen (Hybrid-Modus):**
   - Klicke in der Box **„Dokumenten-Modus & Unterlagen-Uploads“** bei **Eigener Lebenslauf (PDF)** auf **Hochladen**. Dein PDF bleibt unverändert; CAAT erzeugt pro Stelle nur das passende Anschreiben.
   - **Automatische branchenübergreifende Skill-Erkennung:** Per Klick auf **„Skills erkennen“** liest CAAT automatisch alle für deine Branche relevanten Fachkenntnisse aus deinem Lebenslauf und deinen Wunschrollen aus und lernt nach jedem Job-Scout-Durchlauf fehlende Fach-Skills dazu.
3. Optional kannst du auch dein **Zeugnis (PDF)** oder ein **Bewerbungsfoto (JPG/PNG)** hochladen. Danach unten rechts auf **„Profil & CV speichern“** klicken.

#### Formatierungs-Hilfe für die Profil-Felder

| Feld | Empfohlenes Format / Beispiel | Tipp |
|---|---|---|
| **Vollständiger Name** | `Max Mustermann` | Absender im Anschreiben |
| **Vorname / Nachname** | `Max` / `Mustermann` | Für getrennte Formularfelder |
| **Bewerbungs-E-Mail** | `max.mustermann+jobs@example.com` | Gern mit `+jobs`-Zusatz (siehe Schritt 6) |
| **Telefonnummer** | `+49 170 1234567` | Am besten mit `+49` statt führender `0` |
| **Straße, PLZ, Stadt** | `Musterstraße 1`, `10115`, `Berlin` | Einzeln eintragen für Formular-Autofill |
| **Ausbildung / Studium** | `B.Sc. Informatik` *(oder z. B. `Kauffrau für Büromanagement`)* | Wird im Anschreiben & Scout berücksichtigt |
| **Wochenstunden (Zahl)** | `16` *(oder `30` / `40` — reine Zahl)* | Berechnet den passenden Gehalts-Vorschlag |
| **Verfügbarkeit (Text)** | `20 Wochenstunden, ab sofort` | Freitext für Anschreiben & Portale |
| **Fachkenntnisse & Skills** | `DATEV, Buchhaltung, MS Excel` *oder* `Python, SQL, FastAPI` | Kommagetrennt — wird durch **✨ Skills erkennen** automatisch befüllt |
| **Kurz-Bio für KI-Tailoring** | `2–3 Sätze über deine Stärken und bisherigen Schwerpunkte.` | Sorgt für authentische, persönliche Anschreiben |

---

## Schritt 4: Job-Scout & deutschlandweite Jobbörsen anpassen

Wechsle in den Tab **„Job-Scout & Portale“** (`http://127.0.0.1:8000/settings#scout`).

Die wichtigsten deutschlandweiten Portale (StepStone, XING, Arbeitnow, Stellenwerk, StudentJob) sind bereits vorkonfiguriert:

![Einstellungen: Tab Job-Scout und deutschlandweite Portale](docs/screenshots/04_settings_scout_portals.png)

- Passe **Mindest-Stundenlohn**, **Standort-Fokus** (z. B. `Deutschlandweit`, `Hamburg`, `München` oder `Remote`), **Gesuchte Zielrollen** (z. B. deine Wunschberufe) und **Ausschluss-Bereiche** an.
- Klicke auf **„Portale passend zu Position & Standort wählen“** — die KI wählt automatisch die Top 5–7 Portale für deine Rolle und Region aus und setzt passende Abruf-Limits je nach Priorität.
- Klicke auf **„Scout-Konfiguration speichern“**.
- Zurück auf dem Dashboard einfach oben auf **„Job-Scout starten“** klicken — nach wenigen Momenten füllt sich deine Liste mit passenden Stellen, Eignungs-Scores und Skill-Badges!

---

## Schritt 5: Chrome Ausfüllhilfe (Extension) laden *(in 30 Sekunden)*

Die Chrome-Extension liegt bereits fertig entpackt im Ordner **`chrome_extension/`**:

1. Öffne in Google Chrome die Adresse **`chrome://extensions`**.
2. Schalte oben rechts den Schalter **„Entwicklermodus“** ein.
3. Klicke oben links auf **„Entpackte Erweiterung laden“** und wähle den Ordner **`chrome_extension`** aus deinem entpackten Job-Tracker-Ordner aus.

**So nutzt du sie beim Bewerben:**
- Klicke im Dashboard bei einer Stelle auf **✨ Unterlagen & Bewerben** → **🚀 Im Browser bewerben**.
- Drücke auf der Bewerbungsseite **`Alt + Shift + F`** und dann:
  - **`F`** — Formularfelder + Lebenslauf & Zeugnis automatisch ausfüllen
  - **`E`** — E-Mail-Bewerbung direkt vorbereiten
  - **`C`** — Anschreiben-Text kopieren
  - **`M`** — Stelle im Tracker als **„Beworben“** abhaken

---

## Schritt 6 (Optional): Automatischer Mail-Sync

Der Mail-Sync erkennt Antworten auf deine Bewerbungen (Einladungen, Rückfragen, Absagen) automatisch:

![Einstellungen: Tab Mail-Sync mit IMAP-Konfiguration](docs/screenshots/05_settings_mail_sync.png)

1. **Plus-Adressen-Trick (Gmail / Fastmail / Proton):** Nutze beim Bewerben `deinname+jobs@example.com` (landet trotzdem normal in deinem Postfach, aber der Mail-Sync ignoriert dadurch alle privaten Mails).
2. **App-Passwort erstellen:** Bei Gmail (mit aktiver 2-Faktor-Anmeldung) unter *Google-Konto → Sicherheit → App-Passwörter* ein Passwort für „Job-Tracker“ erstellen.
3. Unter **`/settings#mail`** eintragen (`imap.gmail.com`, Port `993`, deine E-Mail, App-Passwort), speichern und auf **„Mail-Verbindung testen“** klicken.

---

## Häufige Fragen & Hilfe

- **Windows zeigt beim Start „Der Computer wurde durch Windows geschützt“:** Klicke auf **„Weitere Informationen“** → **„Trotzdem ausführen“** (die Meldung erscheint bei jeder unsignierten `.bat`-Datei).
- **Mac zeigt „Kann nicht geöffnet werden, da der Entwickler nicht verifiziert ist“:** Rechtsklick auf `Job-Tracker starten.command` → **„Öffnen“** → nochmal **„Öffnen“** bestätigen.
- **Kein PDF-Anschreiben, sondern Klartext?** Ohne lokales LaTeX speichert der Tracker dein Anschreiben direkt als kopierbaren Klartext (Button *„Anschreiben kopieren“* — ideal für E-Mails und Bewerbungsportale) und nutzt deinen hochgeladenen Lebenslauf unverändert als PDF.

<details>
<summary><strong>Für Fortgeschrittene & Entwickler (Docker Compose inkl. Voll-LaTeX, Git & Bundle-Build)</strong></summary>

### Start mit Docker Compose *(inkl. vorinstalliertem `pdflatex` für Voll-LaTeX-PDFs)*

```bash
git clone <REPO-URL>
cd job-tracker
docker compose up --build
```
Persistente Verzeichnisse: `./data` (SQLite-DB, `.env`, `profile.json`, `sources_config.json`, `skills_catalog.json`), `./uploads`, `./output`.

### Fertiges Beta-Tester-ZIP bauen *(ohne `.git`, Tests oder persönliche Daten)*

```bash
python3 scripts/build_release_bundle.py
# -> dist/Job-Tracker-Beta.zip (enthält 1-Klick-Starter + entpackte chrome_extension/)
```

</details>
