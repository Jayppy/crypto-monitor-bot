# Deploy the NORTHSTAR staged live-control update

This update adds the missing dashboard state transitions, authenticated API actions and Cloudflare buttons. It does **not** turn on live order execution during installation.

## 1. Update the Windows project

1. Extract `NORTHSTAR_LIVE_CONTROLS_RELEASE.zip`.
2. Open PowerShell in the extracted `NORTHSTAR_RELEASE` folder.
3. Run:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\INSTALL_NORTHSTAR_RELEASE.ps1
```

The installer creates a timestamped source backup and preserves `.env`, `live_trading_state.json`, `paper_portfolio.json`, `market_history.json`, `.git` and your virtual environment. It compiles the source and runs the test suite using your existing `venv`.

## 2. Push the backend/API update to GitHub

From `C:\Users\johnp\trading_bot`:

```powershell
Set-Location C:\Users\johnp\trading_bot
 git status --short
 git add dashboard.py dashboard_controls.py test_dashboard.py test_dashboard_controls.py README.md RELEASE_NOTES.md LIVE_TRADING_SAFETY.md CLOUDFLARE_PACKAGE_VALIDATION.md VALIDATION_REPORT.md .env.example DEPLOY_NORTHSTAR_LIVE_CONTROLS.md cloudflare-dashboard
 git commit -m "Add staged NORTHSTAR live controls"
 git push origin main
```

Before committing, check that `.env`, runtime JSON state files, tokens and credentials are not listed as staged changes. The commands above intentionally stage only named source/docs/frontend paths.

## 3. Redeploy the existing FadeHost app

In the existing **Monitor bot** FadeHost app, manually redeploy the latest `main` commit (the app was previously configured with no deploy-on-push). Keep the existing Start command:

```text
python supervisor.py
```

Do not create a second app. Keep the same persistent `DATA_DIR`, `DASHBOARD_API_TOKEN`, `KRAKEN_API_KEY`, `KRAKEN_API_SECRET`, and existing Telegram settings. Do not change the Cloudflare/FadeHost shared API secret. Keep `LIVE_TRADING=false` for this deployment and for preparation before funding.

After deployment, confirm the logs show both the bot and Gunicorn dashboard API running. The new backend accepts the staged actions at the existing authenticated `/api/control` endpoint.

## 4. Deploy the Cloudflare Worker frontend

Open a separate PowerShell window:

```powershell
Set-Location C:\Users\johnp\trading_bot\cloudflare-dashboard
npm install
npx wrangler deploy
```

Use the existing Cloudflare account and Worker `northstar-dashboard`. Existing Worker secrets (`BOT_API_ORIGIN` and `DASHBOARD_API_TOKEN`) should remain in place; do not paste them into source or chat. If Wrangler prompts for login, run `npx wrangler login` first.

Open the existing dashboard URL:

```text
https://northstar-dashboard.prod-by-74studio.workers.dev
```

Confirm the three new controls appear: **CLEAR EMERGENCY LATCH**, **ARM LIVE (LOCKED)** and **ENABLE REAL TRADING**.

## 5. Prepare now, enable only after funding

- With `LIVE_TRADING=false`, you can use **CLEAR EMERGENCY LATCH** and type `CLEAR EMERGENCY STOP`. The backend first checks authenticated Kraken balance and open orders, and requires no tracked or exchange open orders. This does not enable orders.
- Then use **ARM LIVE (LOCKED)** and type `ARM NORTHSTAR LIVE`. The state becomes armed but remains disabled and halted. This still cannot submit orders while `LIVE_TRADING=false`.
- Do not enable live execution while available USD is $0. After funding, set `LIVE_TRADING=true` in FadeHost only when you are ready to permit real orders. The dashboard then allows **ENABLE REAL TRADING** only after a fresh private Kraken check, no open orders, and available USD at least `MIN_LIVE_USD` (default `MAX_POSITION_USD`, normally $25). Type `ENABLE REAL TRADING` to open the final gate.
- **PAUSE ALL** halts live execution. **EMERGENCY STOP** latches the emergency stop. Keep withdrawals disabled on the Kraken API key.

The balance/open-order checks cannot prove that the Kraken API key has order-creation permission without placing a real order. No real order is submitted by the deployment or tests. A successful deployment is not evidence of strategy profitability or guaranteed live-trading readiness.

## 6. Quarantine old duplicates

After confirming the updated project works, run:

```powershell
Set-Location C:\Users\johnp\trading_bot
.\CLEAN_NORTHSTAR_DUPLICATES.ps1
```

The cleanup script moves known old source backups and release ZIPs into a timestamped review folder. It does not permanently delete them or touch `.env`, runtime state JSON, `.git` or `venv`.
