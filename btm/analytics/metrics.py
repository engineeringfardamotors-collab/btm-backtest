"""Strategy metrics (Section 11.1)."""
from __future__ import annotations

import numpy as np
import pandas as pd


def max_drawdown(r: np.ndarray) -> float:
    eq = np.cumsum(r)
    peak = np.maximum.accumulate(np.r_[0.0, eq])[1:]
    return float(np.max(peak - eq)) if len(eq) else 0.0


def max_consec_losses(r: np.ndarray) -> int:
    best = cur = 0
    for v in r:
        cur = cur + 1 if v < 0 else 0
        best = max(best, cur)
    return best


def summarize(trades: pd.DataFrame, r_col: str = "result_r") -> dict:
    """trades must be sorted by entry time."""
    r = trades[r_col].to_numpy(float)
    n = len(r)
    if n == 0:
        return {"n": 0}
    wins, losses = r[r > 0], r[r < 0]
    return {
        "n": n,
        "win_rate": float(len(wins) / n),
        "avg_r": float(r.mean()),
        "expectancy": float(r.mean()),
        "total_r": float(r.sum()),
        "profit_factor": float(wins.sum() / -losses.sum()) if len(losses) else float("inf"),
        "max_dd_r": max_drawdown(r),
        "max_consec_losses": max_consec_losses(r),
        "avg_hold_min": float(trades["holding_min"].mean()) if "holding_min" in trades else None,
    }
