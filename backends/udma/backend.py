"""shmem UDMA 通信实现。

被测对象：``shmem/examples/shmem_perftest/udma_perftest``
（``aclshmemx_udma_{put,get,put_signal,put_value,put_reduce}_nbi``）。

【事实】``shmem/examples/shmem_perftest/udma_perftest/README.md``：

- ``--metric bw``：``prof_start → loop(*_nbi) → quiet → prof_end``，窗口**含 quiet**
  → ``T_complete``；``Bandwidth/GB/s = datasize × qp_count × loop_count / (window_us × 1000)``
- ``--metric lat``：测量**接口下发时延（不含完成等待）** → ``T_submit``；
  ``-t put`` 一次遍历 ``plain / qp / defer / submit`` 四种接口形态
- 仅 ``SHMEM_CYCLE_PROF_PE`` 指定的 PE 写 CSV
- 每个 PE 一个进程（``--pe-id``）
"""

from __future__ import annotations

import csv
import hashlib
import os
from pathlib import Path

from ..base import Backend, BackendResult, TimingMeta

#: bw 口径 CSV 表头（README:202-219）
BW_COLUMNS = ("DataSize/B", "Npus", "Blocks", "UBsize/KiB",
              "Bandwidth/GB/s(1000)", "Bandwidth/GiB/s(1024)",
              "CoreMaxTime/us", "SingleCoreTime/us")

#: lat 口径 CSV 表头
LAT_COLUMNS = ("DataSize/B", "Npus", "Blocks", "UBsize/KiB",
               "PlainLat/us", "QpLat/us", "DeferLat/us", "SubmitLat/us")

#: lat 的四种接口形态
LAT_VARIANTS = ("PlainLat/us", "QpLat/us", "DeferLat/us", "SubmitLat/us")

SUPPORTED_OPS = ("put", "bi_put", "get", "bi_get", "put_signal",
                 "put_value", "put_reduce")


class UdmaBackend(Backend):
    name = "shmem_udma"
    supported_scopes = ("T_submit", "T_complete")
    supported_states = ("S2_steady",)

    def __init__(self, binary, backend_commit, shmem_lib=None, cann_home=None):
        self.binary = str(binary)
        self.backend_commit = backend_commit
        self.shmem_lib = str(shmem_lib) if shmem_lib else ""
        self.cann_home = cann_home or os.environ.get("ASCEND_HOME_PATH", "")

    # ---------------------------------------------------------------- 能力
    def unsupported_reason(self, task):
        if task.get("op") not in SUPPORTED_OPS:
            return (f"udma_perftest has no op {task.get('op')!r}; "
                    f"supported: {', '.join(SUPPORTED_OPS)}")
        # S1_first：perftest 的 warmup 固定为 PERFTEST_WARMUP_ITERS=100，不可配
        if task["resource_state"] == "S1_first":
            return ("udma_perftest 的 warmup 固定为 PERFTEST_WARMUP_ITERS=100"
                    "（shmem/examples/utils/perftest_common_types.h:15），不可配，"
                    "因此「资源就绪后首次调用」不可测；不得用 S0_init 顶替")
        if task["resource_state"] == "S0_init":
            return ("udma_perftest 无「仅初始化」的测量模式；"
                    "S0 需要由核心用进程墙钟单独测，不走本后端")
        metric = task.get("metric", "bw")
        scope = task["timing_scope"]
        if metric == "bw" and scope != "T_complete":
            return "udma_perftest --metric bw 的窗口含 quiet，只能对应 T_complete"
        if metric == "lat" and scope != "T_submit":
            return "udma_perftest --metric lat 不含完成等待，只能对应 T_submit"
        return super().unsupported_reason(task)

    # ---------------------------------------------------------------- 命令
    def commands(self, task, pair, port):
        size = int(task["size_bytes"])
        if size <= 0 or size & (size - 1):
            raise ValueError(f"size_bytes must be a power of two, got {size}")
        exponent = size.bit_length() - 1
        ranks = len(pair)
        base = [self.binary,
                "--pes", str(ranks), "--gnpus", str(ranks),
                # 设备映射沿用已验证做法（remote/run_udma_sweep.sh:15,56-58）：
                # 用 ASCEND_RT_VISIBLE_DEVICES 限定可见卡，--fnpu 取可见集首个。
                "--fpe", "0", "--fnpu", "0",
                "--ipport", f"tcp://127.0.0.1:{port}",
                "-t", task["op"], "-d", task.get("dtype", "float"),
                "--exponent-range", str(exponent), str(exponent),
                "--loop-count", str(task.get("rounds", 40)),
                "--ub-size", str(task.get("ub_size_kib", 16)),
                "--metric", task.get("metric", "bw"),
                "--batch", str(task.get("batch", 0)),
                "--block-size", str(task.get("qp", 1)),
                "--shared-jetty", "0"]
        env = dict(os.environ)
        env["ASCEND_RT_VISIBLE_DEVICES"] = ",".join(map(str, pair))
        env["SHMEM_CYCLE_PROF_PE"] = "0"
        libs = [self.shmem_lib, f"{self.cann_home}/lib64", env.get("LD_LIBRARY_PATH", "")]
        env["LD_LIBRARY_PATH"] = ":".join(part for part in libs if part)
        return [(f"pe{rank}", base + ["--pe-id", str(rank)], env)
                for rank in range(ranks)]

    # ---------------------------------------------------------------- 回执
    def parse(self, task, pair, out_dir, exit_codes, wall_us):
        out = Path(out_dir)
        ranks = len(exit_codes)
        evidence = dict(
            backend_commit=self.backend_commit,
            binary_sha256=hashlib.sha256(Path(self.binary).read_bytes()).hexdigest(),
            cann_version=Path(self.cann_home).name or "unknown",
            cann_home=self.cann_home,
            evidence_uri=str(out),
        )
        metric = task.get("metric", "bw")
        meta = self._meta(metric)

        if any(code != 0 for code in exit_codes.values()):
            excerpt = self._error_excerpt(out, ranks)
            return BackendResult(
                raw_samples=[], timing=meta, evidence=evidence,
                correctness_status="not_applicable",
                detail=f"exit={exit_codes}; {excerpt}")

        problems = []
        for rank in range(ranks):
            text = (out / f"pe{rank}.log").read_text(encoding="utf-8", errors="replace")
            if "[Verification] SUCCESS" not in text:
                problems.append(f"pe{rank} missing [Verification] SUCCESS")
        row = self._read_csv(out, task, pair, metric, problems)
        if problems or row is None:
            return BackendResult(
                raw_samples=[], timing=meta, evidence=evidence,
                correctness_status="fail", detail="; ".join(problems))

        if metric == "lat":
            variants = {name: _maybe_float(row.get(name)) for name in LAT_VARIANTS}
            sample = variants["PlainLat/us"]
            if sample is None:
                return BackendResult(
                    raw_samples=[], timing=meta, evidence=evidence,
                    correctness_status="fail", detail="PlainLat/us missing or not numeric")
            return BackendResult(
                raw_samples=[sample], timing=meta, evidence=evidence,
                correctness_status="pass", extra_metrics=dict(lat_variants=variants))

        sample = _maybe_float(row.get("CoreMaxTime/us"))
        if sample is None:
            return BackendResult(
                raw_samples=[], timing=meta, evidence=evidence,
                correctness_status="fail", detail="CoreMaxTime/us missing or not numeric")
        return BackendResult(raw_samples=[sample], timing=meta, evidence=evidence,
                             correctness_status="pass",
                             extra_metrics=dict(
                                 bandwidth_GBps=_maybe_float(row.get("Bandwidth/GB/s(1000)"))))

    # ---------------------------------------------------------------- 内部
    def _meta(self, metric):
        if metric == "lat":
            return TimingMeta(
                timing_scope="T_submit",
                clock_source="shmem_builtin_prof(device cycle)",
                cycles_per_us=1000.0,
                completion_semantics=("接口下发时延，quiet 在计时窗口外；"
                                      "单窗口覆盖 loop_count 次提交后除以 loop_count；"
                                      "打点含 pipe_barrier 开销"))
        return TimingMeta(
            timing_scope="T_complete",
            clock_source="shmem_builtin_prof(device cycle)",
            cycles_per_us=1000.0,
            completion_semantics=("prof_start → loop(*_nbi) → quiet → prof_end，"
                                  "窗口含 quiet；单窗口覆盖 loop_count 次提交"))

    def _read_csv(self, out, task, pair, metric, problems):
        files = sorted((out / "output").glob("*.csv")) if (out / "output").is_dir() else []
        if len(files) != 1:
            problems.append(f"expected exactly 1 CSV under output/, got {len(files)}")
            return None
        with files[0].open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        if len(rows) != 1:
            problems.append(f"expected exactly 1 CSV data row, got {len(rows)}")
            return None
        row = rows[0]
        want = (int(task["size_bytes"]), len(pair), int(task.get("qp", 1)))
        got = (_maybe_int(row.get("DataSize/B")), _maybe_int(row.get("Npus")),
               _maybe_int(row.get("Blocks")))
        if got != want:
            problems.append(f"CSV shape {got} != expected {want}")
        return row

    def _error_excerpt(self, out, ranks, limit=3):
        hits = []
        for rank in range(ranks):
            path = out / f"pe{rank}.log"
            if not path.is_file():
                continue
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                if any(marker in line.lower()
                       for marker in ("error", "fail", "ret=", "abort")):
                    hits.append(f"pe{rank}: {line.strip()}")
        return " | ".join(hits[:limit]) if hits else "no error line in pe logs"


def _maybe_float(value):
    if value is None:
        return None
    text = str(value).strip()
    if text in ("", "-", "N/A", "nan"):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _maybe_int(value):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None
