"""Boundary cases for the denominators and thresholds in docs/CATALOG.md."""

import unittest
from datetime import date

from audit import run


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
