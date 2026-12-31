import sys
import tempfile
import unittest
from pathlib import Path

from benchmark import runner


class RunNativeTests(unittest.TestCase):
    def test_writes_evidence_and_returns_exit_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "case"
            code = runner.run_native(
                [sys.executable, "-c", "print('hello')"], out, timeout_s=30)
            self.assertEqual(code, 0)
            self.assertIn("hello", (out / "stdout.log").read_text(encoding="utf-8"))
            self.assertEqual((out / "native-exit.txt").read_text(encoding="utf-8").strip(), "0")
            self.assertTrue((out / "command.txt").is_file())

    def test_non_zero_exit_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = runner.run_native(
                [sys.executable, "-c", "raise SystemExit(7)"], Path(tmp) / "case",
                timeout_s=30)
            self.assertEqual(code, 7)

    def test_timeout_returns_124_and_kills_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "case"
            code = runner.run_native(
                [sys.executable, "-c", "import time; time.sleep(30)"], out, timeout_s=1)
            self.assertEqual(code, runner.TIMEOUT_EXIT)
            self.assertEqual((out / "native-exit.txt").read_text(encoding="utf-8").strip(), "124")

    def test_creates_nested_output_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "a" / "b" / "case"
            self.assertEqual(runner.run_native(
                [sys.executable, "-c", "pass"], out, timeout_s=30), 0)
            self.assertTrue(out.is_dir())


if __name__ == "__main__":
    unittest.main()
