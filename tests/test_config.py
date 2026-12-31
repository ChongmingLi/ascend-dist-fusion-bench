import json
import tempfile
import unittest
from pathlib import Path

from benchmark import config


def base(**overrides):
    cfg = {
        "run_id": "r", "backend": "example", "scenario": "startup_overhead",
        "devices": [0, 1],
        "tasks": [{"task_id": "t1", "resource_state": "S2_steady",
                   "timing_scope": "T_complete", "size_bytes": 4096}],
        "measure": {"repeats": 6, "warmup": 10, "samples": 40},
        "gate": {"health": "OK", "max_usage_pct": 5, "consecutive": 3},
    }
    cfg.update(overrides)
    return cfg


class ValidateTests(unittest.TestCase):
    def test_base_is_valid(self):
        self.assertEqual(config.validate(base()), [])

    def test_missing_top_level_key(self):
        cfg = base()
        del cfg["gate"]
        self.assertIn("config missing key: gate", config.validate(cfg))

    def test_non_object(self):
        self.assertEqual(config.validate([]), ["config must be an object"])

    def test_tasks_must_be_non_empty(self):
        self.assertIn("tasks must be a non-empty array", config.validate(base(tasks=[])))

    def test_duplicate_task_id(self):
        task = {"task_id": "t1", "resource_state": "S2_steady",
                "timing_scope": "T_complete", "size_bytes": 4096}
        problems = config.validate(base(tasks=[task, dict(task)]))
        self.assertIn("duplicate task_id: 't1'", problems)

    def test_task_missing_key(self):
        problems = config.validate(base(tasks=[{"task_id": "t1"}]))
        self.assertTrue(any("tasks[0] missing key" in p for p in problems))

    def test_measure_must_be_positive_integers(self):
        problems = config.validate(base(measure={"repeats": 0, "warmup": 10, "samples": 40}))
        self.assertTrue(any("measure.repeats" in p for p in problems))
        problems = config.validate(base(measure={"repeats": True, "warmup": 10, "samples": 40}))
        self.assertTrue(any("measure.repeats" in p for p in problems))

    def test_devices_need_two_unique_ids(self):
        for devices in ([0], [0, 0], "0,1"):
            problems = config.validate(base(devices=devices))
            self.assertTrue(any("devices" in p for p in problems), devices)


class LoadTests(unittest.TestCase):
    def test_load_valid_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "c.json"
            path.write_text(json.dumps(base()), encoding="utf-8")
            self.assertEqual(config.load(path)["run_id"], "r")

    def test_load_invalid_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "c.json"
            path.write_text(json.dumps(base(tasks=[])), encoding="utf-8")
            with self.assertRaises(ValueError):
                config.load(path)


class ShippedExampleTests(unittest.TestCase):
    def test_shipped_example_is_shape_valid(self):
        path = Path(__file__).resolve().parent.parent / "configs" / "example.json"
        self.assertEqual(config.validate(json.loads(path.read_text(encoding="utf-8"))), [])


if __name__ == "__main__":
    unittest.main()
