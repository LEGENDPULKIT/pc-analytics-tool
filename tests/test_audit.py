import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlparse, parse_qs

import demo
from audit import run
from pc_analytics.loader import snapshot, read


class AuditTests(unittest.TestCase):
    @patch("pc_analytics.loader.api")
    def test_document_index(self, api):
        api.side_effect = [
            {"namespaces": {}},
            {"upserted_count": 1},
            {
                "documents": {
                    "x": {"_id": "x", "embedding": [1, 2, 3, 4], "visibility": "public"}
                },
                "usage": {"read_units": 1},
            },
        ]
        result, meta = snapshot(
            [dict(c="one", id="x", v=[1, 2, 3, 4], m={})], "load", "demo", 100, 4
        )
        self.assertEqual(
            api.call_args_list[1].args,
            (
                "/namespaces/demo-one/documents/upsert",
                {"documents": [{"_id": "x", "embedding": [1, 2, 3, 4]}]},
            ),
        )
        self.assertEqual(result[0]["m"], {"visibility": "public"})
        self.assertEqual(meta["reported_fetch_ru"], 1)

    def test_labels_and_output_contract(self):
        demo.generate()
        records = read(demo.DATA / "records.jsonl", "records", {})
        events = read(demo.DATA / "events.jsonl", "events", {})
        f, s = run(records, events, date(2026, 3, 10))
        self.assertEqual(len(f), 10)
        self.assertEqual(s["actor_risk"][0]["actor"], "user:sam")
        self.assertNotIn("desk@example.org", json.dumps([f, s]))
        self.assertEqual(s["baselines"]["actors"]["user:sam"]["volume"]["median"], 2)
        for item in f:
            self.assertEqual(
                set(item),
                set(
                    "finding_id area check entity_type entity_id observed_value expected_value severity confidence evidence explanation".split()
                ),
            )
            self.assertTrue(0 <= item["confidence"] <= 1)
            self.assertIn(item["severity"], ("low", "medium", "high"))

    def test_cold_start_and_missing_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "log.csv"
            path.write_text(
                "ts,account,method,namespace,actor_type\n2026-01-01T20:00Z,svc,search,c,service\n"
            )
            events = read(path, "events", {"events": {"actor": "account"}}, 5.5)
            _, s = run([dict(c="c", id="a", v=[1], m={})], events, date.today())
            self.assertEqual(s["log_range"], ["2026-01-02"] * 2)
            self.assertIsNone(s["actor_risk"][0]["risk"])
            self.assertEqual(s["actor_risk"][0]["actor"], "service:svc")
            self.assertIsNone(s["collections"]["c"]["metrics"]["expired"]["value"])
            self.assertEqual(s["missing_return_counts"], 1)

    def test_new_actor_peer_comparison_and_changed_workload(self):
        events = []
        for day in range(1, 6):
            for who in ("a", "b", "c") if day < 5 else ("a", "b", "c", "new"):
                for i in range(4):
                    events.append(
                        dict(
                            day=str(day),
                            hour=14,
                            actor="user:" + who,
                            via="app",
                            group="user",
                            n=50 if who != "new" else 1000,
                            op="read",
                            c="x",
                            row=i,
                        )
                    )
        f, s = run([], events, date.today(), "5")
        self.assertEqual([x["entity_id"] for x in f], ["user:new"])
        self.assertIn("peer", f[0]["observed_value"]["components"])
        self.assertNotIn("self", f[0]["observed_value"]["components"])
        self.assertEqual(s["actor_risk"][1]["risk"], 0)

    def test_duplicate_ids_fail_before_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "r.json"
            p.write_text(json.dumps([{"id": "id", "values": [0]}] * 2))
            with self.assertRaises(ValueError):
                read(p, "records", {})

    @patch("pc_analytics.loader.time.sleep")
    @patch("pc_analytics.loader.api")
    def test_mock_round_trip_and_freshness(self, api, sleep):
        state = {}

        def stub(path, body=None):
            if path == "/describe_index_stats":
                return {"dimension": 2, "namespaces": {}}
            if path == "/vectors/upsert":
                state.update({r["id"]: r for r in body["vectors"]})
                return {"upsertedCount": len(body["vectors"])}
            args = parse_qs(urlparse(path).query)
            self.assertEqual(args["namespace"], ["run-test"])
            return dict(
                usage=dict(readUnits=1),
                vectors={}
                if sleep.call_count == 0
                else {
                    k: dict(values=[1, 2], metadata={"server": True})
                    for k in args["ids"]
                },
            )

        api.side_effect = stub
        records = [dict(c="test", id=str(i), v=[1, 1], m={}) for i in range(101)]
        got, meta = snapshot(records, "load", "run", 100)
        self.assertEqual(len(state), 101)
        self.assertTrue(got[0]["m"]["server"])
        self.assertEqual(meta["reported_fetch_ru"], 3)
        self.assertEqual(len(got), 101)

    @patch(
        "pc_analytics.loader.api",
        return_value={"dimension": 2, "namespaces": {"run-test": {}}},
    )
    def test_refuse_existing_namespace(self, api):
        with self.assertRaises(ValueError):
            snapshot([dict(c="test", id="x", v=[1, 2], m={})], "load", "run", 100)
        api.assert_called_once()


if __name__ == "__main__":
    unittest.main()
