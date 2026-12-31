"""UB_MEM backend 单测。

解析器用 **2026-12-31 远程真实运行输出** 做夹具，避免解析口径靠猜。
"""

import tempfile
import unittest
from pathlib import Path

from backends.ubmem import (CSV_COLUMNS, UbmemBackend, parse_csv, parse_perf_data,
                            parse_result, parse_validation)

# 远程 CANN 9.2.0 / 卡 (4,6) / 1 MiB / read,write / block_dim=1 / bw / rounds=40 的真实输出
REAL_STDOUT = """[rank 0] HCCL buffer: local=419430400B, remote=419430400B, capacity per region=209715200B
[rank 1] HCCL buffer: local=419430400B, remote=419430400B, capacity per region=209715200B
[rank 0] config: DataSize=1048576B..1048576B (1 cases), test=read,write, block_dim=1, metric=bw, rounds=40
[rank 1] config: DataSize=1048576B..1048576B (1 cases), test=read,write, block_dim=1, metric=bw, rounds=40
[rank 1] case=1048576B op=read direction=uni block_dim=1 metric=bw validation: PASS
PERF_DATA | Rank=0 | API=read | DataSize/B=1048576 | BlockDim=1 | TotalSize/B=1048576 | Direction=uni | Metric=bw | Rounds=40 | Cycles=1164126 | AvgCycles=29103.1500 | SingleCoreTime/us=29.103150 | Bandwidth/GB/s=36.0296
[rank 0] case=1048576B op=read direction=uni block_dim=1 metric=bw validation: PASS
PERF_DATA | Rank=0 | API=write | DataSize/B=1048576 | BlockDim=1 | TotalSize/B=1048576 | Direction=uni | Metric=bw | Rounds=40 | Cycles=1881978 | AvgCycles=47049.4500 | SingleCoreTime/us=47.049450 | Bandwidth/GB/s=22.2867

[rank 0] ===== ubmem_perf: PASS =====
[rank 0] perf data written to perf_data_rank0.csv (2 rows)
[rank 1] case=1048576B op=write direction=uni block_dim=1 metric=bw validation: PASS

[rank 1] ===== ubmem_perf: PASS =====
RESULT | Example=ubmem_perf | Status=PASS
"""

# 实测带表头（2026-12-31 远程）；表头大小写不统一，见 backend.CSV_COLUMNS
REAL_CSV = """rank,api,DataSize/B,block_dim,TotalSize/B,direction,metric,rounds,cycles,avg_cycles,SingleCoreTime/us,Bandwidth/GB/s
0,read,1048576,1,1048576,uni,bw,40,1164126,29103.1500,29.103150,36.0296
0,write,1048576,1,1048576,uni,bw,40,1881978,47049.4500,47.049450,22.2867
"""

# 无表头的历史产物，必须仍能解析
LEGACY_CSV = """0,read,1048576,1,1048576,uni,bw,40,1164126,29103.1500,29.103150,36.0296
0,write,1048576,1,1048576,uni,bw,40,1881978,47049.4500,47.049450,22.2867
"""

# 卡 (2,3) 上的真实失败输出
FAIL_STDOUT = """ubmem_perf.asc:212: acl call failed, ret=507033
RESULT | Example=ubmem_perf | Status=FAIL
"""


def task(**over):
    base = {"task_id": "t", "op": "read", "size_bytes": 1048576, "block_dim": 1,
            "metric": "bw", "rounds": 40,
            "ranks": 2, "resource_state": "S2_steady", "timing_scope": "T_complete"}
    base.update(over)
    return base


class ParserTests(unittest.TestCase):
    def test_perf_data(self):
        rows = parse_perf_data(REAL_STDOUT)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["API"], "read")
        self.assertEqual(rows[0]["SingleCoreTime/us"], "29.103150")
        self.assertEqual(rows[1]["Bandwidth/GB/s"], "22.2867")

    def test_validation(self):
        rows = parse_validation(REAL_STDOUT)
        self.assertEqual(len(rows), 3)
        self.assertEqual({r["rank"] for r in rows}, {0, 1})
        self.assertTrue(all(r["validation"] == "PASS" for r in rows))
        self.assertEqual({r["op"] for r in rows}, {"read", "write"})

    def test_result(self):
        self.assertEqual(parse_result(REAL_STDOUT), "PASS")
        self.assertEqual(parse_result(FAIL_STDOUT), "FAIL")
        self.assertIsNone(parse_result("no result line"))

    def test_csv_with_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "perf_data_rank0.csv"
            path.write_text(REAL_CSV, encoding="utf-8")
            rows = parse_csv(path)
        self.assertEqual(len(rows), 2)          # 表头不算数据行
        self.assertEqual(rows[0]["api"], "read")
        self.assertEqual(rows[0]["cycles"], "1164126")
        self.assertEqual(set(rows[0]), set(CSV_COLUMNS))

    def test_csv_without_header_is_still_parsed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "perf_data_rank0.csv"
            path.write_text(LEGACY_CSV, encoding="utf-8")
            rows = parse_csv(path)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["api"], "read")

    def test_csv_column_count_is_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.csv"
            path.write_text("0,read,1\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                parse_csv(path)


class CapabilityTests(unittest.TestCase):
    def setUp(self):
        self.backend = UbmemBackend("/nonexistent", "abc123")

    def test_supported_combinations(self):
        self.assertIsNone(self.backend.unsupported_reason(
            task(resource_state="S2_steady", timing_scope="T_complete")))
        self.assertIsNone(self.backend.unsupported_reason(
            task(resource_state="S0_init", timing_scope="T_e2e")))

    def test_s1_first_is_unsupported_with_reason(self):
        reason = self.backend.unsupported_reason(task(resource_state="S1_first"))
        self.assertIn("min(100, rounds)", reason)
        self.assertIn("不得用 S0_init 顶替", reason)

    def test_t_submit_is_unsupported_with_reason(self):
        reason = self.backend.unsupported_reason(task(timing_scope="T_submit"))
        self.assertIn("没有仅提交口径", reason)

    def test_meaningless_combination_is_rejected(self):
        reason = self.backend.unsupported_reason(
            task(resource_state="S2_steady", timing_scope="T_e2e"))
        self.assertIn("不支持组合", reason)


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.backend = UbmemBackend("/bin/ubmem_perf", "abc123", cann_home="/cann")

    def test_command_shape(self):
        launches = self.backend.commands(task(), (4, 6), 29741)
        self.assertEqual(len(launches), 1)
        name, argv, env = launches[0]
        self.assertEqual(name, "stdout")
        self.assertEqual(argv[0], "/bin/ubmem_perf")
        self.assertEqual(argv[1], "tcp://127.0.0.1:29741")
        self.assertIn("-t", argv)
        self.assertEqual(argv[argv.index("-t") + 1], "read")
        self.assertEqual(argv[argv.index("--exponent") + 1], "20")   # 1 MiB
        self.assertEqual(argv[argv.index("--rounds") + 1], "40")
        self.assertEqual(env["ASCEND_RT_VISIBLE_DEVICES"], "4,6")
        self.assertIn("/cann/lib64", env["LD_LIBRARY_PATH"])

    def test_non_power_of_two_is_rejected(self):
        with self.assertRaises(ValueError):
            self.backend.commands(task(size_bytes=1000), (4, 6), 1)


class ParseResultTests(unittest.TestCase):
    def _out(self, stdout, csv=REAL_CSV):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        out = Path(tmp.name)
        (out / "stdout.log").write_text(stdout, encoding="utf-8")
        if csv is not None:
            (out / "perf_data_rank0.csv").write_text(csv, encoding="utf-8")
        return out

    def _backend(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        binary = Path(tmp.name) / "ubmem_perf"
        binary.write_bytes(b"fake-binary")
        return UbmemBackend(str(binary), "abc123", cann_home="/usr/local/Ascend/cann-9.2.0")

    def test_steady_state_pass(self):
        out = self._out(REAL_STDOUT)
        result = self._backend().parse(task(), (4, 6), out, {"stdout": 0}, 123.0)
        self.assertEqual(result.correctness_status, "pass")
        self.assertEqual(result.raw_samples, [29.10315])
        self.assertEqual(result.timing.timing_scope, "T_complete")
        self.assertEqual(result.timing.cycles_per_us, 1000.0)
        self.assertEqual(result.evidence["cann_version"], "cann-9.2.0")
        self.assertEqual(result.evidence["backend_commit"], "abc123")
        self.assertEqual(len(result.evidence["binary_sha256"]), 64)

    def test_init_state_uses_wall_clock(self):
        out = self._out(REAL_STDOUT)
        result = self._backend().parse(
            task(resource_state="S0_init", timing_scope="T_e2e"), (4, 6), out,
                                      {"stdout": 0}, 987654.0)
        self.assertEqual(result.correctness_status, "pass")
        self.assertEqual(result.raw_samples, [987654.0])
        self.assertEqual(result.timing.timing_scope, "T_e2e")
        self.assertEqual(result.timing.cycles_per_us, 0.0)

    def test_device_setup_failure_is_not_a_correctness_failure(self):
        out = self._out(FAIL_STDOUT, csv=None)
        result = self._backend().parse(task(), (4, 6), out, {"stdout": 1}, 5.0)
        self.assertEqual(result.correctness_status, "not_applicable")
        self.assertEqual(result.raw_samples, [])
        self.assertIn("result='FAIL'", result.detail)

    def test_wrong_op_is_a_correctness_failure(self):
        out = self._out(REAL_STDOUT)
        result = self._backend().parse(task(op="bi_read"), (4, 6), out, {"stdout": 0}, 1.0)
        self.assertEqual(result.correctness_status, "fail")
        self.assertIn("bi_read", result.detail)

    def test_wrong_rounds_is_a_correctness_failure(self):
        out = self._out(REAL_STDOUT)
        result = self._backend().parse(task(rounds=80), (4, 6), out, {"stdout": 0}, 1.0)
        self.assertEqual(result.correctness_status, "fail")
        self.assertIn("Rounds", result.detail)

    def test_missing_csv_is_a_correctness_failure(self):
        out = self._out(REAL_STDOUT, csv=None)
        result = self._backend().parse(task(), (4, 6), out, {"stdout": 0}, 1.0)
        self.assertEqual(result.correctness_status, "fail")
        self.assertIn("perf_data_rank0.csv missing", result.detail)

    def test_csv_row_count_mismatch_is_caught(self):
        out = self._out(REAL_STDOUT, csv=REAL_CSV.splitlines()[0] + "\n")
        result = self._backend().parse(task(), (4, 6), out, {"stdout": 0}, 1.0)
        self.assertEqual(result.correctness_status, "fail")
        self.assertIn("CSV data rows", result.detail)


if __name__ == "__main__":
    unittest.main()
