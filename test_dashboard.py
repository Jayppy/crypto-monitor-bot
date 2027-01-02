import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    import dashboard
    DASHBOARD_IMPORT_ERROR = None
except ModuleNotFoundError as exc:
    dashboard = None
    DASHBOARD_IMPORT_ERROR = str(exc)


@unittest.skipIf(dashboard is None, "Flask dashboard integration dependency is unavailable in this test environment")
class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env_patcher = patch.dict(os.environ, {"DASHBOARD_API_TOKEN": "test-dashboard-token"})
        self.env_patcher.start()
        self.headers = {"X-Dashboard-API-Token": "test-dashboard-token"}
        root = Path(self.temp.name)
        self.old_paths = (dashboard.DATA_DIR, dashboard.LIVE_STATE_FILE,
                          dashboard.PAPER_STATE_FILE, dashboard.HISTORY_FILE)
        dashboard.DATA_DIR = root
        dashboard.LIVE_STATE_FILE = root / 'live_trading_state.json'
        dashboard.PAPER_STATE_FILE = root / 'paper_portfolio.json'
        dashboard.HISTORY_FILE = root / 'market_history.json'
        dashboard._balance_cache.update({"time": 0.0, "payload": None})
        self.client = dashboard.app.test_client()
        self.state = {
            "enabled": False, "halted": False, "live_armed": True,
            "emergency_stop_latched": False, "paper_enabled": False,
            "hold_entries": False, "open_orders": {}, "positions": {},
            "transactions": [],
        }
        dashboard.LIVE_STATE_FILE.write_text(json.dumps(self.state))
        dashboard.PAPER_STATE_FILE.write_text(json.dumps({
            "starting_balance": 1000, "virtual_usdt": 1000,
            "positions": {}, "transactions": [],
        }))
        dashboard.HISTORY_FILE.write_text(json.dumps([]))

    def tearDown(self):
        (dashboard.DATA_DIR, dashboard.LIVE_STATE_FILE,
         dashboard.PAPER_STATE_FILE, dashboard.HISTORY_FILE) = self.old_paths
        dashboard._balance_cache.update({"time": 0.0, "payload": None})
        self.env_patcher.stop()
        self.temp.cleanup()

    def test_dashboard_start_only_enables_paper_and_never_live(self):
        with patch.dict('os.environ', {"LIVE_TRADING": "true", "KRAKEN_API_KEY": "", "KRAKEN_API_SECRET": ""}):
            response = self.client.post('/api/control', json={"action": "start"}, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        saved = json.loads(dashboard.LIVE_STATE_FILE.read_text())
        self.assertTrue(saved['paper_enabled'])
        self.assertFalse(saved['paper_hold_entries'])
        self.assertFalse(saved['enabled'])
        self.assertTrue(saved['live_armed'])
        self.assertFalse(saved['emergency_stop_latched'])

    def test_emergency_stop_latches_and_disables_all_engines(self):
        response = self.client.post('/api/control', json={"action": "emergency_stop"}, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        saved = json.loads(dashboard.LIVE_STATE_FILE.read_text())
        self.assertFalse(saved['paper_enabled'])
        self.assertFalse(saved['enabled'])
        self.assertTrue(saved['halted'])
        self.assertTrue(saved['emergency_stop_latched'])

    def test_missing_gateway_token_is_rejected(self):
        response = self.client.post('/api/control', json={"action": "start"})
        self.assertEqual(response.status_code, 401)
        saved = json.loads(dashboard.LIVE_STATE_FILE.read_text())
        self.assertFalse(saved['paper_enabled'])

    def test_authenticated_remote_gateway_control_is_allowed(self):
        response = self.client.post('/api/control', json={"action": "start"},
                                     headers=self.headers,
                                     environ_base={"REMOTE_ADDR": "10.0.0.8"})
        self.assertEqual(response.status_code, 200)
        saved = json.loads(dashboard.LIVE_STATE_FILE.read_text())
        self.assertTrue(saved['paper_enabled'])

    def test_clear_latch_is_authenticated_and_keeps_live_locked(self):
        self.state["emergency_stop_latched"] = True
        dashboard.LIVE_STATE_FILE.write_text(json.dumps(self.state))
        with patch.dict('os.environ', {"LIVE_TRADING": "true", "KRAKEN_API_KEY": "key", "KRAKEN_API_SECRET": "secret"}), \
             patch.object(dashboard, "_get_live_activation_snapshot", return_value={"configured": True, "connected": True, "usd_free": 100, "open_orders": 0, "error": ""}):
            response = self.client.post('/api/control', json={"action": "clear_emergency", "confirmation": "CLEAR EMERGENCY STOP"}, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        saved = json.loads(dashboard.LIVE_STATE_FILE.read_text())
        self.assertFalse(saved["emergency_stop_latched"])
        self.assertFalse(saved["enabled"])
        self.assertTrue(saved["halted"])

    def test_live_enable_rejects_insufficient_funds(self):
        self.state.update({"emergency_stop_latched": False, "live_armed": True})
        dashboard.LIVE_STATE_FILE.write_text(json.dumps(self.state))
        with patch.dict('os.environ', {"LIVE_TRADING": "true", "KRAKEN_API_KEY": "key", "KRAKEN_API_SECRET": "secret", "MAX_POSITION_USD": "25"}), \
             patch.object(dashboard, "_get_live_activation_snapshot", return_value={"configured": True, "connected": True, "usd_free": 0, "open_orders": 0, "error": ""}):
            response = self.client.post('/api/control', json={"action": "enable_live", "confirmation": "ENABLE REAL TRADING"}, headers=self.headers)
        self.assertEqual(response.status_code, 400)
        saved = json.loads(dashboard.LIVE_STATE_FILE.read_text())
        self.assertFalse(saved["enabled"])
        self.assertTrue(saved["halted"])

    def test_live_arm_is_staged_and_does_not_enable_orders(self):
        self.state["emergency_stop_latched"] = False
        dashboard.LIVE_STATE_FILE.write_text(json.dumps(self.state))
        with patch.dict('os.environ', {"LIVE_TRADING": "true", "KRAKEN_API_KEY": "key", "KRAKEN_API_SECRET": "secret"}), \
             patch.object(dashboard, "_get_live_activation_snapshot", return_value={"configured": True, "connected": True, "usd_free": 100, "open_orders": 0, "error": ""}):
            response = self.client.post('/api/control', json={"action": "arm_live", "confirmation": "ARM NORTHSTAR LIVE"}, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        saved = json.loads(dashboard.LIVE_STATE_FILE.read_text())
        self.assertTrue(saved["live_armed"])
        self.assertFalse(saved["enabled"])
        self.assertTrue(saved["halted"])

    def test_status_is_json_and_reports_locked_live_gates(self):
        with patch.dict('os.environ', {"LIVE_TRADING": "false", "KRAKEN_API_KEY": "", "KRAKEN_API_SECRET": ""}):
            response = self.client.get('/api/status', headers=self.headers)
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertFalse(data['safety']['live_active'])
        self.assertFalse(data['safety']['env_enabled'])
        self.assertFalse(data['exchange']['configured'])
        self.assertIn('paper', data)


if __name__ == '__main__':
    unittest.main(verbosity=2)
