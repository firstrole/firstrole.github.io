import json, os, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent.parent))
import fetch_jobs as f


class Tests(unittest.TestCase):
    def test_classify(self):
        for t in ["Machine Learning Intern", "Intern-Technical Artist", "Associate Product Manager Intern", "Recruiter Intern"]:
            self.assertEqual(f.classify(t), "Internship", t)
        for t in ["Graduate Engineer Trainee", "Management Trainee", "Software Engineer, New Grad", "Fresher - Sales"]:
            self.assertEqual(f.classify(t), "Fresher", t)
        for t in ["Internal Auditor", "International Sales", "Internship Program Manager", "Senior Engineer", "Manager, Graduate Program"]:
            self.assertIsNone(f.classify(t), t)
        self.assertEqual(f.classify("Designer", "Intern"), "Internship")

    def test_location(self):
        self.assertTrue(f.location_ok("Bengaluru, India", ["India"]))
        self.assertTrue(f.location_ok("Remote", ["India"]))
        self.assertFalse(f.location_ok("Indiana, US", ["India"]))
        self.assertFalse(f.location_ok("Remote - US", ["India"]))

    def test_readers(self):
        lv = list(f.lever([{"id": "1", "text": "Intern", "createdAt": 1700000000000, "hostedUrl": "https://x",
                            "categories": {"allLocations": ["Noida", "Pune"], "commitment": "Intern"}}]))[0]
        self.assertEqual(lv[2], "Noida; Pune")
        ab = list(f.ashby({"jobs": [{"id": "1", "title": "A", "location": "Pune", "secondaryLocations": [{"location": "Delhi"}],
                                     "jobUrl": "https://x", "isListed": True}, {"id": "2", "title": "B", "jobUrl": "", "isListed": False}]}))
        self.assertEqual((len(ab), ab[0][2]), (1, "Pune; Delhi"))

    def test_alert_flow(self):
        root = Path(tempfile.mkdtemp()); (root / "docs").mkdir()
        (root / "config.json").write_text(json.dumps({"locations": ["India"], "companies": [
            {"name": "Acme", "portal": "greenhouse", "id": "acme"}]}))
        ids, sent, fail = [1], [], {"portal": False, "email": False}

        class SMTP:
            def __init__(self, *a, **k):
                if fail["email"]: raise OSError
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def login(self, *a): pass
            def send_message(self, msg, to_addrs): sent.append((msg, to_addrs)); return {}

        def fake(url):
            if fail["portal"]: raise OSError
            return {"jobs": [{"id": i, "title": f"Intern <{i}>", "location": {"name": "Pune, India"},
                              "absolute_url": f"https://x/{i}", "first_published": None} for i in ids]}
        listed = lambda: len(json.loads((root / "docs/jobs.json").read_text())["jobs"])
        env = {"EMAIL_ADDRESS": "me@example.com", "EMAIL_APP_PASSWORD": "p",
               "ALERT_EMAILS": "a@example.com, b@example.com"}
        with patch.object(f, "http_json", fake), patch.dict(os.environ, env), patch.object(f.smtplib, "SMTP_SSL", SMTP):
            f.run(root); self.assertEqual((len(sent), listed()), (0, 1))      # first read is quiet
            ids.append(2); f.run(root); self.assertEqual(len(sent), 1)        # new job alerts
            msg, to = sent[0]
            self.assertEqual(to, ["a@example.com", "b@example.com"])
            self.assertNotIn("a@example.com", msg.as_string())                # addresses stay private
            self.assertEqual(msg["Subject"], "Intern <2> at Acme")
            self.assertIn("Intern &lt;2&gt;", msg.get_body(("html",)).get_content())
            f.run(root); self.assertEqual(len(sent), 1)                       # never twice
            fail["portal"] = True; f.run(root); self.assertEqual(listed(), 2) # outage keeps jobs
            fail["portal"] = False
            ids.append(3); fail["email"] = True; f.run(root); self.assertEqual(len(sent), 1)
            fail["email"] = False; f.run(root); self.assertEqual(len(sent), 2)  # retried
            ids.remove(1); f.run(root); self.assertEqual(listed(), 2)         # closed job removed


    def test_only_chosen_companies_alert(self):
        root = Path(tempfile.mkdtemp()); (root / "docs").mkdir()
        cfg = {"locations": [], "alert_companies": ["acme"], "companies": [
            {"name": "Acme", "portal": "greenhouse", "id": "a"}, {"name": "Other", "portal": "greenhouse", "id": "b"}]}
        write = lambda: (root / "config.json").write_text(json.dumps(cfg))
        write(); ids = [1]
        fake = lambda url: {"jobs": [{"id": i, "title": "Intern", "absolute_url": "https://x"} for i in ids]}
        with patch.object(f, "http_json", fake), patch.dict(os.environ, {"EMAIL_ADDRESS": ""}):
            f.run(root); ids.append(2)
            self.assertEqual([j["company"] for j in f.run(root)], ["Acme"])
            self.assertEqual(len(json.loads((root / "docs/jobs.json").read_text())["jobs"]), 4)
            cfg["alert_companies"] = []; write()
            self.assertEqual(f.run(root), [])           # no backlog when switched back on
            ids.append(3); self.assertEqual(len(f.run(root)), 2)


if __name__ == "__main__":
    unittest.main()
