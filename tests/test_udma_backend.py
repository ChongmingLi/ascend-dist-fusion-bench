"""shmem UDMA backend 单测。"""

import tempfile
import unittest
from pathlib import Path

from backends.udma import UdmaBackend

TASK_BW = {"task_id": "t", "op": "put", "dtype": "float", "size_bytes": 4096,
           "qp": 1, "metric": "bw", "rounds": 40, "batch": 0, "ub_size_kib": 16,
           "ranks": 2, "resource_state": "S2_steady", "timing_scope": "T_complete"}

TASK_LAT = dict(TASK_BW, metric="lat", timing_scope="T_submit")

BW_CSV = ("DataSize/B,Npus,Blocks,UBsize/KiB,Bandwidth/GB/s(1000),"
          "Bandwidth/GiB/s(1024),CoreMaxTime/us,SingleCoreTime/us\n"
          "4096,2,1,16,12.5,11.6,0.3277,0.3277\n")

LAT_CSV = ("DataSize/B,Npus,Blocks,UBsize/KiB,PlainLat/us,QpLat/us,"
           "DeferLat/us,SubmitLat/us\n"
           "4096,2,1,16,0.0112,0.0101,0.0003,0.0009\n")


def backend():
    tmp = tempfile.TemporaryDirectory()
    binary = Path(tmp.name) / "udma_perftest"
    binary.write_bytes(b"fake")
    return UdmaBackend(str(binary), "c6a1fff9", shmem_lib="/shmem/lib",
                       cann_home="/usr/local/Ascend/cann-9.2.0"), tmp


class CapabilityTests(unittest.TestCase):
    def setUp(self):
        self.backend, self.tmp = backend()
        self.addCleanup(self.tmp.cleanup)

    def test_bw_maps_to_t_complete(self):
        self.assertIsNone(self.backend.unsupported_reason(TASK_BW))

    def test_lat_maps_to_t_submit(self):
        self.assertIsNone(self.backend.unsupported_reason(TASK_LAT))

    def test_metric_scope_mismatch_is_rejected(self):
        reason = self.backend.unsupported_reason(dict(TASK_BW, timing_scope="T_submit"))
        self.assertIn("只能对应 T_complete", reason)
        reason = self.backend.unsupported_reason(dict(TASK_LAT, timing_scope="T_complete"))
        self.assertIn("只能对应 T_submit", reason)

    def test_s1_first_is_unsupported(self):
        reason = self.backend.unsupported_reason(
            dict(TASK_BW, resource_state="S1_first"))
        self.assertIn("PERFTEST_WARMUP_ITERS=100", reason)

    def test_unknown_op_is_rejected(self):
        reason = self.backend.unsupported_reason(dict(TASK_BW, op="allreduce"))
        self.assertIn("no op", reason)


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.backend, self.tmp = backend()
        self.addCleanup(self.tmp.cleanup)

    def test_one_process_per_pe(self):
        launches = self.backend.commands(TASK_BW, (4, 6), 29741)
        self.assertEqual([name for name, _, _ in launches], ["pe0", "pe1"])
        argv = launches[0][1]
        self.assertEqual(argv[argv.index("--pe-id") + 1], "0")
        self.assertEqual(argv[argv.index("--pes") + 1], "2")
        self.assertEqual(argv[argv.index("--exponent-range") + 1], "12")   # 4096
        self.assertEqual(argv[argv.index("--fnpu") + 1], "0")
        env = launches[0][2]
        self.assertEqual(env["ASCEND_RT_VISIBLE_DEVICES"], "4,6")
        self.assertEqual(env["SHMEM_CYCLE_PROF_PE"], "0")
        self.assertIn("/shmem/lib", env["LD_LIBRARY_PATH"])

    def test_non_power_of_two_is_rejected(self):
        with self.assertRaises(ValueError):
            self.backend.commands(dict(TASK_BW, size_bytes=1000), (4, 6), 1)


class ParseTests(unittest.TestCase):
    def _out(self, csv=None, verify=True):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        out = Path(tmp.name)
        for rank in (0, 1):
            text = "[Verification] SUCCESS\n" if verify else "boom\n"
            (out / f"pe{rank}.log").write_text(text, encoding="utf-8")
        if csv is not None:
            (out / "output").mkdir()
            (out / "output" / "udma_bw_put_float_0.csv").write_text(csv, encoding="utf-8")
        return out

    def test_bw_pass(self):
        backend_obj, tmp = backend()
        self.addCleanup(tmp.cleanup)
        out = self._out(BW_CSV)
        result = backend_obj.parse(TASK_BW, (4, 6), out, {"pe0": 0, "pe1": 0}, 1.0)
        self.assertEqual(result.correctness_status, "pass")
        self.assertEqual(result.raw_samples, [0.3277])
        self.assertEqual(result.timing.timing_scope, "T_complete")
        self.assertEqual(result.extra_metrics["bandwidth_GBps"], 12.5)

    def test_lat_pass_records_four_variants(self):
        backend_obj, tmp = backend()
        self.addCleanup(tmp.cleanup)
        out = self._out(LAT_CSV)
        result = backend_obj.parse(TASK_LAT, (4, 6), out, {"pe0": 0, "pe1": 0}, 1.0)
        self.assertEqual(result.correctness_status, "pass")
        self.assertEqual(result.raw_samples, [0.0112])       # PlainLat
        self.assertEqual(result.timing.timing_scope, "T_submit")
        variants = result.extra_metrics["lat_variants"]
        self.assertEqual(set(variants), {"PlainLat/us", "QpLat/us",
                                         "DeferLat/us", "SubmitLat/us"})

    def test_missing_verification_is_a_failure(self):
        backend_obj, tmp = backend()
        self.addCleanup(tmp.cleanup)
        out = self._out(BW_CSV, verify=False)
        result = backend_obj.parse(TASK_BW, (4, 6), out, {"pe0": 0, "pe1": 0}, 1.0)
        self.assertEqual(result.correctness_status, "fail")
        self.assertIn("[Verification] SUCCESS", result.detail)

    def test_nonzero_exit_is_not_applicable(self):
        backend_obj, tmp = backend()
        self.addCleanup(tmp.cleanup)
        out = self._out(None)
        result = backend_obj.parse(TASK_BW, (4, 6), out, {"pe0": 1, "pe1": 0}, 1.0)
        self.assertEqual(result.correctness_status, "not_applicable")

    def test_csv_shape_mismatch_is_caught(self):
        backend_obj, tmp = backend()
        self.addCleanup(tmp.cleanup)
        out = self._out(BW_CSV.replace("4096,2,1,16", "8192,2,1,16"))
        result = backend_obj.parse(TASK_BW, (4, 6), out, {"pe0": 0, "pe1": 0}, 1.0)
        self.assertEqual(result.correctness_status, "fail")
        self.assertIn("CSV shape", result.detail)


if __name__ == "__main__":
    unittest.main()
