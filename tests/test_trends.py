import unittest
from pc_analytics.behavior import analyze, combine, compare, profile, summary


def day(d, n, result=4):
    return [
        dict(
            day=f"2026-01-{d:02}",
            hour=9,
            actor="principal:alex",
            via="alex",
            op="query",
            c="catalog",
            n=result,
            group="principal",
            row=i,
        )
        for i in range(n)
    ]


class BehaviorRegression(unittest.TestCase):
    def test_collection_cannot_dilute(self):
        parts = {"self": 6, "peer": 6, "collection": 0}
        self.assertEqual(combine(parts, "baseline"), 4)
        self.assertEqual(combine(parts, "aggregate"), 6)
        self.assertEqual(combine({"peer": 6}, "trend"), 6)
        self.assertIsNone(combine({}, "trend"))

    def test_correlated_features(self):
        own = profile(day(1, 10))
        s = summary(day(2, 20))
        self.assertEqual(compare(s, own, "self")[0], 8)
        self.assertEqual(compare(s, own, "self", True)[0], 3)

    def score(self, days, method="trend", history=5):
        training = [x for i in range(1, history + 1) for x in day(i, 8)]
        events = training + [x for args in days for x in day(*args)]
        return analyze(events, "2026-01-06", lambda *args: None, method)[1][0]["days"]

    def test_causal_and_order_independent(self):
        series = [(6, 10), (7, 12), (8, 14)]
        before = self.score(series)
        after = self.score([(9, 100)] + series[::-1])
        self.assertEqual(before, after[:3])
        self.assertEqual([r["flagged"] for r in before], [False, False, True])
        self.assertFalse(self.score(series, "aggregate")[-1]["flagged"])
        self.assertIn("3-day", before[-1]["reasons"][0])

    def test_gaps_short_history_and_missing_returns(self):
        for series, history in [
            ([(6, 10), (7, 12), (9, 14)], 5),
            ([(6, 10), (7, 12), (8, 14)], 4),
            ([(6, 8, 5), (7, 8, None), (8, 8, 7)], 5),
        ]:
            self.assertEqual(self.score(series, history=history)[-1]["trend_score"], 0)
        self.assertGreaterEqual(
            self.score([(6, 8, 5), (7, 8, 6), (8, 8, 7)])[-1]["trend_score"], 6
        )
