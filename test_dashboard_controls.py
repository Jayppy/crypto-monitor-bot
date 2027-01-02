import unittest
from dashboard_controls import apply_control


class DashboardControlLogicTests(unittest.TestCase):
    def setUp(self):
        self.state = {
            "enabled": False, "halted": True, "live_armed": False,
            "emergency_stop_latched": True, "paper_enabled": False,
            "hold_entries": True, "paper_hold_entries": True,
            "open_orders": {},
        }

    def kwargs(self):
        return dict(live_env=True, credentials_configured=True, exchange_connected=True,
                    exchange_open_orders=0, usd_free=100.0, minimum_live_usd=25.0)

    def test_start_only_starts_paper(self):
        apply_control(self.state, "start")
        self.assertTrue(self.state["paper_enabled"])
        self.assertFalse(self.state["enabled"])
        self.assertTrue(self.state["halted"])

    def test_pause_halts_live_and_paper(self):
        self.state["enabled"] = True
        apply_control(self.state, "pause")
        self.assertFalse(self.state["paper_enabled"])
        self.assertFalse(self.state["enabled"])
        self.assertTrue(self.state["halted"])

    def test_hold_only_holds_entries(self):
        apply_control(self.state, "hold")
        self.assertTrue(self.state["hold_entries"])
        self.assertTrue(self.state["paper_hold_entries"])

    def test_emergency_stop_latches_and_disables(self):
        apply_control(self.state, "emergency_stop")
        self.assertTrue(self.state["emergency_stop_latched"])
        self.assertFalse(self.state["enabled"])
        self.assertTrue(self.state["halted"])

    def test_clear_latch_keeps_live_disabled_and_halted(self):
        msg = apply_control(self.state, "clear_emergency", "CLEAR EMERGENCY STOP", **self.kwargs())
        self.assertIn("still DISABLED and HALTED", msg)
        self.assertFalse(self.state["emergency_stop_latched"])
        self.assertFalse(self.state["enabled"])
        self.assertTrue(self.state["halted"])
        self.assertFalse(self.state["live_armed"])

    def test_arm_only_does_not_enable_orders(self):
        self.state["emergency_stop_latched"] = False
        msg = apply_control(self.state, "arm_live", "ARM NORTHSTAR LIVE", **self.kwargs())
        self.assertIn("ARMED only", msg)
        self.assertTrue(self.state["live_armed"])
        self.assertFalse(self.state["enabled"])
        self.assertTrue(self.state["halted"])

    def test_enable_live_requires_arm_and_funds(self):
        self.state.update({"emergency_stop_latched": False, "live_armed": True})
        msg = apply_control(self.state, "enable_live", "ENABLE REAL TRADING", **self.kwargs())
        self.assertIn("LIVE EXECUTION ENABLED", msg)
        self.assertTrue(self.state["enabled"])
        self.assertFalse(self.state["halted"])

    def test_enable_live_rejects_zero_balance(self):
        self.state.update({"emergency_stop_latched": False, "live_armed": True})
        args = self.kwargs(); args["usd_free"] = 0
        with self.assertRaisesRegex(ValueError, "Insufficient available USD"):
            apply_control(self.state, "enable_live", "ENABLE REAL TRADING", **args)

    def test_live_controls_require_exact_phrase(self):
        with self.assertRaisesRegex(ValueError, "Type exactly"):
            apply_control(self.state, "clear_emergency", "yes", **self.kwargs())

    def test_final_live_enable_requires_environment(self):
        self.state.update({"emergency_stop_latched": False, "live_armed": True})
        args = self.kwargs(); args["live_env"] = False
        with self.assertRaisesRegex(ValueError, "LIVE_TRADING"):
            apply_control(self.state, "enable_live", "ENABLE REAL TRADING", **args)

    def test_live_controls_require_clean_exchange_and_no_orders(self):
        args = self.kwargs(); args["exchange_open_orders"] = 1
        with self.assertRaisesRegex(ValueError, "Kraken reports open orders"):
            apply_control(self.state, "clear_emergency", "CLEAR EMERGENCY STOP", **args)
        args = self.kwargs(); self.state["open_orders"] = {"BTC/USD": {"id": "x"}}
        with self.assertRaisesRegex(ValueError, "Tracked live orders"):
            apply_control(self.state, "clear_emergency", "CLEAR EMERGENCY STOP", **args)


if __name__ == "__main__":
    unittest.main(verbosity=2)
