# Release package notes

This package consolidates the current NORTHSTAR source and Cloudflare dashboard files from the uploaded project archive. Obsolete source backups, nested ZIPs, and runtime account/state JSON files are excluded.

## Important execution status

This is a clean source/deployment bundle, not a declaration that real trading is enabled or verified. The supplied validation report says the live Kraken order path was not run and Flask integration tests were skipped in its review environment. The persisted example state remains locked. No real-order activation is performed by the installer.

The install script preserves `.env`, `live_trading_state.json`, `paper_portfolio.json`, `market_history.json`, and `.git`. The cleanup script moves only known old source backups and earlier ZIPs into a review folder; it does not permanently delete anything.

## Install

1. Extract this ZIP. The archive creates a `NORTHSTAR_RELEASE` folder containing the source and both PowerShell scripts.
2. Put `INSTALL_NORTHSTAR_RELEASE.ps1` and `CLEAN_NORTHSTAR_DUPLICATES.ps1` beside that folder.
3. Open PowerShell and run:
   `Set-ExecutionPolicy -Scope Process Bypass`
   `.\INSTALL_NORTHSTAR_RELEASE.ps1`
4. After reviewing the project and test results, run:
   `.\CLEAN_NORTHSTAR_DUPLICATES.ps1`

The scripts do not set `LIVE_TRADING=true`, arm the persisted state, or clear the emergency latch.


## Staged live-control release

- Added authenticated dashboard controls to clear the emergency latch, arm live execution, and separately enable real Kraken orders.
- Added exact typed confirmation phrases and fresh Kraken balance/open-order checks.
- Live enable is blocked when tracked or exchange open orders exist, private account checks fail, `LIVE_TRADING` is not true, or available USD is below `MIN_LIVE_USD` (default `MAX_POSITION_USD`). Emergency-latch clearing and arming can be prepared while `LIVE_TRADING=false`; both leave order execution disabled and halted.
- Arming alone does not enable order submission. Installation leaves live trading locked.
- Added unit and dashboard API tests for staged activation and fail-closed cases.
