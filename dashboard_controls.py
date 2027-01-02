"""Pure state transitions for dashboard controls; never arms live execution."""
from datetime import datetime, timezone


def apply_control(live_state, action):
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
        if not live_state.get("emergency_stop_latched", True):
            live_state["halt_reason"] = "Manual pause: live execution remains locked until independently reviewed."
        return "All engines paused. Live execution is halted; tracked orders will be cancellation-checked by the engine."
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
        live_state["paper_hold_entries"] = True
        live_state["emergency_stop_latched"] = True
        live_state["halt_reason"] = "Emergency stop activated from the local dashboard."
        live_state["halted_at"] = datetime.now(timezone.utc).isoformat()
        return "Emergency stop latched. Manual safety review required; dashboard cannot clear this latch."
    raise ValueError("Invalid control action.")
