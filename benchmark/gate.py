"""设备门控：健康 / 占用 / UB 拓扑检查，以及卡对选择。

解析口径参考现有项目已验证的实现（``ascend-comm-benchmark/bench/p0_runner.py:31-58``），
本模块重新实现并放宽了产品名匹配。

**门控只说明采样时刻**：前后快照无法证明整个计时期间独占设备
（``Distribution/A5-calibration-results-20261231/README.zh.md``）。
"""

from __future__ import annotations

import subprocess

#: 允许的 Health 值
HEALTH_OK = "OK"


class DeviceError(RuntimeError):
    """npu-smi 不可用或输出无法解析。"""


def snapshot(*args, timeout=20):
    """调用 ``npu-smi info <args>``，返回原始文本。"""
    try:
        return subprocess.check_output(["npu-smi", "info", *args],
                                       text=True, timeout=timeout)
    except FileNotFoundError as exc:
        raise DeviceError("npu-smi not found; device gate unavailable") from exc
    except subprocess.SubprocessError as exc:
        raise DeviceError(f"npu-smi failed: {exc}") from exc


def cards(text):
    """解析 ``npu-smi info`` → ``{npu_id: (health, util_pct)}``。

    只认 ``Name`` 含 ``Ascend`` 的行；Alarm 卡也保留，由调用方按策略过滤。
    """
    active, result = None, {}
    for line in text.splitlines():
        row = [cell.strip() for cell in line.split("|")]
        if len(row) != 6:
            continue
        if row[1].isdigit():
            active = (int(row[1]), row[3]) if "Ascend" in row[2] else None
        elif active is not None and not row[1] and ":" in row[3]:
            tokens = row[4].split()
            if tokens and tokens[0].isdigit():
                result[active[0]] = (active[1], int(tokens[0]))
            active = None
    return result


def topology(text):
    """解析 ``npu-smi info -t topo`` → ``{"NPU0": {"NPU1": "UB", ...}, ...}``。"""
    header, links = [], {}
    for line in text.splitlines():
        fields = line.split()
        if not fields:
            continue
        if fields[0] == "NPU0" and "NPU1" in fields:
            header = fields
        elif fields[0].startswith("NPU"):
            links[fields[0]] = dict(zip(header, fields[1:]))
    return links


def ub_linked(links, ids):
    """组内两两必须为 ``UB`` 互联。"""
    return all(links.get(f"NPU{i}", {}).get(f"NPU{j}") == "UB"
               for i in ids for j in ids if i != j)


def ready(state, ids, policy):
    """所有卡都在快照里、Health 满足策略、利用率不超过阈值。"""
    return all(i in state
               and state[i][1] <= policy["max_usage_pct"]
               and (policy["health"] == "any" or state[i][0] == HEALTH_OK)
               for i in ids)


def scope_for(policy):
    """门控口径标签。

    ``health="OK"`` → ``calibration``；``health="any"`` → ``degraded``。
    **降级窗口的数据不得与标定数据混用**（现有项目即如此：降级门控 31/31 与
    干净门控 23/31 分开记录）。
    """
    return "calibration" if policy.get("health", HEALTH_OK) == HEALTH_OK else "degraded"


def select_pair(candidates, policy):
    """返回满足「UB 互联 + 健康策略 + 占用阈值」的**最安静**卡对。

    返回 ``(pair, reason)``；``pair`` 为 None 时 ``reason`` 说明原因。
    候选成对给出，用于在某个卡对状态异常时换对重试
    （实测：卡对 (2,3) 上 ``aclrtSetDevice`` 报 ``507033``，换 (4,6) 即通过）。

    在所有可用候选里取**最大利用率最低**的那一对（并列时保持配置顺序），
    避免默认抢到一张正忙的卡。
    """
    if not candidates:
        return None, "no candidate device pairs configured"
    try:
        state = cards(snapshot())
        links = topology(snapshot("-t", "topo"))
    except DeviceError as exc:
        return None, f"device gate unavailable: {exc}"

    usable, rejected = [], []
    for order, pair in enumerate(candidates):
        pair = tuple(pair)
        if not ub_linked(links, pair):
            rejected.append(f"{pair}: no verified UB topology")
            continue
        if not ready(state, pair, policy):
            detail = ", ".join(f"NPU{i}={state.get(i, ('missing', '?'))}" for i in pair)
            rejected.append(f"{pair}: not healthy/idle ({detail})")
            continue
        worst = max(state[i][1] for i in pair)
        usable.append((worst, order, pair))

    if not usable:
        return None, "; ".join(rejected)
    usable.sort()
    return usable[0][2], "ok"
