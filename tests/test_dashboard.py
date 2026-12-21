import importlib.util
import json
import unittest
from unittest.mock import patch

WEB = all(importlib.util.find_spec(m) for m in ("fastapi", "httpx", "multipart"))


@unittest.skipUnless(WEB, "Install requirements-web.txt for web tests")
class DashboardTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        from dashboard import app

        self.client = TestClient(
            app, base_url="http://localhost", headers={"X-Audit-Client": "dashboard"}
        )
        self.addCleanup(self.client.close)

    def test_demo(self):
        result = self.client.get("/api/sample").json()
        self.assertEqual(len(result["events"]), 439)
        self.assertEqual(result["events"][0]["via_type"], "service")
        files = result["files"]
        self.assertEqual(set(files), {"report.txt", "findings.jsonl", "scorecard.json"})
        self.assertEqual(len(files["findings.jsonl"].splitlines()), 12)
        self.assertEqual(
            json.loads(files["scorecard.json"])["baselines"]["detector"], "persistent"
        )

    def test_local_without_log(self):
        from demo import DATA

        response = self.client.post(
            "/api/audit",
            data={"mode": "local"},
            files={"records": ("records.jsonl", (DATA / "records.jsonl").read_bytes())},
        )
        self.assertEqual(response.status_code, 200, response.text[:150])
        self.assertEqual(response.json()["events"], [])

    def test_reject_unsafe_requests(self):
        for header in (
            {"Origin": "https://example.org"},
            {"Host": "example.org"},
            {"X-Audit-Client": ""},
        ):
            self.assertEqual(
                self.client.post("/api/audit", headers=header).status_code, 403
            )
        with patch("dashboard.audit.main") as run:
            response = self.client.post(
                "/api/audit",
                data={"mode": "load", "key": "dummy"},
                files={"records": ("records.jsonl", b"{}")},
            )
            self.assertEqual(response.status_code, 400)
            run.assert_not_called()

    def test_scan_redacts_credentials(self):
        with patch(
            "dashboard.audit.main", side_effect=ValueError("failed dummy")
        ) as run:
            response = self.client.post(
                "/api/audit",
                data={
                    "mode": "scan",
                    "host": "example.svc.test.pinecone.io",
                    "key": "dummy",
                },
            )
            self.assertEqual(response.status_code, 400)
            self.assertNotIn("dummy", response.text)
            self.assertIn("scan", run.call_args.args[0])
            self.assertNotIn("dummy", run.call_args.args[0])
