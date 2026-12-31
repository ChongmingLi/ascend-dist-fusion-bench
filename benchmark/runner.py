"""任务执行：独立进程 + 进程组级超时 + 证据落盘。

沿用现有项目已验证的隔离做法（``ascend-comm-benchmark/standalone/suite.py:42-62``）：
``start_new_session=True`` + 超时后杀整个进程组，避免子进程残留。

目标平台是 Linux NPU 主机（用 ``os.killpg`` 杀进程组）；在 Windows 上退化为
``terminate()`` / ``kill()``，只保证本进程被结束，便于本地跑离线单测。
"""

from __future__ import annotations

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

_HAS_KILLPG = hasattr(os, "killpg") and hasattr(signal, "SIGKILL")


def _kill_group(proc):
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


def run_native(cmd, out_dir, timeout_s, env=None, cwd=None):
    """执行一次原生命令，把证据写进 ``out_dir``，返回退出码。

    落盘：``command.txt`` / ``stdout.log`` / ``native-exit.txt``。
    超时返回 ``TIMEOUT_EXIT``；``stdin`` 关闭，避免交互阻塞。
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    cmd = [str(part) for part in cmd]
    (out / "command.txt").write_text(shlex.join(cmd) + "\n", encoding="utf-8")
    with (out / "stdout.log").open("wb") as log:
        with subprocess.Popen(cmd, env=env, cwd=cwd, stdin=subprocess.DEVNULL,
                              stdout=log, stderr=subprocess.STDOUT,
                              start_new_session=True) as proc:
            try:
                code = proc.wait(timeout=timeout_s)
            except subprocess.TimeoutExpired:
                _kill_group(proc)
                proc.wait()
                code = TIMEOUT_EXIT
    (out / "native-exit.txt").write_text(f"{code}\n", encoding="utf-8")
    return code
