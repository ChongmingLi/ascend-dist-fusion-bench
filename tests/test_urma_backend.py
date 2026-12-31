"""AIV URMA backend 单测。

⚠️ 夹具按 ``examples/aicore/utils/perf_result.h:157-162,256`` 与样例
``urma_normal_api_perf.asc:482,597,796`` 的**输出契约构造**，尚未经实跑验证；
首次实跑后必须用真实输出替换（TODO）。
"""

import tempfile
import unittest
from pathlib import Path

from backends.urma import (API_NAMES, CSV_COLUMNS, UrmaBackend, parse_csv,
                           parse_perf_data, parse_result, parse_validation)

TASK_BW = {"task_id": "t", "op": "write", "size_bytes": 4096, "metric": "bw",
           "commit": "inline", "perf_type": "p2p", "rounds": 40, "ranks": 2,
           "resource_state": "S2_steady", "timing_scope": "T_complete"}

TASK_LAT = dict(TASK_BW, metric="lat", timing_scope="T_submit")

# 按 perf_result.h:157-162 的 PERF_DATA 格式构造
STDOUT = """[rank 0] case=4096B: len=4096B rounds=40, api=write_nbi, commit=inline, metric=bw, rounds=40
PERF_DATA | Rank=0 | API=write_nbi | DataSize/B=4096 | BatchSize=1 | Commit=inline | Topology=p2p | Metric=bw | Rounds=40 | Cycles=1200000 | AvgCycles=30000.0000 | SingleCoreTime/us=30.000000 | Bandwidth/GB/s=0.1365
[rank 0] case=4096B validation: PASS
PERF_DATA | Rank=1 | API=write_nbi | DataSize/B=4096 | BatchSize=1 | Commit=inline | Topology=p2p | Metric=bw | Rounds=40 | Cycles=1400000 | AvgCycles=35000.0000 | SingleCoreTime/us=35.000000 | Bandwidth/GB/s=0.1170
[rank 1] case=4096B validation: PASS

[rank 0] ===== urma_normal_api_perf: PASS =====
[rank 0] perf data written to perf_data.csv (2 rows)
RESULT | Example=urma_normal_api_perf | Status=PASS
"""

CSV = ("rank,api,DataSize/B,batch,commit,topology,metric,rounds,cycles,avg_cycles,"
       "SingleCoreTime/us,Bandwidth/GB/s\n"
       "0,write_nbi,4096,1,inline,p2p,bw,40,1200000,30000.0000,30.000000,0.1365\n"
       "1,write_nbi,4096,1,inline,p2p,bw,40,1400000,35000.0000,35.000000,0.1170\n")

FAIL_STDOUT = ("[rank 0][FAIL] case=4096B aclrtSynchronizeStream = 507033\n"
               "RESULT | Example=urma_normal_api_perf | Status=FAIL\n")


def backend():
    tmp = tempfile.TemporaryDirectory()
    binary = Path(tmp.name) / "urma_normal_api_perf"
    binary.write_bytes(b"fake")
    return UrmaBackend(str(binary), "f192bd81",
                       cann_home="/usr/local/Ascend/cann-9.2.0"), tmp


class ParserTests(unittest.TestCase):
    def test_perf_data(self):
        rows = parse_perf_data(STDOUT)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["API"], "write_nbi")
        self.assertEqual(rows[1]["Rank"], "1")
        self.assertEqual(rows[0]["Commit"], "inline")
        self.assertEqual(rows[0]["Topology"], "p2p")

    def test_result(self):
        self.assertEqual(parse_result(STDOUT), "PASS")
        self.assertEqual(parse_result(FAIL_STDOUT), "FAIL")
        self.assertIsNone(parse_result("nothing"))

    def test_validation(self):
        rows = parse_validation(STDOUT)
        self.assertEqual(rows, [(0, "4096B", "PASS"), (1, "4096B", "PASS")])

    def test_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "perf_data.csv"
            path.write_text(CSV, encoding="utf-8")
            rows = parse_csv(path)
        self.assertEqual(len(rows), 2)
        self.assertEqual(set(rows[0]), set(CSV_COLUMNS))
        self.assertEqual(rows[1]["SingleCoreTime/us"], "35.000000")


class CapabilityTests(unittest.TestCase):
    def setUp(self):
        self.backend, self.tmp = backend()
        self.addCleanup(self.tmp.cleanup)

    def test_supported(self):
        self.assertIsNone(self.backend.unsupported_reason(TASK_BW))
        self.assertIsNone(self.backend.unsupported_reason(TASK_LAT))
        self.assertIsNone(self.backend.unsupported_reason(
            dict(TASK_BW, resource_state="S0_init", timing_scope="T_e2e")))

    def test_metric_scope_mismatch(self):
        # TASK_BW 是 metric=bw，配 T_submit 不合法
        self.assertIn("只能对应 T_complete",
                      self.backend.unsupported_reason(dict(TASK_BW, timing_scope="T_submit")))
        # TASK_LAT 是 metric=lat，配 T_complete 不合法
        self.assertIn("只能对应 T_submit",
                      self.backend.unsupported_reason(dict(TASK_LAT, timing_scope="T_complete")))

    def test_s0_requires_t_e2e(self):
        self.assertIn("只能对应 T_e2e", self.backend.unsupported_reason(
            dict(TASK_BW, resource_state="S0_init", timing_scope="T_complete")))

    def test_s1_first_unsupported(self):
        self.assertIn("min(100, rounds)",
                      self.backend.unsupported_reason(dict(TASK_BW, resource_state="S1_first")))

    def test_unknown_api(self):
        self.assertIn("no api", self.backend.unsupported_reason(dict(TASK_BW, op="put")))

    def test_api_name_mapping(self):
        self.assertEqual(API_NAMES, {"write": "write_nbi", "read": "read_nbi",
                                     "notify": "write_with_notify_nbi"})


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.backend, self.tmp = backend()
        self.addCleanup(self.tmp.cleanup)

    def test_command_shape(self):
        launches = self.backend.commands(TASK_BW, (4, 6), 29751)
        self.assertEqual(len(launches), 1)
        name, argv, env = launches[0]
        self.assertEqual(name, "stdout")
        self.assertEqual(argv[argv.index("--ranks") + 1], "2")
        self.assertEqual(argv[argv.index("--exponent") + 1], "12")
        self.assertEqual(argv[argv.index("--api") + 1], "write")
        self.assertEqual(argv[argv.index("--metric") + 1], "bw")
        self.assertEqual(argv[argv.index("--commit") + 1], "inline")
        self.assertEqual(env["ASCEND_RT_VISIBLE_DEVICES"], "4,6")

    def test_non_power_of_two(self):
        with self.assertRaises(ValueError):
            self.backend.commands(dict(TASK_BW, size_bytes=1000), (4, 6), 1)


class ParseResultTests(unittest.TestCase):
    def _out(self, stdout=STDOUT, csv=CSV):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        out = Path(tmp.name)
        (out / "stdout.log").write_text(stdout, encoding="utf-8")
        if csv is not None:
            (out / "perf_data.csv").write_text(csv, encoding="utf-8")
        return out

    def test_bw_pass_takes_slowest_rank(self):
        b, tmp = backend()
        self.addCleanup(tmp.cleanup)
        result = b.parse(TASK_BW, (4, 6), self._out(), {"stdout": 0}, 1.0)
        self.assertEqual(result.correctness_status, "pass")
        self.assertEqual(result.raw_samples, [35.0])       # 最慢 rank
        self.assertEqual(result.timing.timing_scope, "T_complete")
        self.assertEqual(result.extra_metrics["per_rank_single_core_us"], {0: 30.0, 1: 35.0})
        self.assertEqual(result.extra_metrics["commit"], "inline")
        self.assertEqual(result.extra_metrics["topology"], "p2p")

    def test_s0_uses_wall_clock(self):
        b, tmp = backend()
        self.addCleanup(tmp.cleanup)
        result = b.parse(dict(TASK_BW, resource_state="S0_init", timing_scope="T_e2e"),
                         (4, 6), self._out(), {"stdout": 0}, 987654.0)
        self.assertEqual(result.correctness_status, "pass")
        self.assertEqual(result.raw_samples, [987654.0])
        self.assertEqual(result.timing.timing_scope, "T_e2e")
        self.assertEqual(result.timing.cycles_per_us, 0.0)

    def test_failure_is_not_applicable(self):
        b, tmp = backend()
        self.addCleanup(tmp.cleanup)
        result = b.parse(TASK_BW, (4, 6), self._out(FAIL_STDOUT, None), {"stdout": 1}, 1.0)
        self.assertEqual(result.correctness_status, "not_applicable")
        self.assertIn("result='FAIL'", result.detail)

    def test_missing_csv_is_a_failure(self):
        b, tmp = backend()
        self.addCleanup(tmp.cleanup)
        result = b.parse(TASK_BW, (4, 6), self._out(csv=None), {"stdout": 0}, 1.0)
        self.assertEqual(result.correctness_status, "fail")
        self.assertIn("perf_data.csv missing", result.detail)

    def test_wrong_size_is_a_failure(self):
        b, tmp = backend()
        self.addCleanup(tmp.cleanup)
        result = b.parse(dict(TASK_BW, size_bytes=8192), (4, 6), self._out(),
                         {"stdout": 0}, 1.0)
        self.assertEqual(result.correctness_status, "fail")
        self.assertIn("no validation lines for case=8192B", result.detail)


if __name__ == "__main__":
    unittest.main()
