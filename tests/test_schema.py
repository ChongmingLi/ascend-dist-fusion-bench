import unittest

from benchmark import schema, stats


def base_record(**overrides):
    samples = [10.0, 10.0, 10.0, 10.0, 10.0, 12.0]
    summary = stats.latency_summary(samples)
    record = {
        "record_id": "r1", "scenario_id": "startup_overhead", "task_id": "t1",
        "backend_id": "example", "timestamp": "2026-12-31T00:00:00+00:00",
        "op": "put", "dtype": "float", "size_bytes": 4096, "ranks": 2,
        "device_ids": [0, 1], "resource_state": "S2_steady",
        "process_boundary": "one process per point",
        "timing_scope": "T_complete", "clock_source": "device_sys_cycle",
        "cycles_per_us": 1000.0, "completion_semantics": "quiet inside window",
        "raw_samples": samples,
        "latency": summary,
        "algbw_GBps": stats.algbw_gbps(4096, summary["inliers"]["mean_us"]),
        "busbw_GBps": None, "bus_factor": None,
        "startup_segments": {"host_submit": None, "device_exec": None, "wait": None},
        "correctness_status": "pass", "status": "pass", "detail": "",
        "exit_code": 0, "device_model": "Ascend950PR", "cann_version": "9.3.0",
        "driver_version": "x", "backend_commit": "abc123", "binary_sha256": "def456",
        "evidence_uri": "raw/t1", "gate_scope": "calibration",
    }
    record.update(overrides)
    return record


class ValidateTests(unittest.TestCase):
    def test_base_record_is_valid(self):
        self.assertEqual(schema.validate_record(base_record()), [])

    def test_missing_field_is_reported(self):
        record = base_record()
        del record["clock_source"]
        problems = schema.validate_record(record)
        self.assertIn("missing field: clock_source", problems)

    def test_unknown_scope_and_state(self):
        problems = schema.validate_record(base_record(timing_scope="T_bogus"))
        self.assertTrue(any("timing_scope" in p for p in problems))
        problems = schema.validate_record(base_record(resource_state="S9"))
        self.assertTrue(any("resource_state" in p for p in problems))

    def test_unknown_gate_scope_is_rejected(self):
        problems = schema.validate_record(base_record(gate_scope="bogus"))
        self.assertTrue(any("gate_scope" in p for p in problems))

    def test_non_pass_requires_reason(self):
        problems = schema.validate_record(base_record(status="unavailable", detail=""))
        self.assertTrue(any("requires a non-empty detail" in p for p in problems))

    def test_correctness_failure_forbids_performance_fields(self):
        problems = schema.validate_record(base_record(correctness_status="fail"))
        self.assertTrue(any("must be empty" in p for p in problems))

    def test_measured_record_requires_raw_samples(self):
        problems = schema.validate_record(base_record(raw_samples=[]))
        self.assertIn("raw_samples required for a measured record", problems)


class RecomputeTests(unittest.TestCase):
    def test_base_record_recomputes(self):
        self.assertEqual(schema.recompute_problems(base_record()), [])

    def test_tampered_latency_is_caught(self):
        record = base_record()
        record["latency"] = {**record["latency"], "p95_us": 999.0}
        problems = schema.recompute_problems(record)
        self.assertTrue(any("p95_us" in p for p in problems))

    def test_tampered_inliers_is_caught(self):
        record = base_record()
        record["latency"]["inliers"] = {**record["latency"]["inliers"],
                                        "retained_indices": [0]}
        problems = schema.recompute_problems(record)
        self.assertTrue(any("retained_indices" in p for p in problems))

    def test_tampered_bandwidth_is_caught(self):
        problems = schema.recompute_problems(base_record(algbw_GBps=12345.0))
        self.assertTrue(any("algbw_GBps" in p for p in problems))

    def test_s0_init_must_not_report_bandwidth(self):
        record = base_record(resource_state="S0_init", timing_scope="T_e2e",
                             algbw_GBps=None)
        self.assertEqual(schema.recompute_problems(record), [])

    def test_s0_init_with_bandwidth_is_rejected(self):
        record = base_record(resource_state="S0_init", timing_scope="T_e2e")
        problems = schema.recompute_problems(record)
        self.assertTrue(any("algbw_GBps must be empty" in p for p in problems))

    def test_t_submit_must_not_report_bandwidth(self):
        record = base_record(timing_scope="T_submit", algbw_GBps=None)
        self.assertEqual(schema.recompute_problems(record), [])

    def test_t_submit_with_bandwidth_is_rejected(self):
        record = base_record(timing_scope="T_submit")
        problems = schema.recompute_problems(record)
        self.assertTrue(any("algbw_GBps must be empty" in p for p in problems))

    def test_unmeasured_record_skips_recompute(self):
        record = base_record(status="unavailable", detail="card busy",
                             correctness_status="not_applicable", latency=None,
                             algbw_GBps=None, startup_segments={}, raw_samples=[])
        self.assertEqual(schema.recompute_problems(record), [])


if __name__ == "__main__":
    unittest.main()
