import unittest

from benchmarks.validation import metrics, paired


class ValidationTests(unittest.TestCase):
    def test_unchanged_alerts_are_retained_in_both_arms(self):
        result = paired(
            [
                dict(old_alert=old, new_alert=new)
                for old, new in [(0, 1), (0, 1), (1, 1), (1, 0), (0, 0)]
            ]
        )
        self.assertEqual([result[k] for k in ("tp", "fp", "fn", "tn")], [3, 2, 2, 3])
        self.assertEqual(result["newly_flagged"], 2)
        self.assertEqual(result["already_flagged"], 1)
        self.assertEqual(result["lost_alerts"], 1)
        self.assertEqual(result["precision_pct"], 60)
        self.assertEqual(result["recall_pct"], 60)
        self.assertEqual(result["fpr_pct"], 40)

    def test_undefined_rates(self):
        result = metrics(0, 0, 0, 4)
        self.assertIsNone(result["precision_pct"])
        self.assertIsNone(result["recall_pct"])
        self.assertEqual(result["fpr_pct"], 0)
