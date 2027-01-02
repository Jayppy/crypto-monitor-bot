import unittest
from dashboard_controls import apply_control


class DashboardControlLogicTests(unittest.TestCase):
    def setUp(self):
        self.state = {
            "enabled": False, "halted": False, "live_armed": True,
            "emergency_stop_latched": False, "paper_enabled": False,
            "hold_entries": False, "paper_hold_entries": True,
        }

    def test_start_only_starts_paper_and_does_not_touch_live_gates(self):
        original = {key: self.state[key] for key in ("enabled", "halted", "live_armed", "emergency_stop_latched")}
        apply_control(self.state, "start")
        self.assertTrue(self.state['paper_enabled'])
        self.assertFalse(self.state['paper_hold_entries'])
        self.assertEqual(original, {key: self.state[key] for key in original})

    def test_pause_turns_off_paper_and_live_execution(self):
        self.state['enabled'] = True
        self.state['paper_enabled'] = True
        apply_control(self.state, "pause")
        self.assertFalse(self.state['paper_enabled'])
        self.assertFalse(self.state['enabled'])
        self.assertTrue(self.state['halted'])

    def test_hold_prevents_new_entries_without_claiming_to_close_positions(self):
        apply_control(self.state, "hold")
        self.assertTrue(self.state['hold_entries'])
        self.assertTrue(self.state['paper_hold_entries'])
        self.assertFalse(self.state['halted'])

    def test_emergency_stop_sets_irreversible_from_dashboard_latch(self):
        apply_control(self.state, "emergency_stop")
        self.assertFalse(self.state['paper_enabled'])
        self.assertFalse(self.state['enabled'])
        self.assertTrue(self.state['halted'])
        self.assertTrue(self.state['hold_entries'])
        self.assertTrue(self.state['paper_hold_entries'])
        self.assertTrue(self.state['emergency_stop_latched'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
