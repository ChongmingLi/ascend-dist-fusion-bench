"""统计口径。

内点规则、分位数与带宽公式全部对齐 asc-comm 的既有实现，**不自行发明**：

- ``median_5x_min5_v1``：``asc-comm/tools/asccomm_api_bench/scripts/profiling/
  inlier_statistics.py:16-80``（Python 参考实现，用 ``Decimal``，带 ``reason`` 码）；
  等价 C++ 实现在 ``src/legacy/inlier_statistics.h:30-58``。
- nearest-rank 分位：``asc-comm/tools/asccomm_api_bench/src/legacy/runtime.cc:1047-1050``
  （``index = ceil(p * n) - 1``）。
- algbw：``asc-comm/tools/asccomm_api_bench/src/legacy/runtime.cc:1099-1101``
  （``payload_bytes / mean_us * 1e-3``）。

分位数用 ``Decimal`` 计算，避免 ``0.95 * n`` 在二进制浮点下落到错误边界。
"""

from __future__ import annotations

from decimal import Decimal
import math

POLICY = "median_5x_min5_v1"


def _decimals(values):
    numbers = []
    for value in values:
        if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
            raise ValueError("timing samples must be numeric")
        numbers.append(Decimal(str(value)))
    if any(not number.is_finite() for number in numbers):
        raise ValueError("timing samples must be finite")
    return numbers


def summarize_inliers(values):
    """median_5x_min5_v1：样本 >=5 且中位数 >0 时，剔除 > 5x 中位数的样本。

    返回值字段与 asc-comm Python 参考实现一致（含 ``reason`` 与 ``threshold_us``）。
    """
    numbers = _decimals(values)
    count = len(numbers)
    if not count:
        return dict(policy=POLICY, sample_count=0, retained_count=0, excluded_count=0,
                    raw_mean_us=None, mean_us=None, median_us=None, threshold_us=None,
                    retained_indices=[], reason="no_samples")
    ordered = sorted(numbers)
    middle = count // 2
    median = ordered[middle] if count % 2 else (ordered[middle - 1] + ordered[middle]) / 2
    enabled = count >= 5 and median > 0
    indices = [i for i, value in enumerate(numbers) if not enabled or value <= median * 5]
    raw = sum(numbers) / count
    mean = raw if len(indices) == count else sum(numbers[i] for i in indices) / len(indices)
    if not math.isfinite(float(mean)) or not math.isfinite(float(raw)):
        raise ValueError("timing mean is not finite")
    threshold = float(median * 5) if enabled else None
    return dict(
        policy=POLICY,
        sample_count=count,
        retained_count=len(indices),
        excluded_count=count - len(indices),
        raw_mean_us=float(raw),
        mean_us=float(mean),
        median_us=float(median),
        threshold_us=threshold if threshold is None or math.isfinite(threshold) else None,
        retained_indices=indices,
        reason=("fewer_than_five" if count < 5
                else "nonpositive_median" if median <= 0 else "median_5x"),
    )


def nearest_rank(values, percentile):
    """nearest-rank 分位：``index = ceil(p * n) - 1``。空样本返回 None。"""
    ordered = sorted(_decimals(values))
    if not ordered:
        return None
    if not 0 < percentile <= 1:
        raise ValueError("percentile must be in (0, 1]")
    index = math.ceil(Decimal(str(percentile)) * len(ordered)) - 1
    return float(ordered[index])


def latency_summary(values):
    """时延汇总。

    ``p50_us`` 是 **nearest-rank** p50（与 asc-comm ``p50_time_us`` 同口径）；
    ``inliers.median_us`` 是内点规则用的**算术中位数**。偶数样本时两者不同，
    不要混用。
    """
    inliers = summarize_inliers(values)
    if inliers["sample_count"] == 0:
        return dict(min_us=None, p50_us=None, p95_us=None, p99_us=None, inliers=inliers)
    return dict(
        min_us=float(min(_decimals(values))),
        p50_us=nearest_rank(values, 0.50),
        p95_us=nearest_rank(values, 0.95),
        p99_us=nearest_rank(values, 0.99),
        inliers=inliers,
    )


def algbw_gbps(payload_bytes, mean_us):
    """有效载荷 / 时间，单位 GB/s（十进制）。分子定义必须由调用方写明。"""
    if payload_bytes is None or mean_us is None or mean_us <= 0:
        return None
    return payload_bytes / mean_us * 1.0e-3
