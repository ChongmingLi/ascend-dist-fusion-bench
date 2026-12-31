"""测试参数配置。

配置来自 JSON，**不在代码里硬编码测试规模与设备配置**
（docs/PROJECT_DESIGN.md §4.1）。

第一阶段只做「加载 + 必填校验」，不做通用任务展开器。
"""

from __future__ import annotations

import json
from pathlib import Path

REQUIRED = ("run_id", "backend", "scenario", "devices", "tasks", "measure", "gate")

REQUIRED_TASK = ("task_id", "resource_state", "timing_scope", "size_bytes")

REQUIRED_MEASURE = ("repeats", "warmup", "samples")

REQUIRED_GATE = ("health", "max_usage_pct", "consecutive")


def _require(mapping, keys, where, problems):
    if not isinstance(mapping, dict):
        problems.append(f"{where} must be an object")
        return
    for key in keys:
        if key not in mapping:
            problems.append(f"{where} missing key: {key}")


def validate(config):
    """返回问题列表；空列表表示合规。"""
    problems = []
    if not isinstance(config, dict):
        return ["config must be an object"]
    _require(config, REQUIRED, "config", problems)
    if problems:
        return problems

    tasks = config["tasks"]
    if not isinstance(tasks, list) or not tasks:
        problems.append("tasks must be a non-empty array")
    else:
        seen = set()
        for index, task in enumerate(tasks):
            _require(task, REQUIRED_TASK, f"tasks[{index}]", problems)
            if isinstance(task, dict) and "task_id" in task:
                if task["task_id"] in seen:
                    problems.append(f"duplicate task_id: {task['task_id']!r}")
                seen.add(task["task_id"])

    _require(config["measure"], REQUIRED_MEASURE, "measure", problems)
    _require(config["gate"], REQUIRED_GATE, "gate", problems)

    measure = config.get("measure")
    if isinstance(measure, dict):
        for key in REQUIRED_MEASURE:
            value = measure.get(key)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                problems.append(f"measure.{key} must be a positive integer")

    devices = config.get("devices")
    if not isinstance(devices, list) or len(devices) < 2 or len(set(devices)) != len(devices):
        problems.append("devices must be a list of at least two unique ids")
    return problems


def load(path):
    """加载并校验配置；不合规时抛 ``ValueError``。"""
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    problems = validate(config)
    if problems:
        raise ValueError(f"{path}: " + "; ".join(problems))
    return config
