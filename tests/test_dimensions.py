import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import audit
from pc_analytics.dimensions import routed_load


def record(d):
    return dict(c="books", id=str(d), v=list(range(1, d + 1)), m={})


class Dimensions(unittest.TestCase):
    def setUp(self):
        self.indexes = {"production": 4, "pc-audit-d3": 3}
        self.created = []
        self.docs = {}
        self.patcher = patch(
            "pc_analytics.loader.request_json", side_effect=self.server
        )
        self.patcher2 = patch(
            "pc_analytics.dimensions.request_json", side_effect=self.server
        )
        self.patcher.start()
        self.patcher2.start()
        self.addCleanup(self.patcher.stop)
        self.addCleanup(self.patcher2.stop)

    def server(self, host, path, body, version):
        if host == "api.pinecone.io":
            if path == "/indexes":
                if body is None:
                    return {"indexes": [{"name": name} for name in self.indexes]}
                name = body["name"]
                self.assertNotIn(name, self.indexes)
                self.created.append(name)
                self.indexes[name] = body["schema"]["fields"]["embedding"]["dimension"]
                return {}
            name = path.split("/")[-1]
            return dict(
                status={"ready": True},
                host=name + ".svc.example.pinecone.io",
                schema={
                    "fields": {
                        "embedding": {
                            "type": "dense_vector",
                            "dimension": self.indexes[name],
                        }
                    }
                },
            )
        name = host.split(".")[0]
        self.assertNotEqual(name, "production")
        if path == "/describe_index_stats":
            return {"namespaces": {ns: {} for idx, ns in self.docs if idx == name}}
        key = name, path.split("/")[2]
        if path.endswith("/upsert"):
            self.docs[key] = {x["_id"]: x for x in body["documents"]}
            return {"upserted_count": len(self.docs[key])}
        self.assertTrue(path.endswith("/fetch"))
        return {"documents": self.docs[key], "usage": {"read_units": 1}}

    def test_mixed_dimensions_preserved_and_reused(self):
        rows = [record(3), record(8)]
        for prefix in ("one", "two"):
            fetched, source = routed_load(rows, prefix, 1)
            self.assertEqual(fetched, rows)
            self.assertEqual(source["reported_fetch_ru"], 2)
        self.assertEqual(self.created, ["pc-audit-d8"])
        with self.assertRaisesRegex(ValueError, "fresh prefix"):
            routed_load(rows, "one", 1)

    def test_schema_mismatch(self):
        self.indexes["pc-audit-d3"] = 4
        with self.assertRaisesRegex(ValueError, "schema"):
            routed_load([record(8), record(3)], "trial", 1)
        self.assertFalse(self.created or self.docs)

    def test_quota_and_budget_before_creation(self):
        for dims, budget in [([2, 4, 7, 9], 1), ([20001], 1), ([3, 8], 0.0002)]:
            with self.assertRaises(ValueError):
                routed_load([record(d) for d in dims], "trial", budget)
        self.assertFalse(self.created or self.docs)

    def test_cli_mixed_and_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "records.json"
            path.write_text(
                json.dumps(
                    [
                        dict(id=str(i), collection="books", values=v)
                        for i, v in enumerate(([0, 0, 0], [1, 2, 3], [1] * 8))
                    ]
                )
            )
            args = ["--records", str(path), "--out", tmp]
            audit.main(args)
            self.assertIn(
                "Mixed dimensions",
                (Path(tmp) / "report.txt").read_text(encoding="utf8"),
            )
            with self.assertRaisesRegex(ValueError, "Mixed vector dimensions"):
                audit.main(args + ["--mode", "load", "--document-dim", "3"])
            audit.main(args + ["--mode", "load", "--auto-index"])
            s = json.loads((Path(tmp) / "scorecard.json").read_text())
            self.assertEqual(s["source"]["input_dimensions"], {"3": 2, "8": 1})
            self.assertEqual(s["source"]["local_rejects"], 1)
            self.assertEqual(s["source"]["fetched_records"], 2)
