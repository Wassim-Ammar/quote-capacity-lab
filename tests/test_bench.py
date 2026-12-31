from unittest import TestCase
from bench import evaluate, percentile


class BudgetTest(TestCase):
    def result(self, latency=80, errors=1):
        return evaluate(4, 12, [latency] * 100, 2, errors, {"p95_ms": 80, "error_pct": 1})

    def test_inclusive_boundary(self):
        self.assertTrue(self.result()["passed"])

    def test_fast_rejections_are_failures(self):
        result = self.result(2, 35)
        self.assertFalse(result["passed"])
        self.assertEqual(result["goodput"], 32.5)

    def test_slow_successes(self):
        self.assertFalse(self.result(81, 0)["passed"])

    def test_nearest_rank(self):
        self.assertEqual(percentile([100, 25, 15] + [10] * 17, 95), 25)
