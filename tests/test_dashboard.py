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

    def search(self, files=None, **fields):
        data = dict(
            host="example.svc.test.pinecone.io",
            key="mock-credential",
            namespace="alpha",
            actor="ann",
            vector="[1,2,3]",
        )
        response = self.client.post("/api/query", data={**data, **fields}, files=files)
        self.assertNotIn("mock-credential", response.text)
        return response

    def test_direct_search(self):
        reply = {
            "result": {
                "hits": [
                    {
                        "_id": "p1",
                        "_score": 0.975,
                        "fields": {"classification": "secret"},
                    }
                ]
            },
            "usage": {"read_units": 4},
        }
        policy = {
            "actors": {"ann": {"clearance": "internal", "allowed_namespaces": ["beta"]}}
        }
        log = b'{"timestamp":"2025-01-01","actor":"svc","end_user":"ann","operation":"query","collection":"beta"}'
        with patch("api_query_runner.api", return_value=reply) as api:
            result = self.search(
                top_k="60",
                files={
                    "map": ("policy.json", json.dumps(policy)),
                    "log": ("activity.jsonl", log),
                },
            ).json()
            self.assertEqual(
                api.call_args.args[0], "/namespaces/alpha/documents/search"
            )
            self.assertEqual(api.call_args.args[1]["score_by"][0]["values"], [1, 2, 3])
        self.assertEqual(result["hits"][0]["score"], 0.975)
        self.assertEqual(result["review"]["metrics"]["search_ru"], 4)
        self.assertEqual(result["graph"]["events"][-1]["actor"], "user:ann")
        self.assertTrue(
            {
                "sensitive_result_access",
                "broad_unfiltered_query",
                "new_collection",
                "namespace_policy_violation",
            }
            <= {c["check"] for c in result["review"]["checks"]}
        )

    def test_stored_search(self):
        with patch(
            "api_query_runner.api",
            side_effect=[
                {
                    "documents": {"doc": {"embedding": [0.1, 0.2]}},
                    "usage": {"readUnits": 1},
                },
                {"result": {"hits": []}},
            ],
        ) as api:
            d = self.search(
                vector="", record_id="doc", top_k="50", filter='{"genre":"art"}'
            ).json()
            self.assertEqual(api.call_count, 2)
            self.assertEqual(api.call_args.args[1]["filter"], {"genre": "art"})
        self.assertEqual(d["review"]["metrics"]["fetch_ru"], 1)
        self.assertIsNone(d["review"]["metrics"]["search_ru"])
        self.assertEqual(d["review"]["checks"], [])
        self.assertEqual(d["event"]["records_returned"], 0)

    def test_session_failures(self):
        prior = []
        with patch(
            "api_query_runner.api",
            side_effect=RuntimeError("mock-credential was rejected"),
        ):
            for _ in range(3):
                d = self.search(session=json.dumps(prior)).json()
                prior.append(d["event"])
                self.assertIsNone(d["event"]["records_returned"])
                self.assertFalse(d["graph"]["events"])
        self.assertEqual(d["review"]["checks"][-1]["check"], "failure_burst")

    def test_reject_bad_queries_before_network(self):
        with patch("pc_analytics.loader.request_json") as api:
            for fields in [
                {"host": "example.com"},
                {"vector": "[true]"},
                {"vector": "[]"},
                {"top_k": "101"},
                {"filter": "[]"},
                {"record_id": "doc"},
            ]:
                self.assertEqual(self.search(**fields).status_code, 400)
            api.assert_not_called()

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
