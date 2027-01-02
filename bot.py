import asyncio
import json
import os
import time
import threading
from datetime import datetime, timezone
from pathlib import Path

import ccxt

from telegram_bot import create_application
from live_trader import process_signal as process_live_signal, monitor_risk, cancel_tracked_orders, SafetyError, state_file_lock
from dotenv import load_dotenv

load_dotenv()

# ============================================================
# COMBINED HOURLY MARKET MONITOR + TELEGRAM BOT
# Public Kraken market data only. PAPER TRADING ONLY.
# The alternating BUY/SELL cycle is an artificial test harness,
# not a trading strategy or a market prediction.
# ============================================================

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("DATA_DIR", str(BASE_DIR))).expanduser()
DATA_DIR.mkdir(parents=True, exist_ok=True)

STATE_FILE = DATA_DIR / "paper_portfolio.json"
LIVE_STATE_FILE = DATA_DIR / "live_trading_state.json"
MARKET_HISTORY_FILE = DATA_DIR / "market_history.json"

# Kraken spot markets are quoted in USD (not USDT).
SYMBOLS = ["BTC/USD", "QNT/USD"]
TIMEFRAME = "1h"
POLL_SECONDS = 30
LIVE_TRADING = os.getenv("LIVE_TRADING", "false").strip().lower() == "true"
TRADE_SIZE_USD = 25.00
PAPER_FEE_RATE = 0.001  # 0.1% simulated fee


def load_json(path, default):
    try:
        if not path.exists():
            return default
        with path.open("r", encoding="utf-8") as file:
            return json.load(file)
    except (json.JSONDecodeError, OSError) as error:
        print(f"Could not read {path.name}: {error}")
        return default


def save_json(path, data):
    temp_path = path.with_suffix(path.suffix + ".tmp")
    with temp_path.open("w", encoding="utf-8") as file:
        json.dump(data, file, indent=2)
        file.flush()
        os.fsync(file.fileno())
    os.replace(temp_path, path)


def calculate_rsi(closes, period=14):
    """Wilder RSI, implemented without pandas to reduce memory use."""
    if len(closes) <= period:
        return None

    changes = [float(closes[i]) - float(closes[i - 1])
               for i in range(1, len(closes))]
    gains = [max(change, 0.0) for change in changes]
    losses = [max(-change, 0.0) for change in changes]

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    for index in range(period, len(changes)):
        avg_gain = ((avg_gain * (period - 1)) + gains[index]) / period
        avg_loss = ((avg_loss * (period - 1)) + losses[index]) / period

    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return float(100 - (100 / (1 + rs)))

def calculate_ema(closes, period):
    """Calculate the exponential moving average."""
    if len(closes) < period:
        return None

    multiplier = 2 / (period + 1)
    ema = sum(closes[:period]) / period

    for price in closes[period:]:
        ema = (price * multiplier) + (ema * (1 - multiplier))

    return float(ema)

def migrate_portfolio(raw):
    """Preserve the existing virtual balance and move old pair keys to USD pairs."""
    if raw is None:
        starting = 1000.0
        cash = starting
        positions = {symbol: {"amount": 0.0, "cost_usdt": 0.0}
                     for symbol in SYMBOLS}
        transactions = []
        last_processed = {}
    else:
        starting = float(raw.get("starting_balance", 1000.0))
        cash = float(raw.get("virtual_usdt", raw.get("virtual_usd", starting)))
        transactions = list(raw.get("transactions", []))
        positions = dict(raw.get("positions", {}))
        last_processed = dict(raw.get("last_processed_candles", {}))

        # Move existing holdings to the equivalent Kraken USD-quoted market.
        for old_symbol, new_symbol in (
            ("BTC/USDT", "BTC/USD"),
            ("QNT/USDT", "QNT/USD"),
        ):
            if new_symbol not in positions and old_symbol in positions:
                positions[new_symbol] = positions.pop(old_symbol)
            elif old_symbol in positions and new_symbol in positions:
                # Do not silently discard either position if both keys exist.
                old_position = positions.pop(old_symbol)
                current = positions[new_symbol]
                current["amount"] = float(current.get("amount", 0.0)) + float(old_position.get("amount", 0.0))
                current["cost_usdt"] = float(current.get("cost_usdt", 0.0)) + float(old_position.get("cost_usdt", 0.0))

        # Migrate the original BTC-only portfolio format if needed.
        if "BTC/USD" not in positions and "virtual_btc" in raw:
            old_btc = float(raw.get("virtual_btc", 0.0))
            if old_btc > 0:
                old_buy = next(
                    (item for item in transactions
                     if item.get("type") in ("SIMULATED BUY", "PAPER BUY")
                     and item.get("btc") is not None),
                    None,
                )
                old_cost = float(old_buy.get("usdt", 0.0)) if old_buy else 0.0
                positions["BTC/USD"] = {
                    "amount": old_btc,
                    "cost_usdt": old_cost,
                }

        for symbol in SYMBOLS:
            positions.setdefault(symbol, {"amount": 0.0, "cost_usdt": 0.0})

        # The candle timestamps are exchange-independent; retain them to avoid duplicate actions.
        for old_symbol, new_symbol in (
            ("BTC/USDT", "BTC/USD"),
            ("QNT/USDT", "QNT/USD"),
        ):
            if old_symbol in last_processed and new_symbol not in last_processed:
                last_processed[new_symbol] = last_processed.pop(old_symbol)

    return {
        "starting_balance": starting,
        "virtual_usdt": cash,  # Kept as the legacy field name for compatibility; amounts are USD.
        "positions": positions,
        "transactions": transactions,
        "last_processed_candles": last_processed,
    }


def execute_strategy_signal(portfolio, symbol, candle_time, price, signal):
    """Execute simulated trades only when the strategy gives a signal."""
    position = portfolio["positions"][symbol]
    cash = float(portfolio["virtual_usdt"])
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    if signal == "BUY" and position["amount"] <= 0:
        spend = min(TRADE_SIZE_USD, cash)

        if spend < 5.00 or price <= 0:
            print(f"{symbol}: insufficient simulated USD; HOLD")
            return

        fee = spend * PAPER_FEE_RATE
        quantity = (spend - fee) / price

        portfolio["virtual_usdt"] = cash - spend
        position["amount"] = quantity
        position["cost_usdt"] = spend

        portfolio["transactions"].append({
            "type": "PAPER BUY",
            "symbol": symbol,
            "price": price,
            "quantity": quantity,
            "usdt": spend,
            "fee_usdt": fee,
            "candle_time": candle_time,
            "time": now,
            "mode": "EMA_RSI_PAPER",
            "quote_currency": "USD",
        })

        print(f"{symbol}: STRATEGY PAPER BUY at {price:.8f}")

    elif signal == "SELL" and position["amount"] > 0:
        quantity = float(position["amount"])
        gross = quantity * price
        fee = gross * PAPER_FEE_RATE
        proceeds = gross - fee

        portfolio["virtual_usdt"] = cash + proceeds

        portfolio["transactions"].append({
            "type": "PAPER SELL",
            "symbol": symbol,
            "price": price,
            "quantity": quantity,
            "usdt": proceeds,
            "fee_usdt": fee,
            "candle_time": candle_time,
            "time": now,
            "mode": "EMA_RSI_PAPER",
            "quote_currency": "USD",
        })

        position["amount"] = 0.0
        position["cost_usdt"] = 0.0

        print(f"{symbol}: STRATEGY PAPER SELL at {price:.8f}")

    else:
        print(f"{symbol}: HOLD at {price:.8f} | Signal: {signal}")

def portfolio_snapshot(portfolio, prices):
    total = float(portfolio["virtual_usdt"])
    position_values = {}

    for symbol, position in portfolio["positions"].items():
        price = prices.get(symbol)
        if price is None:
            continue
        value = float(position["amount"]) * price
        position_values[symbol] = value
        total += value

    return total, position_values


def run_market_engine(stop_event=None):
    stop_event = stop_event or threading.Event()
    api_key = os.getenv("KRAKEN_API_KEY", "").strip()
    api_secret = os.getenv("KRAKEN_API_SECRET", "").strip()
    if bool(api_key) != bool(api_secret):
        raise RuntimeError("Both KRAKEN_API_KEY and KRAKEN_API_SECRET must be set together.")
    if LIVE_TRADING and not (api_key and api_secret):
        raise RuntimeError("Live execution is configured but authenticated Kraken API credentials are missing.")

    exchange_config = {"enableRateLimit": True, "timeout": 20000}
    if api_key and api_secret:
        exchange_config.update({"apiKey": api_key, "secret": api_secret})
    else:
        print("Kraken public-data-only mode. Private balance and live execution are unavailable.")
    exchange = ccxt.kraken(exchange_config)
    print("=" * 60)
    print("BTC + QNT HOURLY PAPER TRADING ENGINE")
    print("PUBLIC KRAKEN SPOT DATA | PAPER ORDERS ONLY")
    print("EMA20/EMA50 + RSI14 strategy | PAPER TRADING ONLY")
    print("=" * 60)
    print(f"Data directory: {DATA_DIR}")

    portfolio = migrate_portfolio(load_json(STATE_FILE, None))
    # Merge safe defaults under the same cross-process lock used by the dashboard
    # and live executor. An old/missing state is never implicitly armed.
    with state_file_lock(LIVE_STATE_FILE):
        if LIVE_STATE_FILE.exists():
            live_state = load_json(LIVE_STATE_FILE, None)
            if not isinstance(live_state, dict):
                raise RuntimeError("Live state file is unreadable or corrupt. Refusing to replace it; inspect Kraken open orders and restore the file manually.")
        else:
            live_state = {}
        if live_state.get("open_orders") and not (api_key and api_secret):
            raise RuntimeError("Tracked live orders exist but Kraken private API credentials are missing. Restore credentials and reconcile/cancel those orders before starting.")
        legacy_paper_enabled = bool(live_state.get("enabled", False) and not live_state.get("halted", True))
        live_state.setdefault("enabled", False)
        live_state.setdefault("halted", True)
        live_state.setdefault("paper_enabled", legacy_paper_enabled)
        live_state.setdefault("open_orders", {})
        live_state.setdefault("positions", {})
        live_state.setdefault("transactions", [])
        live_state.setdefault("last_processed_candles", {})
        live_state.setdefault("live_armed", False)
        # Missing safety-latch state defaults to locked, never to armed.
        live_state.setdefault("emergency_stop_latched", True)
        live_state.setdefault("hold_entries", False)
        live_state.setdefault("paper_hold_entries", True)
        live_state.setdefault("live_last_processed_candles", {})
        live_state.setdefault("symbols", list(SYMBOLS))
        save_json(LIVE_STATE_FILE, live_state)
    history = load_json(MARKET_HISTORY_FILE, [])
    if not isinstance(history, list):
        history = []
    last_prices = {}

    # Retry market loading instead of crashing/restarting the whole service.
    while not stop_event.is_set():
        try:
            markets = exchange.load_markets()
            for symbol in SYMBOLS:
                if symbol not in markets or not markets[symbol].get("spot"):
                    raise RuntimeError(
                        f"{symbol} is not available as a Kraken Spot market."
                    )
            print("Kraken markets loaded successfully:", ", ".join(SYMBOLS))
            break
        except Exception as error:
            print(f"Could not load Kraken markets: {type(error).__name__}: {error}")
            print(f"Retrying in {POLL_SECONDS} seconds.")
            if stop_event.wait(POLL_SECONDS):
                return

    if stop_event.is_set():
        return

    save_json(STATE_FILE, portfolio)

    while not stop_event.is_set():
        live_state = load_json(LIVE_STATE_FILE, None)
        if not isinstance(live_state, dict):
            raise RuntimeError("Live state file became unreadable or was removed. Stopping the engine to avoid losing order-reconciliation state.")

        live_enabled = bool(
            LIVE_TRADING
            and live_state.get("enabled", False)
            and live_state.get("live_armed", False)
            and not live_state.get("halted", True)
            and not live_state.get("emergency_stop_latched", True)
        )
        paper_enabled = bool(live_state.get("paper_enabled", False))
        hold_entries = bool(live_state.get("hold_entries", True))
        paper_hold_entries = bool(live_state.get("paper_hold_entries", hold_entries))
        halted = bool(live_state.get("halted", True))

        if live_state.get("open_orders") and (
            not LIVE_TRADING or not live_enabled or halted
            or live_state.get("emergency_stop_latched", True)
        ):
            try:
                print("Safety halt active: checking cancellation of tracked live orders.")
                cancel_tracked_orders(exchange, LIVE_STATE_FILE)
            except SafetyError as error:
                print(f"LIVE SAFETY HALT: {error}")

        if live_enabled:
            try:
                print("LIVE RISK MONITOR:", monitor_risk(exchange, LIVE_STATE_FILE, SYMBOLS))
            except SafetyError as error:
                print(f"LIVE SAFETY HALT: {error}")
            except Exception as error:
                print(f"LIVE RISK MONITOR ERROR: {type(error).__name__}: {error}")

        for symbol in SYMBOLS:

            try:
                candles = exchange.fetch_ohlcv(
                    symbol, timeframe=TIMEFRAME, limit=100
                )
                if len(candles) < 51:
                    print(f"{symbol}: not enough candles yet")
                    continue

                # The final candle is normally still forming.
                closed_candle = candles[-2]
                candle_timestamp = int(closed_candle[0])
                candle_time = datetime.fromtimestamp(
                    candle_timestamp / 1000, tz=timezone.utc
                ).isoformat(timespec="minutes")
                close_price = float(closed_candle[4])
                last_prices[symbol] = close_price

                closes = [float(candle[4]) for candle in candles[:-1]]
                rsi_value = calculate_rsi(closes)
                ema20 = calculate_ema(closes, 20)
                ema50 = calculate_ema(closes, 50)

                if ema20 is None or ema50 is None or rsi_value is None:
                    print(f"{symbol}: indicators not ready; HOLD")
                    continue

                history.append({
                    "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "symbol": symbol,
                    "price": close_price,
                    "rsi": round(rsi_value, 2),
                    "ema20": round(ema20, 4),
                    "ema50": round(ema50, 4),
                    "candle_time": candle_time,
                    "exchange": "kraken",
                    "quote_currency": "USD",
                })

                previous_candle = portfolio["last_processed_candles"].get(symbol)

                if previous_candle is None:
                    portfolio["last_processed_candles"][symbol] = candle_timestamp
                    save_json(STATE_FILE, portfolio)
                    print(f"{symbol}: initialized; waiting for next closed hourly candle")

                elif previous_candle != candle_timestamp:
                    if ema20 > ema50 and 50 <= rsi_value <= 65:
                        signal = "BUY"
                    elif ema20 < ema50 or rsi_value < 45:
                        signal = "SELL"
                    else:
                        signal = "HOLD"

                    print(
                        f"{symbol}: EMA20={ema20:.4f} | "
                        f"EMA50={ema50:.4f} | RSI={rsi_value:.2f} | "
                        f"Signal={signal}"
                    )

                    if paper_enabled:
                        if signal == "BUY" and paper_hold_entries:
                            print(f"{symbol}: PAPER BUY blocked — paper entry hold is active.")
                        else:
                            execute_strategy_signal(
                                portfolio,
                                symbol,
                                candle_time,
                                close_price,
                                signal
                            )
                    else:
                        print(f"{symbol}: paper signal observed; paper engine is paused.")

                    # A live signal is submitted only when the independent live gates
                    # are already open. The paper dashboard START control cannot do this.
                    if live_enabled:
                        try:
                            result = process_live_signal(
                                exchange,
                                LIVE_STATE_FILE,
                                symbol,
                                signal,
                                close_price,
                                candle_time,
                                SYMBOLS,
                            )
                            print(f"{symbol}: LIVE EXECUTION: {result}")
                        except SafetyError as error:
                            print(f"LIVE SAFETY HALT: {error}")
                        except Exception as error:
                            print(f"LIVE EXECUTION ERROR: {type(error).__name__}: {error}")

                    portfolio["last_processed_candles"][symbol] = candle_timestamp
                    save_json(STATE_FILE, portfolio)

                else:
                    print(f"{symbol}: candle already processed; no duplicate action")

            except (ccxt.NetworkError, ccxt.ExchangeError) as error:
                print(f"{symbol}: Kraken data error: {type(error).__name__}: {error}")
            except Exception as error:
                print(f"{symbol}: engine error: {type(error).__name__}: {error}")

        history = history[-2000:]
        try:
            save_json(MARKET_HISTORY_FILE, history)
            total, values = portfolio_snapshot(portfolio, last_prices)
            print("\nPAPER PORTFOLIO")
            print(f"Available USD: ${portfolio['virtual_usdt']:.2f}")
            for symbol, value in values.items():
                amount = portfolio["positions"][symbol]["amount"]
                print(f"{symbol}: {amount:.8f} | value ${value:.2f}")
            print(f"Estimated total: ${total:.2f}")
            print(f"Paper P/L: ${total - portfolio['starting_balance']:.2f}")
            print(f"Next check in {POLL_SECONDS} seconds.\n")
        except Exception as error:
            print(f"Could not save/report portfolio: {type(error).__name__}: {error}")

        if stop_event.wait(POLL_SECONDS):
            break


async def run_service():
    application = create_application()

    await application.initialize()
    await application.start()
    if application.updater is None:
        raise RuntimeError("Telegram polling updater is unavailable.")
    await application.updater.start_polling()

    print("Telegram bot is running.")
    print("Commands: /start /price /rsi /history /portfolio /status")

    stop_event = threading.Event()
    engine_task = asyncio.create_task(asyncio.to_thread(run_market_engine, stop_event))
    shutdown_waiter = asyncio.create_task(asyncio.Event().wait())
    try:
        done, _ = await asyncio.wait(
            {engine_task, shutdown_waiter},
            return_when=asyncio.FIRST_COMPLETED,
        )
        if engine_task in done:
            # Surface an engine startup/runtime failure instead of leaving a
            # Telegram-only process running as if market monitoring were healthy.
            engine_task.result()
    finally:
        stop_event.set()
        shutdown_waiter.cancel()
        try:
            await shutdown_waiter
        except asyncio.CancelledError:
            pass
        await application.updater.stop()
        await application.stop()
        await application.shutdown()
        try:
            await asyncio.wait_for(engine_task, timeout=60)
        except asyncio.TimeoutError:
            print("Market engine shutdown exceeded 60 seconds; inspect the process and exchange request state.")
        except Exception as error:
            print(f"Market engine exited with an error: {type(error).__name__}: {error}")


if __name__ == "__main__":
    asyncio.run(run_service())
