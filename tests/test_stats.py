import math
import unittest

from benchmark import stats


class InlierTests(unittest.TestCase):
    def test_empty(self):
        got = stats.summarize_inliers([])
        self.assertEqual(got["sample_count"], 0)
        self.assertEqual(got["reason"], "no_samples")
        self.assertIsNone(got["mean_us"])

    def test_fewer_than_five_keeps_everything(self):
        got = stats.summarize_inliers([1.0, 2.0, 100.0, 3.0])
        self.assertEqual(got["reason"], "fewer_than_five")
        self.assertEqual(got["retained_indices"], [0, 1, 2, 3])
        self.assertEqual(got["excluded_count"], 0)
        self.assertAlmostEqual(got["mean_us"], got["raw_mean_us"])
        self.assertIsNone(got["threshold_us"])

    def test_nonpositive_median_keeps_everything(self):
        got = stats.summarize_inliers([0.0, 0.0, 0.0, 0.0, 5.0])
        self.assertEqual(got["reason"], "nonpositive_median")
        self.assertEqual(got["excluded_count"], 0)

    def test_drops_above_five_times_median(self):
        got = stats.summarize_inliers([10.0, 10.0, 10.0, 10.0, 10.0, 500.0])
        self.assertEqual(got["reason"], "median_5x")
        self.assertEqual(got["retained_indices"], [0, 1, 2, 3, 4])
        self.assertEqual(got["excluded_count"], 1)
        self.assertAlmostEqual(got["mean_us"], 10.0)
        self.assertAlmostEqual(got["threshold_us"], 50.0)

    def test_exact_five_times_boundary_is_retained(self):
        got = stats.summarize_inliers([10.0, 10.0, 10.0, 10.0, 10.0, 50.0])
        self.assertEqual(got["retained_indices"], [0, 1, 2, 3, 4, 5])

    def test_even_count_median_is_arithmetic(self):
        got = stats.summarize_inliers([1.0, 2.0, 3.0, 4.0])
        self.assertAlmostEqual(got["median_us"], 2.5)

    def test_rejects_non_numeric_and_non_finite(self):
        with self.assertRaises(ValueError):
            stats.summarize_inliers([1.0, "x"])
        with self.assertRaises(ValueError):
            stats.summarize_inliers([1.0, math.inf])
        with self.assertRaises(ValueError):
            stats.summarize_inliers([True, 1.0])


class PercentileTests(unittest.TestCase):
    def test_nearest_rank_index(self):
        values = list(range(1, 21))  # 1..20
        self.assertEqual(stats.nearest_rank(values, 0.50), 10.0)
        self.assertEqual(stats.nearest_rank(values, 0.95), 19.0)
        # 20 个样本时 p99 落在最大值上
        self.assertEqual(stats.nearest_rank(values, 0.99), 20.0)

    def test_p95_boundary_is_not_pushed_by_float_rounding(self):
        # 0.95 * 20 在二进制浮点下可能略大于 19；Decimal 必须给出 index 18
        values = [float(v) for v in range(1, 21)]
        self.assertEqual(stats.nearest_rank(values, 0.95), 19.0)

    def test_empty_and_bad_percentile(self):
        self.assertIsNone(stats.nearest_rank([], 0.5))
        with self.assertRaises(ValueError):
            stats.nearest_rank([1.0], 0.0)
        with self.assertRaises(ValueError):
            stats.nearest_rank([1.0], 1.5)


class SummaryTests(unittest.TestCase):
    def test_p50_is_nearest_rank_not_arithmetic_median(self):
        got = stats.latency_summary([1.0, 2.0, 3.0, 4.0])
        self.assertEqual(got["p50_us"], 2.0)          # nearest-rank
        self.assertAlmostEqual(got["inliers"]["median_us"], 2.5)  # 算术中位数

    def test_empty_summary(self):
        got = stats.latency_summary([])
        self.assertIsNone(got["p50_us"])
        self.assertEqual(got["inliers"]["sample_count"], 0)


class BandwidthTests(unittest.TestCase):
    def test_algbw_formula(self):
        # bytes / us * 1e-3 -> GB/s（十进制），与 runtime.cc:1099-1101 一致
        self.assertAlmostEqual(stats.algbw_gbps(1_000_000, 100.0), 10.0)

    def test_algbw_guards(self):
        self.assertIsNone(stats.algbw_gbps(None, 100.0))
        self.assertIsNone(stats.algbw_gbps(1000, None))
        self.assertIsNone(stats.algbw_gbps(1000, 0.0))


if __name__ == "__main__":
    unittest.main()
