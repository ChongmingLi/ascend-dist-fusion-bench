"""任务执行：独立进程 + 进程组级超时 + 证据落盘。

沿用现有项目已验证的隔离做法（``ascend-comm-benchmark/standalone/suite.py:42-62``）：
``start_new_session=True`` + 超时后杀整个进程组，避免子进程残留。

**支持一次任务拉起多个进程**：UDMA perftest 每个 PE 一个进程（shmem 的
``udma_perftest`` 就是这种模型），而 UB_MEM / URMA 是单进程内 fork 全部 rank。

**并发轮询 + 提前中止**：实测出现过 pe1 变成 zombie、pe0 仍在空等 bootstrap 的情况
（对端已死，本端会一直挂到超时）。因此不逐个顺序等待，而是轮询全部进程；
任一进程非零退出就立即杀掉其余进程，避免每次失败白等一个完整超时。

目标平台是 Linux NPU 主机（用 ``os.killpg`` 杀进程组）；在 Windows 上退化为
``terminate()`` / ``kill()``，只保证本进程被结束，便于本地跑离线单测。
"""

from __future__ import annotations

import json
import os
import shlex
import signal
import subprocess
import time
from pathlib import Path

#: 超时的统一退出码（沿用现有项目约定）
TIMEOUT_EXIT = 124

#: SIGTERM 之后给进程组的宽限时间
GRACE_S = 3

#: 轮询间隔
POLL_S = 0.2

_HAS_KILLPG = hasattr(os, "killpg") and hasattr(signal, "SIGKILL")


def _kill_group(proc):
    if proc.poll() is not None:
        return
    if not _HAS_KILLPG:
        proc.terminate()
        try:
            proc.wait(timeout=GRACE_S)
        except subprocess.TimeoutExpired:
            proc.kill()
        return
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            return
        if sig == signal.SIGTERM:
            time.sleep(GRACE_S)


def normalize(launches):
    """把 ``[(name, argv, env), ...]`` 或单个 ``argv`` 归一成列表。"""
    if launches and isinstance(launches[0], str):
        return [("stdout", [str(part) for part in launches], None)]
    return [(name, [str(part) for part in argv], env)
            for name, argv, env in launches]


def run_native(launches, out_dir, timeout_s, cwd=None):
    """执行一次任务（可含多个进程），把证据写进 ``out_dir``。

    ``launches`` 可以是单个 argv，也可以是 ``[(name, argv, env), ...]``。
    落盘：``command.txt``（全部命令行）、``<name>.log``（每个进程）、
    ``native-exit.json``（``{name: exit_code}``）。

    返回 ``{name: exit_code}``；超时返回 ``TIMEOUT_EXIT``。
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    plan = normalize(launches)
    (out / "command.txt").write_text(
        "\n".join(f"{name}: {shlex.join(argv)}" for name, argv, _ in plan) + "\n",
        encoding="utf-8")

    procs, logs = {}, []
    for name, argv, env in plan:
        log = (out / f"{name}.log").open("wb")
        logs.append(log)
        procs[name] = subprocess.Popen(argv, env=env, cwd=cwd or out,
                                       stdin=subprocess.DEVNULL, stdout=log,
                                       stderr=subprocess.STDOUT,
                                       start_new_session=True)
    codes = {}
    deadline = time.monotonic() + timeout_s
    try:
        while len(codes) < len(plan):
            for name, proc in procs.items():
                if name in codes:
                    continue
                code = proc.poll()
                if code is None:
                    continue
                codes[name] = code
                if code != 0:
                    # 对端已失败：立即杀掉其余进程，不让它们空等到超时
                    for other, other_proc in procs.items():
                        if other not in codes:
                            _kill_group(other_proc)
                            other_proc.wait()
                            codes[other] = other_proc.returncode
                    break
            if len(codes) >= len(plan):
                break
            if time.monotonic() >= deadline:
                for name, proc in procs.items():
                    if name in codes:
                        continue
                    _kill_group(proc)
                    proc.wait()
                    codes[name] = TIMEOUT_EXIT
                break
            time.sleep(POLL_S)
    finally:
        for log in logs:
            log.close()
    (out / "native-exit.json").write_text(
        json.dumps(codes, indent=2) + "\n", encoding="utf-8")
    return codes
