# NORTHSTAR dashboard: Cloudflare Workers + FadeHost API

This package keeps the dashboard UI on Cloudflare Workers and reads/writes the bot's existing JSON state through a small authenticated Flask API running beside the bot in the **same FadeHost app/container**.

## Architecture

- Cloudflare Worker: serves `public/index.html` and proxies `/api/*`.
- FadeHost: continues running `bot.py`; `supervisor.py` also runs Gunicorn for `dashboard:app`.
- Shared state: bot and API use the same `DATA_DIR` and existing JSON files.
- Authentication: Cloudflare Worker injects `X-Dashboard-API-Token`; the browser never receives this secret.
- Cloudflare Access: require your email sign-in before anyone can open the Worker.

The Worker does not connect directly to Kraken. Kraken credentials remain only in the FadeHost environment.

## 1. Prepare the existing FadeHost app

**Do not create a second FadeHost app for this API.** A separate app would have a different filesystem and could not safely read the bot's local state files.

1. Back up the current runtime files before redeploying:
   - `paper_portfolio.json`
   - `live_trading_state.json`
   - `market_history.json`
2. In FadeHost, confirm the app has a public HTTPS Web address enabled. The address will look like `https://YOUR-APP.fadehost.app`.
3. Check the app's current `DATA_DIR` environment setting:
   - If it is already set, keep the exact same value.
   - If it is not set, the supplied supervisor moves existing state files from the project directory into FadeHost's persistent `/data` directory on first startup, but only if the destination file does not already exist.
   - If your state files are stored in a different directory, set `DATA_DIR` to that exact existing directory. Do not point the app at an empty directory.
4. Generate a strong shared API secret locally in PowerShell:

   ```powershell
   python -c "import secrets; print(secrets.token_urlsafe(48))"
   ```

   Copy the generated value temporarily. Do not paste it into chat or commit it to Git.

5. In the FadeHost app's Environment variables, add:
   - `DASHBOARD_API_TOKEN` = the generated secret
   - Keep your existing `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ALLOWED_USER_IDS`, `KRAKEN_API_KEY`, `KRAKEN_API_SECRET` and risk settings unchanged.
   - Keep `LIVE_TRADING=false` until you are deliberately ready to begin the staged activation sequence in `LIVE_TRADING_SAFETY.md`. Do not enable it as part of routine deployment.
   - Set `MIN_LIVE_USD` only if you want a different minimum available USD balance; it defaults to `MAX_POSITION_USD` (normally $25).
6. Deploy the updated project files to the **same existing FadeHost app**. Set its Start command to:

   ```text
   python supervisor.py
   ```

   The supervisor starts the unchanged bot process and a one-worker Gunicorn dashboard API, both using the same `DATA_DIR`. It monitors both child processes and stops the other if either exits.
7. Make sure the FadeHost web address forwards to the app's `PORT` (normally 8080). Gunicorn binds to `0.0.0.0:$PORT`, as required by FadeHost.
8. Wait for both startup messages in the FadeHost logs:
   - `Telegram bot is running.` (from the bot)
   - Gunicorn reports that it is listening on `0.0.0.0:<PORT>`.

### FadeHost API endpoints

Base URL: `https://YOUR-APP.fadehost.app`

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Authenticated API health check |
| GET | `/api/status` | Dashboard market, portfolio, balance and safety snapshot |
| POST | `/api/control` | Paper controls, emergency latch, staged live arming and final live enable |

`POST /api/control` accepts JSON:

```json
{"action":"start"}
```

Allowed actions: `start`, `pause`, `hold`, `emergency_stop`, `clear_emergency`, `arm_live`, `enable_live`.

- `start`: starts paper mode only.
- `pause`: pauses paper mode and halts live execution.
- `hold`: holds new paper and live entries.
- `emergency_stop`: latches the emergency stop and pauses both engines.
- `clear_emergency`: requires `confirmation: "CLEAR EMERGENCY STOP"`, fresh authenticated Kraken balance/open-order checks and no tracked or exchange open orders. It leaves live disabled and halted.
- `arm_live`: requires `confirmation: "ARM NORTHSTAR LIVE"` and the same checks. It sets `live_armed=true` but leaves `enabled=false` and `halted=true`. These preparation steps are safe while `LIVE_TRADING=false`.
- `enable_live`: requires `confirmation: "ENABLE REAL TRADING"`, a prior arm, `LIVE_TRADING=true`, the same checks and available USD at least `MIN_LIVE_USD` (default `MAX_POSITION_USD`). This is the only action that opens the real-order gate.

The three live actions are available in the Cloudflare dashboard and use exact typed confirmation. They do not validate Kraken order-creation permission by sending a test order. Review `LIVE_TRADING_SAFETY.md` before activation.

Every API request requires this header:

```text
X-Dashboard-API-Token: <the shared secret>
```

The Worker adds this header on the server side. Do not add it to frontend JavaScript, HTML, query strings, or a public Git repository.

## 2. Deploy the dashboard to Cloudflare Workers

On your Windows PC, open PowerShell and enter the extracted `cloudflare-dashboard` directory.

Install Node.js LTS first if `node` and `npm` are not already installed. Then run:

```powershell
npm install
npx wrangler login
```

Set the FadeHost app's HTTPS address as a Worker secret (no trailing slash):

```powershell
npx wrangler secret put BOT_API_ORIGIN
```

When prompted, enter for example:

```text
https://YOUR-APP.fadehost.app
```

Set the same shared API secret as a Worker secret:

```powershell
npx wrangler secret put DASHBOARD_API_TOKEN
```

Paste the exact same value you added to FadeHost. The secret is encrypted by Cloudflare and is not part of the source files.

Deploy:

```powershell
npx wrangler deploy
```

Cloudflare will print your URL:

```text
https://northstar-dashboard.YOUR-SUBDOMAIN.workers.dev
```

The Worker name is `northstar-dashboard`; `YOUR-SUBDOMAIN` is the `workers.dev` subdomain already configured in your Cloudflare account.

## 3. Protect the dashboard with Cloudflare Access

Do this before sharing or using the dashboard:

1. Cloudflare Dashboard → **Workers & Pages** → `northstar-dashboard`.
2. Open **Settings → Domains & Routes** (or the Worker's **Access** tab, depending on the dashboard layout).
3. Enable **Cloudflare Access** for the `workers.dev` production URL.
4. In the Access policy, choose **Allow** and restrict it to your own verified email address.
5. Save and test in a private/incognito browser: you should be asked to sign in before the dashboard loads.

Do not leave the dashboard publicly accessible. `workers.dev` URLs are public by default unless Access is enabled.

## 4. Verify the connection

After the Worker is deployed and Access is enabled:

1. Open the `workers.dev` URL and sign in.
2. Confirm the dashboard loads and the status refreshes.
3. Confirm the connection status reflects the FadeHost bot/API.
4. Test a paper control only if you intend to change the paper engine. `START PAPER` must not alter live safety gates.
5. Confirm the FadeHost bot logs continue showing normal market polling and Telegram operation.

If the dashboard says API unavailable:
- Check the FadeHost app is running and its Web address is enabled.
- Check `BOT_API_ORIGIN` is the exact HTTPS FadeHost address, with no trailing slash or extra path.
- Confirm `DASHBOARD_API_TOKEN` matches exactly in FadeHost and Cloudflare.
- Check FadeHost logs for Gunicorn startup errors.
- Check that the API and bot share the same `DATA_DIR`.

## 5. Security and operational notes

- Never put `.env`, Kraken credentials, Telegram token, API secret, runtime JSON state or backups in the Cloudflare folder or Git repository.
- The API secret is a server-to-server credential. Cloudflare Access is the separate user sign-in layer.
- Keep the FadeHost API origin private in practice: the API rejects requests without the shared secret even if someone visits the FadeHost URL directly.
- This setup uses HTTPS from Cloudflare to FadeHost.
- `workers.dev` is suitable to get started; Cloudflare recommends a custom domain or Worker route rather than `workers.dev` for business-critical production.
- The Worker serves the dashboard frontend; the bot and its state remain on FadeHost.
- The supplied `supervisor.py` restarts both processes together when either one exits. It does not make the trading strategy profitable or guarantee exchange availability.
