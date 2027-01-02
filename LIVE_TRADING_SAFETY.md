# Live-trading safety and operating limits

## Default state

Live execution is locked by default. The environment must explicitly contain `LIVE_TRADING=true`, and the persisted state must independently contain `live_armed: true`, `enabled: true`, `halted: false` and `emergency_stop_latched: false`. The release example state is locked. The dashboard and Telegram cannot arm live execution or clear the emergency-stop latch.

**Do not enable live orders based only on the automated tests in this repository.** No real Kraken order has been submitted as part of this review.

## Execution controls implemented

- Fresh Kraken tickers are fetched for all configured markets before live sizing and risk evaluation; the strategy candle price is not trusted for live execution.
- Only configured USD-quoted spot markets are accepted. Kraken market metadata, active/spot status, amount precision, minimum amount and minimum notional are checked before an order is submitted.
- Per-entry notional is capped by `MAX_POSITION_USD` (default $25); aggregate bot-owned exposure across configured markets is capped by `MAX_TOTAL_EXPOSURE_USD` (default $50).
- Available quote funds and a fee buffer are checked before buys. Bot-owned quantities are tracked separately from pre-existing balances; sells are limited to the bot-owned position.
- Buy and sell fill accounting includes reported base- or quote-currency fees. Fees in an unsupported third currency halt for manual reconciliation.
- An order intent is persisted before submission. A unique UUID client order ID is attached through CCXT `clientOrderId` (mapped to Kraken `cl_ord_id`), the returned exchange order ID is checked, and the order is fetched to verify cumulative fills, cost, status and fees. Kraken enforces uniqueness for `cl_ord_id` across open orders; `userref` is not unique and is not used as an idempotency control. Unknown outcomes are not automatically retried.
- Open and partially filled orders remain tracked and block replacement orders. Restart recovery accounts recorded fills before comparing the account balance with the bot's expected position.
- State updates use atomic replacement and a cross-process file lock. A missing or corrupt live state is not silently recreated during execution.
- A 5% per-position stop-loss and 3% daily equity-loss halt are configured by default. A risk halt disables both engines, latches the emergency stop and prevents new orders. **The daily-loss halt does not automatically liquidate open positions**; the user must inspect and manage any remaining exposure after a halt.
- The dashboard exposes paper controls only. In the Cloudflare deployment, the UI is served by a Cloudflare Worker protected with Cloudflare Access; its API runs beside the bot and requires the server-side `DASHBOARD_API_TOKEN` on every API request. The browser never receives that token. The API does not expose a live-arm or emergency-latch-clear control. Telegram commands are restricted by `TELEGRAM_ALLOWED_USER_IDS` and contain no trading-control handlers.
- The market-engine thread has a cooperative shutdown event and checks/cancels known tracked orders when live mode is switched off or safety gates close.

## Important limits and assumptions

1. **Neither the monitored stop-loss nor the daily-loss halt is a hard maximum-loss guarantee.** The stop only acts while the process is running, the exchange connection is available and the ticker can be refreshed. A gap, outage, process crash or market slippage can produce a worse exit or no exit. A daily-loss halt blocks further automated orders but does not liquidate remaining positions; review those positions manually.
2. Daily equity valuation includes USD and the configured base assets (currently BTC and QNT). Other account assets are not valued by this risk calculation. Use a dedicated account/subaccount holding only the configured trading assets and USD, or extend and validate the valuation model first.
3. The bot uses a fixed baseline for pre-existing configured base-asset balances. Deposits, withdrawals or manual trades in the same assets can trigger reconciliation differences or affect equity calculations. Do not manually trade those markets while the bot is active.
4. The aggregate exposure cap applies to bot-owned open positions in configured markets. It does not protect unrelated holdings or other exchange accounts.
5. Kraken API behavior, actual fill timing, account fee tier, rate limits, private API permissions, deployment uptime and network recovery require account-specific external validation. Mock tests are not equivalent to a live dry-run and no test in this package sends a real order.
6. The historical research scripts use Kraken's available recent OHLCV window and may not deliver a multi-year history, particularly for hourly candles. The uploaded market-history file contained indicator snapshots, not full OHLCV, so it is not a usable substitute for a deep backtest dataset.
7. Prior project backtests were negative with very few trades. This review does not establish profitability. More independent data, realistic execution modeling and a genuinely untouched holdout period are required before treating the strategy as viable.

## If the bot halts

- Stop and inspect the terminal logs and `halt_reason` in `live_trading_state.json`.
- For any ambiguous order, inspect Kraken's open orders, closed orders and trade history. Match the exchange order ID, executed quantity, price and fees against the persisted `open_orders` entry and tracked position.
- Do not delete the order intent, clear the emergency latch or restart by overwriting state until the exchange account and bot ledger have been reconciled.
- Keep API withdrawal permission disabled. Keep `.env` out of source control, support tickets, screenshots and ZIP exports.
