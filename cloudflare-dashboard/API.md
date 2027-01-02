# NORTHSTAR Bot ↔ Dashboard API

**Origin:** `https://YOUR-APP.fadehost.app`

**Authentication:** Every endpoint requires `X-Dashboard-API-Token`. The Cloudflare Worker injects it from its encrypted secret. Do not expose it to the browser.

## `GET /api/health`

Returns `{"ok":true,"service":"northstar-dashboard-api"}`.

## `GET /api/status`

Returns the dashboard snapshot: markets, market series, paper portfolio, live safety gates, authenticated Kraken balance snapshot, and recent transactions.

## `POST /api/control`

Content-Type: `application/json`

```json
{"action":"start"}
```

Accepted `action` values: `start`, `pause`, `hold`, `emergency_stop`.

The API intentionally has no live-arm or emergency-latch-clear action. All controls are authenticated. Requests without the correct token return HTTP 401.
