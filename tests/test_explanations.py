import json
import tempfile
import unittest
from pathlib import Path

import audit
from pc_analytics.behavior import analyze
from tests.test_trends import day


class ExplanationTests(unittest.TestCase):
    def test_sample_report_and_scorecard(self):
        sample = Path(__file__).resolve().parents[1] / "sample"
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            audit.main(
                [
                    "--records",
                    str(sample / "records.jsonl"),
                    "--log",
                    str(sample / "events.jsonl"),
                    "--as-of",
                    "2026-03-10",
                    "--out",
                    folder,
                ]
            )
            findings = [
                json.loads(line)
                for line in (out / "findings.jsonl")
                .read_text(encoding="utf8")
                .splitlines()
            ]
            flag = next(f for f in findings if f["check"] == "activity_shift")
            report = " ".join((out / "report.txt").read_text(encoding="utf8").split())
            score = json.loads((out / "scorecard.json").read_text(encoding="utf8"))
            result = next(d for d in score["actor_risk"][0]["days"] if d["flagged"])
            self.assertEqual(result["explanation"], flag["explanation"])
            self.assertEqual(result["score"], 15.1)
            self.assertEqual(
                result["reasons"], flag["observed_value"]["scoring_reasons"]
            )
            for phrase in (
                "sam made 12 requests through search-api",
                "1,200",
                "120 times",
                "02:00",
                "approval to access billing",
                "threshold of 6",
            ):
                self.assertIn(phrase, flag["explanation"])
                self.assertIn(phrase, report)
            self.assertNotIn("self strongest", report)
            self.assertIn("log row 97", report)

    def test_peer_only_and_fractional_timezone(self):
        events = day(1, 4) + [
            dict(e, actor="service:jobs", group="service", via="jobs", hour=2)
            for e in day(2, 80)
        ]
        for e in events[:4]:
            e.update(actor="service:other", group="service")
        alerts = []
        analyze(events, "2026-01-02", lambda *args: alerts.append(args), utc_offset=5.5)
        text = alerts[0][-1]
        for phrase in (
            "Service account jobs",
            "no personal history",
            "peers",
            "UTC+05:30",
        ):
            self.assertIn(phrase, text)

    def test_zero_median_no_ratio_and_multiple_days(self):
        alerts = []
        events = day(1, 4, 0) + day(2, 4, 500) + day(3, 4, 500)
        analyze(events, "2026-01-02", lambda *args: alerts.append(args))
        self.assertEqual(len(alerts), 2)
        for flag in alerts:
            self.assertIn("was 0.", flag[-1])
            self.assertNotIn("times the usual", flag[-1])
