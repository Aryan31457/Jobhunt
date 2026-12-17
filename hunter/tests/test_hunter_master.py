import contextlib
import http.client
import json
import sqlite3
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

HUNTER_DIR = Path(__file__).resolve().parent.parent
if str(HUNTER_DIR) not in sys.path:
    sys.path.insert(0, str(HUNTER_DIR))

import config_loader
import contacts
import jobs
import leads
import linkedin_outreach
import outreach
import pipeline
import rate_limiter
import resume_customizer
import scheduler
import setup_resume
import tracker
import web_app


class TestHunterMasterSuite(unittest.TestCase):
    def test_existing_db_migrated_and_intact(self):
        tracker.init_db()
        stats = tracker.get_stats()
        self.assertIn("jobs_scraped", stats)
        self.assertIn("total_contacts", stats)
        with sqlite3.connect(tracker.DB_PATH) as con:
            cols = {row[1] for row in con.execute("PRAGMA table_info(jobs)").fetchall()}
        self.assertIn("description", cols)
        self.assertIn("tailored_resume_path", cols)

    def test_tracker_contacts_jobs_and_cleanup_temp_db(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            db_p = str(td / "hunter.db")
            tr_csv = td / "job_tracker.csv"
            ct_csv = td / "company_contacts.csv"
            ct_json = td / "company_contacts.json"
            with patch.object(tracker, "DB_PATH", db_p), \
                 patch.object(tracker, "TRACKER_PATH", tr_csv), \
                 patch.object(tracker, "CONTACTS_CSV_PATH", ct_csv), \
                 patch.object(tracker, "CONTACTS_JSON_PATH", ct_json):
                tracker.init_db()
                jid = tracker.save_job(
                    "Acme", "Python Engineer", "Bangalore", "https://example.com/j/1", "LinkedIn",
                    fitness_score=85, description="Python FastAPI Docker microservices",
                )
                self.assertGreater(jid, 0)
                with contextlib.closing(sqlite3.connect(db_p)) as con:
                    con.execute(
                        "INSERT INTO jobs (scraped_on, company, title, url, source) VALUES ('2025-01-01', 'OldCo', 'Old Role', 'https://example.com/old', 'Indeed')"
                    )
                    con.commit()
                deleted = tracker.delete_old_jobs(older_than_days=7)
                self.assertEqual(deleted["jobs"], 1)
                self.assertEqual(len(tracker.get_jobs()), 1)

                cid = tracker.save_contact(
                    company="Acme", name="Priya Sharma", email="priya@acme.com",
                    phone="+91-9876543210", linkedin_url="https://www.linkedin.com/in/priya/",
                    position="Technical Recruiter", category="HR",
                )
                self.assertGreater(cid, 0)
                tracker.update_contact_outreach(cid, "Connection Sent", message_used="Hi Priya", dm_sent=True)
                rows = tracker.get_contacts(company="Acme")
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["phone"], "+91-9876543210")
                self.assertEqual(rows[0]["outreach_status"], "Connection Sent")
                self.assertEqual(len(tracker.get_outreach_persons()), 1)
                self.assertTrue(tr_csv.exists())
                self.assertTrue(ct_csv.exists())
                self.assertTrue(ct_json.exists())

    def test_safe_rate_limiter_caps_and_block_detection(self):
        lim = rate_limiter.SafeRateLimiter({
            "enabled": True,
            "min_delay_sec": 0.01,
            "max_delay_sec": 0.02,
            "max_requests_per_platform_run": 2,
            "max_jobs_per_platform_cap": 5,
        })
        self.assertEqual(lim.cap_job_target(25), 5)
        self.assertTrue(lim.before_request("linkedin"))
        self.assertTrue(lim.before_request("linkedin"))
        self.assertFalse(lim.before_request("linkedin"))
        self.assertEqual(rate_limiter.detect_block("https://x.com/authwall", "", 200), "/authwall")
        self.assertEqual(rate_limiter.detect_block("https://x.com", "Too Many Requests", 429), "HTTP 429")
        lim.trip("naukri", "captcha")
        self.assertFalse(lim.can_request("naukri"))

    def test_jobs_fitness_and_senior_filter(self):
        profile = {"skills": ["Python", "FastAPI", "Docker"], "search_strategy": {"keywords": ["Python"], "target_roles": ["Backend Developer"]}}
        search_cfg = {"exclude_senior_titles": True, "max_experience_years": 2, "conflicting_skills": ["php"]}
        self.assertGreaterEqual(jobs.calculate_fitness("Backend Developer Python FastAPI Docker 0-2 years", "swe", profile, search_cfg), 70)
        self.assertEqual(jobs.calculate_fitness("Senior Staff Backend Architect 8+ years", "swe", profile, search_cfg), 0)
        self.assertEqual(jobs.calculate_fitness("PHP Laravel Developer", "swe", profile, search_cfg), 0)

    def test_resume_customizer_generates_ats_pdf_and_docx(self):
        base_text = (
            "Aryan Singh\n"
            "Professional Summary\n"
            "AI Engineer and Backend Developer building scalable systems with 4x SQL speedup.\n"
            "Technical Skills\n"
            "Python, FastAPI, Kafka, Docker, SQL, React\n"
        )
        profile = {
            "name": "Aryan Singh",
            "email": "aryan.singh.root64@gmail.com",
            "phone": "735-155-4661",
            "current_city": "Delhi-NCR",
            "current_role": "Python Developer",
            "total_experience_years": 1.0,
            "skills": ["React", "SQL", "Docker", "FastAPI", "Python", "Kafka"],
        }
        job = {
            "id": 99,
            "job_id": "LIN-99",
            "company": "FinTechX",
            "title": "Python Backend Engineer",
            "description": "Looking for Python, FastAPI, Kafka, Docker, and Kubernetes skills.",
            "tags": "Python, FastAPI",
        }
        self.assertEqual(
            resume_customizer.build_resume_filename("Aryan", "FinTechX", "Python Backend Engineer"),
            "Aryan_FinTechX_Python_Backend_Engineer_resume.pdf",
        )
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            data = resume_customizer.build_tailored_resume_data(job, profile=profile, base_resume_text=base_text)
            self.assertIn("Kubernetes", data["analysis"]["missing_keywords"])
            self.assertIn("Kubernetes", data["added_keywords"])
            self.assertIn("Kubernetes", data["summary"])
            self.assertNotIn("Docker, AWS, Kafka/RabbitMQ, Docker/Kubernetes", data["summary"])
            tex = resume_customizer.render_latex_source(data)
            self.assertIn(r"\documentclass[a4paper,11pt]{article}", tex)
            self.assertIn("FinTechX", tex)
            self.assertIn("Kubernetes", tex)
            pdf_p = resume_customizer.write_ats_pdf(td / "Aryan_FinTechX_Python_Backend_Engineer_resume.pdf", data)
            self.assertTrue(pdf_p.exists())
            self.assertTrue(pdf_p.read_bytes().startswith(b"%PDF-1.4"))
            extracted = setup_resume.extract_resume_text(pdf_p)
            self.assertIn("Aryan Singh", extracted)
            self.assertIn("FinTechX", extracted)
            self.assertIn("Kubernetes", extracted)

    def test_contacts_html_phone_email_and_outreach_templates(self):
        html = """
        <html><head><script>var id = 1797099353;</script></head>
        <body>
          <p>Reach HR at <a href="mailto:careers@acme.io">careers@acme.io</a> or +91 98765 43210</p>
          <p>Ignore <a href="mailto:applicantaccessibility@acme.io">applicantaccessibility@acme.io</a></p>
          <p>US Support: +1-800-435-4000 | Ignore logo@2x.png</p>
        </body></html>
        """
        em, ph = contacts.extract_emails_and_phones_from_html(html, company_domain="acme.io")
        self.assertEqual(em, ["careers@acme.io"])
        self.assertEqual(ph, ["+91-9876543210", "+18004354000"])

        cfg = config_loader.load_pipeline_config()["linkedin_outreach"]
        contact = {"company": "Acme", "name": "Priya Sharma", "category": "HR", "job_role": "Backend Engineer", "job_url": "https://example.com/1"}
        prof = {"name": "Alex", "current_role": "Backend Engineer", "total_experience_years": 2, "skills": ["Python", "FastAPI", "Docker"]}
        note = linkedin_outreach.render_message_template(cfg["templates"]["hr_connect_note"], contact, prof, max_chars=280)
        self.assertIn("Priya", note)
        self.assertLessEqual(len(note), 280)

        subj, body = outreach.preview_email("Priya Sharma", "Acme", "hiring_manager", "Backend Engineer")
        self.assertIn("Acme", subj)
        self.assertIn("Hi Priya", body)
        self.assertFalse(outreach._is_outreach_eligible_email("applicantaccessibility@schwab.com"))
        self.assertTrue(outreach._is_outreach_eligible_email("priya.singh@schwab.com"))

        with patch.object(contacts, "extract_from_scraped_jobs", return_value=[{"name": "Priya", "category": "HR"}]) as m_ext, \
             patch.object(linkedin_outreach, "run_outreach", return_value={"connected": 2, "messaged": 0, "previewed": 0, "skipped": 0, "failed": 0}) as m_li:
            res = contacts.extract_and_connect_outreach(target_company="Acme", max_companies=5, connect_linkedin=True, connect_mode="auto")
            m_ext.assert_called_once()
            m_li.assert_called_once_with(mode="auto", action="connect", category="all", company="Acme", limit=None, headless=True)
            self.assertEqual(res["contacts_extracted"], 1)
            self.assertEqual(res["linkedin_connect"]["connected"], 2)

    def test_resume_parser_and_web_dashboard_api(self):
        parsed = setup_resume.parse_resume_locally("Alex Verma\nalex@example.com\n+91 9876543210\nPython FastAPI Docker SQL Bangalore\n2 years of experience")
        self.assertEqual(parsed["name"], "Alex Verma")
        self.assertIn("Python", parsed["skills"])

        server = ThreadingHTTPServer(("127.0.0.1", 0), web_app.HunterHandler)
        port = server.server_address[1]
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            for path in ("/", "/api/overview", "/api/jobs", "/api/contacts", "/api/outreach", "/api/settings"):
                conn.request("GET", path)
                resp = conn.getresponse()
                body = resp.read().decode("utf-8")
                self.assertEqual(resp.status, 200, f"Failed GET {path}")
                if path.startswith("/api/"):
                    json.loads(body)

            conn.request(
                "POST", "/api/outreach/email",
                body=json.dumps({"preview_only": True, "name": "Priya", "company": "Acme", "template": "hr"}),
                headers={"Content-Type": "application/json"},
            )
            resp = conn.getresponse()
            data = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(resp.status, 200)
            self.assertIn("subject", data)
            self.assertIn("body", data)
            conn.close()
        finally:
            server.shutdown()
            server.server_close()

    def test_report_includes_activity_links_and_proof_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            db_p = str(td / "hunter.db")
            tr_csv = td / "job_tracker.csv"
            ct_csv = td / "company_contacts.csv"
            ct_json = td / "company_contacts.json"
            app_dir = td / "applications"
            res_dir = app_dir / "tailored_resumes"
            out_dir = app_dir / "outreach"
            out_dir.mkdir(parents=True, exist_ok=True)
            res_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "Acme_Priya_connect_review.png").write_bytes(b"png")
            (res_dir / "Acme_Python_1.pdf").write_bytes(b"%PDF-1.4")
            with patch.object(tracker, "DB_PATH", db_p), \
                 patch.object(tracker, "TRACKER_PATH", tr_csv), \
                 patch.object(tracker, "CONTACTS_CSV_PATH", ct_csv), \
                 patch.object(tracker, "CONTACTS_JSON_PATH", ct_json), \
                 patch.object(pipeline, "TRACKER_PATH", tr_csv), \
                 patch.object(pipeline, "CONTACTS_CSV_PATH", ct_csv), \
                 patch.object(pipeline, "APPLICATIONS_DIR", app_dir), \
                 patch.object(pipeline, "TAILORED_RESUMES_DIR", res_dir):
                tracker.init_db()
                tracker.save_job("Acme", "Python Engineer", "Delhi", "https://example.com/job/1", "LinkedIn", fitness_score=90, tailored_resume_path=str(res_dir / "Acme_Python_1.pdf"))
                cid = tracker.save_contact(company="Acme", name="Priya", email="priya@acme.com", linkedin_url="https://www.linkedin.com/in/priya/", category="HR")
                tracker.mark_email_sent(cid, message_used="Subject: Test\n\nHello Priya")
                tracker.log("Acme", "Email Sent", "Priya", "Subject: Test", "priya@acme.com")
                txt, htm = pipeline.generate_report({"name": "Alex"}, config_loader.load_pipeline_config(), "all", {})
                self.assertIn("Pipeline Stats:", txt)
                self.assertIn("Jobs Extracted", htm)
                self.assertIn("pipeline_activity_logs.csv", txt)
                atts = pipeline.build_report_attachments()
                self.assertTrue(any(a.endswith("pipeline_activity_logs.csv") for a in atts))
                self.assertTrue(any(a.endswith("outreach_proofs_bundle.zip") for a in atts))

    def test_scheduler_task_definitions(self):
        defs = scheduler.build_task_definitions(("09:30", "17:30"))
        self.assertEqual([d["name"] for d in defs], ["HunterMasterPipeline_0930", "HunterMasterPipeline_1730"])
        self.assertEqual([d["time"] for d in defs], ["09:30", "17:30"])
        self.assertTrue(all("--run-now" in d["arguments"] for d in defs))


if __name__ == "__main__":
    unittest.main()
