"""统一结果格式与校验。

一条记录 = 一个测量点。规则对应 ``docs/SCENARIO_DESIGN.md`` §3.1 / §3.4：

1. 口径四元组必填：``timing_scope`` / ``clock_source`` / ``cycles_per_us`` /
   ``completion_semantics``。
2. provenance 必填：``backend_commit`` / ``binary_sha256`` / ``cann_version`` /
   ``driver_version`` / ``device_model``。
3. **正确性先行**：``correctness_status != "pass"`` 时，性能字段必须为空。
4. 原始样本必须落盘，且聚合值必须能从 ``raw_samples`` 复算。
5. 非 ``pass`` 状态必须带 ``reason``。

本模块**不**做跨记录聚合，也不做横比合法性判定（那是后续阶段的事）。
"""

from __future__ import annotations

from . import stats

#: 任务状态集合（沿用现有项目的状态语义）
STATUSES = ("pass", "failed", "timeout", "unavailable", "unsupported",
            "build_failed", "not_started")

#: 计时口径（docs/SCENARIO_DESIGN.md §1.3）
TIMING_SCOPES = ("T_submit", "T_complete", "T_e2e")

#: 资源状态（docs/SCENARIO_DESIGN.md §1.2）
RESOURCE_STATES = ("S0_init", "S1_first", "S2_steady")

IDENTITY_FIELDS = ("record_id", "scenario_id", "task_id", "backend_id", "timestamp")
CONFIG_FIELDS = ("op", "dtype", "size_bytes", "ranks", "device_ids",
                 "resource_state", "process_boundary")
SCOPE_FIELDS = ("timing_scope", "clock_source", "cycles_per_us", "completion_semantics")
ENV_FIELDS = ("correctness_status", "status", "detail", "exit_code",
              "device_model", "cann_version", "driver_version",
              "backend_commit", "binary_sha256", "evidence_uri", "gate_scope")

#: 门控口径标签。degraded 数据**不得**与 calibration 数据混用
GATE_SCOPES = ("calibration", "degraded")
PERF_FIELDS = ("latency", "algbw_GBps", "busbw_GBps", "bus_factor", "startup_segments")

#: 复算时允许的相对误差（浮点往返）
REL_TOL = 1e-12


def _close(left, right):
    if left is None or right is None:
        return left is None and right is None
    return abs(left - right) <= REL_TOL * max(1.0, abs(left), abs(right))


def validate_record(record):
    """返回问题列表；空列表表示合规。"""
    problems = []
    for field in IDENTITY_FIELDS + CONFIG_FIELDS + SCOPE_FIELDS + ENV_FIELDS:
        if field not in record:
            problems.append(f"missing field: {field}")
    if problems:
        return problems

    status = record["status"]
    if status not in STATUSES:
        problems.append(f"unknown status: {status!r}")
    if record["timing_scope"] not in TIMING_SCOPES:
        problems.append(f"unknown timing_scope: {record['timing_scope']!r}")
    if record["resource_state"] not in RESOURCE_STATES:
        problems.append(f"unknown resource_state: {record['resource_state']!r}")
    if record["gate_scope"] not in GATE_SCOPES:
        problems.append(f"unknown gate_scope: {record['gate_scope']!r}")
    if status != "pass" and not record.get("detail"):
        problems.append(f"status {status!r} requires a non-empty detail/reason")

    correctness = record["correctness_status"]
    measured = correctness == "pass" and status == "pass"
    for field in PERF_FIELDS:
        if record.get(field) not in (None, {}, []):
            if not measured:
                problems.append(
                    f"{field} must be empty when correctness_status={correctness!r} "
                    f"/ status={status!r}")
    if measured and not record.get("raw_samples"):
        problems.append("raw_samples required for a measured record")
    return problems


def recompute_problems(record):
    """从 ``raw_samples`` 复算聚合值，返回不一致项；空列表表示可复算。"""
    problems = validate_record(record)
    if problems:
        return problems
    if not (record["correctness_status"] == "pass" and record["status"] == "pass"):
        return problems

    samples = record["raw_samples"]
    expected = stats.latency_summary(samples)
    latency = record.get("latency") or {}
    for key in ("min_us", "p50_us", "p95_us", "p99_us"):
        if not _close(latency.get(key), expected[key]):
            problems.append(
                f"latency.{key} = {latency.get(key)!r} does not recompute "
                f"from raw_samples ({expected[key]!r})")

    got = latency.get("inliers") or {}
    want = expected["inliers"]
    for key in ("policy", "sample_count", "retained_count", "excluded_count",
                "retained_indices", "reason"):
        if got.get(key) != want[key]:
            problems.append(
                f"latency.inliers.{key} = {got.get(key)!r} does not recompute "
                f"({want[key]!r})")
    for key in ("raw_mean_us", "mean_us", "median_us", "threshold_us"):
        if not _close(got.get(key), want[key]):
            problems.append(
                f"latency.inliers.{key} = {got.get(key)!r} does not recompute "
                f"({want[key]!r})")

    # S0_init 测的是端到端墙钟、T_submit 测的是提交时延，都不是带宽口径：
    # algbw 必须为空且不做复算。
    if record["resource_state"] == "S0_init" or record["timing_scope"] == "T_submit":
        if record.get("algbw_GBps") is not None:
            problems.append(
                f"algbw_GBps must be empty for "
                f"resource_state={record['resource_state']}/"
                f"timing_scope={record['timing_scope']} (not a bandwidth scope)")
        return problems

    expected_bw = stats.algbw_gbps(record["size_bytes"], want["mean_us"])
    if not _close(record.get("algbw_GBps"), expected_bw):
        problems.append(
            f"algbw_GBps = {record.get('algbw_GBps')!r} does not recompute "
            f"({expected_bw!r})")
    return problems
