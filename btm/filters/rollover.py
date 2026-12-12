"""Rollover entry ban (Section 8)."""
from __future__ import annotations

from btm.data.loaders import in_window
from btm.signals.loader import Signal

FILTERED_ROLLOVER = "FILTERED_ROLLOVER"


def rollover_filter(sig: Signal, cfg, session_windows: dict | None = None) -> dict:
    start, end = cfg.rollover_window(sig.symbol, session_windows)
    dt = sig.decision_time(cfg.get("time.base_tf_minutes", 5))
    hit = cfg.get("filters.rollover.enabled", True) and in_window(dt.time(), start, end)
    return {"filtered": bool(hit), "window": f"{start:%H:%M}-{end:%H:%M}", "decision_time": dt}
