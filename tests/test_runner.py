"""runner 单测：多进程启动、证据落盘、超时。"""

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

from benchmark import runner


class RunNativeTests(unittest.TestCase):
    def test_single_argv_writes_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "case"
            codes = runner.run_native(
                [sys.executable, "-c", "print('hello')"], out, timeout_s=30)
            self.assertEqual(codes, {"stdout": 0})
            self.assertIn("hello", (out / "stdout.log").read_text(encoding="utf-8"))
            self.assertEqual(json.loads((out / "native-exit.json").read_text(encoding="utf-8")),
                             {"stdout": 0})
            self.assertIn("stdout:", (out / "command.txt").read_text(encoding="utf-8"))

    def test_non_zero_exit_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            codes = runner.run_native(
                [sys.executable, "-c", "raise SystemExit(7)"], Path(tmp) / "case",
                timeout_s=30)
            self.assertEqual(codes, {"stdout": 7})

    def test_timeout_returns_124(self):
        with tempfile.TemporaryDirectory() as tmp:
            codes = runner.run_native(
                [sys.executable, "-c", "import time; time.sleep(30)"],
                Path(tmp) / "case", timeout_s=1)
            self.assertEqual(codes, {"stdout": runner.TIMEOUT_EXIT})

    def test_creates_nested_output_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "a" / "b" / "case"
            self.assertEqual(runner.run_native(
                [sys.executable, "-c", "pass"], out, timeout_s=30), {"stdout": 0})
            self.assertTrue(out.is_dir())

    def test_multi_process_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "case"
            launches = [("pe0", [sys.executable, "-c", "print('p0')"], None),
                        ("pe1", [sys.executable, "-c", "print('p1')"], None)]
            codes = runner.run_native(launches, out, timeout_s=30)
            self.assertEqual(codes, {"pe0": 0, "pe1": 0})
            self.assertIn("p0", (out / "pe0.log").read_text(encoding="utf-8"))
            self.assertIn("p1", (out / "pe1.log").read_text(encoding="utf-8"))
            self.assertEqual(json.loads((out / "native-exit.json").read_text(encoding="utf-8")),
                             {"pe0": 0, "pe1": 0})

    def test_failing_peer_aborts_the_rest_early(self):
        """一个进程非零退出时，其余进程必须被立即杀掉，而不是空等到超时。"""
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "case"
            launches = [("pe0", [sys.executable, "-c", "import time; time.sleep(60)"], None),
                        ("pe1", [sys.executable, "-c", "raise SystemExit(153)"], None)]
            started = time.monotonic()
            codes = runner.run_native(launches, out, timeout_s=60)
            elapsed = time.monotonic() - started
        self.assertEqual(codes["pe1"], 153)
        self.assertNotEqual(codes["pe0"], 0)
        self.assertLess(elapsed, 30, "应提前中止，而不是等满 60 秒超时")

    def test_normalize_accepts_both_forms(self):
        self.assertEqual(runner.normalize(["a", "b"]),
                         [("stdout", ["a", "b"], None)])
        self.assertEqual(runner.normalize([("x", ["a"], {"K": "V"})]),
                         [("x", ["a"], {"K": "V"})])


if __name__ == "__main__":
    unittest.main()
