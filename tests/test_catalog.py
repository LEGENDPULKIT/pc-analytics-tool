"""Boundary cases for the denominators and thresholds in docs/CATALOG.md."""

import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from audit import main, run
from pc_analytics.loader import read


def record(key, vector, **metadata):
    return dict(id=key, c="help", v=vector, m=metadata)


def event(day, collection, volume=1):
    return [
        dict(
            day=f"2026-03-{day:02}",
            hour=8,
            actor="user:jo",
            via="portal",
            group="user",
            c=collection,
            op="query",
            n=0,
            row=i + 1,
        )
        for i in range(volume)
    ]


class CatalogTests(unittest.TestCase):
    def test_float32_rounding_and_normalized_metadata(self):
        records = [
            record("a", [-1e-50], visibility=" Public ", text="a@x.org", expires_at=0),
            record("b", [1, -1e-50]),
            record("c", [1, 0]),
        ]
        findings, score = run(records, [], date(2026, 3, 10))
        self.assertCountEqual(
            [f["check"] for f in findings],
            ["zero_vector", "duplicate_vector", "public_email", "expired"],
        )
        self.assertEqual(
            score["collections"]["help"]["metrics"]["duplicate_vector"]["denominator"],
            2,
        )

    def test_failed_read_is_not_successful_usage(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "log.jsonl"
            path.write_text(
                json.dumps(
                    dict(
                        actor="app",
                        timestamp="2026-03-01",
                        collection="help",
                        operation="query",
                        status=" Failed ",
                    )
                ),
                encoding="utf8",
            )
            events = read(path, "events", {})
        findings, score = run([record("a", [1])], events, date(2026, 3, 10))
        self.assertEqual([f["check"] for f in findings], ["no_reads"])
        self.assertEqual(score["collections"]["help"]["events"], 1)

    @patch("audit.snapshot")
    def test_preflight_only_collection_keeps_all_six_metrics(self, snapshot):
        snapshot.return_value = ([record("a", [1, 2])], {"mode": "load"})
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "records.jsonl"
            path.write_text(
                "\n".join(
                    json.dumps(row)
                    for row in [
                        dict(id="a", collection="help", values=[1, 2]),
                        dict(id="b", collection="empty", values=[0, 0]),
                    ]
                ),
                encoding="utf8",
            )
            main(["--records", str(path), "--mode", "load", "--out", folder])
            score = json.loads((root / "scorecard.json").read_text(encoding="utf8"))
            self.assertEqual(len(snapshot.call_args.args[0]), 1)
            self.assertEqual(
                score["source"]["vector_coverage"], {"vectors": 1, "records": 1}
            )
            metrics = score["collections"]["empty"]["metrics"]
            self.assertEqual(len(metrics), 6)
            self.assertEqual(metrics["zero_vector"]["value"], 100)
            self.assertTrue(
                all(
                    m["value"] is None for k, m in metrics.items() if k != "zero_vector"
                )
            )

    def test_record_denominators(self):
        records = [
            record(
                "c",
                [1, -0.0],
                visibility="public",
                text="a@x.org b@x.org",
                expires_at="2026-03-10T00:10:00+02:00",
            ),
            record(
                "a",
                [1, 0],
                access="private",
                public=True,
                text="a@x.org",
                expiry_date="2026-03-10",
            ),
            record(
                "b",
                [1, 0],
                visibility="unknown",
                public=True,
                text="a@x.org",
                expires_at="invalid",
            ),
            record("zero", [-0.0, 0]),
        ]
        findings, score = run(records, [], date(2026, 3, 10))
        metrics = score["collections"]["help"]["metrics"]
        for name, count, denominator, value in [
            ("public_email", 1, 2, 50),
            ("expired", 1, 2, 50),
            ("zero_vector", 1, 4, 25),
            ("duplicate_vector", 2, 3, 66.667),
        ]:
            m = metrics[name]
            self.assertEqual(
                (m["count"], m["denominator"], m["value"]), (count, denominator, value)
            )
        self.assertEqual(
            [f["observed_value"] for f in findings if f["check"] == "duplicate_vector"],
            ["a", "a"],
        )

    def test_no_log_no_collection_events_and_zero_results(self):
        for events, expected, flag in [
            ([], None, False),
            (event(1, "elsewhere"), 0, True),
            (event(1, "help"), 1, False),
        ]:
            findings, score = run([record("a", [1])], events, date(2026, 3, 10))
            self.assertEqual(
                score["collections"]["help"]["metrics"]["no_reads"]["value"], expected
            )
            self.assertEqual(any(f["check"] == "no_reads" for f in findings), flag)

    def test_one_alert_shared_by_two_collections(self):
        events = event(1, "help") + event(2, "help", 40) + event(2, "archive")
        findings, score = run([], events, date(2026, 3, 10))
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["check"], "activity_shift")
        for c in ("help", "archive"):
            m = score["collections"][c]["metrics"]["activity_shift"]
            self.assertEqual((m["count"], m["denominator"], m["value"]), (1, 1, 100))
