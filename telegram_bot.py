
import json
import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
)

# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

load_dotenv()

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

BASE_DIR = Path(__file__).resolve().parent
HISTORY_FILE = BASE_DIR / "market_history.json"
PORTFOLIO_FILE = BASE_DIR / "paper_portfolio.json"

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)

logger = logging.getLogger(__name__)


# --------------------------------------------------
# DATA HELPERS
# --------------------------------------------------

def load_json(path, default):
    try:
        if not path.exists():
            return default

        with open(path, "r", encoding="utf-8") as file:
            return json.load(file)

    except (json.JSONDecodeError, OSError) as error:
        logger.error("Could not read %s: %s", path.name, error)
        return default


def get_history():
    data = load_json(HISTORY_FILE, [])

    if isinstance(data, list):
        return data

    return []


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


# --------------------------------------------------
# TELEGRAM COMMANDS
# --------------------------------------------------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = (
        "🤖 Crypto Monitor Bot\n\n"
        "Available commands:\n\n"
        "/price - Latest BTC and QNT prices\n"
        "/rsi - RSI for both markets\n"
        "/history - Recent market history\n"
        "/portfolio - Paper trading portfolio\n"
        "/start - Show this message\n\n"
        "Monitoring BTC/USDT and QNT/USDT."
    )

    await update.message.reply_text(message)


async def price_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    market = latest_market_data()

    if not market:
        await update.message.reply_text(
            "No market data available yet. Check that bot.py is running."
        )
        return

    lines = ["📊 LATEST MARKET PRICES\n"]

    for symbol in ("BTC/USDT", "QNT/USDT"):
        record = market.get(symbol)

        if record:
            price = record.get("price")

            if price is not None:
                lines.append(f"{symbol}: {format_price(price)}")
            else:
                lines.append(f"{symbol}: Price unavailable")
        else:
            lines.append(f"{symbol}: No data yet")

    await update.message.reply_text("\n".join(lines))


async def rsi_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    market = latest_market_data()

    if not market:
        await update.message.reply_text("No RSI data available yet.")
        return

    lines = ["📈 MARKET RSI\n"]

    for symbol in ("BTC/USDT", "QNT/USDT"):
        record = market.get(symbol)

        if record and record.get("rsi") is not None:
            lines.append(f"{symbol}: {float(record['rsi']):.2f}")
        else:
            lines.append(f"{symbol}: RSI unavailable")

    await update.message.reply_text("\n".join(lines))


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

        rsi_text = (
            f"{float(rsi):.2f}"
            if rsi is not None
            else "N/A"
        )

        lines.append(
            f"{symbol}\n"
            f"Price: {price_text}\n"
            f"RSI: {rsi_text}\n"
            f"Time: {candle_time}\n"
        )

    await update.message.reply_text("\n".join(lines))


async def portfolio_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    portfolio = get_portfolio()
    market = latest_market_data()

    if not portfolio:
        await update.message.reply_text("Portfolio data is not available.")
        return

    cash = float(portfolio.get("virtual_usdt", 0.0))
    starting_balance = float(portfolio.get("starting_balance", 0.0))

    positions = portfolio.get("positions", {})

    # Backwards compatibility with the previous BTC-only format.
    if not positions and "virtual_btc" in portfolio:
        positions = {
            "BTC/USDT": {
                "amount": portfolio.get("virtual_btc", 0.0),
                "cost_usdt": 0.0,
            }
        }

    lines = [
        "💼 PAPER TRADING PORTFOLIO",
        "",
        f"Available USDT: ${cash:,.2f}",
        "",
        "ASSET POSITIONS",
    ]

    total_value = cash

    for symbol in ("BTC/USDT", "QNT/USDT"):
        position = positions.get(symbol, {})

        amount = float(position.get("amount", 0.0))
        cost = float(position.get("cost_usdt", 0.0))

        record = market.get(symbol)
        price = record.get("price") if record else None

        if price is not None:
            price = float(price)
            value = amount * price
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

        lines.append(
            f"Paper P/L: ${profit_loss:+,.2f} ({percentage:+.2f}%)"
        )

    lines.append("\nPaper trading only — no real orders are placed.")

    await update.message.reply_text("\n".join(lines))


# --------------------------------------------------
# ERROR HANDLER
# --------------------------------------------------

async def error_handler(
    update: object,
    context: ContextTypes.DEFAULT_TYPE,
):
    logger.error(
        "Telegram update failed:",
        exc_info=context.error,
    )


# --------------------------------------------------
# MAIN
# --------------------------------------------------

def main():
    if not TOKEN:
        raise RuntimeError(
            "TELEGRAM_BOT_TOKEN is missing from your .env file."
        )

    application = Application.builder().token(TOKEN).build()

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("price", price_status))
    application.add_handler(CommandHandler("rsi", rsi_status))
    application.add_handler(CommandHandler("history", history_status))
    application.add_handler(CommandHandler("portfolio", portfolio_status))

    application.add_error_handler(error_handler)

    print("Crypto Monitor Bot is starting...")
    print("Commands: /start /price /rsi /history /portfolio")

    application.run_polling()


if __name__ == "__main__":
    main()
