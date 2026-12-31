"""结果采集与落盘。

分层（docs/SCENARIO_DESIGN.md §3.2）：

- ``raw/<task_id>/``  每个测量点的原始材料（由 runner 与 backend 写）
- ``records.jsonl``   一行一条记录（含未通过项）
- ``status.csv``      一行一任务
- ``results.csv``     仅 ``pass`` 项
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

#: 汇总表固定列在前，其余列按首次出现顺序追加
FIXED_COLUMNS = ("record_id", "scenario_id", "task_id", "backend_id", "status")

#: results.csv 只收录这些列（性能口径），避免把状态列混进实测表
RESULT_COLUMNS = ("record_id", "task_id", "backend_id", "op", "dtype", "size_bytes",
                  "ranks", "resource_state", "timing_scope", "repeats", "warmup",
                  "samples", "p50_us", "p95_us", "p99_us", "algbw_GBps",
                  "correctness_status")


def _atomic(path, write):
    temp = path.with_suffix(path.suffix + ".tmp")
    write(temp)
    temp.replace(path)


def _flatten(record):
    latency = record.get("latency") or {}
    return {**record, "p50_us": latency.get("p50_us"), "p95_us": latency.get("p95_us"),
            "p99_us": latency.get("p99_us")}


def write_records(results_dir, records):
    """写 ``records.jsonl``（一行一条，含未通过项）。"""
    path = Path(results_dir) / "records.jsonl"

    def write(temp):
        with temp.open("w", encoding="utf-8") as handle:
            for record in records:
                handle.write(json.dumps(record, ensure_ascii=False,
                                        allow_nan=False) + "\n")
    _atomic(path, write)
    return path


def write_status(results_dir, records):
    """写 ``status.csv``（一行一任务）。"""
    path = Path(results_dir) / "status.csv"

    def write(temp):
        columns = list(dict.fromkeys(
            [*FIXED_COLUMNS, *(key for record in records for key in record)]))
        with temp.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(records)
    _atomic(path, write)
    return path


def write_results(results_dir, records):
    """写 ``results.csv``（仅 ``pass`` 项，性能列固定）。"""
    path = Path(results_dir) / "results.csv"
    rows = [_flatten(record) for record in records if record.get("status") == "pass"]

    def write(temp):
        with temp.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(RESULT_COLUMNS),
                                    extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
    _atomic(path, write)
    return path


def write_all(results_dir, records):
    out = Path(results_dir)
    out.mkdir(parents=True, exist_ok=True)
    return (write_records(out, records), write_status(out, records),
            write_results(out, records))
