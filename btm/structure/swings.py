"""Fractal pivots of order N with confirmation lag.

Pivot low at i if Low[i] < Low[j] strictly for the N bars on each side.
The pivot becomes KNOWN at bar i + N; callers must only use pivots with
confirm_pos <= t.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def pivots(df: pd.DataFrame, order: int) -> pd.DataFrame:
    """All pivots: columns pos, time, kind ('high'|'low'), price, confirm_pos, confirm_time."""
    hi = df["high"].to_numpy()
    lo = df["low"].to_numpy()
    n = len(df)
    rows = []
    for i in range(order, n - order):
        lw = np.r_[lo[i - order:i], lo[i + 1:i + 1 + order]]
        hw = np.r_[hi[i - order:i], hi[i + 1:i + 1 + order]]
        if (lo[i] < lw).all():
            rows.append((i, "low", lo[i]))
        if (hi[i] > hw).all():
            rows.append((i, "high", hi[i]))
    out = pd.DataFrame(rows, columns=["pos", "kind", "price"])
    if out.empty:
        return out.assign(time=pd.Series(dtype="datetime64[ns]"), confirm_pos=[], confirm_time=pd.Series(dtype="datetime64[ns]"))
    out["time"] = df.index[out["pos"]]
    out["confirm_pos"] = out["pos"] + order
    out["confirm_time"] = df.index[out["confirm_pos"]]
    return out


def known_pivots(piv: pd.DataFrame, t_pos: int, lookback: int | None = None, kind: str | None = None) -> pd.DataFrame:
    """Pivots confirmed at or before bar t_pos (by close of t), optionally within lookback bars."""
    m = piv["confirm_pos"] <= t_pos
    if lookback is not None:
        m &= piv["pos"] >= t_pos - lookback
    if kind:
        m &= piv["kind"] == kind
    return piv[m]
