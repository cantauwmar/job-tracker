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


if __name__ == "__main__":
    unittest.main()
