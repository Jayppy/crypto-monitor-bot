"""Fail-closed state transitions for paper and explicitly confirmed live controls."""
from datetime import datetime, timezone


def apply_control(
    live_state, action, confirmation=None, *, live_env=False,
    credentials_configured=False, exchange_connected=False,
    exchange_open_orders=0, usd_free=0.0, minimum_live_usd=25.0,
):
    if not isinstance(live_state, dict):
        raise ValueError("Live state must be a JSON object.")

    if action == "start":
        live_state["paper_enabled"] = True
        live_state["paper_hold_entries"] = False
        return "Paper engine start requested. Live trading gates were not changed."

    if action == "pause":
        live_state["paper_enabled"] = False
        live_state["paper_hold_entries"] = True
        live_state["enabled"] = False
        live_state["halted"] = True
        live_state["hold_entries"] = True
        if not live_state.get("emergency_stop_latched", True):
            live_state["halt_reason"] = "Manual pause: live execution is halted."
        return "All engines paused. Live execution is halted; tracked orders remain subject to reconciliation."

    if action == "hold":
        live_state["hold_entries"] = True
        live_state["paper_hold_entries"] = True
        return "Entry hold enabled. Existing positions are unchanged."

    if action == "emergency_stop":
        live_state["paper_enabled"] = False
        live_state["paper_hold_entries"] = True
        live_state["enabled"] = False
        live_state["halted"] = True
        live_state["hold_entries"] = True
        live_state["emergency_stop_latched"] = True
        live_state["halt_reason"] = "Emergency stop activated from the dashboard."
        live_state["halted_at"] = datetime.now(timezone.utc).isoformat()
        return "Emergency stop latched. A typed, account-checked manual reset is required."

    if action in {"clear_emergency", "arm_live", "enable_live"}:
        expected = {
            "clear_emergency": "CLEAR EMERGENCY STOP",
            "arm_live": "ARM NORTHSTAR LIVE",
            "enable_live": "ENABLE REAL TRADING",
        }[action]
        if confirmation != expected:
            raise ValueError(f"Type exactly: {expected}")
        if action == "enable_live" and not live_env:
            raise ValueError("LIVE_TRADING must be set to true in the FadeHost environment before real orders can be enabled.")
        if not credentials_configured or not exchange_connected:
            raise ValueError("Authenticated Kraken balance and open-order checks must succeed first.")
        tracked = live_state.get("open_orders")
        if not isinstance(tracked, dict) or tracked:
            raise ValueError("Tracked live orders must be fully reconciled before changing live safety controls.")
        if int(exchange_open_orders) != 0:
            raise ValueError("Kraken reports open orders. Resolve them on Kraken before continuing.")

        if action == "clear_emergency":
            if not live_state.get("emergency_stop_latched", True):
                raise ValueError("Emergency stop is not latched.")
            live_state["emergency_stop_latched"] = False
            live_state["enabled"] = False
            live_state["halted"] = True
            live_state["live_armed"] = False
            live_state["hold_entries"] = True
            live_state["halt_reason"] = "Emergency latch cleared after authenticated account/open-order check; live remains disabled and halted."
            return "Emergency latch cleared. Live trading is still DISABLED and HALTED; arm and enable are separate actions."

        if live_state.get("emergency_stop_latched", True):
            raise ValueError("Clear the emergency-stop latch before arming live execution.")

        if action == "arm_live":
            live_state["live_armed"] = True
            live_state["enabled"] = False
            live_state["halted"] = True
            live_state["hold_entries"] = True
            live_state["halt_reason"] = "Live execution is armed but remains disabled and halted until separately enabled."
            return "Live execution ARMED only. It is still disabled and halted; no real orders can be submitted yet."

        if not live_state.get("live_armed", False):
            raise ValueError("Arm live execution before enabling it.")
        try:
            available = float(usd_free)
            required = float(minimum_live_usd)
        except (TypeError, ValueError):
            raise ValueError("Could not validate available USD against the configured minimum.")
        if required <= 0:
            raise ValueError("MIN_LIVE_USD must be greater than zero.")
        if available < required:
            raise ValueError(f"Insufficient available USD: ${available:.2f} available; at least ${required:.2f} required.")
        live_state["enabled"] = True
        live_state["halted"] = False
        live_state["hold_entries"] = False
        live_state["halt_reason"] = ""
        live_state["live_enabled_at"] = datetime.now(timezone.utc).isoformat()
        return "LIVE EXECUTION ENABLED. The bot may submit real Kraken spot orders under its configured risk limits."

    raise ValueError("Invalid control action.")
