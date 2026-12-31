"""报告与数据质量清单单测。"""

import unittest

from benchmark import report
from benchmark import stats


def record(**over):
    samples = [10.0, 10.0, 10.0, 10.0, 10.0, 12.0]
    latency = stats.latency_summary(samples)
    base = {
        "record_id": "r", "scenario_id": "s", "task_id": "t", "backend_id": "aiv_ubmem",
        "timestamp": "2026-12-31T00:00:00+00:00", "op": "read", "dtype": "float",
        "size_bytes": 4096, "ranks": 2, "device_ids": [4, 6],
        "resource_state": "S2_steady", "process_boundary": "one process per point",
        "timing_scope": "T_complete", "clock_source": "device_sys_cycle",
        "cycles_per_us": 1000.0, "completion_semantics": "rounds total",
        "repeats": 6, "warmup": 40, "samples": 40, "raw_samples": samples,
        "latency": latency,
        "algbw_GBps": stats.algbw_gbps(4096, latency["inliers"]["mean_us"]),
        "busbw_GBps": None, "bus_factor": None, "startup_segments": {},
        "correctness_status": "pass", "status": "pass", "detail": "", "exit_code": 0,
        "device_model": "Ascend950PR", "cann_version": "cann-9.2.0",
        "driver_version": "26.2.rc1", "backend_commit": "abc", "binary_sha256": "def",
        "evidence_uri": "raw/t", "gate_scope": "calibration",
    }
    base.update(over)
    return base


CONFIG = {"run_id": "r", "scenario": "s", "devices": [4, 6],
          "device_pairs": [[4, 6], [2, 3]]}


class QualityTests(unittest.TestCase):
    def _levels(self, records):
        return {level for level, _ in report.quality_issues(records)}

    def test_clean_run_has_only_info(self):
        levels = self._levels([record()])
        self.assertNotIn("ERROR", levels)
        self.assertNotIn("WARN", levels)
        self.assertIn("INFO", levels)

    def test_missing_measurement_is_warned(self):
        issues = report.quality_issues(
            [record(), record(task_id="t2", status="unavailable", detail="card busy",
                              correctness_status="not_applicable", latency=None,
                              algbw_GBps=None, raw_samples=[])])
        self.assertTrue(any("缺测 1/2" in m for _, m in issues))

    def test_thin_repeats_is_an_error(self):
        issues = report.quality_issues([record(repeats=3)])
        self.assertTrue(any(level == "ERROR" and "重复次数" in m for level, m in issues))

    def test_mixed_cann_versions_is_an_error(self):
        issues = report.quality_issues([record(), record(task_id="t2",
                                                         cann_version="cann-9.3.0")])
        self.assertTrue(any(level == "ERROR" and "CANN 版本不一致" in m
                            for level, m in issues))

    def test_non_monotonic_curve_is_warned(self):
        small = record(task_id="small", size_bytes=1024)
        big = record(task_id="big", size_bytes=1048576)
        big["latency"] = {**big["latency"], "p50_us": 1.0}
        issues = report.quality_issues([small, big])
        self.assertTrue(any("非单调" in m for _, m in issues))

    def test_degraded_scope_is_an_error(self):
        issues = report.quality_issues([record(gate_scope="degraded")])
        self.assertTrue(any(level == "ERROR" and "degraded" in m
                            for level, m in issues))

    def test_monotonic_check_never_mixes_timing_scopes(self):
        """跨口径比较是设计明令禁止的（docs/SCENARIO_DESIGN.md §3.4）。"""
        small_bw = record(task_id="bw-64", size_bytes=64, timing_scope="T_complete")
        small_bw["latency"] = {**small_bw["latency"], "p50_us": 0.665}
        big_lat = record(task_id="lat-4096", size_bytes=4096, timing_scope="T_submit")
        big_lat["latency"] = {**big_lat["latency"], "p50_us": 0.181}
        issues = report.quality_issues([small_bw, big_lat])
        self.assertFalse(any("非单调" in m for _, m in issues),
                         "不同 timing_scope 的点不得被拿来做单调性比较")

    def test_monotonic_check_still_works_within_one_scope(self):
        small = record(task_id="s", size_bytes=1024, timing_scope="T_complete")
        small["latency"] = {**small["latency"], "p50_us": 5.0}
        big = record(task_id="b", size_bytes=1048576, timing_scope="T_complete")
        big["latency"] = {**big["latency"], "p50_us": 1.0}
        issues = report.quality_issues([small, big])
        self.assertTrue(any("非单调" in m and "T_complete" in m for _, m in issues))

    def test_detail_pipes_are_escaped_in_the_table(self):
        text = report.render(CONFIG, [record(task_id="t2", status="failed",
                                             detail="a | b | c",
                                             correctness_status="not_applicable",
                                             latency=None, algbw_GBps=None,
                                             raw_samples=[])])
        self.assertIn("a \\| b \\| c", text)

    def test_snapshot_limitation_is_always_stated(self):
        issues = report.quality_issues([record()])
        self.assertTrue(any("无法证明整个计时期间独占设备" in m for _, m in issues))


class RenderTests(unittest.TestCase):
    def test_report_has_mandatory_sections(self):
        text = report.render(CONFIG, [record(),
                                      record(task_id="t2", status="unsupported",
                                             detail="S1 不可测",
                                             correctness_status="not_applicable",
                                             latency=None, algbw_GBps=None,
                                             raw_samples=[])])
        self.assertIn("## 1. 结果", text)
        self.assertIn("## 2. 未通过 / 不支持 / 缺测", text)
        self.assertIn("## 3. 数据质量清单（强制）", text)
        self.assertIn("## 4. 口径说明", text)
        self.assertIn("S1 不可测", text)
        self.assertIn("T_complete", text)


if __name__ == "__main__":
    unittest.main()
