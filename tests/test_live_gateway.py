import json
from unittest import TestCase, skipUnless
from unittest.mock import patch
from tests.test_dashboard import WEB


@skipUnless(WEB, "Install requirements-web.txt")
class GatewayTests(TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        from dashboard import app
        from pc_analytics.live_gateway import Gateway

        active = patch("pc_analytics.live_gateway.gateway", Gateway())
        self.gateway = active.start()
        self.addCleanup(active.stop)
        self.client = TestClient(app, base_url="http://127.0.0.1")
        self.addCleanup(self.client.close)
        self.host = "example.svc.test.pinecone.io"
        self.ui = {"X-Audit-Client": "dashboard"}
        self.data = {"app": "books", "host": self.host}
        self.item = {"namespace": "fiction", "vector": [1.234567, 4], "actor": "mira"}
        self.hit = {
            "result": {
                "hits": [
                    {
                        "_id": "private-doc",
                        "_score": 0.8,
                        "fields": {"classification": "secret"},
                    }
                ]
            },
            "usage": {"read_units": 2},
        }

    def enroll(self, files=None):
        result = self.client.post(
            "/api/live/connect", headers=self.ui, data=self.data, files=files
        )
        self.assertEqual(result.status_code, 200, result.text[:50])
        return {
            "Authorization": "Bearer " + result.json()["token"],
            "Api-Key": "private-key",
        }

    def send(self, headers, item=None):
        return self.client.post(
            "/api/v1/search", headers=headers, json=item or self.item
        )

    def test_replay_and_intentional_repeat(self):
        headers = {**self.enroll(), "Idempotency-Key": "run-1.control"}
        with patch("api_query_runner.api", return_value=self.hit) as call:
            self.assertEqual(self.send(headers).status_code, 200)
            self.assertEqual(self.send(headers).status_code, 409)
            self.assertEqual(
                self.send(headers, dict(self.item, actor="other")).status_code, 409
            )
            headers["Idempotency-Key"] = "run-2.control"
            self.assertEqual(self.send(headers).status_code, 200)
            self.assertEqual(call.call_count, 2)
            self.assertEqual(self.gateway.count, 2)

    def test_identity_scoping_and_redaction(self):
        headers = self.enroll()
        with patch("api_query_runner.api", return_value=self.hit) as call:
            response = self.send(headers)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["matches"][0]["id"], "private-doc")
            self.assertEqual(
                call.call_args.args[0], "/namespaces/fiction/documents/search"
            )
            self.assertEqual(response.json()["review"]["identity"], "user:mira")
            self.send(
                headers,
                {
                    "namespace": "fiction",
                    "vector": [2, 3],
                    "filter": {"topic": "private-filter"},
                },
            )
        feed = self.client.get("/api/live")
        self.assertEqual(feed.json()["count"], 2)
        self.assertEqual(feed.json()["entries"][0]["identity"], "service:books")
        graph = self.client.get("/api/live/graph")
        self.assertEqual(
            [e["actor"] for e in graph.json()["events"]], ["user:mira", "service:books"]
        )
        for private in [
            "private-key",
            headers["Authorization"][7:],
            "private-doc",
            "1.234567",
            "private-filter",
        ]:
            self.assertNotIn(private, feed.text + graph.text)

    def test_revoke_and_reject_spoofing(self):
        headers = self.enroll()
        with patch("api_query_runner.api") as api:
            self.assertEqual(self.send({}).status_code, 401)
            self.assertEqual(
                self.send({**headers, "Origin": "https://example.org"}).status_code, 403
            )
            for bad in [
                {"host": "example.org"},
                {"caller": "another"},
                {"_force_failure": True},
                {"vector": []},
                {"top_k": 101},
            ]:
                self.assertEqual(
                    self.send(headers, {**self.item, **bad}).status_code, 400
                )
            self.assertEqual(
                self.client.post("/api/live/connect", data=self.data).status_code, 403
            )
            self.client.post(
                "/api/live/disconnect", headers=self.ui, json={"app": "books"}
            )
            self.assertEqual(self.send(headers).status_code, 401)
            api.assert_not_called()

    def test_failed_search_alerts_without_exposing_upstream_details(self):
        headers = self.enroll()
        with patch(
            "api_query_runner.api", side_effect=RuntimeError("private-key private-doc")
        ):
            for n in range(3):
                response = self.send(headers)
                self.assertEqual(response.status_code, 502)
                self.assertNotIn("private", response.text)
                self.assertIsNone(response.json()["review"]["returned_count"])
            self.assertEqual(
                response.json()["review"]["checks"][0]["check"], "failure_burst"
            )
        self.assertEqual(self.gateway.graph()["events"], [])
        self.client.post("/api/live/disconnect", headers=self.ui, json={"reset": True})
        self.assertEqual(self.gateway.state()["count"], 0)

    def test_behavior_policy_and_broad_search(self):
        policy = {
            "actors": {
                "mira": {"allowed_namespaces": ["other"], "clearance": "internal"}
            }
        }
        history = "\n".join(
            json.dumps(
                dict(
                    timestamp=f"2025-02-{day:02d}T09:00:00Z",
                    actor="books",
                    end_user="mira",
                    operation="query",
                    collection="other",
                    records_returned=2,
                )
            )
            for day in range(1, 15)
        )
        headers = self.enroll(
            {
                "map": ("policy.json", json.dumps(policy)),
                "log": ("events.jsonl", history),
            }
        )
        self.hit["result"]["hits"] *= 50
        with patch("api_query_runner.api", return_value=self.hit):
            review = self.send(headers, {**self.item, "top_k": 50}).json()["review"]
        self.assertTrue(review["risk"]["flagged"])
        self.assertEqual(review["metrics"]["search_ru"], 2)
        self.assertEqual(
            {x["check"] for x in review["checks"]},
            {
                "sensitive_result_access",
                "broad_unfiltered_query",
                "namespace_policy_violation",
                "past_activity_deviation",
                "new_collection",
            },
        )
        self.assertEqual(len(self.gateway.graph()["events"]), 15)
