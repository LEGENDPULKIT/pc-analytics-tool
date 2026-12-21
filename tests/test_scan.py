import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import audit
from pc_analytics.loader import read
from pc_analytics.scan import scan, align_events


class ScanTests(unittest.TestCase):
    def test_sample_scan_replays_stored_subset(self):
        base = Path(__file__).resolve().parents[1]
        stored = {}
        for row in read(base / "sample/records.jsonl", "records", {}):
            if any(row["v"]):
                stored.setdefault("saved-" + row["c"], {})[row["id"]] = {
                    "embedding": row["v"],
                    **row["m"],
                }

        def server(path, body=None):
            if path == "/namespaces":
                return {
                    "namespaces": [
                        {"name": n, "record_count": len(records)}
                        for n, records in stored.items()
                    ]
                }
            docs = stored[path.split("/")[2]]
            if path.endswith("/list"):
                return {"documents": [{"_id": k} for k in docs]}
            if path.endswith("/fetch"):
                return {"documents": {k: docs[k] for k in body["ids"]}}
            self.fail("Unexpected endpoint")

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("pc_analytics.scan.api", side_effect=server),
        ):
            audit.main(
                [
                    "--mode",
                    "scan",
                    "--prefix",
                    "saved",
                    "--log",
                    str(base / "sample/events.jsonl"),
                    "--as-of",
                    "2026-03-10",
                    "--out",
                    tmp,
                ]
            )
            s = json.loads((Path(tmp) / "scorecard.json").read_text())
            issues = [
                json.loads(line)
                for line in (Path(tmp) / "findings.jsonl").read_text().splitlines()
            ]
            self.assertEqual(s["source"]["fetched_records"], 98)
            self.assertEqual(len(issues), 8)
            self.assertFalse(any(f["check"] == "zero_vector" for f in issues))

    def test_document_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "docs.json"
            p.write_text(
                json.dumps(
                    {
                        "namespace": "blue",
                        "documents": {
                            "b": {"embedding": [1, 2], "expiresAt": "2030-02-01"}
                        },
                    }
                )
            )
            record = read(p, "records", {})[0]
            self.assertEqual(
                (record["id"], record["c"], record["m"]["expires_at"]),
                ("b", "blue", "2030-02-01"),
            )

    @patch("audit.snapshot", side_effect=AssertionError("Unexpected upload path"))
    @patch("pc_analytics.scan.api")
    def test_read_only_scan(self, api, upload):
        api.side_effect = [
            {
                "namespaces": [{"name": "run-one", "record_count": "2"}],
                "pagination": {"next": "more+"},
            },
            {
                "namespaces": [
                    {"name": "run-empty", "record_count": "0"},
                    {"name": "skip"},
                ]
            },
            {
                "documents": [{"_id": "a"}],
                "pagination": {"next": "next"},
                "usage": {"read_units": 1},
            },
            {"documents": {"a": {"vec": [5, 3]}}, "usage": {"read_units": 1}},
            {"documents": [{"_id": "b"}], "usage": {"read_units": 1}},
            {"documents": {"b": {"vec": [5, 3]}}, "usage": {"read_units": 1}},
            {"documents": [], "usage": {"read_units": 1}},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            audit.main(
                [
                    "--mode",
                    "scan",
                    "--prefix",
                    "run",
                    "--vector-field",
                    "vec",
                    "--out",
                    tmp,
                ]
            )
            s = json.loads((Path(tmp) / "scorecard.json").read_text())
            f = json.loads((Path(tmp) / "findings.jsonl").read_text())
        self.assertEqual(s["source"]["counts"], {"one": 2, "empty": 0})
        self.assertEqual(s["source"]["reported_list_ru"], 3)
        self.assertEqual(s["source"]["reported_fetch_ru"], 2)
        self.assertIsNone(s["collections"]["one"]["metrics"]["no_reads"]["value"])
        self.assertEqual(f["check"], "duplicate_vector")
        self.assertEqual(api.call_args_list[4].args[1]["pagination_token"], "next")
        self.assertIn("more%2B", api.call_args_list[1].args[0])
        for call in api.call_args_list:
            self.assertTrue(
                call.args[0].split("?")[0]
                in [
                    "/namespaces",
                    "/namespaces/run-one/documents/list",
                    "/namespaces/run-one/documents/fetch",
                    "/namespaces/run-empty/documents/list",
                ]
            )
        upload.assert_not_called()

    @patch("pc_analytics.scan.api")
    def test_vector_and_default(self, api):
        api.side_effect = [
            {"namespaces": [{"name": "", "record_count": 1}]},
            {"vectors": [{"id": "a+b"}]},
            {
                "vectors": {"a+b": {"values": [1, 2], "metadata": {"doc": "v"}}},
                "usage": {"readUnits": 2},
            },
        ]
        results, source = scan("vector")
        self.assertEqual(results[0]["c"], "default")
        self.assertEqual(results[0]["m"]["doc"], "v")
        self.assertEqual(source["reported_fetch_ru"], 2)
        self.assertIn("a%2Bb", api.call_args.args[0])

    @patch("pc_analytics.scan.api")
    def test_refuse_incomplete_scan(self, api):
        for records in [[], [{"_id": "a"}]]:
            api.side_effect = [
                {"namespaces": [{"name": "a", "record_count": 2}]},
                {"documents": records},
                {"documents": {}},
            ]
            with self.assertRaises(RuntimeError):
                scan()

    def test_log_alignment(self):
        events = [{"c": "prefix-invoices"}, {"c": "invoices"}, {"c": "old"}]
        align_events(events, {"invoices": "prefix-invoices"}, {"old": "invoices"})
        self.assertEqual({e["c"] for e in events}, {"invoices"})
        with self.assertRaises(ValueError):
            align_events(events, {"new": "new"}, {})

    def test_unseen_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            data = base / "different.tsv"
            data.write_text(
                "document\tgroup\tx\ty\texpires_at\n99\tBlue\t1\t2\t2020-02-01\n"
            )
            log = base / "different.json"
            log.write_text(
                json.dumps(
                    {
                        "queries": [
                            {
                                "who": {"name": "mary"},
                                "ts": 1700000000,
                                "method": "lookup",
                                "table": "Blue",
                                "count": 4,
                            }
                        ]
                    }
                )
            )
            mapping = base / "mapping.json"
            mapping.write_text(
                json.dumps(
                    {
                        "records": {"id": "document", "collection": "group"},
                        "vector_columns": ["x", "y"],
                        "events": {
                            "actor": "who.name",
                            "collection": "table",
                            "records_returned": "count",
                        },
                        "operations": {"lookup": "query"},
                    }
                )
            )
            with patch(
                "pc_analytics.loader.api", side_effect=AssertionError("network")
            ):
                audit.main(
                    [
                        "--records",
                        str(data),
                        "--log",
                        str(log),
                        "--map",
                        str(mapping),
                        "--out",
                        tmp,
                    ]
                )
            score = json.loads((base / "scorecard.json").read_text())
            self.assertEqual(
                score["collections"]["Blue"]["metrics"]["no_reads"]["count"], 1
            )
            self.assertEqual(score["actor_risk"][0]["actor"], "principal:mary")
            self.assertEqual(
                json.loads((base / "findings.jsonl").read_text())["check"], "expired"
            )

    def test_json_csv_vectors(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "r.csv"
            file.write_text('id,embedding\na,"1,2,3"\nb,2 3 4\n')
            self.assertEqual(read(file, "records", {})[1]["v"], [2, 3, 4])
