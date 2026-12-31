"""门控单测。夹具是 2026-12-31 远程 npu-smi 的真实输出片段。"""

import unittest

from benchmark import gate

NPU_SMI = """+------------------------------------------------------------------------------------------------------------------+
| npu-smi 26.2.rc1                                 Version: 26.2.rc1                                               |
+--------+------------------+---------------+----------------------------------------------------------------------+
| NPU ID | Name             | Health        | Power(W)              Temp(C)                  Hugepages-Usage(page) |
|        |                  | Bus-Id        | NPU Util(%)           Memory-Usage(MB)         HBM-Usage(MB)         |
+========+==================+===============+======================================================================+
| 0      | Ascend950PR      | Alarm         | 232.4                 67                       0     / 0             |
|        |                  | 0000:0D:00.0  | 100                   0     / 0                5714  / 131072        |
+===========================+===============+======================================================================+
| 1      | Ascend950PR      | OK            | 318.9                 82                       0     / 0             |
|        |                  | 0000:0E:00.0  | 100                   0     / 0                16695 / 131072        |
+===========================+===============+======================================================================+
| 2      | Ascend950PR      | OK            | 220.0                 62                       0     / 0             |
|        |                  | 0000:57:00.0  | 0                     0     / 0                6996  / 131072        |
+===========================+===============+======================================================================+
| 3      | Ascend950PR      | OK            | 218.4                 64                       0     / 0             |
|        |                  | 0000:55:00.0  | 0                     0     / 0                6761  / 131072        |
+===========================+===============+======================================================================+
| 4      | Ascend950PR      | OK            | 286.0                 66                       0     / 0             |
|        |                  | 0000:D4:00.0  | 0                     0     / 0                10942 / 131072        |
+===========================+===============+======================================================================+
| 6      | Ascend950PR      | OK            | 237.1                 70                       0     / 0             |
|        |                  | 0000:8C:00.0  | 0                     0     / 0                8000  / 131072        |
+===========================+===============+======================================================================+
"""

TOPO = """	   NPU0       NPU1       NPU2       NPU3       NPU4       NPU5       NPU6       CPU Affinity
NPU0       X          UB         UB         UB         SYS        SYS        SYS        0-63,128-191
NPU1       UB         X          UB         UB         SYS        SYS        SYS        0-63,128-191
NPU2       UB         UB         X          UB         SYS        SYS        SYS        0-63,128-191
NPU3       UB         UB         UB         X          SYS        SYS        SYS        0-63,128-191
NPU4       SYS        SYS        SYS        SYS        X          UB         UB         64-127,192-255
NPU5       SYS        SYS        SYS        SYS        UB         X          UB         64-127,192-255
NPU6       SYS        SYS        SYS        SYS        UB         UB         X          64-127,192-255
"""

POLICY = {"health": "OK", "max_usage_pct": 5}


class CardsTests(unittest.TestCase):
    def test_parses_health_and_utilisation(self):
        state = gate.cards(NPU_SMI)
        self.assertEqual(state[0], ("Alarm", 100))
        self.assertEqual(state[1], ("OK", 100))
        self.assertEqual(state[2], ("OK", 0))
        self.assertEqual(state[4], ("OK", 0))
        self.assertEqual(state[6], ("OK", 0))

    def test_ignores_non_ascend_rows(self):
        text = NPU_SMI.replace("Ascend950PR", "OtherVendor", 1)
        state = gate.cards(text)
        self.assertNotIn(0, state)
        self.assertIn(2, state)


class TopologyTests(unittest.TestCase):
    def test_ub_groups(self):
        links = gate.topology(TOPO)
        self.assertTrue(gate.ub_linked(links, (2, 3)))
        self.assertTrue(gate.ub_linked(links, (4, 6)))
        self.assertFalse(gate.ub_linked(links, (2, 4)))   # 跨组 SYS

    def test_missing_entry_is_not_linked(self):
        links = gate.topology(TOPO)
        self.assertFalse(gate.ub_linked(links, (2, 99)))


class ReadyTests(unittest.TestCase):
    def test_alarm_card_is_rejected(self):
        state = gate.cards(NPU_SMI)
        self.assertFalse(gate.ready(state, (0, 1), POLICY))

    def test_busy_card_is_rejected(self):
        state = gate.cards(NPU_SMI)
        self.assertFalse(gate.ready(state, (1, 2), POLICY))

    def test_idle_healthy_pair_is_accepted(self):
        state = gate.cards(NPU_SMI)
        self.assertTrue(gate.ready(state, (4, 6), POLICY))

    def test_health_any_accepts_alarm(self):
        state = gate.cards(NPU_SMI)
        self.assertTrue(gate.ready(state, (0, 1), {"health": "any", "max_usage_pct": 100}))


class ScopeTests(unittest.TestCase):
    def test_ok_health_is_calibration(self):
        self.assertEqual(gate.scope_for({"health": "OK"}), "calibration")

    def test_any_health_is_degraded(self):
        self.assertEqual(gate.scope_for({"health": "any"}), "degraded")

    def test_default_is_calibration(self):
        self.assertEqual(gate.scope_for({}), "calibration")


class SelectPairTests(unittest.TestCase):
    def test_picks_first_usable_pair(self):
        gate.snapshot = lambda *a, **k: TOPO if a and a[0] == "-t" else NPU_SMI
        pair, why = gate.select_pair([(2, 3), (4, 6)], POLICY)
        self.assertEqual(pair, (2, 3))
        self.assertEqual(why, "ok")

    def test_skips_unusable_pair(self):
        gate.snapshot = lambda *a, **k: TOPO if a and a[0] == "-t" else NPU_SMI
        pair, why = gate.select_pair([(0, 1), (4, 6)], POLICY)
        self.assertEqual(pair, (4, 6))

    def test_reports_all_rejections(self):
        gate.snapshot = lambda *a, **k: TOPO if a and a[0] == "-t" else NPU_SMI
        pair, why = gate.select_pair([(0, 1), (2, 4)], POLICY)
        self.assertIsNone(pair)
        self.assertIn("(0, 1)", why)
        self.assertIn("(2, 4)", why)

    def test_pair_with_card_missing_from_snapshot_is_rejected(self):
        gate.snapshot = lambda *a, **k: TOPO if a and a[0] == "-t" else NPU_SMI
        pair, why = gate.select_pair([(2, 99), (4, 6)], POLICY)
        self.assertEqual(pair, (4, 6))   # 99 不在快照里，必须被跳过

    def test_prefers_the_quietest_pair(self):
        # (0,1) 两张都 100%，(2,3) 两张都 0%；策略放宽后应选最安静的 (2,3)
        gate.snapshot = lambda *a, **k: TOPO if a and a[0] == "-t" else NPU_SMI
        policy = {"health": "any", "max_usage_pct": 100}
        pair, _ = gate.select_pair([(0, 1), (2, 3)], policy)
        self.assertEqual(pair, (2, 3))

    def test_no_candidates(self):
        pair, why = gate.select_pair([], POLICY)
        self.assertIsNone(pair)
        self.assertIn("no candidate", why)


if __name__ == "__main__":
    unittest.main()
