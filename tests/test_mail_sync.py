import email.message
import os
import sqlite3
import tempfile
import unittest

import harness.mail_sync as mail_sync


class TestMailSyncClassification(unittest.TestCase):
    def test_polite_rejection_with_thank_you_classified_as_absage_not_beworben(self):
        subject = "Deine Bewerbung bei Example GmbH"
        body = (
            "Hallo,\n\nvielen Dank für deine Bewerbung als Werkstudent bei uns. "
            "Wir konnten die Stelle leider anderweitig vergeben und wünschen dir "
            "für deinen weiteren beruflichen Weg alles Gute."
        )
        self.assertEqual(mail_sync.classify_deterministic(subject, body), "Absage")

    def test_soft_thank_you_without_receipt_returns_none_for_gemini_fallback(self):
        subject = "Rückmeldung zu deiner Bewerbung"
        body = "Vielen Dank für deine Bewerbung bei uns. Wir melden uns in Kürze mit einer Entscheidung."
        self.assertIsNone(mail_sync.classify_deterministic(subject, body))

    def test_explicit_receipt_confirmation_classified_as_beworben(self):
        subject = "Eingangsbestätigung"
        body = "Vielen Dank, wir haben deine Bewerbung erhalten und prüfen deine Unterlagen."
        self.assertEqual(mail_sync.classify_deterministic(subject, body), "Beworben")

    def test_extract_plain_body_falls_back_to_html(self):
        msg = email.message.EmailMessage()
        msg.add_alternative("<html><body><p>Leider <b>nicht berücksichtigen</b>.</p></body></html>", subtype="html")
        extracted = mail_sync._extract_plain_body(msg)
        self.assertIn("nicht berücksichtigen", extracted)

    def test_update_app_status_ignores_identical_status_and_applies_rejection(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "test.db")
            conn = sqlite3.connect(db_path)
            conn.execute(
                "CREATE TABLE applications (id INTEGER PRIMARY KEY, company TEXT, position TEXT, status TEXT, notes TEXT, job_url TEXT)"
            )
            conn.execute(
                "INSERT INTO applications (id, company, position, status, notes, job_url) VALUES (1, 'Acme', 'Dev', 'APPLIED', 'init', 'https://acme.example')"
            )
            conn.commit()
            conn.close()

            orig_db = mail_sync.DB_PATH
            mail_sync.DB_PATH = db_path
            try:
                self.assertFalse(mail_sync.update_app_status(1, "Beworben", "Wiederholt"))
                self.assertTrue(mail_sync.update_app_status(1, "Absage", "Absage erhalten"))

                conn = sqlite3.connect(db_path)
                status_val = conn.execute("SELECT status FROM applications WHERE id = 1").fetchone()[0]
                conn.close()
                self.assertEqual(status_val, "REJECTED")
            finally:
                mail_sync.DB_PATH = orig_db

    def test_select_imap_mailbox_resolves_custom_folder_and_falls_back_to_inbox(self):
        class _FakeImap:
            def __init__(self, mailboxes):
                self.mailboxes = mailboxes
                self.selected = None

            def select(self, name, readonly=True):
                clean = name.strip('"')
                if clean == "INBOX" or clean in self.mailboxes:
                    self.selected = clean
                    return ("OK", [b"1"])
                return ("NO", [b"not found"])

            def list(self):
                return ("OK", [f'(\\HasNoChildren) "/" "{m}"'.encode() for m in self.mailboxes])

        # Standard leer -> INBOX
        imap_default = _FakeImap(["Jobs"])
        self.assertEqual(mail_sync._select_imap_mailbox(imap_default, ""), "INBOX")

        # Case-insensitiver Match "jobs" -> "Jobs"
        imap_jobs = _FakeImap(["Jobs"])
        self.assertEqual(mail_sync._select_imap_mailbox(imap_jobs, "jobs"), "Jobs")

        # Unterordner-Match "jobs" -> "INBOX/jobs"
        imap_sub = _FakeImap(["INBOX/jobs"])
        self.assertEqual(mail_sync._select_imap_mailbox(imap_sub, "jobs"), "INBOX/jobs")

        # Ordner existiert nicht -> sicherer Fallback auf INBOX
        imap_missing = _FakeImap(["Archive"])
        self.assertEqual(mail_sync._select_imap_mailbox(imap_missing, "jobs"), "INBOX")

    def test_fetch_tracked_apps_orders_id_desc_and_prioritizes_non_terminal(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "test.db")
            conn = sqlite3.connect(db_path)
            conn.execute(
                "CREATE TABLE applications (id INTEGER PRIMARY KEY, company TEXT, position TEXT, status TEXT, notes TEXT, job_url TEXT)"
            )
            # Newer terminal rows (higher IDs) and older non-terminal rows (lower IDs)
            rows = []
            for i in range(1, 6):
                rows.append((i, f"ActiveCo {i}", "Werkstudent", "APPLIED" if i % 2 else "Entwurf", "", ""))
            for i in range(6, 90):
                rows.append((i, f"ClosedCo {i}", "Werkstudent", "REJECTED" if i % 2 else "Zusage", "", ""))
            conn.executemany(
                "INSERT INTO applications (id, company, position, status, notes, job_url) VALUES (?, ?, ?, ?, ?, ?)",
                rows,
            )
            conn.commit()
            conn.close()

            orig_db = mail_sync.DB_PATH
            mail_sync.DB_PATH = db_path
            try:
                fetched = mail_sync.fetch_tracked_apps()
                self.assertEqual(len(fetched), 89)
                # First 5 must be the non-terminal apps ordered by id DESC
                self.assertEqual([a["id"] for a in fetched[:5]], [5, 4, 3, 2, 1])
                # Remaining terminal apps also ordered by id DESC
                self.assertEqual(fetched[5]["id"], 89)
                self.assertEqual(fetched[-1]["id"], 6)
                # Slicing [:80] keeps all non-terminal apps
                top80_ids = {a["id"] for a in fetched[:80]}
                self.assertTrue({1, 2, 3, 4, 5}.issubset(top80_ids))
            finally:
                mail_sync.DB_PATH = orig_db

    def test_match_company_local_scores_position_and_prefers_active_apps(self):
        apps = [
            {"id": 1, "company": "Acme GmbH", "position": "Werkstudent Frontend React", "status": "Absage"},
            {"id": 2, "company": "Acme GmbH", "position": "Werkstudent Data Engineering Python", "status": "Beworben"},
            {"id": 3, "company": "Acme GmbH", "position": "Werkstudent Frontend React", "status": "Beworben"},
            {"id": 4, "company": "OtherCorp", "position": "Werkstudent Data Engineering Python", "status": "Beworben"},
        ]

        # Matches position in subject -> picks id 2 (Data Engineering)
        m_subj = mail_sync.match_company_local(
            "Acme Recruiting <recruiting@example.com>",
            "Einladung: Werkstudent Data Engineering",
            "Wir freuen uns auf das Gespräch.",
            apps,
        )
        self.assertIsNotNone(m_subj)
        self.assertEqual(m_subj["id"], 2)

        # Matches position in body -> picks id 2
        m_body = mail_sync.match_company_local(
            "Acme Recruiting <recruiting@example.com>",
            "Rückmeldung zu Ihrer Bewerbung bei Acme",
            "Vielen Dank für Ihr Interesse an der Position Werkstudent Python.",
            apps,
        )
        self.assertIsNotNone(m_body)
        self.assertEqual(m_body["id"], 2)

        # Same company & same position -> prefers active app (id 3) over rejected app (id 1)
        m_active = mail_sync.match_company_local(
            "Acme Recruiting <recruiting@example.com>",
            "Update zu Ihrer Bewerbung als Frontend React Entwickler",
            "",
            apps,
        )
        self.assertIsNotNone(m_active)
        self.assertEqual(m_active["id"], 3)

        # Position match alone without company match must NOT match OtherCorp
        m_none = mail_sync.match_company_local(
            "jobs@example.com",
            "Werkstudent Data Engineering Python",
            "Data Engineering Python",
            apps,
        )
        self.assertIsNone(m_none)

    def test_update_app_status_allows_beworben_to_followup_and_persists_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "test.db")
            conn = sqlite3.connect(db_path)
            conn.execute(
                "CREATE TABLE applications (id INTEGER PRIMARY KEY, company TEXT, position TEXT, status TEXT, notes TEXT, job_url TEXT)"
            )
            conn.execute(
                "INSERT INTO applications (id, company, position, status, notes, job_url) VALUES (1, 'Acme', 'Dev', 'APPLIED', 'init', 'https://acme.example/job')"
            )
            conn.execute(
                "INSERT INTO applications (id, company, position, status, notes, job_url) VALUES (2, 'Beta', 'Dev', 'FIRST_ROUND', 'init', 'https://beta.example/job')"
            )
            conn.commit()
            conn.close()

            orig_db = mail_sync.DB_PATH
            mail_sync.DB_PATH = db_path
            try:
                followup_link = "https://acme.example/questionnaire?token=abc"
                changed = mail_sync.update_app_status(
                    1,
                    "Follow-Up",
                    "Follow-Up: Nächster Schritt Ihrer Bewerbung",
                    new_job_url=followup_link,
                )
                self.assertTrue(changed)

                conn = sqlite3.connect(db_path)
                row = conn.execute("SELECT status, job_url, notes FROM applications WHERE id = 1").fetchone()
                conn.close()
                self.assertEqual(row[0], "FOLLOW_UP")
                self.assertEqual(row[1], followup_link)
                self.assertIn("Nächster Schritt Ihrer Bewerbung", row[2])

                # Downgrade Follow-Up -> Beworben must be blocked
                self.assertFalse(mail_sync.update_app_status(1, "Beworben", "Late receipt"))

                # Downgrade Erstgespräch -> Follow-Up must be blocked
                self.assertFalse(mail_sync.update_app_status(2, "Follow-Up", "Late form", new_job_url="https://beta.example/form"))
            finally:
                mail_sync.DB_PATH = orig_db

    def test_classify_deterministic_formal_followup_and_domain_interviews(self):
        self.assertEqual(
            mail_sync.classify_deterministic(
                "Nächster Schritt Ihrer Bewerbung",
                "Bitte füllen Sie die Angaben unter https://example.com/form aus.",
            ),
            "Follow-Up",
        )
        self.assertEqual(
            mail_sync.classify_deterministic(
                "Rückfragen zu Ihrer Bewerbung",
                "Wir haben noch kurze Fragen zu Ihrem Profil.",
            ),
            "Follow-Up",
        )
        self.assertEqual(
            mail_sync.classify_deterministic("Einladung zum Fachgespräch", "Wir laden Sie herzlich ein."),
            "Tech-Interview",
        )
        self.assertEqual(
            mail_sync.classify_deterministic("Einladung zum Fachinterview", "Terminabstimmung."),
            "Tech-Interview",
        )
        self.assertEqual(
            mail_sync.classify_deterministic("Einladung zum Probearbeiten", "Wir würden Sie gerne einen Tag kennenlernen."),
            "Tech-Interview",
        )
        self.assertEqual(
            mail_sync.classify_deterministic("Einladung zur Hospitation", "Wir freuen uns auf Ihren Besuch."),
            "Erstgespräch",
        )

    def test_run_privacy_mail_sync_disambiguates_by_body_and_persists_followup_url(self):
        from unittest.mock import patch

        msg = email.message.EmailMessage()
        msg["From"] = "Acme Recruiting <recruiting@example.com>"
        msg["To"] = "applicant+jobs@example.com"
        msg["Subject"] = "Nächster Schritt Ihrer Bewerbung"
        msg["Message-ID"] = "<followup-body-disambig@example.com>"
        msg.set_content(
            "Hallo,\n\nvielen Dank für Ihre Bewerbung als Werkstudent Backend.\n"
            "Bitte füllen Sie den kurzen Fragebogen aus:\n"
            "https://acme.example/fragebogen?token=xyz123\n"
        )
        raw_bytes = msg.as_bytes()
        hdr_bytes = (
            b"From: Acme Recruiting <recruiting@example.com>\r\n"
            b"To: applicant+jobs@example.com\r\n"
            b"Subject: =?utf-8?q?N=C3=A4chster_Schritt_Ihrer_Bewerbung?=\r\n"
            b"Message-ID: <followup-body-disambig@example.com>\r\n\r\n"
        )

        class _FakeImap:
            def select(self, folder, readonly=True):
                return ("OK", [b"1"])

            def uid(self, cmd, *args):
                if cmd == "search":
                    return ("OK", [b"101"])
                if cmd == "fetch" and args[1] != "(BODY.PEEK[])":
                    return ("OK", [(b"1 (UID 101 BODY[HEADER.FIELDS (...)] {100})", hdr_bytes)])
                if cmd == "fetch" and args[1] == "(BODY.PEEK[])":
                    return ("OK", [(b"1 (UID 101 BODY[] {200})", raw_bytes)])
                return ("NO", [])

            def logout(self):
                return ("BYE", [])

        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "test.db")
            seen_path = os.path.join(tmp, "seen_mails.json")
            conn = sqlite3.connect(db_path)
            conn.execute(
                "CREATE TABLE applications (id INTEGER PRIMARY KEY, company TEXT, position TEXT, status TEXT, notes TEXT, job_url TEXT)"
            )
            conn.execute(
                "INSERT INTO applications (id, company, position, status, notes, job_url) VALUES (1, 'Acme GmbH', 'Werkstudent Frontend', 'APPLIED', '', 'https://acme.example/fe')"
            )
            conn.execute(
                "INSERT INTO applications (id, company, position, status, notes, job_url) VALUES (2, 'Acme GmbH', 'Werkstudent Backend', 'APPLIED', '', 'https://acme.example/be')"
            )
            conn.commit()
            conn.close()

            orig_db = mail_sync.DB_PATH
            orig_seen = mail_sync.SEEN_MAILS_PATH
            mail_sync.DB_PATH = db_path
            mail_sync.SEEN_MAILS_PATH = seen_path
            try:
                with patch.object(mail_sync, "load_mail_bridge", return_value=None), \
                     patch.object(mail_sync, "_connect_direct_imap", return_value=_FakeImap()), \
                     patch.dict(os.environ, {"IMAP_HOST": "imap.example", "IMAP_USER": "u", "IMAP_PASSWORD": "p"}):
                    res = mail_sync.run_privacy_mail_sync(limit_per_account=10)

                self.assertEqual(res["updated_count"], 1)
                self.assertEqual(res["updates"][0]["app_id"], 2)
                self.assertEqual(res["updates"][0]["new_status"], "Follow-Up")

                conn = sqlite3.connect(db_path)
                row1 = conn.execute("SELECT status, job_url FROM applications WHERE id = 1").fetchone()
                row2 = conn.execute("SELECT status, job_url FROM applications WHERE id = 2").fetchone()
                conn.close()
                self.assertEqual(row1[0], "APPLIED")
                self.assertEqual(row1[1], "https://acme.example/fe")
                self.assertEqual(row2[0], "FOLLOW_UP")
                self.assertEqual(row2[1], "https://acme.example/fragebogen?token=xyz123")
            finally:
                mail_sync.DB_PATH = orig_db
                mail_sync.SEEN_MAILS_PATH = orig_seen

    def test_classify_with_gemini_prioritizes_non_terminal_and_scrubs_pii(self):
        from unittest.mock import patch

        apps = [
            {"id": i, "company": f"ClosedCo {i}", "position": "Dev", "status": "REJECTED"}
            for i in range(1, 86)
        ] + [
            {"id": 999, "company": "ActiveCo", "position": "Werkstudent", "status": "APPLIED"}
        ]
        captured = {}

        def _fake_generate_json(prompt, schema, **kwargs):
            captured["prompt"] = prompt
            return mail_sync.MailClassification(
                matched_app_id=999,
                new_status="Follow-Up",
                summary="Rückmeldung für Max Mustermann erhalten",
                followup_url="https://active.example/form",
            )

        with tempfile.TemporaryDirectory() as tmp:
            prof_path = os.path.join(tmp, "profile.json")
            with open(prof_path, "w", encoding="utf-8") as f:
                f.write('{"name": "Max Mustermann", "email": "max.mustermann@example.com"}')

            with patch.object(mail_sync, "has_llm_configured", return_value=True), \
                 patch.object(mail_sync, "get_profile_path", return_value=prof_path), \
                 patch.object(mail_sync, "generate_json", side_effect=_fake_generate_json):
                res = mail_sync.classify_with_gemini(
                    "Rückmeldung für Max Mustermann",
                    "Bitte melden Sie sich bei max.mustermann@example.com",
                    apps,
                )

        self.assertIsNotNone(res)
        self.assertEqual(res.matched_app_id, 999)
        self.assertIn("ID 999: ActiveCo", captured["prompt"])
        self.assertNotIn("Max Mustermann", captured["prompt"])
        self.assertNotIn("max.mustermann@example.com", captured["prompt"])
        self.assertIn("Max Mustermann", res.summary)


if __name__ == "__main__":
    unittest.main()
