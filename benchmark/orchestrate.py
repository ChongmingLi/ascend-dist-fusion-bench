"""任务编排：重复、门控、换卡对重试、样本聚合、记录生成。

**每点独立进程**（``process_boundary``），外层重复次数由 Config 决定；
内层 rounds 由被测程序聚合，核心只做外层统计（docs/SCENARIO_DESIGN.md §3.3）。

门控失败与设备设置失败一律记 ``unavailable`` + 原因，**不记 failed** ——
实测卡对 (2,3) 上 ``aclrtSetDevice`` 报 ``507033``，换 (4,6) 即通过，
说明这是环境状态问题而非被测代码问题。
"""

from __future__ import annotations

import socket
import time
from datetime import datetime, timezone
from pathlib import Path

from . import gate, runner, stats
from .schema import RESOURCE_STATES, TIMING_SCOPES


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def now():
    return datetime.now(timezone.utc).isoformat()


def _base_record(config, task, backend_name):
    return {
        "record_id": f"{config['run_id']}:{task['task_id']}",
        "scenario_id": config["scenario"],
        "task_id": task["task_id"],
        "backend_id": backend_name,
        "timestamp": now(),
        "op": task["op"],
        "dtype": task.get("dtype", "float"),
        "size_bytes": int(task["size_bytes"]),
        "ranks": int(task.get("ranks", len(config["devices"]))),
        "device_ids": list(config["devices"]),
        "resource_state": task["resource_state"],
        "process_boundary": "one process per (task, repeat); inner rounds aggregated by the native binary",
        "timing_scope": task["timing_scope"],
        "clock_source": "",
        "cycles_per_us": 0.0,
        "completion_semantics": "",
        "repeats": int(config["measure"]["repeats"]),
        "warmup": int(task.get("warmup", min(100, int(task.get("rounds", config["measure"]["samples"]))))),
        "samples": int(task.get("rounds", config["measure"]["samples"])),
        "raw_samples": [],
        "latency": None,
        "algbw_GBps": None,
        "busbw_GBps": None,
        "bus_factor": None,
        "startup_segments": {},
        "correctness_status": "not_applicable",
        "status": "not_started",
        "detail": "",
        "exit_code": "",
        "device_model": "",
        "cann_version": "",
        "driver_version": "",
        "backend_commit": "",
        "binary_sha256": "",
        "evidence_uri": "",
    }


def run_task(config, task, backend, results_dir, policy, timeout_s):
    """跑一个任务的所有重复，返回一条记录。"""
    record = _base_record(config, task, backend.name)
    raw = Path(results_dir) / "raw" / task["task_id"]

    reason = backend.unsupported_reason(task)
    if reason:
        record.update(status="unsupported", detail=reason)
        return record

    samples, timing, evidence = [], None, {}
    for rep in range(int(config["measure"]["repeats"])):
        pair, why = gate.select_pair(config.get("device_pairs", [config["devices"]]), policy)
        if pair is None:
            record.update(status="unavailable",
                          detail=f"no usable device pair: {why}")
            return record
        out_dir = raw / f"rep{rep:02d}"
        argv, env = backend.command(task, pair, free_port())
        started = time.perf_counter()
        code = runner.run_native(argv, out_dir, timeout_s, env=env, cwd=out_dir)
        wall_us = (time.perf_counter() - started) * 1e6
        result = backend.parse(task, out_dir, code, wall_us)
        record["exit_code"] = code
        record["evidence_uri"] = str(out_dir)
        evidence = result.evidence or evidence
        if result.correctness_status != "pass":
            # 设备/环境类失败记 unavailable，被测代码类失败记 failed
            setup_failure = "aclrtSetDevice" in result.detail or "507033" in result.detail
            record.update(
                status="unavailable" if setup_failure else "failed",
                correctness_status=result.correctness_status,
                detail=(f"repeat {rep} on pair {pair}: {result.detail}"))
            return record
        samples.extend(result.raw_samples)
        timing = result.timing

    latency = stats.latency_summary(samples)
    record.update(
        status="pass",
        correctness_status="pass",
        raw_samples=samples,
        latency=latency,
        algbw_GBps=stats.algbw_gbps(int(task["size_bytes"]),
                                    latency["inliers"]["mean_us"]),
        timing_scope=timing.timing_scope,
        clock_source=timing.clock_source,
        cycles_per_us=timing.cycles_per_us,
        completion_semantics=timing.completion_semantics,
        device_model=evidence.get("device_model", ""),
        cann_version=evidence.get("cann_version", ""),
        driver_version=evidence.get("driver_version", ""),
        backend_commit=evidence.get("backend_commit", ""),
        binary_sha256=evidence.get("binary_sha256", ""),
        detail="",
    )
    return record


def run_all(config, backend, results_dir, timeout_s=180):
    """跑完配置里的全部任务，返回记录列表。"""
    policy = dict(config["gate"])
    policy.setdefault("health", "OK")
    records = []
    for task in config["tasks"]:
        record = run_task(config, task, backend, results_dir, policy, timeout_s)
        print(f"{record['task_id']:<28} {record['status']:<12} {record['detail']}",
              flush=True)
        records.append(record)
    return records
