import json
import logging
from functools import wraps
import os
from pathlib import Path

from dotenv import load_dotenv
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
)
from telegram_security import parse_allowed_user_ids, is_authorized_user

load_dotenv()

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
try:
    ALLOWED_USER_IDS = parse_allowed_user_ids(os.getenv("TELEGRAM_ALLOWED_USER_IDS", ""))
except ValueError as exc:
    raise RuntimeError(str(exc)) from exc


def restricted(handler):
    """Restrict every command to explicitly allowlisted Telegram account IDs."""
    @wraps(handler)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        user_id = user.id if user else None
        if not is_authorized_user(user_id, ALLOWED_USER_IDS):
            message = update.effective_message
            if message is not None:
                identifier = str(user_id) if user_id is not None else "unavailable"
                await message.reply_text(
                    "Access denied. Your Telegram user ID is " + identifier + ". "
                    "Add this ID to TELEGRAM_ALLOWED_USER_IDS in your local .env file."
                )
            return
        return await handler(update, context)
    return wrapper
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("DATA_DIR", str(BASE_DIR))).expanduser()
HISTORY_FILE = DATA_DIR / "market_history.json"
PORTFOLIO_FILE = DATA_DIR / "paper_portfolio.json"
LIVE_STATE_FILE = DATA_DIR / "live_trading_state.json"

MARKET_SYMBOLS = ("BTC/USD", "QNT/USD")

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


def load_json(path, default):
    try:
        if not path.exists():
            return default
        with path.open("r", encoding="utf-8") as file:
            return json.load(file)
    except (json.JSONDecodeError, OSError) as error:
        logger.error("Could not read %s: %s", path.name, error)
        return default


def get_history():
    data = load_json(HISTORY_FILE, [])
    return data if isinstance(data, list) else []


def get_portfolio():
    data = load_json(PORTFOLIO_FILE, {})
    return data if isinstance(data, dict) else {}


def latest_market_data():
    latest = {}
    for record in get_history():
        symbol = record.get("symbol")
        if symbol:
            latest[symbol] = record
    return latest


def format_price(price):
    return f"${float(price):,.4f}"


@restricted
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = (
        "🤖 Crypto Monitor Bot\n\n"
        "Available commands:\n\n"
        "/price - Latest BTC and QNT prices\n"
        "/rsi - RSI for both markets\n"
        "/history - Recent market history\n"
        "/portfolio - Paper trading portfolio\n"
        "/status - Engine and live safety status\n"
        "/start - Show this message\n\n"
        "Monitoring BTC/USD and QNT/USD using Kraken public spot data."
    )
    await update.message.reply_text(message)


@restricted
async def price_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    market = latest_market_data()
    if not market:
        await update.message.reply_text(
            "No market data available yet. Check the market engine logs."
        )
        return

    lines = ["📊 LATEST MARKET PRICES\n"]
    for symbol in MARKET_SYMBOLS:
        record = market.get(symbol)
        if record and record.get("price") is not None:
            lines.append(f"{symbol}: {format_price(record['price'])}")
        else:
            lines.append(f"{symbol}: No data yet")
    await update.message.reply_text("\n".join(lines))


@restricted
async def rsi_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    market = latest_market_data()
    if not market:
        await update.message.reply_text("No RSI data available yet.")
        return

    lines = ["📈 MARKET RSI\n"]
    for symbol in MARKET_SYMBOLS:
        record = market.get(symbol)
        if record and record.get("rsi") is not None:
            lines.append(f"{symbol}: {float(record['rsi']):.2f}")
        else:
            lines.append(f"{symbol}: RSI unavailable")
    await update.message.reply_text("\n".join(lines))


@restricted
async def history_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    history = get_history()
    if not history:
        await update.message.reply_text("No market history available yet.")
        return

    lines = ["📜 RECENT MARKET HISTORY\n"]
    for record in reversed(history[-10:]):
        symbol = record.get("symbol", "Unknown")
        price = record.get("price", "N/A")
        rsi = record.get("rsi")
        candle_time = record.get("candle_time", "Unknown time")
        try:
            price_text = format_price(price)
        except (TypeError, ValueError):
            price_text = str(price)

        rsi_text = f"{float(rsi):.2f}" if rsi is not None else "N/A"
        exchange = record.get("exchange", "")
        source_text = f"Source: {exchange}\n" if exchange else ""
        lines.append(
            f"{symbol}\n"
            f"Price: {price_text}\n"
            f"RSI: {rsi_text}\n"
            f"Time: {candle_time}\n"
            f"{source_text}"
        )
    await update.message.reply_text("\n".join(lines))


@restricted
async def portfolio_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    portfolio = get_portfolio()
    market = latest_market_data()
    if not portfolio:
        await update.message.reply_text("Portfolio data is not available.")
        return

    cash = float(portfolio.get("virtual_usdt", portfolio.get("virtual_usd", 0.0)))
    starting_balance = float(portfolio.get("starting_balance", 0.0))
    positions = portfolio.get("positions", {})

    # Backwards compatibility with old pair names.
    if "BTC/USD" not in positions and "BTC/USDT" in positions:
        positions["BTC/USD"] = positions["BTC/USDT"]
    if "QNT/USD" not in positions and "QNT/USDT" in positions:
        positions["QNT/USD"] = positions["QNT/USDT"]

    lines = [
        "💼 PAPER TRADING PORTFOLIO",
        "",
        f"Available USD: ${cash:,.2f}",
        "",
        "ASSET POSITIONS",
    ]
    total_value = cash

    for symbol in MARKET_SYMBOLS:
        position = positions.get(symbol, {})
        amount = float(position.get("amount", 0.0))
        cost = float(position.get("cost_usdt", 0.0))
        record = market.get(symbol)
        price = record.get("price") if record else None

        if price is not None:
            value = amount * float(price)
            total_value += value
            lines.append(
                f"\n{symbol}\n"
                f"Amount: {amount:.8f}\n"
                f"Market value: ${value:,.2f}\n"
                f"Cost basis: ${cost:,.2f}"
            )
        else:
            lines.append(
                f"\n{symbol}\n"
                f"Amount: {amount:.8f}\n"
                "Market value: Price unavailable"
            )

    lines.extend([
        "",
        "PORTFOLIO SUMMARY",
        f"Estimated total: ${total_value:,.2f}",
    ])

    if starting_balance > 0:
        profit_loss = total_value - starting_balance
        percentage = (profit_loss / starting_balance) * 100
        lines.append(f"Paper P/L: ${profit_loss:+,.2f} ({percentage:+.2f}%)")

    lines.append("\nPaper trading only — no real orders are placed.")
    await update.message.reply_text("\n".join(lines))




@restricted
async def system_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Read-only state report; Telegram has no live-arm or order-control commands."""
    live = load_json(LIVE_STATE_FILE, {})
    if not isinstance(live, dict):
        live = {}
    live_env = os.getenv("LIVE_TRADING", "false").strip().lower() == "true"
    armed = bool(live.get("live_armed", False))
    enabled = bool(live.get("enabled", False))
    halted = bool(live.get("halted", True))
    emergency = bool(live.get("emergency_stop_latched", True))
    live_active = live_env and armed and enabled and not halted and not emergency
    paper_active = bool(live.get("paper_enabled", False))
    open_orders = live.get("open_orders") if isinstance(live.get("open_orders"), dict) else {}
    message = [
        "🛡 SYSTEM SAFETY STATUS",
        "",
        f"Paper engine: {'RUNNING' if paper_active else 'PAUSED'}",
        f"Live environment switch: {'ON' if live_env else 'OFF'}",
        f"Persisted live arming: {'ON' if armed else 'OFF'}",
        f"Live execution: {'ACTIVE' if live_active else 'LOCKED'}",
        f"Safety halt: {'ON' if halted else 'OFF'}",
        f"Emergency stop latch: {'ON' if emergency else 'OFF'}",
        f"Tracked open orders: {len(open_orders)}",
    ]
    if live.get("halt_reason"):
        message.extend(["", "Safety note: " + str(live.get("halt_reason"))[:300]])
    message.extend(["", "Read-only status. Telegram cannot arm or enable live orders."])
    await update.message.reply_text("\n".join(message))


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    logger.error("Telegram update failed:", exc_info=context.error)


def create_application():
    if not TOKEN:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is missing from the environment.")
    if not ALLOWED_USER_IDS:
        logger.warning("Telegram commands are locked: TELEGRAM_ALLOWED_USER_IDS is empty.")

    application = Application.builder().token(TOKEN).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("price", price_status))
    application.add_handler(CommandHandler("rsi", rsi_status))
    application.add_handler(CommandHandler("history", history_status))
    application.add_handler(CommandHandler("portfolio", portfolio_status))
    application.add_handler(CommandHandler("status", system_status))
    application.add_error_handler(error_handler)
    return application


def main():
    """Optional standalone mode for local testing."""
    application = create_application()
    print("Crypto Monitor Telegram bot is starting...")
    application.run_polling()


if __name__ == "__main__":
    main()
