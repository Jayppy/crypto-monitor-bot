# Kraken Crypto Monitor & Paper Trading System

A local Kraken spot-market monitor with a Telegram status bot, a premium local dashboard, paper trading, guarded order-execution code, and historical strategy-research tools.

> **Default operating mode is paper-only.** `LIVE_TRADING=false` is required by default, and the persisted live state is independently locked. Passing software tests does not establish that a strategy is profitable or that a live exchange order is risk-free.

## Included

- `bot.py` — Kraken market-data engine, closed-candle indicators and paper portfolio.
- `dashboard.py` — local premium dashboard at `http://127.0.0.1:5000`.
- `telegram_bot.py` — private Telegram status commands (`/start`, `/price`, `/rsi`, `/history`, `/portfolio`, `/status`).
- `live_trader.py` — separately gated Kraken spot execution, balance/order reconciliation, fee accounting and safety halts.
- `strategy_research.py` plus the small entry-point scripts — walk-forward, final holdout and strategy-comparison research.
- `test_*.py` — mocked-exchange, state-control, Telegram-access and strategy-research tests.
- `LIVE_TRADING_SAFETY.md` — safety behavior and limitations.
- `export_project.ps1` — creates a clean ZIP without local state or credentials.

The configured markets are `BTC/USD` and `QNT/USD`. The paper portfolio starts with a virtual USD balance; it never represents money held at Kraken.

## Windows setup (PowerShell)

Open PowerShell in the extracted project folder:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` locally. Public Kraken market monitoring and paper simulation can run without private API credentials. Set both `KRAKEN_API_KEY` and `KRAKEN_API_SECRET` only when you need authenticated balance display or private order reconciliation. Live mode requires both. The API key should have **no withdrawal permission**. Keep the secret file private and never include it in a ZIP or Git commit.

Keep these settings while evaluating the project:

```dotenv
LIVE_TRADING=false
MAX_POSITION_USD=25
MAX_TOTAL_EXPOSURE_USD=50
STOP_LOSS_PCT=5
MAX_DAILY_LOSS_PCT=3
```

### Lock Telegram commands to your account

Set `TELEGRAM_ALLOWED_USER_IDS` to your numeric Telegram account ID. For initial discovery, start the Telegram bot and send it `/start`; an unapproved account receives only its own numeric ID and an instruction to add it to `.env`. Add the ID, then restart the application. An empty allowlist denies every command. Do not use a public group as the allowlist.

Example:

```dotenv
TELEGRAM_ALLOWED_USER_IDS=123456789
```

## Run the application

Start the market engine and Telegram service in one PowerShell window:

```powershell
python .\bot.py
```

Start the dashboard in a second PowerShell window (same project folder and environment):

```powershell
.\.venv\Scripts\Activate.ps1
python .\dashboard.py
```

Open `http://127.0.0.1:5000`. The dashboard binds to loopback only. Its START control starts the paper engine; it cannot enable or arm real orders. Telegram commands are read-only and require an allowlisted user ID.

## Verify the project

```powershell
python -m py_compile *.py
python -m unittest discover -v
pip check
```

Tests use a fake exchange. They do not call Kraken `create_order` and must never be represented as live-order verification.

## Strategy research

The research scripts download public Kraken OHLCV data and simulate only:

```powershell
python .\walk_forward.py
python .\out_of_sample.py
python .\compare_backtests_daily.py
python .\compare_backtests.py
```

Optional cost assumptions can be supplied to the relevant entry point:

```powershell
python .\walk_forward.py --fee 0.001 --slippage 0.0005
```

The simulator uses closed candles, signals from completed bars, next-bar-open entries/exits, fees, slippage and an intrabar stop-loss assumption. Kraken's OHLC endpoint has a bounded recent-candle window; these scripts are not a substitute for a multi-year, independently sourced market dataset. Always inspect the generated report in `reports/`. A positive historical result is not a forecast.

## Local data files

At runtime the application creates its paper portfolio, live safety state and market history in `DATA_DIR` (the project folder by default). These are intentionally excluded from the release ZIP because they are account-specific runtime data. Back them up separately. Never delete or manually rewrite an unresolved `open_orders` entry after an ambiguous order outcome; reconcile it against Kraken first.

## Export a clean release ZIP

From the project folder run:

```powershell
.\export_project.ps1
```

The script writes `crypto_trading_bot_release.zip` one directory above the project. It excludes `.env`, runtime balance/order/portfolio data, backups, logs, virtual environments, caches, Git metadata and previous ZIPs. The separate `.env.example` remains included.

## Important operating boundary

This project is not a promise of profit or a guarantee against market loss. Software tests cover deterministic mocked scenarios; they do not prove actual Kraken order behavior under latency, outages, partial fills, fee-tier differences or extreme markets. The stop-loss is monitored by the running process and is not a guaranteed exchange-hosted stop order. See `LIVE_TRADING_SAFETY.md` before making any live-trading decision.


## Cloudflare dashboard deployment

See `cloudflare-dashboard/DEPLOYMENT_GUIDE.md`. The dashboard UI is deployed to Cloudflare Workers; its authenticated API runs beside the bot in the same FadeHost app so both services share the existing runtime state files. Deploy the updated project to the existing FadeHost app with start command `python supervisor.py`, then deploy `cloudflare-dashboard` with Wrangler. Do not deploy the bot and API as separate FadeHost apps.


### Staged live controls

The Cloudflare dashboard includes typed-confirmation controls to clear the emergency latch, arm live execution while it remains halted, and separately enable real orders. These controls require successful fresh authenticated Kraken balance/open-order checks and no unresolved tracked or exchange open orders; only final live enable requires `LIVE_TRADING=true` and sufficient free USD for the configured minimum (`MIN_LIVE_USD`, defaulting to `MAX_POSITION_USD`). The release does not set `LIVE_TRADING=true` automatically and does not enable live orders on installation. Review `LIVE_TRADING_SAFETY.md` before using these controls.
