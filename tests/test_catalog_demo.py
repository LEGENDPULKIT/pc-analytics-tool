import re
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest import TestCase, skipUnless
from unittest.mock import patch
from tests.test_dashboard import WEB


@skipUnless(WEB, "Install requirements-web.txt")
class DemoTests(TestCase):
    def test_overlapping_submit_refresh_and_new_run(self):
        from examples.catalog_demo import create_app
        from fastapi.testclient import TestClient

        origin = "http://127.0.0.1:8768"
        app = create_app("fiction", "test-token")
        entered, release = Event(), Event()
        ids = []

        def fake(*args, **kwargs):
            ids.append(kwargs["request_id"])
            entered.set()
            assert release.wait(5)
            return {"matches": [{"id": "demo"}], "review": {"checks": []}}

        with (
            TestClient(app, base_url=origin, headers={"Origin": origin}) as client,
            patch("examples.catalog_demo.search", side_effect=fake),
        ):

            def form():
                return {
                    "batch": re.search(
                        'name="batch" value="(.*?)"', client.get("/").text
                    )[1],
                    "scenario": "all",
                    "key": "test-key",
                }

            data = form()
            with ThreadPoolExecutor(1) as pool:
                pending = pool.submit(client.post, "/run", data=data)
                try:
                    self.assertTrue(entered.wait(5))
                    self.assertIn(
                        "Already running", client.post("/run", data=data).text
                    )
                finally:
                    release.set()
                response = pending.result()
            self.assertEqual(response.history[0].status_code, 303)
            self.assertEqual(client.get(response.url).text, response.text)
            self.assertEqual(client.post("/run", data=data).text, response.text)
            self.assertEqual(len(ids), 4)
            self.assertEqual(len(set(ids)), 4)
            client.post("/run", data=dict(form(), scenario="control"))
            self.assertEqual(len(set(ids)), 5)
