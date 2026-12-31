"""编排单测：门控、换卡对重试、状态分类。

不触碰真实设备 —— ``gate.select_pair`` 与 ``runner.run_native`` 被替换成假实现。
"""

import tempfile
import unittest
from pathlib import Path

from backends.base import BackendResult, TimingMeta
from benchmark import orchestrate, runner

CONFIG = {
    "run_id": "r", "scenario": "s", "backend": "fake", "devices": [4, 6],
    "device_pairs": [[4, 6], [2, 3]],
    "tasks": [], "measure": {"repeats": 2, "warmup": 40, "samples": 40},
    "gate": {"health": "OK", "max_usage_pct": 5, "consecutive": 3},
}

TASK = {"task_id": "t", "op": "read", "size_bytes": 4096, "ranks": 2,
        "resource_state": "S2_steady", "timing_scope": "T_complete"}

META = TimingMeta("T_complete", "device_sys_cycle", 1000.0, "rounds total")

DEVICE_FAIL = BackendResult(
    raw_samples=[], timing=META, evidence={}, correctness_status="not_applicable",
    detail="exit=1 result='FAIL'; ubmem_perf.asc:212: acl call failed, ret=507033")

CODE_FAIL = BackendResult(
    raw_samples=[], timing=META, evidence={}, correctness_status="fail",
    detail="PERF_DATA Rounds='40' != '80'")

OK = BackendResult(raw_samples=[10.0], timing=META,
                   evidence={"cann_version": "cann-9.2.0", "backend_commit": "abc"},
                   correctness_status="pass")


class FakeBackend:
    name = "fake"

    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    def unsupported_reason(self, task):
        return None

    def commands(self, task, pair, port):
        self.calls.append(tuple(pair))
        return [("stdout", ["fake-binary"], {})]

    def parse(self, task, pair, out_dir, exit_codes, wall_us):
        return self.results.pop(0)


class OrchestrateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.results_dir = Path(self.tmp.name)
        self._select = orchestrate.gate.select_pair
        self._run = orchestrate.runner.run_native
        def fake_run(launches, out_dir, timeout_s, cwd=None):
            Path(out_dir).mkdir(parents=True, exist_ok=True)
            return {name: 0 for name, _, _ in runner.normalize(launches)}
        orchestrate.runner.run_native = fake_run
        self.addCleanup(self._restore)

    def _restore(self):
        orchestrate.gate.select_pair = self._select
        orchestrate.runner.run_native = self._run

    def _pair_sequence(self, pairs):
        """按顺序循环返回卡对，但只返回仍在 candidates 里的（模拟门控过滤）。"""
        pairs = [tuple(pair) for pair in pairs]
        cursor = {"index": 0}

        def select(candidates, policy):
            allowed = [tuple(c) for c in candidates]
            for _ in range(len(pairs)):
                pair = pairs[cursor["index"] % len(pairs)]
                cursor["index"] += 1
                if pair in allowed:
                    return pair, "ok"
            return None, "none usable"
        orchestrate.gate.select_pair = select

    def test_unsupported_task_is_recorded_without_running(self):
        class Unsupported(FakeBackend):
            def unsupported_reason(self, task):
                return "S1 不可测"
        record = orchestrate.run_task(CONFIG, TASK, Unsupported([]), self.results_dir,
                                      CONFIG["gate"], 10)
        self.assertEqual(record["status"], "unsupported")
        self.assertEqual(record["detail"], "S1 不可测")

    def test_device_setup_failure_retries_next_pair(self):
        self._pair_sequence([(4, 6), (2, 3)])
        backend = FakeBackend([DEVICE_FAIL, OK, OK])
        record = orchestrate.run_task(CONFIG, TASK, backend, self.results_dir,
                                      CONFIG["gate"], 10)
        self.assertEqual(record["status"], "pass")
        self.assertEqual(backend.calls[0], (4, 6))
        self.assertEqual(backend.calls[1], (2, 3))
        self.assertEqual(record["raw_samples"], [10.0, 10.0])
        self.assertEqual(record["cann_version"], "cann-9.2.0")

    def test_failed_pair_is_not_retried_in_later_repeats(self):
        """任务级排除：候选数 x 重复数次的进程启动会让运行时间失控。"""
        self._pair_sequence([(4, 6), (2, 3)])
        backend = FakeBackend([DEVICE_FAIL, OK, OK])
        record = orchestrate.run_task(CONFIG, TASK, backend, self.results_dir,
                                      CONFIG["gate"], 10)
        self.assertEqual(record["status"], "pass")
        # rep0: (4,6) 失败 -> (2,3) 成功；rep1 只应再用 (2,3)，不再回 (4,6)
        self.assertEqual(backend.calls, [(4, 6), (2, 3), (2, 3)])

    def test_all_pairs_device_failure_is_unavailable(self):
        self._pair_sequence([(4, 6), (2, 3)])
        backend = FakeBackend([DEVICE_FAIL, DEVICE_FAIL])
        record = orchestrate.run_task(CONFIG, TASK, backend, self.results_dir,
                                      CONFIG["gate"], 10)
        self.assertEqual(record["status"], "unavailable")
        self.assertIn("507033", record["detail"])

    def test_code_failure_is_failed_and_not_retried(self):
        self._pair_sequence([(4, 6), (2, 3)])
        backend = FakeBackend([CODE_FAIL])
        record = orchestrate.run_task(CONFIG, TASK, backend, self.results_dir,
                                      CONFIG["gate"], 10)
        self.assertEqual(record["status"], "failed")
        self.assertEqual(len(backend.calls), 1)

    def test_no_usable_pair_is_unavailable(self):
        orchestrate.gate.select_pair = lambda c, p: (None, "all busy")
        record = orchestrate.run_task(CONFIG, TASK, FakeBackend([]), self.results_dir,
                                      CONFIG["gate"], 10)
        self.assertEqual(record["status"], "unavailable")
        self.assertIn("all busy", record["detail"])

    def test_retry_evidence_dir_is_preserved(self):
        self._pair_sequence([(4, 6), (2, 3)])
        orchestrate.run_task(CONFIG, TASK, FakeBackend([DEVICE_FAIL, OK, OK]),
                             self.results_dir, CONFIG["gate"], 10)
        self.assertTrue((self.results_dir / "raw" / "t" / "rep00.attempt1").is_dir())


class ClassificationTests(unittest.TestCase):
    def test_device_setup_markers(self):
        self.assertTrue(orchestrate.is_device_setup_failure("ret=507033"))
        self.assertTrue(orchestrate.is_device_setup_failure("aclrtSetDevice failed"))
        self.assertFalse(orchestrate.is_device_setup_failure("Rounds mismatch"))


if __name__ == "__main__":
    unittest.main()
