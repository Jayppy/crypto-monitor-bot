"""Chronological Kraken OHLCV research: walk-forward and untouched holdout tests.

All strategies are long-only spot simulations. Decisions use fully closed candles;
orders are simulated at the NEXT candle open with configurable fees, slippage and
an intrabar stop-loss. No real exchange orders are possible from this module.
"""
from __future__ import annotations

import argparse
import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path


SYMBOLS = ("BTC/USD", "QNT/USD")
STRATEGIES = (
    "Baseline EMA20/50 RSI14",
    "Relaxed RSI EMA20/50",
    "EMA10/30 RSI14",
    "EMA20/50 Crossover",
)
INITIAL_BALANCE = 1000.0
TRADE_SIZE_USD = 25.0
DEFAULT_FEE_RATE = 0.001
DEFAULT_SLIPPAGE_RATE = 0.0005
DEFAULT_STOP_LOSS_PCT = 5.0
WARMUP_BARS = 60
TRAINING_BARS = 180
TESTING_BARS = 60
MAX_DAILY_CANDLES = 720  # Kraken's public OHLC endpoint returns a bounded recent window.
REPORT_DIR = Path(__file__).resolve().parent / "reports"


def calculate_ema(values, period):
    if period < 1 or len(values) < period:
        return None
    multiplier = 2.0 / (period + 1.0)
    ema = sum(float(value) for value in values[:period]) / period
    for value in values[period:]:
        ema = float(value) * multiplier + ema * (1.0 - multiplier)
    return ema


def calculate_rsi(closes, period=14):
    if period < 1 or len(closes) <= period:
        return None
    changes = [float(closes[i]) - float(closes[i - 1]) for i in range(1, len(closes))]
    gains = [max(change, 0.0) for change in changes]
    losses = [max(-change, 0.0) for change in changes]
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for index in range(period, len(changes)):
        avg_gain = (avg_gain * (period - 1) + gains[index]) / period
        avg_loss = (avg_loss * (period - 1) + losses[index]) / period
    if avg_loss == 0:
        return 100.0
    relative_strength = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + relative_strength))


def get_signal(strategy, closes):
    rsi = calculate_rsi(closes, 14)
    if rsi is None:
        return "HOLD"

    if strategy == "Baseline EMA20/50 RSI14":
        short = calculate_ema(closes, 20)
        long = calculate_ema(closes, 50)
        if short is not None and long is not None:
            if short > long and 50 <= rsi <= 65:
                return "BUY"
            if short < long or rsi < 45:
                return "SELL"

    elif strategy == "Relaxed RSI EMA20/50":
        short = calculate_ema(closes, 20)
        long = calculate_ema(closes, 50)
        if short is not None and long is not None:
            if short > long and 45 <= rsi <= 60:
                return "BUY"
            if short < long or rsi < 40:
                return "SELL"

    elif strategy == "EMA10/30 RSI14":
        short = calculate_ema(closes, 10)
        long = calculate_ema(closes, 30)
        if short is not None and long is not None:
            if short > long and 50 <= rsi <= 70:
                return "BUY"
            if short < long or rsi < 45:
                return "SELL"

    elif strategy == "EMA20/50 Crossover":
        if len(closes) < 51:
            return "HOLD"
        previous_short = calculate_ema(closes[:-1], 20)
        previous_long = calculate_ema(closes[:-1], 50)
        current_short = calculate_ema(closes, 20)
        current_long = calculate_ema(closes, 50)
        if None not in (previous_short, previous_long, current_short, current_long):
            if previous_short <= previous_long and current_short > current_long and rsi >= 50:
                return "BUY"
            if (previous_short >= previous_long and current_short < current_long) or rsi < 40:
                return "SELL"
    else:
        raise ValueError(f"Unknown strategy: {strategy}")
    return "HOLD"


def validate_candles(candles):
    if not isinstance(candles, (list, tuple)) or len(candles) < 3:
        raise ValueError("At least three OHLCV candles are required.")
    previous_ts = None
    clean = []
    for candle in candles:
        if len(candle) < 6:
            raise ValueError("Each candle must contain timestamp, OHLC and volume.")
        timestamp = int(candle[0])
        open_price, high, low, close, volume = map(float, candle[1:6])
        if not all(math.isfinite(x) for x in (open_price, high, low, close, volume)):
            raise ValueError("OHLCV data contains a non-finite value.")
        if min(open_price, high, low, close) <= 0 or volume < 0:
            raise ValueError("OHLCV data contains a non-positive price or negative volume.")
        if high < max(open_price, close, low) or low > min(open_price, close, high):
            raise ValueError("OHLCV high/low values are inconsistent.")
        if previous_ts is not None and timestamp <= previous_ts:
            raise ValueError("Candles must be strictly chronological and unique.")
        previous_ts = timestamp
        clean.append([timestamp, open_price, high, low, close, volume])
    return clean


def _close_trade(cash, quantity, position_cost, raw_price, fee_rate, slippage_rate):
    execution_price = raw_price * (1.0 - slippage_rate)
    gross = quantity * execution_price
    fee = gross * fee_rate
    proceeds = gross - fee
    profit = proceeds - position_cost
    return cash + proceeds, 0.0, 0.0, fee, profit, execution_price


def calculate_metrics(name, equity_curve, trades, total_fees, open_position=False,
                      timeframe="1d", initial_balance=INITIAL_BALANCE):
    if not equity_curve:
        equity_curve = [initial_balance]
    peak = initial_balance
    max_drawdown = 0.0
    for equity in equity_curve:
        peak = max(peak, equity)
        if peak > 0:
            max_drawdown = max(max_drawdown, (peak - equity) / peak * 100.0)

    returns = []
    for previous, current in zip(equity_curve, equity_curve[1:]):
        if previous > 0:
            returns.append(current / previous - 1.0)
    if len(returns) > 1:
        avg = sum(returns) / len(returns)
        variance = sum((value - avg) ** 2 for value in returns) / (len(returns) - 1)
        volatility = math.sqrt(max(0.0, variance))
        periods = 365.0 if timeframe == "1d" else 24.0 * 365.0
        sharpe = (avg / volatility) * math.sqrt(periods) if volatility > 0 else 0.0
    else:
        sharpe = 0.0

    wins = sum(1 for trade in trades if trade["profit"] > 0)
    losses = sum(1 for trade in trades if trade["profit"] < 0)
    final_equity = equity_curve[-1]
    pnl = final_equity - initial_balance
    return {
        "name": name,
        "initial_balance": initial_balance,
        "final_equity": final_equity,
        "profit": pnl,
        "return_pct": pnl / initial_balance * 100.0 if initial_balance else 0.0,
        "trades": len(trades),
        "wins": wins,
        "losses": losses,
        "win_rate": wins / len(trades) * 100.0 if trades else 0.0,
        "max_drawdown_pct": max_drawdown,
        "sharpe_ratio": sharpe,
        "fees_paid": total_fees,
        "open_position_at_end": bool(open_position),
    }


def simulate_strategy(strategy, candles, *, start_index=WARMUP_BARS,
                      initial_balance=INITIAL_BALANCE, trade_size=TRADE_SIZE_USD,
                      fee_rate=DEFAULT_FEE_RATE, slippage_rate=DEFAULT_SLIPPAGE_RATE,
                      stop_loss_pct=DEFAULT_STOP_LOSS_PCT, timeframe="1d"):
    """Simulate with no look-ahead: close[i] signal -> open[i+1] execution."""
    data = validate_candles(candles)
    if start_index < 1 or start_index >= len(data) - 1:
        raise ValueError("Not enough candles after the warm-up period.")
    if initial_balance <= 0 or trade_size <= 0 or trade_size > initial_balance:
        raise ValueError("Balance and trade size must be positive and trade size <= balance.")
    if fee_rate < 0 or slippage_rate < 0 or slippage_rate >= 1 or stop_loss_pct < 0 or stop_loss_pct >= 100:
        raise ValueError("Invalid fee, slippage or stop-loss setting.")

    cash = float(initial_balance)
    quantity = 0.0
    position_cost = 0.0
    entry_execution_price = 0.0
    entry_timestamp = None
    trade_log = []
    equity_curve = [float(initial_balance)]
    total_fees = 0.0

    for index in range(start_index, len(data) - 1):
        signal_closes = [candle[4] for candle in data[:index + 1]]
        signal = get_signal(strategy, signal_closes)
        next_candle = data[index + 1]
        next_open, next_high, next_low, next_close = next_candle[1:5]
        timestamp = next_candle[0]
        exit_reason = None

        if quantity > 0:
            stop_price = entry_execution_price * (1.0 - stop_loss_pct / 100.0)
            if next_low <= stop_price:
                # Model gap-through conservatively: an opening gap below the stop fills at the open.
                raw_exit = min(next_open, stop_price)
                cash, quantity, position_cost, fee, profit, exit_price = _close_trade(
                    cash, quantity, position_cost, raw_exit, fee_rate, slippage_rate
                )
                total_fees += fee
                trade_log.append({"entry_time": entry_timestamp, "exit_time": timestamp,
                                  "entry_price": entry_execution_price, "exit_price": exit_price,
                                  "profit": profit, "exit_reason": "STOP_LOSS"})
                entry_execution_price = 0.0
                entry_timestamp = None
                exit_reason = "STOP_LOSS"
            elif signal == "SELL":
                cash, quantity, position_cost, fee, profit, exit_price = _close_trade(
                    cash, quantity, position_cost, next_open, fee_rate, slippage_rate
                )
                total_fees += fee
                trade_log.append({"entry_time": entry_timestamp, "exit_time": timestamp,
                                  "entry_price": entry_execution_price, "exit_price": exit_price,
                                  "profit": profit, "exit_reason": "SIGNAL"})
                entry_execution_price = 0.0
                entry_timestamp = None
                exit_reason = "SIGNAL"

        if quantity <= 0 and signal == "BUY" and exit_reason is None:
            spend = min(trade_size, cash)
            if spend >= 5.0:
                entry_price = next_open * (1.0 + slippage_rate)
                buy_fee = spend * fee_rate
                bought = (spend - buy_fee) / entry_price
                if bought > 0:
                    cash -= spend
                    quantity = bought
                    position_cost = spend
                    entry_execution_price = entry_price
                    entry_timestamp = timestamp
                    total_fees += buy_fee
                    # The entry candle can hit the stop after the simulated market buy.
                    stop_price = entry_execution_price * (1.0 - stop_loss_pct / 100.0)
                    if next_low <= stop_price:
                        raw_exit = min(next_open, stop_price)
                        cash, quantity, position_cost, fee, profit, exit_price = _close_trade(
                            cash, quantity, position_cost, raw_exit, fee_rate, slippage_rate
                        )
                        total_fees += fee
                        trade_log.append({"entry_time": entry_timestamp, "exit_time": timestamp,
                                          "entry_price": entry_execution_price, "exit_price": exit_price,
                                          "profit": profit, "exit_reason": "STOP_LOSS_SAME_BAR"})
                        entry_execution_price = 0.0
                        entry_timestamp = None

        equity_curve.append(cash + quantity * next_close)

    final_close = data[-1][4]
    final_equity = cash + quantity * final_close
    if equity_curve:
        equity_curve[-1] = final_equity
    metrics = calculate_metrics(strategy, equity_curve, trade_log, total_fees,
                                open_position=quantity > 0, timeframe=timeframe,
                                initial_balance=initial_balance)
    metrics["trade_log"] = trade_log
    metrics["equity_curve"] = equity_curve
    return metrics


def simulate_buy_and_hold(candles, *, start_index=WARMUP_BARS,
                          initial_balance=INITIAL_BALANCE, trade_size=TRADE_SIZE_USD,
                          fee_rate=DEFAULT_FEE_RATE, slippage_rate=DEFAULT_SLIPPAGE_RATE,
                          timeframe="1d"):
    data = validate_candles(candles)
    if start_index >= len(data) - 1:
        raise ValueError("Not enough candles for buy-and-hold test.")
    cash = float(initial_balance)
    spend = min(float(trade_size), cash)
    entry_price = data[start_index + 1][1] * (1.0 + slippage_rate)
    fee = spend * fee_rate
    quantity = (spend - fee) / entry_price
    cash -= spend
    total_fees = fee
    equity_curve = [float(initial_balance)]
    for candle in data[start_index + 1:]:
        equity_curve.append(cash + quantity * candle[4])
    final_equity = cash + quantity * data[-1][4]
    if equity_curve:
        equity_curve[-1] = final_equity
    result = calculate_metrics("Buy and Hold ($25)", equity_curve, [], total_fees,
                               open_position=quantity > 0, timeframe=timeframe,
                               initial_balance=initial_balance)
    result["trade_log"] = []
    result["equity_curve"] = equity_curve
    return result


def run_walk_forward(candles, *, warmup=WARMUP_BARS, training=TRAINING_BARS,
                     testing=TESTING_BARS, strategies=STRATEGIES, fee_rate=DEFAULT_FEE_RATE,
                     slippage_rate=DEFAULT_SLIPPAGE_RATE, stop_loss_pct=DEFAULT_STOP_LOSS_PCT,
                     timeframe="1d"):
    data = validate_candles(candles)
    window = warmup + training + testing
    if len(data) < window:
        raise ValueError(f"Need at least {window} candles for one walk-forward fold; received {len(data)}.")

    folds = []
    fold_start = 0
    while fold_start + window <= len(data):
        train_end = fold_start + warmup + training
        test_start_global = train_end - warmup
        test_end_global = test_start_global + warmup + testing
        train = data[fold_start:train_end]
        test = data[test_start_global:test_end_global]

        training_results = [
            simulate_strategy(name, train, start_index=warmup, fee_rate=fee_rate,
                              slippage_rate=slippage_rate, stop_loss_pct=stop_loss_pct,
                              timeframe=timeframe)
            for name in strategies
        ]
        selected = max(training_results, key=lambda item: item["return_pct"])
        if selected["return_pct"] <= 0:
            out = {
                "name": "Cash (No Trade)", "initial_balance": INITIAL_BALANCE,
                "final_equity": INITIAL_BALANCE, "profit": 0.0, "return_pct": 0.0,
                "trades": 0, "wins": 0, "losses": 0, "win_rate": 0.0,
                "max_drawdown_pct": 0.0, "sharpe_ratio": 0.0, "fees_paid": 0.0,
                "open_position_at_end": False, "trade_log": [], "equity_curve": [INITIAL_BALANCE] * (testing + 1),
            }
            choice = "Cash (No Trade)"
        else:
            choice = selected["name"]
            out = simulate_strategy(choice, test, start_index=warmup, fee_rate=fee_rate,
                                    slippage_rate=slippage_rate, stop_loss_pct=stop_loss_pct,
                                    timeframe=timeframe)
        benchmark = simulate_buy_and_hold(test, start_index=warmup, fee_rate=fee_rate,
                                          slippage_rate=slippage_rate, timeframe=timeframe)
        folds.append({
            "fold": len(folds) + 1,
            "train_start": train[0][0],
            "train_end": train[-1][0],
            "test_start": test[warmup][0],
            "test_end": test[-1][0],
            "selected_strategy": choice,
            "best_training_return_pct": selected["return_pct"],
            "out_of_sample": out,
            "buy_and_hold": benchmark,
            "outperformance_pp": out["return_pct"] - benchmark["return_pct"],
        })
        fold_start += testing

    summary = {
        "folds": len(folds),
        "total_strategy_profit": sum(f["out_of_sample"]["profit"] for f in folds),
        "total_buy_hold_profit": sum(f["buy_and_hold"]["profit"] for f in folds),
        "average_oos_return_pct": sum(f["out_of_sample"]["return_pct"] for f in folds) / len(folds),
        "average_buy_hold_return_pct": sum(f["buy_and_hold"]["return_pct"] for f in folds) / len(folds),
        "total_oos_trades": sum(f["out_of_sample"]["trades"] for f in folds),
        "positive_oos_folds": sum(1 for f in folds if f["out_of_sample"]["profit"] > 0),
        "oos_outperforming_folds": sum(1 for f in folds if f["outperformance_pp"] > 0),
        "worst_oos_drawdown_pct": max(f["out_of_sample"]["max_drawdown_pct"] for f in folds),
    }
    return {"summary": summary, "folds": folds}


def run_final_holdout(candles, *, warmup=60, training=180, holdout=180,
                      strategies=STRATEGIES, fee_rate=DEFAULT_FEE_RATE,
                      slippage_rate=DEFAULT_SLIPPAGE_RATE,
                      stop_loss_pct=DEFAULT_STOP_LOSS_PCT, timeframe="1d"):
    data = validate_candles(candles)
    required = warmup + training + holdout
    if len(data) < required:
        raise ValueError(f"Need at least {required} candles for a final holdout; received {len(data)}.")
    split = len(data) - holdout
    train = data[:split]
    test = data[split - warmup:]
    training_results = [
        simulate_strategy(name, train, start_index=warmup, fee_rate=fee_rate,
                          slippage_rate=slippage_rate, stop_loss_pct=stop_loss_pct,
                          timeframe=timeframe)
        for name in strategies
    ]
    selected = max(training_results, key=lambda item: item["return_pct"])
    if selected["return_pct"] <= 0:
        strategy_result = {
            "name": "Cash (No Trade)", "initial_balance": INITIAL_BALANCE,
            "final_equity": INITIAL_BALANCE, "profit": 0.0, "return_pct": 0.0,
            "trades": 0, "wins": 0, "losses": 0, "win_rate": 0.0,
            "max_drawdown_pct": 0.0, "sharpe_ratio": 0.0, "fees_paid": 0.0,
            "open_position_at_end": False, "trade_log": [], "equity_curve": [INITIAL_BALANCE],
        }
        selected_name = "Cash (No Trade)"
    else:
        selected_name = selected["name"]
        strategy_result = simulate_strategy(selected_name, test, start_index=warmup,
                                             fee_rate=fee_rate, slippage_rate=slippage_rate,
                                             stop_loss_pct=stop_loss_pct, timeframe=timeframe)
    benchmark = simulate_buy_and_hold(test, start_index=warmup, fee_rate=fee_rate,
                                      slippage_rate=slippage_rate, timeframe=timeframe)
    return {
        "training_start": train[0][0],
        "training_end": train[-1][0],
        "holdout_start": test[warmup][0],
        "holdout_end": test[-1][0],
        "selected_strategy": selected_name,
        "training_results": training_results,
        "out_of_sample": strategy_result,
        "buy_and_hold": benchmark,
        "outperformance_pp": strategy_result["return_pct"] - benchmark["return_pct"],
    }


def download_candles(exchange, symbol, timeframe="1d", limit=MAX_DAILY_CANDLES):
    exchange.load_markets()
    market = exchange.market(symbol)
    if market.get("active") is False or market.get("spot") is False:
        raise RuntimeError(f"{symbol} is not an active Kraken spot market.")
    candles = exchange.fetch_ohlcv(symbol, timeframe=timeframe, limit=limit)
    if not candles:
        raise RuntimeError(f"No OHLCV data received for {symbol}.")
    data = validate_candles(candles)
    # The last bar may still be forming; only closed bars are used for research.
    if len(data) > 2:
        data = data[:-1]
    return data


def _date(timestamp_ms):
    return datetime.fromtimestamp(timestamp_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")


def _brief(result):
    return {
        key: result[key] for key in (
            "name", "initial_balance", "final_equity", "profit", "return_pct",
            "trades", "wins", "losses", "win_rate", "max_drawdown_pct",
            "sharpe_ratio", "fees_paid", "open_position_at_end"
        ) if key in result
    }


def _print_results(symbol, result, mode):
    print("\n" + "=" * 78)
    print(f"{mode.upper()} RESULTS · {symbol}")
    print("=" * 78)
    if mode == "walk-forward":
        summary = result["summary"]
        print(f"Completed unseen test folds : {summary['folds']}")
        print(f"Combined strategy P/L        : ${summary['total_strategy_profit']:+.2f}")
        print(f"Combined buy-and-hold P/L    : ${summary['total_buy_hold_profit']:+.2f}")
        print(f"Average OOS return            : {summary['average_oos_return_pct']:+.3f}%")
        print(f"Average benchmark return      : {summary['average_buy_hold_return_pct']:+.3f}%")
        print(f"OOS trades                    : {summary['total_oos_trades']}")
        print(f"Positive OOS folds            : {summary['positive_oos_folds']}/{summary['folds']}")
        print(f"Folds beating benchmark       : {summary['oos_outperforming_folds']}/{summary['folds']}")
        print(f"Worst OOS drawdown             : {summary['worst_oos_drawdown_pct']:.2f}%")
        for fold in result["folds"]:
            out = fold["out_of_sample"]
            print(f"Fold {fold['fold']}: {_date(fold['test_start'])} to {_date(fold['test_end'])} | "
                  f"{fold['selected_strategy']} | return {out['return_pct']:+.2f}% | "
                  f"trades {out['trades']} | DD {out['max_drawdown_pct']:.2f}% | "
                  f"vs B&H {fold['outperformance_pp']:+.2f} pp")
    elif mode == "holdout":
        out = result["out_of_sample"]
        benchmark = result["buy_and_hold"]
        print(f"Training period : {_date(result['training_start'])} to {_date(result['training_end'])}")
        print(f"Unseen holdout   : {_date(result['holdout_start'])} to {_date(result['holdout_end'])}")
        print(f"Selected strategy: {result['selected_strategy']}")
        print(f"Strategy return  : {out['return_pct']:+.3f}% | P/L ${out['profit']:+.2f} | trades {out['trades']}")
        print(f"Buy & hold       : {benchmark['return_pct']:+.3f}% | P/L ${benchmark['profit']:+.2f}")
        print(f"Difference       : {result['outperformance_pp']:+.3f} percentage points")
        print(f"Maximum drawdown : {out['max_drawdown_pct']:.2f}%")
        print(f"Sharpe ratio     : {out['sharpe_ratio']:.3f}")
    else:
        for strategy in result:
            print(f"{strategy['name']:<28} {strategy['return_pct']:+8.3f}% | P/L ${strategy['profit']:+8.2f} | "
                  f"trades {strategy['trades']:>3} | DD {strategy['max_drawdown_pct']:>6.2f}% | "
                  f"Sharpe {strategy['sharpe_ratio']:>6.2f}")
    print("All fills assume next-bar open execution, fees, slippage and a 5% intrabar stop-loss.")
    print("These are simulations, not forecasts or evidence of future profitability.")
    print("=" * 78)


def run_research(mode="walk-forward", timeframe="1d", fee_rate=DEFAULT_FEE_RATE,
                 slippage_rate=DEFAULT_SLIPPAGE_RATE):
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    try:
        import ccxt
    except ImportError as exc:
        raise RuntimeError("CCXT is required for online OHLCV downloads. Install requirements.txt first.") from exc
    exchange = ccxt.kraken({"enableRateLimit": True, "timeout": 20000})
    print("KRAKEN OHLCV STRATEGY RESEARCH · SIMULATION ONLY")
    print(f"Timeframe: {timeframe} | Fee per side: {fee_rate * 100:.3f}% | Slippage per side: {slippage_rate * 100:.3f}%")
    print(f"Stop loss: {DEFAULT_STOP_LOSS_PCT:.2f}% | Position size: ${TRADE_SIZE_USD:.2f}")

    all_reports = {}
    for symbol in SYMBOLS:
        try:
            data = download_candles(exchange, symbol, timeframe=timeframe)
            print(f"\n{symbol}: {len(data)} closed candles, {_date(data[0][0])} to {_date(data[-1][0])}")
            if mode == "walk-forward":
                result = run_walk_forward(data, fee_rate=fee_rate, slippage_rate=slippage_rate, timeframe=timeframe)
                _print_results(symbol, result, "walk-forward")
            elif mode == "holdout":
                result = run_final_holdout(data, fee_rate=fee_rate, slippage_rate=slippage_rate, timeframe=timeframe)
                _print_results(symbol, result, "holdout")
            elif mode == "compare":
                start_index = WARMUP_BARS
                result = [
                    simulate_strategy(strategy, data, start_index=start_index,
                                      fee_rate=fee_rate, slippage_rate=slippage_rate,
                                      timeframe=timeframe)
                    for strategy in STRATEGIES
                ]
                result.append(simulate_buy_and_hold(data, start_index=start_index,
                                                    fee_rate=fee_rate, slippage_rate=slippage_rate,
                                                    timeframe=timeframe))
                _print_results(symbol, result, "compare")
            else:
                raise ValueError(f"Unsupported research mode: {mode}")
            all_reports[symbol] = result
            time.sleep(1)
        except Exception as exc:
            print(f"{symbol}: research failed: {type(exc).__name__}: {exc}")
            all_reports[symbol] = {"error": f"{type(exc).__name__}: {exc}"}

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    report_path = REPORT_DIR / f"research_{mode}_{timeframe}_{stamp}.json"
    serializable = {}
    for symbol, result in all_reports.items():
        if isinstance(result, list):
            serializable[symbol] = [_brief(item) for item in result]
        elif mode == "walk-forward" and "folds" in result:
            serializable[symbol] = {
                "summary": result["summary"],
                "folds": [{
                    "fold": f["fold"], "train_start": _date(f["train_start"]),
                    "train_end": _date(f["train_end"]), "test_start": _date(f["test_start"]),
                    "test_end": _date(f["test_end"]), "selected_strategy": f["selected_strategy"],
                    "best_training_return_pct": f["best_training_return_pct"],
                    "out_of_sample": _brief(f["out_of_sample"]),
                    "buy_and_hold": _brief(f["buy_and_hold"]),
                    "outperformance_pp": f["outperformance_pp"],
                } for f in result["folds"]],
            }
        elif mode == "holdout" and "out_of_sample" in result:
            serializable[symbol] = {
                "training_start": _date(result["training_start"]),
                "training_end": _date(result["training_end"]),
                "holdout_start": _date(result["holdout_start"]),
                "holdout_end": _date(result["holdout_end"]),
                "selected_strategy": result["selected_strategy"],
                "training_results": [_brief(x) for x in result["training_results"]],
                "out_of_sample": _brief(result["out_of_sample"]),
                "buy_and_hold": _brief(result["buy_and_hold"]),
                "outperformance_pp": result["outperformance_pp"],
            }
        else:
            serializable[symbol] = result
    report_path.write_text(json.dumps({
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "mode": mode, "timeframe": timeframe, "fee_rate": fee_rate,
        "slippage_rate": slippage_rate, "stop_loss_pct": DEFAULT_STOP_LOSS_PCT,
        "results": serializable,
    }, indent=2), encoding="utf-8")
    print(f"\nResearch report saved to: {report_path}")
    return all_reports


def main(default_mode="walk-forward", default_timeframe="1d"):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("walk-forward", "holdout", "compare"), default=default_mode)
    parser.add_argument("--timeframe", choices=("1h", "1d"), default=default_timeframe)
    parser.add_argument("--fee", type=float, default=DEFAULT_FEE_RATE, help="Fee rate per side; 0.001 = 0.10%%")
    parser.add_argument("--slippage", type=float, default=DEFAULT_SLIPPAGE_RATE, help="Slippage per side; 0.0005 = 0.05%%")
    args = parser.parse_args()
    if args.fee < 0 or args.slippage < 0 or args.slippage >= 1:
        parser.error("Fee must be >=0; slippage must be >=0 and <1.")
    run_research(args.mode, args.timeframe, args.fee, args.slippage)


if __name__ == "__main__":
    main()
