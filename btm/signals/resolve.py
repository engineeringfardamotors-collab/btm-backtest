"""Signal-bar resolution: the signal bar is the M5 bar whose close equals the entry line.

Candidates are the arrow bar and the label bar, each +/- `close_match_search_bars`.
The closest matching close wins; ties go to the earliest bar (no extra delay assumed).
If nothing matches within tolerance, the configured fallback is used and flagged.
"""
from __future__ import annotations

import pandas as pd

from btm.data.market import Market
from btm.signals.loader import Signal


def resolve_signal_bar(sig: Signal, arrow_time, label_time, mkt: Market, cfg) -> dict:
    rule = cfg.get("btm.signal_bar_rule", "close_matches_entry")
    if rule == "label_time" and pd.notna(label_time):
        return {"time": pd.Timestamp(label_time), "method": "label_time", "matched": None}
    if rule == "arrow_bar" or mkt is None:
        t = arrow_time if pd.notna(arrow_time) else label_time
        return {"time": pd.Timestamp(t), "method": "arrow_bar", "matched": None}

    n = cfg.get("btm.close_match_search_bars", 2)
    tol = cfg.get("btm.close_match_tolerance_points", 0.5) * mkt.point
    idx = mkt.m5.index
    cands: set[int] = set()
    for anchor in (arrow_time, label_time):
        if pd.isna(anchor):
            continue
        p = int(idx.searchsorted(pd.Timestamp(anchor)))
        cands.update(range(max(0, p - n), min(len(idx), p + n + 1)))
    best = None
    for p in sorted(cands):
        d = abs(float(mkt.m5["close"].iloc[p]) - sig.entry)
        if d <= tol + 1e-12 and (best is None or d < best[1] - 1e-12):
            best = (p, d)
    if best is not None:
        return {"time": idx[best[0]], "method": "close_matches_entry", "matched": True,
                "close_diff": best[1]}
    fb = cfg.get("btm.close_match_fallback", "arrow_bar")
    t = label_time if fb == "label_time" and pd.notna(label_time) else (arrow_time if pd.notna(arrow_time) else label_time)
    return {"time": pd.Timestamp(t), "method": f"fallback_{fb}", "matched": False}
