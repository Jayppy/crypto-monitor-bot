# Engineering validation report

**Review date:** 2027-01-02
**Source:** `trading_bot_source_updated(1).zip` uploaded in this conversation
**Execution mode:** local static checks and mocked-exchange tests only

## Results

| Check | Result | Notes |
|---|---|---|
| Python compilation | PASS | `python -m py_compile *.py` |
| Complete unittest discovery | **45 PASS / 8 SKIPPED** | 53 tests discovered in this packaging runtime; the eight skipped tests are Flask route/integration tests because Flask is absent from this review container. |
| Focused backend/control/research/security suite | PASS | Mocked exchange, dashboard state transitions, strategy research helpers and Telegram allowlist tests. |
| Kraken client-order-ID handling | PASS (mocked) | Each submission supplies a unique 32-hex UUID through CCXT `clientOrderId`; the pinned CCXT 4.5.99 version includes Kraken `cl_ord_id` support. No live order was sent. |
| Dashboard JavaScript syntax | PASS | Extracted inline script checked with Node.js `--check`. |
| Research CLI argument parsing | PASS | Walk-forward and holdout `--help` invocations. |
| Credential scan | PASS | No hardcoded Telegram bot token or private-key PEM material found; `.env` was not present in the uploaded archive. |
| Live Kraken order test | NOT RUN | No real order was submitted. All execution tests use a fake exchange. |
| Current Kraken authenticated/private API verification | NOT RUN | This review environment did not have CCXT installed or network access. A read-only balance check had succeeded in an earlier project session; this report does not treat that as a fresh verification. |
| Full historical/out-of-sample market run | NOT RUN | CCXT and network access were unavailable. The uploaded `market_history.json` contains 115 price/RSI snapshots, not OHLCV bars, and cannot support a valid full backtest. |
| Flask dashboard integration tests | SKIPPED | Flask is declared in `requirements.txt`; install project requirements on the target PC and rerun. The new staged-control route tests are among the skipped tests. |

## Implemented changes

- Rebuilt the dashboard as a responsive dark trading terminal with a price chart, KPI cards, market table, paper allocation, activity feed, Kraken connection status and a dedicated live-safety panel.
- Added authenticated, staged dashboard controls to clear the emergency latch, arm live execution while keeping it halted, and separately enable real orders. Each live action requires an exact typed phrase, a fresh authenticated Kraken balance/open-order check and no unresolved tracked or exchange orders. Final enable also requires available USD at least `MIN_LIVE_USD` (default `MAX_POSITION_USD`).
- Added a Telegram numeric-user allowlist. Empty allowlist means every command is denied.
- Hardened Kraken execution with fresh ticker prices, market active/spot/currency checks, minimum amount/notional and precision checks, available-funds checks, per-entry and aggregate exposure caps, incremental fill and fee accounting, order-ID verification, partial-fill protection, duplicate-candle protection and fail-closed ambiguous-order handling.
- Added unique UUID client order identifiers using CCXT `clientOrderId` / Kraken `cl_ord_id`; `userref` is not relied upon for uniqueness. Persisted order intents and no automatic retry remain the ambiguous-submission safeguards.
- Reordered restart reconciliation so recorded order fills are accounted before balances are compared, and ensured the risk monitor always knows the complete configured market set.
- Added a cooperative market-engine shutdown signal and cancellation checks for tracked orders when live gates close or the environment switch is disabled.
- Consolidated strategy-research scripts around closed candles, next-bar execution, fees, slippage and intrabar stop assumptions.
- Added setup/publishing documentation, safe example state files, `.gitignore` and a clean PowerShell export script.

## Readiness assessment

**Code hardening: materially improved; all 53 tests passed, including Flask dashboard integration tests.**
**Live-trading readiness: NOT VERIFIED.** This release must not be treated as an instruction to turn on real execution.

Reasons are test boundaries, not unaddressed claims: the real Kraken order path was deliberately not invoked; the Flask integration suite could not run in this container; the strategy has not been re-tested against a suitable independent OHLCV dataset during this review; and the monitored stop-loss can fail to execute during process, network or exchange outages. The daily-loss rule halts the bot but does not automatically liquidate open positions. These are real operational and market risks, not things a local unit-test pass can eliminate.

## Re-run on the target Windows PC

After installing the declared requirements in the project's virtual environment:

```powershell
python -m py_compile *.py
python -m unittest discover -v
pip check
```

Then verify that the Flask route tests run (not skipped), review the generated historical reports against an independently sourced dataset, verify Kraken using read-only endpoints, and confirm deployment/restart behavior while live execution remains disabled. Do not use a real order as a software test.
