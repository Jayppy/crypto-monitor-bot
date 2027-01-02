# Cloudflare package validation

- Python source compilation: PASS (`python -m py_compile *.py`).
- Unit test discovery in the packaging runtime: 53 tests discovered; 45 passed and 8 Flask dashboard integration tests skipped because Flask is not installed in this runtime. The skipped tests are included in the release and will run after installing `requirements.txt` on the Windows PC or FadeHost build environment.
- Dashboard control-state tests: PASS, including exact confirmation phrases, environment gating, account/open-order checks, staged arming, and insufficient-balance rejection.
- Cloudflare Worker JavaScript syntax: PASS (`node --check` on the extracted dashboard inline script and `cloudflare-dashboard/worker/index.js`).
- No `.env`, Kraken credentials, Telegram token, runtime state JSON, or backups are included.
- Live execution is not enabled by the release. The user must deliberately configure `LIVE_TRADING=true` before the final enable step; emergency-latch clearing and arming leave execution disabled and halted. Final enable requires available USD at least `MIN_LIVE_USD` (default `MAX_POSITION_USD`).
- No real Kraken order was submitted. The new API checks verify authenticated balance and open-order reads, but cannot prove order-creation permission without submitting an actual order.
