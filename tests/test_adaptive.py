import unittest

from pc_analytics.behavior import adaptive_limit, analyze, profile, summary
from tests.test_trends import day


class AdaptiveTests(unittest.TestCase):
    def score(self, method="adaptive", people=4, extra=(), returned=4):
        events = [
            dict(e, actor=f"principal:{actor}")
            for actor in range(people)
            for d, n in enumerate([8] * 14 + [9, 10, 20], start=1)
            for e in day(d, n, returned if d == 17 else 4)
        ]
        events.extend(extra)
        _, rank = analyze(events[::-1], "2026-01-15", lambda *args: None, method)
        return next(r for r in rank if r["actor"] == "principal:0")["days"][2]

    def test_shared_peak_changes_decision_only(self):
        fixed = self.score("trend")
        adaptive = self.score()
        self.assertEqual(fixed["score"], adaptive["score"])
        self.assertTrue(fixed["flagged"])
        self.assertFalse(adaptive["flagged"])
        self.assertEqual(adaptive["threshold"], 8)
        self.assertIn("shared daily peak", adaptive["reasons"][0])
        self.assertTrue(self.score(people=3)["flagged"])
        self.assertTrue(self.score(returned=None)["flagged"])
        self.assertTrue(self.score(returned=6)["flagged"])
        self.assertEqual(adaptive, self.score(extra=day(18, 100)))

    def test_group_already_elevated(self):
        peers = [
            dict(e, actor=f"principal:{i}")
            for i in range(4, 9)
            for d, n in enumerate([8] * 14 + [10, 12, 16], start=1)
            for e in day(d, n)
        ]
        self.assertTrue(self.score(extra=peers)["flagged"])

    def test_history_and_novelty_guards(self):
        history = [e for i in range(1, 15) for e in day(i, 8)]
        own = profile(history)
        obs = summary(day(15, 8))
        parts = {"self": 2, "peer": 9}

        def limit(p, s, trend=0):
            return adaptive_limit(p, s, parts, False, trend)[0]

        self.assertEqual(limit(own, obs), 7)
        self.assertEqual(limit(None, obs), 6)
        self.assertEqual(limit(profile(history[:-8]), obs), 6)
        self.assertEqual(limit(own, obs, 7), 6)
        for key, value in (
            ("hours", [1]),
            ("collections", ["new"]),
            ("operations", {"fetch": 8}),
        ):
            self.assertEqual(limit(own, {**obs, key: value}), 6)
