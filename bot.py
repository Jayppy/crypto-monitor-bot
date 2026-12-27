import asyncio
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import ccxt

from telegram_bot import create_application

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
MARKET_HISTORY_FILE = DATA_DIR / "market_history.json"

# Kraken spot markets are quoted in USD (not USDT).
SYMBOLS = ["BTC/USD", "QNT/USD"]
TIMEFRAME = "1h"
POLL_SECONDS = 30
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


def execute_paper_cycle(portfolio, symbol, candle_time, price):
    """Artificial test cycle: BUY when flat; SELL on the next closed candle."""
    position = portfolio["positions"][symbol]
    cash = float(portfolio["virtual_usdt"])
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    if position["amount"] <= 0:
        spend = min(TRADE_SIZE_USD, cash)
        if spend < 5.00:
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
            "mode": "ARTIFICIAL_TEST",
            "quote_currency": "USD",
        })
        print(f"{symbol}: PAPER BUY {quantity:.8f} at {price:.8f}")
    else:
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
            "mode": "ARTIFICIAL_TEST",
            "quote_currency": "USD",
        })
        print(f"{symbol}: PAPER SELL {quantity:.8f} at {price:.8f}")

        position["amount"] = 0.0
        position["cost_usdt"] = 0.0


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


def run_market_engine():
    exchange = ccxt.kraken({
        "enableRateLimit": True,
        "timeout": 20000,
    })

    print("=" * 60)
    print("BTC + QNT HOURLY PAPER TRADING ENGINE")
    print("PUBLIC KRAKEN SPOT DATA | PAPER ORDERS ONLY")
    print("Artificial alternating test cycle; not a trading strategy.")
    print("=" * 60)
    print(f"Data directory: {DATA_DIR}")

    portfolio = migrate_portfolio(load_json(STATE_FILE, None))
    history = load_json(MARKET_HISTORY_FILE, [])
    if not isinstance(history, list):
        history = []
    last_prices = {}

    # Retry market loading instead of crashing/restarting the whole service.
    while True:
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
            time.sleep(POLL_SECONDS)

    save_json(STATE_FILE, portfolio)

    while True:
        for symbol in SYMBOLS:
            try:
                candles = exchange.fetch_ohlcv(
                    symbol, timeframe=TIMEFRAME, limit=100
                )
                if len(candles) < 16:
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

                history.append({
                    "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "symbol": symbol,
                    "price": close_price,
                    "rsi": round(rsi_value, 2) if rsi_value is not None else None,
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
                    execute_paper_cycle(
                        portfolio, symbol, candle_time, close_price
                    )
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

        time.sleep(POLL_SECONDS)


async def run_service():
    application = create_application()

    await application.initialize()
    await application.start()
    if application.updater is None:
        raise RuntimeError("Telegram polling updater is unavailable.")
    await application.updater.start_polling()

    print("Telegram bot is running.")
    print("Commands: /start /price /rsi /history /portfolio")

    engine_task = asyncio.create_task(asyncio.to_thread(run_market_engine))
    try:
        await asyncio.Event().wait()
    finally:
        await application.updater.stop()
        await application.stop()
        await application.shutdown()
        engine_task.cancel()


if __name__ == "__main__":
    asyncio.run(run_service())
