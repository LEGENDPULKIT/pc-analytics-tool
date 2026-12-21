import unittest

from pc_analytics.behavior import analyze
from tests.test_trends import day


class PersistenceTests(unittest.TestCase):
    def evaluate(self, series, method="persistent", history=14, typical=16):
        events = [e for d in range(1, history + 1) for e in day(d, typical)]
        events.extend(e for args in series for e in day(*args))
        findings = []
        _, actors = analyze(
            events[::-1], "2026-01-15", lambda *x: findings.append(x), method
        )
        return actors[0]["days"], findings

    def test_level_shift_and_reset(self):
        series = [(15, 28), (16, 29), (17, 28)]
        self.assertFalse(self.evaluate(series, "adaptive")[1])
        days, flags = self.evaluate(series)
        self.assertEqual([d["flagged"] for d in days], [False, False, True])
        self.assertEqual(len(flags), 1)
        self.assertEqual(flags[0][4]["persistence_score"], 6.5)
        self.assertIn("Persistent volume", flags[0][-1])
        self.assertIn("2026-01-15", flags[0][-1])
        extended, _ = self.evaluate(series + [(18, 16), (19, 28), (20, 28)])
        self.assertEqual(extended[:3], days)
        self.assertFalse(any(d["persistence_score"] for d in extended[3:]))

    def test_response_size_and_incomplete_measurements(self):
        rows = [(15, 16, 8), (16, 16, 8), (17, 16, 8)]
        days, _ = self.evaluate(rows)
        self.assertIn("per_request", days[-1]["reasons"][0])
        self.assertEqual(
            self.evaluate(rows[:2] + [(17, 16, None)])[0][-1]["persistence_score"], 0
        )
        self.assertTrue(
            self.evaluate([(d, 28, None) for d in (15, 16, 17)])[0][-1]["flagged"]
        )

    def test_gaps_noise_and_short_history(self):
        for series, history, typical in [
            ([(15, 28), (16, 28), (18, 28)], 14, 16),
            ([(15, 28), (16, 28), (17, 28)], 13, 16),
            ([(15, 6), (16, 6), (17, 6)], 14, 4),
            ([(15, 28), (16, 40), (17, 28)], 14, 16),
        ]:
            with self.subTest(series=series):
                days, _ = self.evaluate(series, history=history, typical=typical)
                self.assertEqual(days[-1]["persistence_score"], 0)
