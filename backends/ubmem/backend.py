"""asc-comm AIV UB_MEM 通信实现。

被测对象：``asc-comm/examples/aicore/asccomm/11_asccomm_ubmem_perf``
（HCCL Resource API 建 UB_MEM 通道 + AIV MTE 搬运，``GetSystemCycle`` 计时）。

【实测】2026-12-31 远程 CANN 9.2.0（``/usr/local/Ascend/cann-9.2.0``）：
构建成功并端到端跑通；1 MiB / block_dim=1 / bw / rounds=40 下
read 36.0296 GB/s、write 22.2867 GB/s，两 rank ``validation: PASS``。

口径事实（``11_asccomm_ubmem_perf/README.md``）：

- 每次启动 kernel 先跑 ``min(100, rounds)`` 轮预热，再 ``SyncAll``；
- ``Cycles`` 是 ``rounds`` 轮搬运总耗时，**不含预热、Host 下发与校验**；
- Host 取**所有 block 最大**的 ``Cycles``；Ascend 950 系统计数器 1 GHz；
- ``--metric lat`` 与 ``bw`` **都等待写回完成**，因此只有 ``T_complete``，
  **没有仅提交口径（``T_submit``）**；
- 预热轮数固定为 ``min(100, rounds)``，**无法设为 0**，因此
  「资源就绪后首次调用」（S1_first）**不可测**。
"""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

from ..base import Backend, BackendResult, TimingMeta

#: ``perf_data_rank0.csv`` 的**实际表头**（2026-12-31 远程实测）。
#: 注意大小写不统一：rank/api/block_dim/direction/metric/rounds/cycles/avg_cycles
#: 是小写，只有 DataSize/B、TotalSize/B、SingleCoreTime/us、Bandwidth/GB/s 保留原样。
CSV_COLUMNS = ("rank", "api", "DataSize/B", "block_dim", "TotalSize/B", "direction",
               "metric", "rounds", "cycles", "avg_cycles", "SingleCoreTime/us",
               "Bandwidth/GB/s")

#: 支持的 (resource_state, timing_scope) 组合
SUPPORTED = {("S0_init", "T_e2e"), ("S2_steady", "T_complete")}


def _kv(tokens):
    out = {}
    for token in tokens:
        key, _, value = token.partition("=")
        if key:
            out[key.strip()] = value.strip()
    return out


def parse_perf_data(text):
    """解析 ``PERF_DATA | Key=Value | ...`` 行。"""
    rows = []
    for line in text.splitlines():
        if not line.startswith("PERF_DATA"):
            continue
        rows.append(_kv(line.split("|")[1:]))
    return rows


_VALIDATION = re.compile(r"\[rank (\d+)\]\s*(.*?)\s*validation:\s*(\S+)")


def parse_validation(text):
    """解析 ``[rank N] case=.. op=.. ... validation: PASS/FAIL`` 行。"""
    out = []
    for line in text.splitlines():
        match = _VALIDATION.search(line)
        if not match:
            continue
        rank, body, status = int(match.group(1)), match.group(2), match.group(3)
        out.append(dict(rank=rank, **_kv(body.split()), validation=status))
    return out


def parse_result(text):
    """解析 ``RESULT | Example=ubmem_perf | Status=PASS/FAIL``；缺失返回 None。"""
    for line in text.splitlines():
        if line.startswith("RESULT"):
            return _kv(line.split("|")[1:]).get("Status")
    return None


def parse_csv(path):
    """解析 ``perf_data_rank<rank>.csv``，**有表头则按表头取列，否则按位置**。

    实测该文件带表头行；为兼容无表头的历史产物，首格不是整数时视为表头。
    """
    rows = []
    columns = CSV_COLUMNS
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines()):
        if not line.strip():
            continue
        cells = line.split(",")
        if number == 0 and not cells[0].strip().lstrip("-").isdigit():
            columns = tuple(cell.strip() for cell in cells)
            continue
        if len(cells) != len(columns):
            raise ValueError(f"{path}:{number + 1}: expected {len(columns)} columns, "
                             f"got {len(cells)}")
        rows.append(dict(zip(columns, cells)))
    return rows


#: 用于摘出原生错误行（编排器据此区分设备类失败）
_ERROR_MARKERS = ("acl call failed", "ret=", "error", "failed")


def _error_excerpt(text, limit=3):
    hits = [line.strip() for line in text.splitlines()
            if any(marker in line.lower() for marker in _ERROR_MARKERS)]
    return " | ".join(hits[:limit]) if hits else "no error line in stdout.log"


class UbmemBackend(Backend):
    name = "aiv_ubmem"
    supported_scopes = ("T_complete", "T_e2e")
    supported_states = ("S0_init", "S2_steady")

    def __init__(self, binary, backend_commit, cann_home=None):
        self.binary = str(binary)
        self.backend_commit = backend_commit
        self.cann_home = cann_home or os.environ.get("ASCEND_HOME_PATH", "")

    # ---------------------------------------------------------------- 能力
    def unsupported_reason(self, task):
        state, scope = task["resource_state"], task["timing_scope"]
        if (state, scope) in SUPPORTED:
            return None
        if state == "S1_first":
            return ("ubmem_perf 的预热轮数固定为 min(100, rounds)，无法设为 0，"
                    "因此「资源就绪后首次调用」不可测；不得用 S0_init 顶替")
        if scope == "T_submit":
            return ("ubmem_perf 的 --metric lat/bw 都等待写回完成，"
                    "没有仅提交口径")
        return f"ubmem_perf 不支持组合 resource_state={state} + timing_scope={scope}"

    # ---------------------------------------------------------------- 命令
    def commands(self, task, pair, port):
        size = int(task["size_bytes"])
        if size <= 0 or size & (size - 1):
            raise ValueError(f"size_bytes must be a power of two, got {size}")
        exponent = size.bit_length() - 1
        argv = [self.binary, f"tcp://127.0.0.1:{port}",
                "-t", task["op"],
                "--block_dim", str(task.get("block_dim", 1)),
                "--exponent", str(exponent),
                "--metric", task.get("metric", "bw"),
                "--rounds", str(task.get("rounds", 40))]
        env = dict(os.environ)
        env["ASCEND_RT_VISIBLE_DEVICES"] = ",".join(map(str, pair))
        env["LD_LIBRARY_PATH"] = f"{self.cann_home}/lib64:{env.get('LD_LIBRARY_PATH', '')}"
        # 单进程内 fork 全部 rank，日志名沿用 stdout.log
        return [("stdout", argv, env)]

    # ---------------------------------------------------------------- 回执
    def parse(self, task, pair, out_dir, exit_codes, wall_us):
        exit_code = exit_codes.get("stdout")
        out = Path(out_dir)
        text = (out / "stdout.log").read_text(encoding="utf-8", errors="replace")
        evidence = dict(
            backend_commit=self.backend_commit,
            binary_sha256=hashlib.sha256(Path(self.binary).read_bytes()).hexdigest(),
            cann_version=Path(self.cann_home).name or "unknown",
            cann_home=self.cann_home,
            evidence_uri=str(out),
        )
        state, scope = task["resource_state"], task["timing_scope"]

        status = parse_result(text)
        if exit_code != 0 or status != "PASS":
            # 带上原生错误摘要，编排器要靠它区分「设备/环境类失败」与「被测代码类失败」
            return BackendResult(
                raw_samples=[], timing=self._meta(state, scope), evidence=evidence,
                correctness_status="not_applicable",
                detail=(f"exit={exit_code} result={status!r}; "
                        f"{_error_excerpt(text)}"))

        checks = self._check(task, text, out)
        if checks:
            return BackendResult(
                raw_samples=[], timing=self._meta(state, scope), evidence=evidence,
                correctness_status="fail", detail="; ".join(checks))

        if state == "S0_init":
            # S0 测的是进程端到端墙钟（含 aclInit / 建链 / 首次调用 / 完成）
            return BackendResult(
                raw_samples=[wall_us], timing=self._meta(state, scope),
                evidence=evidence, correctness_status="pass")

        rows = [r for r in parse_perf_data(text) if r.get("API") == task["op"]]
        return BackendResult(
            raw_samples=[float(rows[0]["SingleCoreTime/us"])],
            timing=self._meta(state, scope), evidence=evidence,
            correctness_status="pass")

    # ---------------------------------------------------------------- 内部
    def _meta(self, state, scope):
        if state == "S0_init":
            return TimingMeta(
                timing_scope="T_e2e",
                clock_source="host_monotonic",
                cycles_per_us=0.0,
                completion_semantics=("整个进程墙钟：含 aclInit、建链、资源创建、"
                                      "首次调用与完成；cycles_per_us=0 表示非设备计数器"))
        return TimingMeta(
            timing_scope="T_complete",
            clock_source="device_sys_cycle(GetSystemCycle)",
            cycles_per_us=1000.0,
            completion_semantics=("rounds 轮搬运总耗时（GetSystemCycle 差值），"
                                  "不含预热、Host 下发与校验；取所有 block 最大值；"
                                  "单轮 = Cycles / rounds"))

    def _check(self, task, text, out):
        problems = []
        size = int(task["size_bytes"])
        rounds = str(task.get("rounds", 40))
        block_dim = str(task.get("block_dim", 1))
        metric = task.get("metric", "bw")

        # 只要求「请求的 op」在每个 rank 上都校验通过；日志里其它 op 的行不参与判定
        validations = [r for r in parse_validation(text) if r.get("op") == task["op"]]
        if not validations:
            problems.append(f"no validation lines for op={task['op']!r}")
        else:
            ranks = task.get("ranks")
            expected = set(range(ranks)) if ranks else {r["rank"] for r in validations}
            passed = set()
            for row in validations:
                if row.get("validation") != "PASS":
                    problems.append(
                        f"rank {row.get('rank')} op={task['op']} "
                        f"validation={row.get('validation')!r}")
                    continue
                if row.get("case", "").rstrip("B") != str(size):
                    problems.append(
                        f"rank {row.get('rank')} case={row.get('case')!r} != {size}B")
                    continue
                passed.add(row["rank"])
            missing = expected - passed
            if missing:
                problems.append(
                    f"op={task['op']} missing PASS validation on rank(s) {sorted(missing)}")

        rows = [r for r in parse_perf_data(text) if r.get("API") == task["op"]]
        if len(rows) != 1:
            problems.append(f"expected exactly 1 PERF_DATA row for op={task['op']}, got {len(rows)}")
        else:
            row = rows[0]
            for key, want in (("TotalSize/B", str(size)), ("BlockDim", block_dim),
                              ("Metric", metric), ("Rounds", rounds)):
                if row.get(key) != want:
                    problems.append(f"PERF_DATA {key}={row.get(key)!r} != {want!r}")
            if int(row.get("Cycles", "0")) <= 0:
                problems.append("PERF_DATA Cycles must be positive")

        csv_path = out / "perf_data_rank0.csv"
        if not csv_path.is_file():
            problems.append("perf_data_rank0.csv missing")
        else:
            try:
                csv_rows = parse_csv(csv_path)
            except ValueError as exc:
                problems.append(str(exc))
            else:
                if len(csv_rows) != len(parse_perf_data(text)):
                    problems.append(
                        f"CSV data rows {len(csv_rows)} != "
                        f"PERF_DATA rows {len(parse_perf_data(text))}")
        return problems
