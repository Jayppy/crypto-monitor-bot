import json
import os
import time
from datetime import datetime, timezone

import ccxt
import pandas as pd

# ============================================================
# HOURLY MULTI-ASSET PAPER TRADING ENGINE
# Binance public market data only. NO REAL ORDERS ARE SENT.
# The alternating BUY/SELL cycle is an artificial test harness,
# not a trading strategy or a market prediction.
# ============================================================

STATE_FILE = "paper_portfolio.json"
MARKET_HISTORY_FILE = "market_history.json"

SYMBOLS = ["BTC/USDT", "QNT/USDT"]
TIMEFRAME = "1h"
POLL_SECONDS = 30
TRADE_SIZE_USDT = 25.00
PAPER_FEE_RATE = 0.001  # 0.1% simulated fee

def load_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

def save_json(path, data):
    temp_path = path + ".tmp"
    with open(temp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)
    os.replace(temp_path, path)

def calculate_rsi(closes, period=14):
    series = pd.Series(closes, dtype="float64")
    changes = series.diff()
    gains = changes.clip(lower=0)
    losses = -changes.clip(upper=0)
    avg_gain = gains.ewm(
        alpha=1 / period, min_periods=period, adjust=False
    ).mean()
    avg_loss = losses.ewm(
        alpha=1 / period, min_periods=period, adjust=False
    ).mean()

    if len(series) <= period:
        return None
    if avg_loss.iloc[-1] == 0:
        return 100.0
    rs = avg_gain.iloc[-1] / avg_loss.iloc[-1]
    return float(100 - (100 / (1 + rs)))

def migrate_portfolio(raw):
    """Keep the existing BTC paper balance and transaction history."""
    if raw is None:
        starting = 1000.0
        cash = starting
        positions = {symbol: {"amount": 0.0, "cost_usdt": 0.0}
                     for symbol in SYMBOLS}
        transactions = []
    else:
        starting = float(raw.get("starting_balance", 1000.0))
        cash = float(raw.get("virtual_usdt", starting))
        transactions = list(raw.get("transactions", []))
        positions = raw.get("positions", {})

        for symbol in SYMBOLS:
            positions.setdefault(symbol, {"amount": 0.0, "cost_usdt": 0.0})

        # Migrate the BTC holding from the original portfolio format.
        if "BTC/USDT" not in raw.get("positions", {}):
            old_btc = float(raw.get("virtual_btc", 0.0))
            if old_btc > 0:
                old_buy = next(
                    (t for t in transactions
                     if t.get("type") == "SIMULATED BUY"
                     and t.get("btc") is not None),
                    None
                )
                old_cost = float(old_buy.get("usdt", 0.0)) if old_buy else 0.0
                positions["BTC/USDT"] = {
                    "amount": old_btc,
                    "cost_usdt": old_cost
                }

    return {
        "starting_balance": starting,
        "virtual_usdt": cash,
        "positions": positions,
        "transactions": transactions,
        "last_processed_candles": raw.get("last_processed_candles", {})
            if raw else {}
    }

def execute_paper_cycle(portfolio, symbol, candle_time, price):
    """Artificial test cycle: BUY when flat; SELL the next closed candle."""
    position = portfolio["positions"][symbol]
    cash = float(portfolio["virtual_usdt"])
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    if position["amount"] <= 0:
        spend = min(TRADE_SIZE_USDT, cash)
        if spend < 5.00:
            print(f"{symbol}: insufficient simulated USDT; HOLD")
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
            "mode": "ARTIFICIAL_TEST"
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
            "mode": "ARTIFICIAL_TEST"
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

def main():
    exchange = ccxt.binance({
        "enableRateLimit": True,
        "options": {"defaultType": "spot"}
    })

    print("=" * 60)
    print("BTC + QNT HOURLY PAPER TRADING ENGINE")
    print("PUBLIC BINANCE DATA | PAPER ORDERS ONLY")
    print("Artificial alternating test cycle; not a trading strategy.")
    print("=" * 60)

    portfolio = migrate_portfolio(load_json(STATE_FILE, None))
    history = load_json(MARKET_HISTORY_FILE, [])
    last_prices = {}

    # Validate symbols against the live public market catalogue.
    markets = exchange.load_markets()
    for symbol in SYMBOLS:
        if symbol not in markets or not markets[symbol].get("spot"):
            raise RuntimeError(f"{symbol} is not available as a Binance Spot market.")

    save_json(STATE_FILE, portfolio)

    while True:
        try:
            for symbol in SYMBOLS:
                candles = exchange.fetch_ohlcv(
                    symbol, timeframe=TIMEFRAME, limit=100
                )
                if len(candles) < 16:
                    print(f"{symbol}: not enough candles yet")
                    continue

                # Binance's final candle is normally still forming.
                closed_candle = candles[-2]
                candle_timestamp = int(closed_candle[0])
                candle_time = datetime.fromtimestamp(
                    candle_timestamp / 1000, tz=timezone.utc
                ).isoformat(timespec="minutes")
                close_price = float(closed_candle[4])
                last_prices[symbol] = close_price

                closes = [float(c[4]) for c in candles[:-1]]
                rsi_value = calculate_rsi(closes)

                history.append({
                    "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "symbol": symbol,
                    "price": close_price,
                    "rsi": round(rsi_value, 2) if rsi_value is not None else None,
                    "candle_time": candle_time
                })

                previous_candle = portfolio["last_processed_candles"].get(symbol)
                if previous_candle is None:
                    # First startup: record the current closed candle without
                    # trading, preserving any existing paper holdings.
                    portfolio["last_processed_candles"][symbol] = candle_timestamp
                    save_json(STATE_FILE, portfolio)
                    print(f"{symbol}: initialized; waiting for the next closed hourly candle")
                elif previous_candle != candle_timestamp:
                    execute_paper_cycle(
                        portfolio, symbol, candle_time, close_price
                    )
                    portfolio["last_processed_candles"][symbol] = candle_timestamp
                    save_json(STATE_FILE, portfolio)
                else:
                    print(f"{symbol}: candle already processed; no duplicate action")

            # Retain a bounded history file.
            history = history[-2000:]
            save_json(MARKET_HISTORY_FILE, history)

            total, values = portfolio_snapshot(portfolio, last_prices)
            print("\nPORTFOLIO")
            print(f"Virtual USDT: ${portfolio['virtual_usdt']:.2f}")
            for symbol, value in values.items():
                amount = portfolio["positions"][symbol]["amount"]
                print(f"{symbol}: {amount:.8f} | value ${value:.2f}")
            print(f"Estimated total: ${total:.2f}")
            print(f"Paper P/L: ${total - portfolio['starting_balance']:.2f}")
            print(f"Next check in {POLL_SECONDS} seconds.\n")

        except ccxt.NetworkError as error:
            print(f"Binance network error: {error}")
        except ccxt.ExchangeError as error:
            print(f"Binance exchange error: {error}")
        except Exception as error:
            print(f"Engine error: {type(error).__name__}: {error}")

        time.sleep(POLL_SECONDS)

if __name__ == "__main__":
    main()
