"""Fail-closed Kraken spot execution with persistent reconciliation and risk locks.

Real orders require all of these independent gates:
- LIVE_TRADING=true in the environment
- live_armed=true in the persistent state
- enabled=true, halted=false, emergency_stop_latched=false in the state

Dashboard and Telegram controls never arm live trading. All exchange operations in
this module are expected to be called with a dedicated Kraken API key that has no
withdrawal permission.
"""
from __future__ import annotations

import json
import math
import os
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _env_float(name: str, default: str, *, minimum: float = 0.0) -> float:
    try:
        value = float(os.getenv(name, default))
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"Invalid numeric environment setting: {name}") from exc
    if not math.isfinite(value) or value < minimum:
        raise RuntimeError(f"{name} must be a finite number >= {minimum}.")
    return value


def _env_int(name: str, default: str, *, minimum: int = 0) -> int:
    try:
        value = int(os.getenv(name, default))
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"Invalid integer environment setting: {name}") from exc
    if value < minimum:
        raise RuntimeError(f"{name} must be >= {minimum}.")
    return value


MAX_DAILY_LOSS_PCT = _env_float("MAX_DAILY_LOSS_PCT", "3.0", minimum=0.01)
STOP_LOSS_PCT = _env_float("STOP_LOSS_PCT", "5.0", minimum=0.01)
MAX_POSITION_USD = _env_float("MAX_POSITION_USD", "25", minimum=0.01)
MAX_TOTAL_EXPOSURE_USD = _env_float("MAX_TOTAL_EXPOSURE_USD", "50", minimum=0.01)
FEE_BUFFER_PCT = _env_float("FEE_BUFFER_PCT", "1.0", minimum=0.0)
ORDER_POLL_SECONDS = _env_float("ORDER_POLL_SECONDS", "1", minimum=0.0)
ORDER_POLL_ATTEMPTS = _env_int("ORDER_POLL_ATTEMPTS", "5", minimum=1)
QUOTE = "USD"
TERMINAL_ORDER_STATUSES = {"closed", "canceled", "cancelled", "expired", "rejected"}

_PROCESS_LOCK = threading.RLock()
_LOCK_LOCAL = threading.local()


@contextmanager
def state_file_lock(path, timeout: float = 15.0):
    """Cross-process lock for read/modify/write operations on the live state file."""
    state_path = Path(path).expanduser().resolve()
    lock_path = state_path.with_suffix(state_path.suffix + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    key = str(state_path)

    with _PROCESS_LOCK:
        held = getattr(_LOCK_LOCAL, "held", set())
        if key in held:
            yield
            return

        lock_handle = lock_path.open("a+b")
        try:
            lock_handle.seek(0, os.SEEK_END)
            if lock_handle.tell() == 0:
                lock_handle.write(b"0")
                lock_handle.flush()
            deadline = time.monotonic() + timeout
            while True:
                try:
                    lock_handle.seek(0)
                    if os.name == "nt":
                        import msvcrt
                        msvcrt.locking(lock_handle.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except (OSError, BlockingIOError):
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"Timed out waiting for state lock: {lock_path.name}")
                    time.sleep(0.05)

            held = set(held)
            held.add(key)
            _LOCK_LOCAL.held = held
            try:
                yield
            finally:
                held = set(getattr(_LOCK_LOCAL, "held", set()))
                held.discard(key)
                _LOCK_LOCAL.held = held
                lock_handle.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(lock_handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)
        finally:
            lock_handle.close()


def _read(path):
    try:
        with Path(path).open("r", encoding="utf-8") as file:
            value = json.load(file)
        if not isinstance(value, dict):
            raise SafetyError("Live state file is not a JSON object.")
        return value
    except FileNotFoundError as exc:
        raise SafetyError("Live state file is missing; refusing live execution.") from exc
    except json.JSONDecodeError as exc:
        raise SafetyError("Live state file is corrupt; refusing live execution.") from exc


def _write(path, state):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8") as file:
        json.dump(state, file, indent=2, allow_nan=False)
        file.flush()
        os.fsync(file.fileno())
    os.replace(temp, path)


def _halt(path, state, reason):
    state["enabled"] = False
    state["halted"] = True
    state["emergency_stop_latched"] = True
    state["paper_enabled"] = False
    state["halt_reason"] = str(reason)[:500]
    state["halted_at"] = datetime.now(timezone.utc).isoformat()
    _write(path, state)
    raise SafetyError(str(reason))


class SafetyError(RuntimeError):
    """A safety gate prevented trading or latched a safety halt."""


def _asset_for(symbol):
    return symbol.split("/")[0]


def _quote_for(symbol):
    parts = symbol.split("/")
    return parts[1] if len(parts) == 2 else QUOTE


def _safe_float(value, default=0.0):
    try:
        result = float(value)
        return result if math.isfinite(result) else default
    except (TypeError, ValueError, OverflowError):
        return default


def _balance_total(balance, asset):
    return _safe_float((balance.get("total") or {}).get(asset, 0))


def _balance_free(balance, asset):
    return _safe_float((balance.get("free") or {}).get(asset, 0))


def _market_limits(exchange, symbol, amount, price):
    try:
        market = exchange.market(symbol)
        if not isinstance(market, dict):
            raise SafetyError(f"{symbol}: Kraken market metadata is unavailable.")
        if market.get("active") is not True:
            raise SafetyError(f"{symbol}: Kraken market is not confirmed active.")
        if market.get("spot") is not True:
            raise SafetyError(f"{symbol}: Kraken market is not confirmed as spot.")
        precise = _safe_float(exchange.amount_to_precision(symbol, amount))
    except SafetyError:
        raise
    except Exception as exc:
        raise SafetyError(f"{symbol}: market precision/limits lookup failed ({type(exc).__name__}).") from exc

    market_base = str(market.get("base") or "").upper()
    market_quote = str(market.get("quote") or "").upper()
    if market_base and market_base != _asset_for(symbol).upper():
        raise SafetyError(f"{symbol}: Kraken market base currency does not match the requested symbol.")
    if market_quote and market_quote != _quote_for(symbol).upper():
        raise SafetyError(f"{symbol}: Kraken market quote currency does not match the requested symbol.")
    if _quote_for(symbol).upper() != QUOTE:
        raise SafetyError(f"{symbol}: only USD-quoted spot markets are supported by the risk-equity model.")

    limits = market.get("limits") or {}
    min_amount = _safe_float((limits.get("amount") or {}).get("min"))
    min_cost = _safe_float((limits.get("cost") or {}).get("min"))
    cost = precise * price
    if precise <= 0 or (min_amount > 0 and precise < min_amount):
        raise SafetyError(f"{symbol}: rounded order amount {precise} is below minimum {min_amount}.")
    if min_cost > 0 and cost + 1e-10 < min_cost:
        raise SafetyError(f"{symbol}: order value ${cost:.4f} is below minimum ${min_cost:.4f}.")
    return precise, cost


def _extract_cumulative_fees(order):
    """Return cumulative fees by currency, or None when CCXT has no fee data."""
    if "fees" in order and isinstance(order.get("fees"), list):
        fee_items = order.get("fees") or []
    elif isinstance(order.get("fee"), dict):
        fee_items = [order["fee"]]
    else:
        return None

    totals = {}
    for fee in fee_items:
        if not isinstance(fee, dict):
            continue
        currency = str(fee.get("currency") or "").upper()
        cost = _safe_float(fee.get("cost"))
        if currency and cost > 0:
            totals[currency] = totals.get(currency, 0.0) + cost
    return totals


def _apply_incremental_fill(state, tracked, delta_amount, delta_cost, fee_deltas):
    symbol = tracked["symbol"]
    side = tracked["side"].lower()
    base = _asset_for(symbol).upper()
    quote = _quote_for(symbol).upper()
    base_fee = _safe_float(fee_deltas.get(base))
    quote_fee = _safe_float(fee_deltas.get(quote))
    unsupported_fees = {
        currency: value for currency, value in fee_deltas.items()
        if currency not in (base, quote) and value > 0
    }
    if unsupported_fees:
        raise SafetyError(
            f"{symbol}: fee charged in an unpriced third currency; manual reconciliation required."
        )

    pos = state.setdefault("positions", {}).setdefault(
        symbol, {"amount": 0.0, "cost_usd": 0.0, "average_entry": 0.0}
    )
    old_amount = _safe_float(pos.get("amount"))
    old_cost = _safe_float(pos.get("cost_usd"))

    if side == "buy":
        # Some exchange adapters report fee totals after the fill update. If a
        # base-currency fee arrives late, deduct it from the already-accounted
        # bot-owned quantity rather than double-counting or halting needlessly.
        fee_applied_to_new_fill = min(base_fee, delta_amount)
        delayed_base_fee = max(0.0, base_fee - fee_applied_to_new_fill)
        if delayed_base_fee > old_amount + 1e-10:
            raise SafetyError(f"{symbol}: delayed base-currency fee exceeds the existing bot-owned position.")
        net_quantity = max(0.0, delta_amount - fee_applied_to_new_fill)
        total_cost = delta_cost + quote_fee
        pos["amount"] = max(0.0, old_amount - delayed_base_fee) + net_quantity
        pos["cost_usd"] = old_cost + total_cost
        pos["average_entry"] = pos["cost_usd"] / pos["amount"] if pos["amount"] > 0 else 0.0
        realized_pnl = 0.0
    elif side == "sell":
        base_debit = delta_amount + base_fee
        if base_debit > old_amount + 1e-10:
            raise SafetyError(f"Exchange debited more {symbol} than the bot-owned position.")
        ratio = min(1.0, base_debit / old_amount) if old_amount > 0 else 0.0
        released_cost = old_cost * ratio
        pos["amount"] = max(0.0, old_amount - base_debit)
        pos["cost_usd"] = max(0.0, old_cost - released_cost)
        pos["average_entry"] = pos["cost_usd"] / pos["amount"] if pos["amount"] > 1e-12 else 0.0
        realized_pnl = delta_cost - quote_fee - released_cost
        state["daily_realized_pnl"] = _safe_float(state.get("daily_realized_pnl")) + realized_pnl
    else:
        raise SafetyError(f"Unknown order side: {side}")

    return {
        "quantity": delta_amount,
        "base_fee": base_fee,
        "quote_fee": quote_fee,
        "realized_pnl": realized_pnl,
    }


def _account_order_update(exchange, path, state, tracked):
    order_id = tracked.get("id")
    if not order_id:
        _halt(path, state, "Order submission outcome is ambiguous. Check Kraken manually; no retry was made.")

    try:
        order = exchange.fetch_order(order_id, tracked["symbol"])
    except Exception as exc:
        # Leave the persisted order in place; the engine cannot send a replacement.
        raise SafetyError(f"Could not verify Kraken order {order_id} ({type(exc).__name__}); trading remains blocked by the tracked order.") from exc

    returned_id = order.get("id")
    returned_symbol = order.get("symbol")
    returned_side = str(order.get("side") or tracked.get("side") or "").lower()
    if returned_id is not None and str(returned_id) != str(order_id):
        _halt(path, state, "Kraken returned a different order ID during verification.")
    if returned_symbol and returned_symbol != tracked["symbol"]:
        _halt(path, state, "Kraken order symbol does not match the persisted order intent.")
    if returned_side and returned_side != str(tracked.get("side", "")).lower():
        _halt(path, state, "Kraken order side does not match the persisted order intent.")

    filled = _safe_float(order.get("filled"))
    accounted = _safe_float(tracked.get("accounted_filled"))
    requested = _safe_float(tracked.get("amount"))
    if filled + 1e-10 < accounted:
        _halt(path, state, "Kraken cumulative filled quantity moved backwards; manual reconciliation required.")
    if filled > requested + max(1e-10, requested * 1e-8):
        _halt(path, state, "Kraken reports fills above the persisted requested order quantity.")

    delta = max(0.0, filled - accounted)
    average = _safe_float(order.get("average"), _safe_float(tracked.get("price")))
    cumulative_cost = _safe_float(order.get("cost"))
    if cumulative_cost <= 0 and filled > 0 and average > 0:
        cumulative_cost = filled * average
    previous_cost = _safe_float(tracked.get("accounted_cost"))
    if cumulative_cost + 1e-8 < previous_cost:
        _halt(path, state, "Kraken cumulative order cost moved backwards.")
    delta_cost = max(0.0, cumulative_cost - previous_cost)
    if delta > 0 and delta_cost <= 0:
        if average <= 0:
            _halt(path, state, "Filled order has no verifiable average execution price.")
        delta_cost = delta * average

    fee_totals = _extract_cumulative_fees(order)
    previous_fees = tracked.get("accounted_fees") or {}
    fee_deltas = {}
    if fee_totals is None:
        fee_totals = dict(previous_fees)
    else:
        for currency, previous in previous_fees.items():
            if currency not in fee_totals:
                fee_totals[currency] = _safe_float(previous)
        for currency, cumulative in fee_totals.items():
            prior = _safe_float(previous_fees.get(currency))
            if cumulative + 1e-10 < prior:
                _halt(path, state, "Kraken cumulative fee data moved backwards.")
            difference = max(0.0, _safe_float(cumulative) - prior)
            if difference > 0:
                fee_deltas[currency] = difference

    if delta > 0 or fee_deltas:
        try:
            fill_detail = _apply_incremental_fill(state, tracked, delta, delta_cost, fee_deltas)
        except SafetyError as exc:
            _halt(path, state, str(exc))
        state.setdefault("transactions", []).append({
            "type": "LIVE " + tracked["side"].upper(),
            "symbol": tracked["symbol"],
            "order_id": str(order_id),
            "quantity": fill_detail["quantity"],
            "average_price": average,
            "cost_usd": delta_cost,
            "fee_base": fill_detail["base_fee"],
            "fee_quote": fill_detail["quote_fee"],
            "realized_pnl": fill_detail["realized_pnl"],
            "time": datetime.now(timezone.utc).isoformat(),
        })

    tracked["accounted_filled"] = filled
    tracked["accounted_cost"] = max(previous_cost, cumulative_cost)
    tracked["accounted_fees"] = fee_totals
    status = str(order.get("status", "unknown")).lower()
    tracked["status"] = status
    tracked["last_checked_at"] = datetime.now(timezone.utc).isoformat()
    if status in TERMINAL_ORDER_STATUSES:
        state.setdefault("live_last_processed_candles", {})[tracked["symbol"]] = tracked.get("candle_time")
        state.setdefault("open_orders", {}).pop(tracked["symbol"], None)
    _write(path, state)
    return order


def _fresh_prices(exchange, path, state, symbols):
    prices = {}
    for symbol in symbols:
        try:
            ticker = exchange.fetch_ticker(symbol)
        except Exception as exc:
            _halt(path, state, f"Cannot obtain a fresh {symbol} ticker ({type(exc).__name__}); refusing live execution.")
        ticker = ticker or {}
        price = _safe_float(ticker.get("last"))
        if price <= 0:
            _halt(path, state, f"Kraken returned an invalid current price for {symbol}; refusing live execution.")
        ticker_timestamp = _safe_float(ticker.get("timestamp"))
        if ticker_timestamp > 0:
            age_ms = int(time.time() * 1000) - ticker_timestamp
            if age_ms > 120_000 or age_ms < -30_000:
                _halt(path, state, f"Kraken ticker for {symbol} is stale or has an invalid timestamp; refusing live execution.")
        prices[symbol] = price
    return prices


def reconcile(exchange, path, state, prices):
    """Resolve known order fills first, then verify real balances and risk limits."""
    state.setdefault("positions", {})
    state.setdefault("open_orders", {})
    symbols = list(state.get("symbols", []))

    try:
        exchange_open = exchange.fetch_open_orders()
    except Exception as exc:
        _halt(path, state, f"Could not retrieve Kraken open orders ({type(exc).__name__}); trading halted.")

    tracked_ids = set()
    for symbol, tracked in list(state["open_orders"].items()):
        order_id = tracked.get("id")
        if not order_id:
            _halt(path, state, "Unresolved order intent found after restart. Check Kraken manually; no duplicate will be submitted.")
        tracked_ids.add(str(order_id))
        _account_order_update(exchange, path, state, tracked)

    # Re-read after the incremental fill accounting above, which may have closed orders.
    state = _read(path)
    unknown = [
        order for order in exchange_open
        if order.get("symbol") in symbols and str(order.get("id")) not in tracked_ids
    ]
    if unknown:
        _halt(path, state, "Untracked Kraken open order detected for a configured market. Manual reconciliation required.")

    try:
        balance = exchange.fetch_balance()
    except Exception as exc:
        _halt(path, state, f"Authenticated Kraken balance request failed ({type(exc).__name__}); trading halted.")

    baseline = state.get("baseline_assets")
    if baseline is None:
        baseline = {}
        for symbol in symbols:
            asset = _asset_for(symbol)
            bot_amount = _safe_float((state["positions"].get(symbol) or {}).get("amount"))
            baseline[asset] = max(0.0, _balance_total(balance, asset) - bot_amount)
        state["baseline_assets"] = baseline
        _write(path, state)

    for symbol in symbols:
        asset = _asset_for(symbol)
        expected = _safe_float(baseline.get(asset)) + _safe_float((state["positions"].get(symbol) or {}).get("amount"))
        actual = _balance_total(balance, asset)
        tolerance = max(1e-8, expected * 0.00001)
        if actual + tolerance < expected:
            _halt(path, state, f"Balance mismatch for {asset}: exchange total {actual} is below expected bot+baseline {expected}.")

    # Estimate USD equity only from USD and the two configured, priced spot assets.
    equity = _balance_total(balance, QUOTE)
    for symbol in symbols:
        asset = _asset_for(symbol)
        price = _safe_float(prices.get(symbol))
        if price <= 0:
            _halt(path, state, f"No valid current price available to value {asset} risk exposure.")
        equity += _balance_total(balance, asset) * price

    today = datetime.now(timezone.utc).date().isoformat()
    if state.get("risk_day") != today:
        state["risk_day"] = today
        state["day_start_equity"] = equity
        state["daily_realized_pnl"] = 0.0
    start_equity = _safe_float(state.get("day_start_equity"), equity)
    if start_equity > 0 and equity <= start_equity * (1 - MAX_DAILY_LOSS_PCT / 100):
        _halt(path, state, f"Maximum daily equity loss reached ({MAX_DAILY_LOSS_PCT:.2f}%).")

    for symbol, position in state.get("positions", {}).items():
        amount = _safe_float(position.get("amount"))
        entry = _safe_float(position.get("average_entry"))
        current = _safe_float(prices.get(symbol))
        if amount > 0 and entry > 0 and current > 0 and current <= entry * (1 - STOP_LOSS_PCT / 100):
            _write(path, state)
            return balance, (symbol, "SELL")

    _write(path, state)
    return balance, None


def _process_signal_locked(exchange, path, symbol, signal, candle_time, symbols):
    state = _read(path)
    configured_symbols = list(dict.fromkeys(symbols))
    if symbol not in configured_symbols:
        return f"Signal ignored: {symbol} is not in the configured live market list."
    if any(not isinstance(item, str) or item.count("/") != 1 or _quote_for(item).upper() != QUOTE
           for item in configured_symbols):
        _halt(path, state, "Only explicitly supported USD-quoted spot markets can be configured for live execution.")
    state["symbols"] = configured_symbols

    if os.getenv("LIVE_TRADING", "false").strip().lower() != "true":
        return "Live execution disabled by LIVE_TRADING."
    if not state.get("live_armed", False):
        return "Live execution locked: live_armed is false."
    if (not state.get("enabled", False) or state.get("halted", True)
            or state.get("emergency_stop_latched", True)):
        return "Live execution blocked by safety state."

    # Never size an order or evaluate a stop from an old candle close. Use fresh Kraken tickers.
    prices = _fresh_prices(exchange, path, state, configured_symbols)
    current_price = prices[symbol]
    balance, stop_signal = reconcile(exchange, path, state, prices)
    state = _read(path)

    if stop_signal and state.get("open_orders"):
        for tracked in list(state["open_orders"].values()):
            order_id = tracked.get("id")
            if not order_id:
                _halt(path, state, "Stop-loss triggered while an order outcome is ambiguous. Manual Kraken review required.")
            try:
                exchange.cancel_order(order_id, tracked["symbol"])
            except Exception as exc:
                try:
                    updated = _account_order_update(exchange, path, state, tracked)
                except Exception:
                    _halt(path, state, f"Stop-loss triggered but pending order {order_id} could not be verified ({type(exc).__name__}).")
                if str(updated.get("status", "unknown")).lower() not in TERMINAL_ORDER_STATUSES:
                    _halt(path, state, f"Stop-loss triggered but pending order {order_id} remains active.")
            else:
                _account_order_update(exchange, path, state, tracked)
            state = _read(path)
        balance, stop_signal = reconcile(exchange, path, state, prices)
        state = _read(path)

    if state.get("open_orders"):
        for tracked in list(state["open_orders"].values()):
            order = _account_order_update(exchange, path, state, tracked)
            if str(order.get("status", "unknown")).lower() not in TERMINAL_ORDER_STATUSES:
                return f"Existing order {tracked.get('id')} remains {order.get('status')}; no duplicate submitted."
        state = _read(path)

    if stop_signal:
        symbol, signal = stop_signal
        current_price = _safe_float(prices.get(symbol))
    else:
        current_price = _safe_float(prices.get(symbol))

    if state.get("live_last_processed_candles", {}).get(symbol) == candle_time:
        return "Live candle already processed; duplicate signal ignored."
    if signal not in ("BUY", "SELL"):
        return "No live order: HOLD signal."
    if signal == "BUY" and state.get("hold_entries", False):
        return "BUY blocked by entry hold."

    pos = state.setdefault("positions", {}).setdefault(
        symbol, {"amount": 0.0, "cost_usd": 0.0, "average_entry": 0.0}
    )
    if signal == "BUY" and _safe_float(pos.get("amount")) > 1e-12:
        return f"BUY skipped: bot already holds {symbol}."
    if signal == "SELL" and _safe_float(pos.get("amount")) <= 1e-12:
        return f"SELL skipped: no bot-owned {symbol} position."

    side = "buy" if signal == "BUY" else "sell"
    quote = _quote_for(symbol)
    quote_free = _balance_free(balance, quote)
    if side == "buy":
        current_exposure = sum(
            _safe_float(position.get("amount")) * _safe_float(prices.get(position_symbol))
            for position_symbol, position in state.get("positions", {}).items()
            if position_symbol in configured_symbols
        )
        remaining_exposure = max(0.0, MAX_TOTAL_EXPOSURE_USD - current_exposure)
        spend = min(
            MAX_POSITION_USD,
            remaining_exposure,
            quote_free / (1.0 + FEE_BUFFER_PCT / 100.0),
        )
        if spend <= 0:
            return f"BUY blocked: total exposure cap of ${MAX_TOTAL_EXPOSURE_USD:.2f} is reached or no available {quote}."
        amount, estimated_cost = _market_limits(exchange, symbol, spend / current_price, current_price)
        if estimated_cost > quote_free + 1e-8:
            raise SafetyError(f"BUY blocked: rounded order value exceeds available {quote}.")
    else:
        asset = _asset_for(symbol)
        try:
            amount, _ = _market_limits(exchange, symbol, _safe_float(pos.get("amount")), current_price)
        except SafetyError as exc:
            _halt(path, state, f"Cannot safely liquidate the bot-owned {symbol} position under current Kraken market minimums/precision: {exc}")
        if amount > _balance_free(balance, asset) + 1e-10:
            _halt(path, state, f"SELL blocked: available {asset} is below the bot-owned position.")

    # Kraken enforces uniqueness for client order IDs across open orders.
    # CCXT 4.5.99 maps clientOrderId to Kraken's cl_ord_id field.
    client_order_id = uuid.uuid4().hex
    tracked = {
        "id": None, "symbol": symbol, "side": side, "amount": amount,
        "price": current_price, "candle_time": candle_time,
        "client_order_id": client_order_id,
        "accounted_filled": 0.0, "accounted_cost": 0.0,
        "accounted_fees": {}, "status": "submitting",
        "submitted_at": datetime.now(timezone.utc).isoformat(),
    }
    state.setdefault("open_orders", {})[symbol] = tracked
    _write(path, state)

    try:
        order = exchange.create_order(
            symbol, "market", side, amount, None, {"clientOrderId": client_order_id}
        )
    except Exception as exc:
        state = _read(path)
        _halt(path, state, f"Order submission result is unknown ({type(exc).__name__}). Check Kraken manually; no retry was made.")

    if not isinstance(order, dict) or order.get("id") is None:
        state = _read(path)
        _halt(path, state, "Kraken submission returned no verifiable order ID; manual review required.")
    if order.get("symbol") and order.get("symbol") != symbol:
        state = _read(path)
        _halt(path, state, "Kraken submission response returned a different market than requested.")
    if order.get("side") and str(order.get("side")).lower() != side:
        state = _read(path)
        _halt(path, state, "Kraken submission response returned a different side than requested.")

    state = _read(path)
    tracked = state["open_orders"][symbol]
    tracked["id"] = str(order["id"])
    tracked["status"] = str(order.get("status", "submitted")).lower()
    _write(path, state)

    for _ in range(ORDER_POLL_ATTEMPTS):
        current_state = _read(path)
        tracked = current_state.get("open_orders", {}).get(symbol)
        if not tracked:
            break
        result = _account_order_update(exchange, path, current_state, tracked)
        if str(result.get("status", "unknown")).lower() in TERMINAL_ORDER_STATUSES:
            break
        if ORDER_POLL_SECONDS:
            time.sleep(ORDER_POLL_SECONDS)

    final_state = _read(path)
    remaining = final_state.get("open_orders", {}).get(symbol)
    if remaining:
        return f"Order {remaining.get('id')} remains {remaining.get('status')}; tracked and protected against replacement."
    return f"Kraken {side.upper()} order completed/closed for {symbol}; reported fills and fees saved."


def process_signal(exchange, state_path, symbol, signal, price, candle_time, symbols):
    """Execute a single signal under a cross-process state lock.

    ``price`` is retained for compatibility with the existing engine interface; it
    is deliberately not trusted for live order sizing or stop-loss checks.
    """
    with state_file_lock(state_path):
        return _process_signal_locked(exchange, Path(state_path), symbol, signal, candle_time, symbols)


def cancel_tracked_orders(exchange, state_path):
    """Cancel only known tracked orders and verify their final state."""
    path = Path(state_path)
    with state_file_lock(path):
        state = _read(path)
        for symbol, tracked in list(state.get("open_orders", {}).items()):
            order_id = tracked.get("id")
            if not order_id:
                _halt(path, state, "Cannot safely cancel an order with an unknown exchange ID. Manual Kraken review required.")
            try:
                exchange.cancel_order(order_id, symbol)
            except Exception as exc:
                try:
                    order = _account_order_update(exchange, path, state, tracked)
                except Exception:
                    _halt(path, state, f"Could not cancel or verify order {order_id} ({type(exc).__name__}).")
                if str(order.get("status", "unknown")).lower() not in TERMINAL_ORDER_STATUSES:
                    _halt(path, state, f"Order {order_id} remains active after cancellation attempt.")
            else:
                _account_order_update(exchange, path, state, tracked)
            state = _read(path)
        return "Tracked Kraken orders cancellation checked and verified."


def monitor_risk(exchange, state_path, symbols):
    """Refresh live prices, reconcile the account, and execute stop-loss exits."""
    path = Path(state_path)
    with state_file_lock(path):
        state = _read(path)
        if (os.getenv("LIVE_TRADING", "false").strip().lower() != "true"
                or not state.get("live_armed", False)
                or not state.get("enabled", False)
                or state.get("halted", True)
                or state.get("emergency_stop_latched", True)):
            return "Live risk monitor locked or inactive."
        configured_symbols = list(dict.fromkeys(symbols))
        if any(not isinstance(item, str) or item.count("/") != 1 or _quote_for(item).upper() != QUOTE
               for item in configured_symbols):
            _halt(path, state, "Only USD-quoted spot markets can be monitored by the configured live risk model.")
        # Reconciliation must know the full configured market set even before the
        # first signal has ever been submitted (e.g. immediately after arming).
        state["symbols"] = configured_symbols
        _write(path, state)
        prices = _fresh_prices(exchange, path, state, configured_symbols)
        _, stop_signal = reconcile(exchange, path, state, prices)
        if stop_signal:
            symbol, _ = stop_signal
            return _process_signal_locked(
                exchange, path, symbol, "HOLD",
                "risk-check-" + str(int(time.time())), configured_symbols
            )
        return "Live balances, tracked orders, stop-losses and daily risk limits reconciled."
