import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import database as db
import main
from harness.matcher import (
    analyze_application,
    extract_skills,
    is_agency_posting,
    pre_filter_job,
)


class TestMatcherAndScoring(unittest.TestCase):
    def test_extract_skills_disambiguates_substrings_and_contexts(self):
        # JavaScript must not trigger Java; B.Sc. / C1/C2 / example.net must not trigger C or C#
        skills = extract_skills(
            "B.Sc. Student mit C1/C2 Englisch, Erfahrung in JavaScript, FastAPI, SQL und Docker (portal.example.net)."
        )
        self.assertIn("JavaScript", skills)
        self.assertIn("FastAPI", skills)
        self.assertIn("SQL", skills)
        self.assertIn("Docker", skills)
        self.assertNotIn("Java", skills)
        self.assertNotIn("C", skills)
        self.assertNotIn("C#", skills)

    def test_extract_skills_detects_c_and_r_with_valid_context(self):
        c_skills = extract_skills("Systemprogrammierung in C und Python unter Linux (POSIX).")
        self.assertIn("C", c_skills)
        self.assertIn("Python", c_skills)
        self.assertIn("Linux", c_skills)

        r_skills = extract_skills("Statistische Datenanalyse mit Python, R und SQL.")
        self.assertIn("R", r_skills)
        self.assertNotIn("R", extract_skills("Werkstudent (m/w/d) in der Abteilung R in Berlin"))

    def test_agency_detection_flags_recruiters_not_engineering_firms(self):
        self.assertTrue(is_agency_posting("Hays AG", "Werkstudent Python"))
        self.assertTrue(is_agency_posting("univativ GmbH", "Werkstudent IT-Support"))
        self.assertTrue(is_agency_posting("Academic Work Germany GmbH", "Working Student Data"))
        self.assertTrue(is_agency_posting("StudentJob Berlin", "Nachhilfelehrer"))
        self.assertTrue(
            is_agency_posting(
                "TechPartner GmbH",
                "Werkstudent Backend",
                notes="Wir suchen im Auftrag unseres Kunden einen Entwickler.",
            )
        )

        self.assertFalse(is_agency_posting("Dr.-Ing. Käser Consulting GmbH", "Werkstudent ISMS-Beratung"))
        self.assertFalse(is_agency_posting("Pliant GmbH", "Working Student AI & Python"))
        self.assertFalse(is_agency_posting("LANIAKEA solutions", "Applied ML Engineer"))

    def test_pre_filter_rejects_false_alarms_and_keeps_student_tech_jobs(self):
        ok, reason = pre_filter_job("Initiativbewerbung Software Engineering (m/w/d)")
        self.assertFalse(ok)
        self.assertIn("Initiativ", reason)

        ok, reason = pre_filter_job("Senior Principal Cloud Architect (m/w/d)")
        self.assertFalse(ok)
        self.assertIn("Senior", reason)

        ok, reason = pre_filter_job("Pflegefachkraft (m/w/d) in Teilzeit")
        self.assertFalse(ok)

        ok, reason = pre_filter_job("Quality Assurance Rater - German (DE)")
        self.assertFalse(ok)

        ok, reason = pre_filter_job("Ausbildung zum Fachinformatiker Systemintegration (m/w/d)")
        self.assertFalse(ok)

        ok, reason = pre_filter_job("Werkstudent Softwareentwicklung Python & FastAPI (m/w/d)")
        self.assertTrue(ok)
        self.assertIsNone(reason)

        # Senior keyword combined with explicit Werkstudent title should still pass
        ok, reason = pre_filter_job("Werkstudent zur Unterstützung des Senior Data Teams (m/w/d)")
        self.assertTrue(ok)

    def test_pre_filter_rejects_non_it_engineering_but_allows_hybrid_it_titles(self):
        rejected_titles = [
            "Werkstudent Verfahrenstechnik (m/w/d)",
            "Werkstudent Elektrotechnik (m/w/d)",
            "Werkstudent Maschinenbau / Anlagenbau (m/w/d)",
            "Praktikum Automatisierungstechnik & Leittechnik",
            "Werkstudent Prozessleittechnik (m/w/d)",
            "Werkstudent Bauingenieurwesen (m/w/d)",
            "Werkstudent Energietechnik / Versorgungstechnik",
            "Werkstudent Mechatronik (m/w/d)",
            "Werkstudent Anlagenbau mit Softwarekenntnissen (m/w/d)",
            "Werkstudent Produktentwicklung Maschinenbau (m/w/d)",
            "Werkstudent Verfahrensentwicklung Verfahrenstechnik (m/w/d)",
            "Werkstudent Hardwareentwicklung Elektrotechnik (m/w/d)",
        ]
        for title in rejected_titles:
            ok, reason = pre_filter_job(title)
            self.assertFalse(ok, f"Expected pre-filter rejection for: {title}")
            self.assertIsNotNone(reason)

        hybrid_it_titles = [
            "Werkstudent Softwareentwicklung Elektrotechnik (m/w/d)",
            "Werkstudent Web-Entwicklung & Mechatronik (m/w/d)",
            "Werkstudent Python / Automatisierungstechnik (m/w/d)",
            "Werkstudent Informatik & Mechatronik (m/w/d)",
            "Working Student Data Analytics Energietechnik (m/w/d)",
            "Werkstudent Embedded Systems Elektrotechnik (m/w/d)",
        ]
        for title in hybrid_it_titles:
            ok, reason = pre_filter_job(title)
            self.assertTrue(ok, f"Expected hybrid IT title to pass pre-filter: {title} ({reason})")
            self.assertIsNone(reason)

        # Explicit target_roles opt-in still allows the matching discipline
        ok, reason = pre_filter_job(
            "Werkstudent Elektrotechnik (m/w/d)",
            target_roles="Werkstudent Elektrotechnik",
        )
        self.assertTrue(ok)
        self.assertIsNone(reason)

    def test_analyze_application_scores_and_penalizes_agencies(self):
        own = {"Python", "SQL", "FastAPI", "Linux", "Git"}
        direct = analyze_application(
            company="Acme AI GmbH",
            position="Werkstudent Backend Python & FastAPI",
            job_type="IT-Werkstudent",
            hourly_wage=20.0,
            location="Berlin",
            notes="Stack: Python, FastAPI, SQL, Docker, AWS",
            candidate_skills=own,
        )
        agency = analyze_application(
            company="Hays AG",
            position="Werkstudent Backend Python & FastAPI",
            job_type="IT-Werkstudent",
            hourly_wage=20.0,
            location="Berlin",
            notes="Stack: Python, FastAPI, SQL, Docker, AWS",
            candidate_skills=own,
        )
        self.assertEqual(direct["match_tier"], "top")
        self.assertFalse(direct["is_agency"])
        self.assertTrue(agency["is_agency"])
        self.assertGreaterEqual(direct["match_score"] - agency["match_score"], 15)
        self.assertIn("Python", direct["matched_skills"])
        self.assertIn("Docker", direct["extra_skills"])

    def test_dynamic_skills_catalog_supports_non_it_domains(self):
        import os
        import tempfile
        from unittest.mock import patch
        from harness import matcher, skill_discovery

        with tempfile.TemporaryDirectory() as tmp:
            cat_path = os.path.join(tmp, "skills_catalog.json")
            with patch.object(skill_discovery, "get_skills_catalog_path", lambda: cat_path), \
                 patch.object(matcher, "get_state_file", lambda fn: os.path.join(tmp, fn)):
                state = {"catalog": {}, "candidate_skills": []}
                added = skill_discovery._merge_entries(
                    state,
                    [
                        skill_discovery.SkillEntry(name="DATEV", aliases=["datev", "datev unternehmen online"]),
                        skill_discovery.SkillEntry(name="Lohnbuchhaltung", aliases=["lohnbuchhaltung", "entgeltabrechnung"]),
                    ],
                    candidate_skills=["DATEV"],
                )
                self.assertEqual(added, 2)
                skill_discovery.save_dynamic_skills_state(state)

                res = matcher.analyze_application(
                    company="Musterkanzlei GmbH",
                    position="Sachbearbeitung Buchhaltung",
                    job_type="Sonstige",
                    hourly_wage=20.0,
                    location="Berlin",
                    notes="Kenntnisse in DATEV und Entgeltabrechnung erforderlich.",
                )
                self.assertIn("DATEV", res["matched_skills"])
                self.assertIn("Lohnbuchhaltung", res["extra_skills"])


class TestDashboardIntegration(unittest.TestCase):
    def test_dashboard_and_api_expose_badges_and_deprioritize_agencies(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "test.db"
            engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
            TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
            db.Base.metadata.create_all(bind=engine)

            s = TestingSession()
            # Insert direct company first (lower ID), then agency (higher ID)
            s.add(
                db.Application(
                    company="DirectTech GmbH",
                    position="Werkstudent Python & SQL",
                    job_type=db.JobType.IT_STUDENT,
                    hourly_wage=19.0,
                    location="Berlin",
                    notes="Python, FastAPI, Docker",
                )
            )
            s.add(
                db.Application(
                    company="Hays Recruiting",
                    position="Werkstudent IT",
                    job_type=db.JobType.IT_STUDENT,
                    hourly_wage=18.0,
                    location="Berlin",
                    notes="Vermittlung",
                )
            )
            s.commit()
            s.close()

            def override_get_db():
                sess = TestingSession()
                try:
                    yield sess
                finally:
                    sess.close()

            main.app.dependency_overrides[db.get_db] = override_get_db
            try:
                client = TestClient(main.app)
                api_res = client.get("/api/applications")
                self.assertEqual(api_res.status_code, 200)
                payload = api_res.json()
                by_comp = {row["company"]: row for row in payload}
                self.assertFalse(by_comp["DirectTech GmbH"]["is_agency"])
                self.assertTrue(by_comp["Hays Recruiting"]["is_agency"])
                self.assertGreater(
                    by_comp["DirectTech GmbH"]["match_score"],
                    by_comp["Hays Recruiting"]["match_score"],
                )
                self.assertIn("Python", by_comp["DirectTech GmbH"]["matched_skills"])
                self.assertIn("Basis", by_comp["DirectTech GmbH"]["score_breakdown"])

                html_res = client.get("/")
                self.assertEqual(html_res.status_code, 200)
                html = html_res.text
                # DirectTech should appear BEFORE Hays in rendered HTML despite lower ID
                self.assertLess(html.index("DirectTech GmbH"), html.index("Hays Recruiting"))
                self.assertIn("Vermittler", html)
                self.assertIn('class="badge-skill matched"', html)
                self.assertIn(">Python<", html)
                self.assertIn("Follow-Up", html)
            finally:
                main.app.dependency_overrides.clear()
                engine.dispose()

    def test_applied_plus_green_highlight_hides_tailor_and_followup_mail_sync(self):
        from harness import mail_sync
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "test_fu.db"
            engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
            TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
            db.Base.metadata.create_all(bind=engine)

            s = TestingSession()
            a1 = db.Application(
                company="Arbeitnow Test GmbH",
                position="Werkstudent Python",
                status=db.ApplicationStatus.DRAFT,
                job_url="https://www.arbeitnow.com/jobs/old-listing",
            )
            a2 = db.Application(
                company="AppliedTech GmbH",
                position="Werkstudent FastAPI",
                status=db.ApplicationStatus.APPLIED,
                job_url="https://example.org/applied",
            )
            s.add_all([a1, a2])
            s.commit()
            app1_id = a1.id
            s.close()

            # 1. Verify Follow-Up deterministic classification, URL extraction, and DB update
            body = "Hi Max, please complete your application here: https://join.com/apply/follow-up-12345"
            self.assertEqual(mail_sync.classify_deterministic("Complete your application", body), "Follow-Up")
            self.assertEqual(
                mail_sync.classify_deterministic(
                    "Navaris - Deine Bewerbung",
                    "Leider muss ich Dir mitteilen, dass wir Deine Bewerbung nicht für die engere Auswahl berücksichtigen können.",
                ),
                "Absage",
            )
            f_url = mail_sync.extract_followup_url(body)
            self.assertEqual(f_url, "https://join.com/apply/follow-up-12345")

            with patch.object(mail_sync, "DB_PATH", str(db_path)):
                updated = mail_sync.update_app_status(app1_id, "Follow-Up", "2-Phasen Formular", new_job_url=f_url)
                self.assertTrue(updated)

            # 2. Verify Dashboard renders is-applied-plus on Applied row without Tailor button
            def override_get_db():
                sess = TestingSession()
                try:
                    yield sess
                finally:
                    sess.close()

            main.app.dependency_overrides[db.get_db] = override_get_db
            try:
                client = TestClient(main.app)
                html = client.get("/").text
                self.assertIn("https://join.com/apply/follow-up-12345", html)
                self.assertIn("is-applied-plus", html)
                # AppliedTech row must not have openTailorPreview, Draft/Follow-Up row must
                applied_idx = html.index("AppliedTech GmbH")
                next_row_idx = html.find("</tr>", applied_idx)
                self.assertNotIn("openTailorPreview", html[applied_idx:next_row_idx])

                # 3. Settings page & API + mail-draft endpoint
                self.assertEqual(client.get("/settings").status_code, 200)
                s_res = client.get("/api/settings")
                self.assertEqual(s_res.status_code, 200)
                self.assertIn("diagnostics", s_res.json())

                md_res = client.post(
                    f"/api/applications/{app1_id}/mail-draft",
                    json={"to": "jobs@arbeitnow-test.example"},
                )
                self.assertEqual(md_res.status_code, 200)
                md_json = md_res.json()
                self.assertEqual(md_json["to"], "jobs@arbeitnow-test.example")
                self.assertTrue(md_json["mailto_url"].startswith("mailto:jobs%40arbeitnow-test.example"))
            finally:
                main.app.dependency_overrides.clear()
                engine.dispose()


if __name__ == "__main__":
    unittest.main()
