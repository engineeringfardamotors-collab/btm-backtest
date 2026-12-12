"""Core 4/4 Ichimoku gate (Section 5). Strict comparisons: equality fails."""
from __future__ import annotations

import math

from btm.data.market import Market
from btm.signals.loader import Signal

ACCEPTED = "ACCEPTED"
REJECTED = "REJECTED_ICHIMOKU"


def _cond(name: str, lhs: float, rhs: float, want_less: bool, R: float) -> dict:
    """Pass when lhs < rhs (want_less) or lhs > rhs. margin > 0 means passing side."""
    if any(map(lambda v: v is None or (isinstance(v, float) and math.isnan(v)), (lhs, rhs))):
        return {"cond": name, "pass": False, "lhs": lhs, "rhs": rhs, "margin": None, "margin_r": None,
                "note": "insufficient history"}
    margin = (rhs - lhs) if want_less else (lhs - rhs)
    return {"cond": name, "pass": margin > 0, "lhs": lhs, "rhs": rhs,
            "margin": margin, "margin_r": margin / R if R else None}


def validate(sig: Signal, mkt: Market, D: int) -> dict:
    t = mkt.pos(sig.signal_time)
    row = mkt.m5.iloc[t]
    sell = sig.direction == "SELL"
    R = sig.R
    conds = [
        _cond("C1", row["close"], row["cloud_bottom"] if sell else row["cloud_top"], sell, R),
        _cond("C2", row["tenkan"], row["kijun"], sell, R),
        _cond("C3", row["close"], row["ref_low"] if sell else row["ref_high"], sell, R),
        _cond("C4", row["span_a_raw"], row["span_b_raw"], sell, R),
    ]
    failed = [c["cond"] for c in conds if not c["pass"]]
    return {
        "signal_pos": t,
        "chikou_ref_time": mkt.m5.index[t - D] if t - D >= 0 else None,
        "conditions": {c["cond"]: c for c in conds},
        "n_pass": 4 - len(failed),
        "failed": failed,
        "gate_status": ACCEPTED if not failed else REJECTED,
        "tenkan": row["tenkan"], "kijun": row["kijun"],
        "span_a_cur": row["span_a_cur"], "span_b_cur": row["span_b_cur"],
        "span_a_raw": row["span_a_raw"], "span_b_raw": row["span_b_raw"],
    }
