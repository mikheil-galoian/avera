"""The local review screen must show exactly what the engine decides."""

from __future__ import annotations

import http.client
import json
import shutil
import tempfile
import threading
import unittest
from unittest.mock import patch
from pathlib import Path

from avera.classify.verdicts import ALL_VERDICTS
from avera.web.server import MAX_BODY_BYTES, ReviewServer, find_projects

ROOT = Path(__file__).resolve().parents[1]
CASE = ROOT / "benchmark" / "cases" / "toolz-f0831e7"


class WebUiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ReviewServer(find_projects(ROOT / "fixtures"), "general")
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def call(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(conn.close)
        conn.request(method, path, body, headers or {})
        response = conn.getresponse()
        return response, response.read()

    def check(self, baseline, current):
        body = json.dumps({"baseline": baseline, "current": current})
        response, data = self.call("POST", "/api/check", body, {"Content-Type": "application/json"})
        return response.status, json.loads(data)

    def test_static_files(self):
        for path, kind in (("/", "text/html"), ("/app.js", "text/javascript"), ("/app.css", "text/css")):
            with self.subTest(path=path):
                response, data = self.call("GET", path)
                self.assertEqual(response.status, 200)
                self.assertTrue(response.getheader("Content-Type").startswith(kind))
                self.assertIn("default-src 'none'", response.getheader("Content-Security-Policy"))
                self.assertTrue(data)

    def test_every_verdict_has_plain_wording(self):
        script = self.call("GET", "/app.js")[1].decode()
        for verdict in ALL_VERDICTS:
            with self.subTest(verdict=verdict):
                self.assertIn(f'case "{verdict}"', script)

    def test_verdicts_match_expected_outcomes(self):
        expected = {
            "bms-fast-charge": ("block", "confirmed_regression"),
            "bms-insufficient-evidence": ("review", "insufficient_evidence"),
            "bms-preexisting-failure": ("pass", "preexisting_failure"),
            "bms-successful-change": ("pass", "successful_change"),
        }
        listed = {p["name"]: p for p in json.loads(self.call("GET", "/api/projects")[1])}
        self.assertEqual(set(listed), set(find_projects(ROOT / "fixtures")))
        self.assertFalse([p for p in listed.values() if "error" in p])
        for name, (gate, verdict) in expected.items():
            with self.subTest(name=name):
                self.assertEqual((listed[name]["gate"], listed[name]["verdict"]), (gate, verdict))

    def test_project_detail_has_signals(self):
        response, data = self.call("GET", "/api/projects/bms-fast-charge")
        review = json.loads(data)
        self.assertEqual(response.status, 200)
        self.assertEqual(len(review["signals"]), 8)
        self.assertEqual(review["report"]["introduced_failures"][0]["test_id"], "BMS-SIL-FASTCHARGE-01")

    def explain(self, review):
        return self.call("POST", "/api/explain", json.dumps({"id": review["explanation_id"]}),
                         {"Content-Type": "application/json"})

    @patch("avera.web.explanation._select")
    def test_explanation_uses_snapshot_and_only_new_violations(self, select):
        review = json.loads(self.call("GET", "/api/projects/bms-mixed-results")[1])
        select.assert_not_called()
        select.return_value = {"lead": 0, "evidence": 0, "next": 0}
        response, data = self.explain(review)
        self.assertEqual(response.status, 200)
        self.assertIn("blocked", json.loads(data)["text"])
        facts = select.call_args.args[0]["evidence"]
        self.assertFalse(any("BMS-REQ-205" in line for line in facts))
        self.assertTrue(any("BMS-REQ-112" in line for line in facts))

    @patch("avera.web.explanation._select")
    def test_invalid_or_offline_model_cannot_override_report(self, select):
        review = json.loads(self.call("GET", "/api/projects/bms-fast-charge")[1])
        self.assertEqual(self.explain({"explanation_id": "unknown"})[0].status, 404)
        select.assert_not_called()
        for bad in (-1, 999, True, "approve release", None):
            select.return_value = {"lead": 0, "evidence": bad, "next": 0}
            self.assertEqual(self.explain(review)[0].status, 502)
        select.return_value = {"lead": 0, "evidence": 0, "next": 0, "gate": "pass"}
        self.assertEqual(self.explain(review)[0].status, 502)
        select.side_effect = ConnectionRefusedError()
        self.assertEqual(self.explain(review)[0].status, 503)
        self.assertEqual(json.loads(self.call("GET", "/api/projects/bms-fast-charge")[1])["gate"], "block")

    @patch("avera.web.explanation._select")
    def test_report_parity_after_explanation(self, select):
        path = "/api/projects/bms-fast-charge"
        def snapshot():
            review = json.loads(self.call("GET", path)[1])
            token = review.pop("explanation_id")
            return review, token

        before, token = snapshot()
        select.side_effect = [{"lead": 0, "evidence": 0, "next": 0}, {}, ConnectionRefusedError()]
        for expected in (200, 502, 503):
            self.assertEqual(self.explain({"explanation_id": token})[0].status, expected)
            self.assertEqual(snapshot()[0], before)

    def test_only_listed_projects_are_served(self):
        for name in ("..", "%2e%2e%2fsrc", "nope", "bms-fast-charge%2f.."):
            with self.subTest(name=name):
                self.assertEqual(self.call("GET", f"/api/projects/{name}")[0].status, 404)

    def test_junit_check_matches_benchmark(self):
        expected = json.loads((CASE / "case.json").read_text())["expected"]
        status, review = self.check((CASE / "baseline.xml").read_text(), (CASE / "current.xml").read_text())
        self.assertEqual(status, 200)
        self.assertEqual(review["gate"], expected["gate_status"])
        self.assertEqual(review["report"]["verdict"], expected["verdict"])
        self.assertEqual(
            [t["test_id"] for t in review["report"]["introduced_failures"]], expected["introduced_failures"]
        )

    def test_unusable_files_are_refused(self):
        good = (CASE / "baseline.xml").read_text()
        cases = {
            "not xml": "hello",
            "no tests": "<testsuites/>",
            "doctype": '<!DOCTYPE a [<!ENTITY b "c">]><testsuite/>',
            "empty": "",
        }
        for label, bad in cases.items():
            with self.subTest(label=label):
                status, data = self.check(good, bad)
                self.assertEqual(status, 422)
                self.assertIn('"after"', data["error"])
                self.assertNotIn("/", data["error"])

    def test_foreign_requests_are_refused(self):
        self.assertEqual(self.call("GET", "/api/projects", headers={"Host": "evil.example"})[0].status, 403)
        self.assertEqual(self.call("POST", "/api/check", "{}", {"Content-Type": "text/plain"})[0].status, 415)
        json_type = {"Content-Type": "application/json"}
        self.assertEqual(self.call("POST", "/api/check", "[]", json_type)[0].status, 400)
        huge = {**json_type, "Content-Length": str(MAX_BODY_BYTES + 1)}
        self.assertEqual(self.call("POST", "/api/check", "", huge)[0].status, 413)

    def test_find_projects(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(find_projects(Path(tmp)), {})
        self.assertEqual(list(find_projects(ROOT / "fixtures" / "bms-fast-charge")), ["bms-fast-charge"])

    def test_broken_pack_does_not_hide_the_others(self):
        with tempfile.TemporaryDirectory() as tmp:
            broken = Path(tmp) / "broken"
            shutil.copytree(ROOT / "fixtures" / "bms-fast-charge", broken)
            (broken / "baseline_results.json").write_text("{", encoding="utf-8")
            self.server.projects["broken"] = broken
            self.addCleanup(self.server.projects.pop, "broken")
            listed = {p["name"]: p for p in json.loads(self.call("GET", "/api/projects")[1])}
            self.assertIn("error", listed["broken"])
            self.assertEqual(listed["bms-fast-charge"]["gate"], "block")
            self.assertEqual(self.call("GET", "/api/projects/broken")[0].status, 422)


if __name__ == "__main__":
    unittest.main()
