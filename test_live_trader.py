import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from live_trader import process_signal, monitor_risk, cancel_tracked_orders, SafetyError, _apply_incremental_fill


class FakeExchange:
    def __init__(self, partial=False, fee_rate=0.0, fee_currency="USD"):
        self.bal = {"USD": 100.0, "BTC": 0.0, "QNT": 0.0}
        self.orders = {}
        self.partial = partial
        self.next_id = 1
        self.fee_rate = fee_rate
        self.fee_currency = fee_currency
        self.fail_create = False
        self.ticker_prices = {"BTC/USD": 50000.0, "QNT/USD": 100.0}
        self.markets = {
            "BTC/USD": {"active": True, "spot": True, "limits": {"amount": {"min": 0.00006}, "cost": {"min": 0.5}}},
            "QNT/USD": {"active": True, "spot": True, "limits": {"amount": {"min": 0.035}, "cost": {"min": 0.5}}},
        }
        self.ticker_calls = 0
        self.balance_calls = 0
        self.submission_params = []

    def market(self, symbol):
        return self.markets[symbol]

    def amount_to_precision(self, symbol, amount):
        return f"{amount:.8f}"

    def fetch_balance(self):
        self.balance_calls += 1
        return {"total": dict(self.bal), "free": dict(self.bal), "used": {}}

    def fetch_open_orders(self):
        return [o for o in self.orders.values() if o["status"] == "open"]

    def fetch_ticker(self, symbol):
        self.ticker_calls += 1
        return {"last": self.ticker_prices[symbol]}

    def create_order(self, symbol, typ, side, amount, price, params):
        self.submission_params.append(dict(params or {}))
        if self.fail_create:
            raise TimeoutError("simulated network timeout after submission attempt")
        oid = str(self.next_id)
        self.next_id += 1
        fill = amount / 2 if self.partial else amount
        status = "open" if self.partial else "closed"
        avg = self.ticker_prices[symbol]
        cost = fill * avg
        fee_cost = cost * self.fee_rate
        order = {
            "id": oid, "symbol": symbol, "side": side, "amount": amount,
            "filled": fill, "cost": cost, "average": avg, "status": status,
            "fees": ([{"currency": self.fee_currency, "cost": fee_cost}] if fee_cost else []),
        }
        self.orders[oid] = order
        self._apply(side, symbol, fill, cost, fee_cost)
        return dict(order)

    def fetch_order(self, oid, symbol):
        return dict(self.orders[oid])

    def _apply(self, side, symbol, amount, cost, fee=0.0):
        asset = symbol.split('/')[0]
        if side == 'buy':
            self.bal['USD'] -= cost
            self.bal['BTC' if asset == 'BTC' else asset] += amount
            if self.fee_currency == 'USD':
                self.bal['USD'] -= fee
        else:
            self.bal['USD'] += cost
            self.bal[asset] -= amount
            if self.fee_currency == 'USD':
                self.bal['USD'] -= fee

    def cancel_order(self, oid, symbol):
        self.orders[oid]['status'] = 'canceled'
        return dict(self.orders[oid])


class LiveTraderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'state.json'
        self.state = {
            "enabled": True, "halted": False, "emergency_stop_latched": False,
            "live_armed": True, "paper_enabled": False, "hold_entries": False,
            "open_orders": {}, "positions": {}, "transactions": [],
            "symbols": ["BTC/USD", "QNT/USD"],
        }
        self.path.write_text(json.dumps(self.state))

    def tearDown(self):
        self.temp.cleanup()

    def call(self, exchange, signal="BUY", candle="candle-1", passed_price=50000):
        with patch.dict(os.environ, {"LIVE_TRADING": "true", "ORDER_POLL_SECONDS": "0"}):
            return process_signal(exchange, self.path, "BTC/USD", signal, passed_price, candle, ["BTC/USD", "QNT/USD"])

    def read_state(self):
        return json.loads(self.path.read_text())

    def test_buy_fill_uses_fresh_kraken_ticker_not_signal_candle_price(self):
        ex = FakeExchange()
        ex.ticker_prices["BTC/USD"] = 40000.0
        result = self.call(ex, "BUY", "candle-1", passed_price=50000.0)
        state = self.read_state()
        self.assertIn("completed/closed", result)
        self.assertAlmostEqual(state['positions']['BTC/USD']['amount'], 0.000625, places=8)
        self.assertEqual(len(ex.orders), 1)
        self.assertAlmostEqual(state['open_orders'].get('BTC/USD', {}).get('price', 40000), 40000)

    def test_kraken_order_uses_unique_client_order_id(self):
        ex = FakeExchange()
        self.call(ex, "BUY", "candle-1")
        # Use the second market to create a second independent intent.
        with patch.dict(os.environ, {"LIVE_TRADING": "true", "ORDER_POLL_SECONDS": "0"}):
            process_signal(ex, self.path, "QNT/USD", "BUY", 100, "candle-qnt", ["BTC/USD", "QNT/USD"])
        self.assertEqual(len(ex.submission_params), 2)
        ids = [params.get("clientOrderId") for params in ex.submission_params]
        self.assertTrue(all(isinstance(value, str) and len(value) == 32 for value in ids))
        self.assertEqual(len(set(ids)), 2)
        self.assertTrue(all(all(char in "0123456789abcdef" for char in value) for value in ids))

    def test_buy_fill_fee_is_included_in_cost_basis(self):
        ex = FakeExchange(fee_rate=0.001, fee_currency="USD")
        result = self.call(ex)
        state = self.read_state()
        self.assertIn("completed/closed", result)
        pos = state['positions']['BTC/USD']
        self.assertAlmostEqual(pos['cost_usd'], 25.025, places=6)
        self.assertAlmostEqual(pos['average_entry'], 50050.0, places=4)
        self.assertAlmostEqual(ex.bal['USD'], 74.975, places=6)

    def test_duplicate_candle_protection(self):
        ex = FakeExchange()
        self.call(ex, "BUY", "candle-1")
        duplicate = self.call(ex, "BUY", "candle-1")
        self.assertIn("duplicate", duplicate)
        self.assertEqual(len(ex.orders), 1)

    def test_partial_fill_blocks_replacement_order(self):
        ex = FakeExchange(partial=True)
        result = self.call(ex, "BUY", "candle-1")
        self.assertIn("remains open", result)
        self.assertEqual(len(ex.orders), 1)
        state = self.read_state()
        self.assertIn("BTC/USD", state['open_orders'])
        self.assertAlmostEqual(state['positions']['BTC/USD']['amount'], 0.00025, places=8)

    def test_ambiguous_order_intent_latches_halt(self):
        ex = FakeExchange()
        state = self.read_state()
        state['open_orders'] = {"BTC/USD": {"id": None, "symbol": "BTC/USD", "side": "buy"}}
        self.path.write_text(json.dumps(state))
        with patch.dict(os.environ, {"LIVE_TRADING": "true"}):
            with self.assertRaises(SafetyError):
                process_signal(ex, self.path, "BTC/USD", "BUY", 50000, "candle-1", ["BTC/USD", "QNT/USD"])
        saved = self.read_state()
        self.assertTrue(saved['emergency_stop_latched'])
        self.assertTrue(saved['halted'])

    def test_live_disabled_by_default_does_not_call_exchange(self):
        ex = FakeExchange()
        with patch.dict(os.environ, {"LIVE_TRADING": "false"}):
            result = process_signal(ex, self.path, "BTC/USD", "BUY", 50000, "candle-1", ["BTC/USD", "QNT/USD"])
        self.assertIn("disabled", result)
        self.assertEqual(len(ex.orders), 0)
        self.assertEqual(ex.ticker_calls, 0)
        self.assertEqual(ex.balance_calls, 0)

    def test_entry_hold_blocks_buy(self):
        ex = FakeExchange()
        state = self.read_state(); state['hold_entries'] = True
        self.path.write_text(json.dumps(state))
        result = self.call(ex)
        self.assertIn("entry hold", result)
        self.assertEqual(len(ex.orders), 0)

    def test_stop_loss_uses_current_ticker_even_when_passed_candle_is_stale(self):
        ex = FakeExchange()
        self.call(ex, "BUY", "candle-1", passed_price=50000)
        ex.ticker_prices["BTC/USD"] = 47000.0
        # Intentionally pass an old, above-stop candle close. Live ticker must win.
        result = self.call(ex, "HOLD", "candle-2", passed_price=50000)
        state = self.read_state()
        self.assertIn("SELL", result)
        self.assertAlmostEqual(state['positions']['BTC/USD']['amount'], 0.0, places=8)
        self.assertEqual(len(ex.orders), 2)
        self.assertEqual(ex.orders['2']['side'], 'sell')

    def test_restart_reconciliation_accounts_completed_sell_before_balance_check(self):
        ex = FakeExchange()
        ex.bal['BTC'] = 0.001
        state = self.read_state()
        state.update({
            "baseline_assets": {"BTC": 0.0, "QNT": 0.0},
            "risk_day": __import__('datetime').datetime.now(__import__('datetime').timezone.utc).date().isoformat(),
            "day_start_equity": 100.0,
            "positions": {"BTC/USD": {"amount": 0.001, "cost_usd": 50.0, "average_entry": 50000.0}},
            "open_orders": {"BTC/USD": {
                "id": "sell-crash", "symbol": "BTC/USD", "side": "sell", "amount": 0.001,
                "price": 47000.0, "candle_time": "candle-before-crash", "accounted_filled": 0.0,
                "accounted_cost": 0.0, "accounted_fees": {}, "status": "submitted"
            }},
        })
        ex._apply('sell', 'BTC/USD', 0.001, 47.0)
        ex.orders['sell-crash'] = {
            "id": "sell-crash", "symbol": "BTC/USD", "side": "sell", "amount": 0.001,
            "filled": 0.001, "cost": 47.0, "average": 47000.0, "status": "closed", "fees": []
        }
        self.path.write_text(json.dumps(state))
        result = self.call(ex, "HOLD", "new-candle")
        saved = self.read_state()
        self.assertIn("HOLD", result)
        self.assertAlmostEqual(saved['positions']['BTC/USD']['amount'], 0.0, places=8)
        self.assertNotIn('BTC/USD', saved['open_orders'])
        self.assertFalse(saved.get('emergency_stop_latched', False))


    def test_inactive_market_is_rejected_before_order_submission(self):
        ex = FakeExchange()
        ex.markets["BTC/USD"]["active"] = False
        with self.assertRaises(SafetyError):
            self.call(ex)
        self.assertEqual(len(ex.orders), 0)

    def test_non_spot_market_is_rejected_before_order_submission(self):
        ex = FakeExchange()
        ex.markets["BTC/USD"]["spot"] = False
        with self.assertRaises(SafetyError):
            self.call(ex)
        self.assertEqual(len(ex.orders), 0)

    def test_minimum_order_amount_is_enforced(self):
        ex = FakeExchange()
        ex.markets['BTC/USD']['limits']['amount']['min'] = 0.001
        with self.assertRaises(SafetyError):
            self.call(ex)
        self.assertEqual(len(ex.orders), 0)
        self.assertNotIn('BTC/USD', self.read_state()['open_orders'])

    def test_zero_available_quote_balance_blocks_buy(self):
        ex = FakeExchange()
        ex.bal['USD'] = 0.0
        result = self.call(ex)
        self.assertIn("no available USD", result)
        self.assertEqual(len(ex.orders), 0)


    def test_invalid_fresh_ticker_latches_halt_before_any_order(self):
        ex = FakeExchange()
        ex.ticker_prices["BTC/USD"] = 0.0
        with self.assertRaises(SafetyError):
            self.call(ex)
        saved = self.read_state()
        self.assertTrue(saved["halted"])
        self.assertTrue(saved["emergency_stop_latched"])
        self.assertEqual(len(ex.orders), 0)


    def test_risk_monitor_initializes_configured_symbols_before_reconciliation(self):
        ex = FakeExchange()
        state = self.read_state()
        state.pop("symbols", None)
        self.path.write_text(json.dumps(state))
        with patch.dict(os.environ, {"LIVE_TRADING": "true"}):
            result = monitor_risk(ex, self.path, ["BTC/USD", "QNT/USD"])
        saved = self.read_state()
        self.assertIn("reconciled", result)
        self.assertEqual(saved["symbols"], ["BTC/USD", "QNT/USD"])
        self.assertEqual(set(saved["baseline_assets"]), {"BTC", "QNT"})

    def test_risk_monitor_detects_untracked_order_before_first_signal(self):
        ex = FakeExchange()
        state = self.read_state()
        state.pop("symbols", None)
        self.path.write_text(json.dumps(state))
        ex.orders["manual-first"] = {
            "id": "manual-first", "symbol": "BTC/USD", "side": "buy", "amount": 0.001,
            "filled": 0.0, "cost": 0.0, "average": 0.0, "status": "open", "fees": []
        }
        with patch.dict(os.environ, {"LIVE_TRADING": "true"}):
            with self.assertRaises(SafetyError):
                monitor_risk(ex, self.path, ["BTC/USD", "QNT/USD"])
        saved = self.read_state()
        self.assertTrue(saved["emergency_stop_latched"])
        self.assertEqual(saved["symbols"], ["BTC/USD", "QNT/USD"])

    def test_total_exposure_cap_applies_across_configured_markets(self):
        ex = FakeExchange()
        self.call(ex, "BUY", "btc-candle")
        with patch("live_trader.MAX_TOTAL_EXPOSURE_USD", 40.0):
            with patch.dict(os.environ, {"LIVE_TRADING": "true", "ORDER_POLL_SECONDS": "0"}):
                result = process_signal(ex, self.path, "QNT/USD", "BUY", 100.0,
                                        "qnt-candle", ["BTC/USD", "QNT/USD"])
        self.assertIn("completed/closed", result)
        self.assertEqual(len(ex.orders), 2)
        self.assertAlmostEqual(ex.orders["2"]["cost"], 15.0, places=6)

    def test_delayed_base_currency_fee_adjusts_previously_accounted_buy(self):
        state = {"positions": {"BTC/USD": {
            "amount": 0.001, "cost_usd": 50.0, "average_entry": 50000.0
        }}}
        tracked = {"symbol": "BTC/USD", "side": "buy"}
        _apply_incremental_fill(state, tracked, 0.0, 0.0, {"BTC": 0.000001})
        position = state["positions"]["BTC/USD"]
        self.assertAlmostEqual(position["amount"], 0.000999, places=10)
        self.assertAlmostEqual(position["cost_usd"], 50.0, places=8)
        self.assertAlmostEqual(position["average_entry"], 50.0 / 0.000999, places=4)

    def test_unknown_exchange_open_order_latches_halt(self):
        ex = FakeExchange()
        ex.orders['manual-1'] = {
            "id": "manual-1", "symbol": "BTC/USD", "side": "buy", "amount": 0.001,
            "filled": 0.0, "cost": 0.0, "average": 0.0, "status": "open", "fees": []
        }
        with self.assertRaises(SafetyError):
            self.call(ex)
        saved = self.read_state()
        self.assertTrue(saved['emergency_stop_latched'])
        self.assertEqual(len(ex.orders), 1)


    def test_sell_fill_accounts_quote_fees_and_realized_pnl(self):
        ex = FakeExchange(fee_rate=0.001, fee_currency="USD")
        self.call(ex, "BUY", "buy-candle")
        result = self.call(ex, "SELL", "sell-candle")
        saved = self.read_state()
        self.assertIn("completed/closed", result)
        self.assertAlmostEqual(saved["positions"]["BTC/USD"]["amount"], 0.0, places=8)
        self.assertAlmostEqual(saved["daily_realized_pnl"], -0.05, places=6)
        self.assertEqual(len(ex.orders), 2)

    def test_tracked_partial_order_is_cancelled_and_verified(self):
        ex = FakeExchange(partial=True)
        result = self.call(ex)
        self.assertIn("remains open", result)
        cancel_result = cancel_tracked_orders(ex, self.path)
        saved = self.read_state()
        self.assertIn("verified", cancel_result)
        self.assertNotIn("BTC/USD", saved["open_orders"])
        self.assertEqual(ex.orders["1"]["status"], "canceled")
        self.assertAlmostEqual(saved["positions"]["BTC/USD"]["amount"], 0.00025, places=8)

    def test_mismatched_order_response_latches_halt(self):
        ex = FakeExchange()
        with patch.object(ex, "create_order", return_value={
            "id": "wrong-market-order", "symbol": "QNT/USD", "side": "buy", "status": "open"
        }):
            with self.assertRaises(SafetyError):
                self.call(ex)
        saved = self.read_state()
        self.assertTrue(saved["emergency_stop_latched"])
        self.assertTrue(saved["halted"])
        self.assertIn("BTC/USD", saved["open_orders"])

    def test_order_submission_timeout_persists_ambiguous_intent_and_halts(self):
        ex = FakeExchange()
        ex.fail_create = True
        with self.assertRaises(SafetyError):
            self.call(ex)
        saved = self.read_state()
        self.assertTrue(saved['emergency_stop_latched'])
        self.assertIn('BTC/USD', saved['open_orders'])
        self.assertIsNone(saved['open_orders']['BTC/USD']['id'])
        self.assertEqual(len(ex.orders), 0)

    def test_daily_loss_limit_latches_safety_halt(self):
        ex = FakeExchange()
        state = self.read_state()
        state['baseline_assets'] = {'BTC': 0.0, 'QNT': 0.0}
        state['risk_day'] = __import__('datetime').datetime.now(__import__('datetime').timezone.utc).date().isoformat()
        state['day_start_equity'] = 100.0
        self.path.write_text(json.dumps(state))
        ex.bal['USD'] = 96.0
        with self.assertRaises(SafetyError):
            self.call(ex)
        self.assertTrue(self.read_state()['emergency_stop_latched'])

    def test_external_balance_shortfall_latches_halt(self):
        ex = FakeExchange()
        state = self.read_state()
        state['baseline_assets'] = {'BTC': 0.2, 'QNT': 0.0}
        self.path.write_text(json.dumps(state))
        with self.assertRaises(SafetyError):
            self.call(ex)
        self.assertTrue(self.read_state()['emergency_stop_latched'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
