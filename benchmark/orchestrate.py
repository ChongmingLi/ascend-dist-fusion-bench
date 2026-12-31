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


def _base_record(config, task, backend_name, policy):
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
        "gate_scope": gate.scope_for(policy),
        "extra_metrics": {},
    }


#: 设备设置类失败的特征。实测：卡对 (2,3) 上 aclrtSetDevice 报 507033，
#: 换 (4,6) 即通过 —— 这类失败是环境状态问题，必须换卡对重试，且记 unavailable 而非 failed。
DEVICE_SETUP_MARKERS = ("507033", "ACL_ERROR_RT_DEV_SETUP_ERROR", "aclrtSetDevice")


def is_device_setup_failure(detail):
    return any(marker in detail for marker in DEVICE_SETUP_MARKERS)


def run_task(config, task, backend, results_dir, policy, timeout_s):
    """跑一个任务的所有重复，返回一条记录。"""
    record = _base_record(config, task, backend.name, policy)
    raw = Path(results_dir) / "raw" / task["task_id"]

    reason = backend.unsupported_reason(task)
    if reason:
        record.update(status="unsupported", detail=reason)
        return record

    candidates = [tuple(pair) for pair in config.get("device_pairs", [config["devices"]])]
    samples, timing, evidence = [], None, {}
    # 任务级排除：某卡对在本任务里出现过设备设置失败，后续重复不再重试它。
    # 否则每轮重复都会把全部候选试一遍（候选数 x 重复数次进程启动），
    # 在争用环境下会让单任务运行时间失控。
    excluded = set()

    for rep in range(int(config["measure"]["repeats"])):
        attempt = 0
        while True:
            usable = [pair for pair in candidates if pair not in excluded]
            pair, why = gate.select_pair(usable, policy)
            if pair is None:
                record.update(status="unavailable",
                              detail=f"no usable device pair: {why}")
                return record
            # 记录**实际使用**的卡对，而不是配置里的首选值（provenance 必须可回溯）
            record["device_ids"] = list(pair)
            out_dir = raw / (f"rep{rep:02d}" if attempt == 0
                             else f"rep{rep:02d}.attempt{attempt}")
            launches = backend.commands(task, pair, free_port())
            started = time.perf_counter()
            # 大规模与 S0（要注册 2GB 内存）可能超过默认超时，允许任务级覆盖
            codes = runner.run_native(
                launches, out_dir, int(task.get("timeout_s", timeout_s)), cwd=out_dir)
            wall_us = (time.perf_counter() - started) * 1e6
            result = backend.parse(task, pair, out_dir, codes, wall_us)
            record["exit_code"] = codes
            record["evidence_uri"] = str(out_dir)

            if result.correctness_status != "pass":
                if is_device_setup_failure(result.detail) and len(excluded) + 1 < len(candidates):
                    print(f"  pair {pair} device-setup failure; trying next pair",
                          flush=True)
                    excluded.add(tuple(pair))
                    attempt += 1
                    continue
                record.update(
                    status="unavailable" if is_device_setup_failure(result.detail) else "failed",
                    correctness_status=result.correctness_status,
                    detail=f"repeat {rep} on pair {pair}: {result.detail}")
                return record

            evidence = result.evidence or evidence
            samples.extend(result.raw_samples)
            timing = result.timing
            break

    latency = stats.latency_summary(samples)
    # S0 是进程端到端墙钟、T_submit 是提交时延，都不是带宽口径，不报 algbw
    not_bandwidth = (task["resource_state"] == "S0_init"
                     or timing.timing_scope == "T_submit")
    record.update(
        status="pass",
        correctness_status="pass",
        raw_samples=samples,
        latency=latency,
        algbw_GBps=(None if not_bandwidth
                    else stats.algbw_gbps(int(task["size_bytes"]),
                                          latency["inliers"]["mean_us"])),
        extra_metrics=result.extra_metrics or {},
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
