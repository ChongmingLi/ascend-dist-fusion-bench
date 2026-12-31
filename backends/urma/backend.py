"""asc-comm AIV URMA 通信实现。

被测对象：``asc-comm/examples/aicore/asccomm/09_asccomm_urma_normal_api_perf``
（AIV Kernel 直驱 URMA 的 ``write_nbi`` / ``read_nbi`` / ``write_with_notify_nbi``）。

【事实】输出契约（``examples/aicore/utils/perf_result.h`` 与样例 ``urma_normal_api_perf.asc``）：

- ``PERF_DATA | Rank= | API= | DataSize/B= | BatchSize= | Commit= | Topology= |
  Metric= | Rounds= | Cycles= | AvgCycles= | SingleCoreTime/us= | Bandwidth/GB/s=``
  （``perf_result.h:157-162``）
- CSV 由 rank 0 写 ``perf_data.csv``，**含全 rank 行**，表头
  ``rank,api,DataSize/B,batch,commit,topology,metric,rounds,cycles,avg_cycles,
  SingleCoreTime/us,Bandwidth/GB/s``（``perf_result.h:256``、样例 ``:597``）
- 逐档校验行 ``[rank N] case=<len>B validation: PASS|FAIL``（样例 ``:482``）
- 终局 ``RESULT | Example=urma_normal_api_perf | Status=PASS|FAIL|INTERRUPTED``（``:793,796``）

【重要语义】``--perf_type p2p`` 是**两卡对称收发（双流并发）**口径，
与 UDMA 的单向 ``put``、UB_MEM 的单向 ``read``/``write`` **不可直接比带宽**。
"""

from __future__ import annotations

import csv
import hashlib
import os
from pathlib import Path

from ..base import Backend, BackendResult, TimingMeta

#: 任务 op -> PERF_DATA / CSV 的 API 列名
API_NAMES = {"write": "write_nbi", "read": "read_nbi",
             "notify": "write_with_notify_nbi"}

CSV_COLUMNS = ("rank", "api", "DataSize/B", "batch", "commit", "topology", "metric",
               "rounds", "cycles", "avg_cycles", "SingleCoreTime/us", "Bandwidth/GB/s")

_RESULT_PREFIX = "RESULT | Example=urma_normal_api_perf"
_CSV_NAME = "perf_data.csv"


def _kv(tokens):
    out = {}
    for token in tokens:
        key, _, value = token.partition("=")
        if key:
            out[key.strip()] = value.strip()
    return out


def parse_perf_data(text):
    rows = []
    for line in text.splitlines():
        if line.startswith("PERF_DATA"):
            rows.append(_kv(line.split("|")[1:]))
    return rows


def parse_result(text):
    for line in text.splitlines():
        if line.startswith(_RESULT_PREFIX):
            return _kv(line.split("|")[1:]).get("Status")
    return None


def parse_validation(text):
    """``[rank N] case=<len>B validation: PASS|FAIL`` → ``[(rank, case, status)]``。"""
    out = []
    for line in text.splitlines():
        if "validation:" not in line or not line.startswith("[rank "):
            continue
        head, _, status = line.partition("validation:")
        rank = int(head.split("]", 1)[0].split()[1])
        case = head.split("case=", 1)[1].strip() if "case=" in head else ""
        # 实测该行带后缀，例如 "PASS (checked 0MB per region)"，只取第一个 token
        out.append((rank, case, status.strip().split()[0] if status.strip() else ""))
    return out


def parse_csv(path):
    rows = []
    with Path(path).open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            rows.append(dict(row))
    return rows


class UrmaBackend(Backend):
    name = "aiv_urma"
    supported_scopes = ("T_submit", "T_complete")
    supported_states = ("S0_init", "S2_steady")

    def __init__(self, binary, backend_commit, cann_home=None):
        self.binary = str(binary)
        self.backend_commit = backend_commit
        self.cann_home = cann_home or os.environ.get("ASCEND_HOME_PATH", "")

    # ---------------------------------------------------------------- 能力
    def unsupported_reason(self, task):
        op = task.get("op")
        if op not in API_NAMES:
            return f"urma_normal_api_perf has no api {op!r}; supported: {', '.join(API_NAMES)}"
        state = task["resource_state"]
        if state == "S1_first":
            return ("urma_normal_api_perf 的预热轮数固定为 min(100, rounds)，无法设为 0，"
                    "因此「资源就绪后首次调用」不可测；不得用 S0_init 顶替")
        # S0 由核心用进程墙钟测，口径固定为 T_e2e，必须先于 metric/scope 判定
        if state == "S0_init":
            if task["timing_scope"] != "T_e2e":
                return "S0_init 由核心用进程墙钟测，只能对应 T_e2e"
            return None
        metric = task.get("metric", "bw")
        scope = task["timing_scope"]
        if metric == "lat" and scope != "T_submit":
            return "urma --metric lat 的计时段不含 drain，只能对应 T_submit"
        if metric == "bw" and scope != "T_complete":
            return "urma --metric bw 的计时段含末尾 drain，只能对应 T_complete"
        return super().unsupported_reason(task)

    # ---------------------------------------------------------------- 命令
    def commands(self, task, pair, port):
        size = int(task["size_bytes"])
        if size <= 0 or size & (size - 1):
            raise ValueError(f"size_bytes must be a power of two, got {size}")
        exponent = size.bit_length() - 1
        argv = [self.binary, f"tcp://127.0.0.1:{port}",
                "--ranks", str(len(pair)),
                "--perf_type", task.get("perf_type", "p2p"),
                "--exponent", str(exponent),
                "--api", task["op"],
                "--metric", task.get("metric", "bw"),
                "--commit", task.get("commit", "inline"),
                "--rounds", str(task.get("rounds", 40))]
        env = dict(os.environ)
        env["ASCEND_RT_VISIBLE_DEVICES"] = ",".join(map(str, pair))
        env["LD_LIBRARY_PATH"] = f"{self.cann_home}/lib64:{env.get('LD_LIBRARY_PATH', '')}"
        # 单进程内 fork 全部 rank
        return [("stdout", argv, env)]

    # ---------------------------------------------------------------- 回执
    def parse(self, task, pair, out_dir, exit_codes, wall_us):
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
        metric = task.get("metric", "bw")
        meta = self._meta(state, metric)

        exit_code = exit_codes.get("stdout")
        status = parse_result(text)
        if exit_code != 0 or status != "PASS":
            return BackendResult(
                raw_samples=[], timing=meta, evidence=evidence,
                correctness_status="not_applicable",
                detail=f"exit={exit_code} result={status!r}; {_error_excerpt(text)}")

        problems = []
        size = int(task["size_bytes"])
        want_case = f"{size}B"
        validations = [v for v in parse_validation(text) if v[1] == want_case]
        if not validations:
            problems.append(f"no validation lines for case={want_case}")
        else:
            expected = set(range(len(pair)))
            passed = {rank for rank, _, st in validations if st == "PASS"}
            if passed != expected:
                problems.append(
                    f"case={want_case} validation PASS on {sorted(passed)} != {sorted(expected)}")

        api_name = API_NAMES[task["op"]]
        rows = [r for r in parse_perf_data(text)
                if r.get("API") == api_name and r.get("Metric") == metric
                and r.get("DataSize/B") == str(size)]
        if len(rows) != len(pair):
            problems.append(
                f"expected {len(pair)} PERF_DATA rows for api={api_name} metric={metric} "
                f"size={size}, got {len(rows)}")

        csv_path = out / _CSV_NAME
        if not csv_path.is_file():
            problems.append(f"{_CSV_NAME} missing")
        else:
            try:
                csv_rows = parse_csv(csv_path)
            except (OSError, csv.Error) as exc:
                problems.append(f"{_CSV_NAME}: {exc}")
            else:
                picked = [r for r in csv_rows
                          if r.get("api") == api_name and r.get("metric") == metric
                          and r.get("DataSize/B") == str(size)]
                if len(picked) != len(pair):
                    problems.append(
                        f"{_CSV_NAME}: expected {len(pair)} rows for api={api_name} "
                        f"metric={metric} size={size}, got {len(picked)}")

        if problems:
            return BackendResult(raw_samples=[], timing=meta, evidence=evidence,
                                 correctness_status="fail", detail="; ".join(problems))

        if state == "S0_init":
            return BackendResult(raw_samples=[wall_us], timing=meta, evidence=evidence,
                                 correctness_status="pass")

        per_rank = {int(r["Rank"]): float(r["SingleCoreTime/us"]) for r in rows}
        # 时延取最慢 rank（docs/SCENARIO_DESIGN.md §3.3）
        slowest = max(per_rank.values())
        return BackendResult(
            raw_samples=[slowest], timing=meta, evidence=evidence,
            correctness_status="pass",
            extra_metrics=dict(
                per_rank_single_core_us=per_rank,
                commit=rows[0].get("Commit"),
                topology=rows[0].get("Topology"),
                bandwidth_GBps=float(rows[0]["Bandwidth/GB/s"]),
                cycles=int(rows[0]["Cycles"])))

    # ---------------------------------------------------------------- 内部
    def _meta(self, state, metric):
        if state == "S0_init":
            return TimingMeta(
                timing_scope="T_e2e", clock_source="host_monotonic", cycles_per_us=0.0,
                completion_semantics=("整个进程墙钟：含 fork 全部 rank、2GB 内存注册、"
                                      "建链、首次调用与完成；cycles_per_us=0 表示非设备计数器"))
        semantics = {
            "lat": ("计时段内只有发起循环，末尾**不含 drain**（final 方式的末尾 commit "
                    "也在段外）→ 纯提交路径时延；两卡**对称收发**（双流并发）"),
            "bw": ("发起全部完成后、末尾一次 drain 等收尾完成才停表 → 端到端带宽；"
                   "两卡**对称收发**（双流并发）"),
        }[metric]
        return TimingMeta(
            timing_scope="T_submit" if metric == "lat" else "T_complete",
            clock_source="device_sys_cycle(GetSystemCycle)", cycles_per_us=1000.0,
            completion_semantics=semantics + "；单轮 = Cycles / rounds")


def _error_excerpt(text, limit=3):
    hits = [line.strip() for line in text.splitlines()
            if any(marker in line.lower()
                   for marker in ("fail", "error", "ret=", "aclrtSetDevice"))]
    return " | ".join(hits[:limit]) if hits else "no error line in stdout.log"
