---
description: Verbindliche Datenschutz- & Pseudonymisierungsregel für alle externen API-/LLM-Aufrufe im Projekt
alwaysApply: true
---

# Pflichtregel: Strikte Pseudonymisierung vor jedem externen API-/LLM-Aufruf

1. **Keine Nutzerdaten im Klartext an externe APIs:** Personenbezogene Daten (PII) aus `harness/profile.json`, hochgeladenen Dokumenten (CV, Zeugnisse, Notenspiegel), Bewerbungsnotizen, E-Mails oder Formularinhalten dürfen **niemals im Klartext** an externe LLM- oder Drittanbieter-APIs (z. B. Gemini) gesendet werden.
2. **Pflichteinsatz von `PiiVault`:** Jeder Prompt bzw. jede Payload, die an eine externe KI-API gesendet wird, **muss** zuvor über `PiiVault(profile).scrub(...)` aus `harness/privacy_guard.py` pseudonymisiert werden. Die Rückwandlung erfolgt ausschließlich lokal nach Erhalt der Antwort über `vault.unscrub(...)`.
3. **Geltungsbereich:** Diese Regel gilt ausnahmslos für alle bestehenden und zukünftigen Module (u. a. `harness/scout.py`, `harness/tailor.py`, `harness/mail_sync.py`, `harness/cv_builder.py`, `harness/question_answerer.py`, `harness/portal_discovery.py` sowie alle neuen Endpunkte in `main.py`).
4. **Testpflicht:** Jedes neue LLM-Feature muss einen Unit-Test enthalten, der verifiziert, dass im gesendeten Prompt keine Klartext-PII (Name, E-Mail, Telefon, Adresse) enthalten ist und Platzhalter lokal wieder sauber aufgelöst werden.
