"""Conditional breakdowns (Section 11.2) with N, bootstrap CI and N<30 warnings."""
from __future__ import annotations

import numpy as np
import pandas as pd

from btm.analytics.bootstrap import bootstrap_ci

OBSTACLE_BINS = [-np.inf, 0.5, 1.0, 2.0, np.inf]
OBSTACLE_LABELS = ["<0.5R", "0.5-1R", "1-2R", ">2R"]


def bucketize(main: pd.DataFrame) -> pd.DataFrame:
    """Add bucket columns used by the conditional tables."""
    df = main.copy()
    if "path_major_nearest_r" in df:
        df["obstacle_bucket"] = pd.cut(df["path_major_nearest_r"], OBSTACLE_BINS, labels=OBSTACLE_LABELS)
    if "spread_pct_of_risk" in df:
        df["spread_bucket"] = pd.cut(df["spread_pct_of_risk"], [-1, 5, 15, 30, np.inf],
                                     labels=["<5%", "5-15%", "15-30%", ">30%"])
    if "risk_pct" in df:
        df["risk_bucket"] = pd.cut(df["risk_pct"], [-1, 0.05, 0.1, 0.25, np.inf],
                                   labels=["<0.05%", "0.05-0.1%", "0.1-0.25%", ">0.25%"])
    if "btm_score" in df:
        df["score_bucket"] = pd.cut(df["btm_score"], [-1, 70, 80, 90, 101], labels=["<70", "70-80", "80-90", "90+"])
    if "signal_candle_size_atr" in df:
        df["candle_atr_bucket"] = pd.cut(df["signal_candle_size_atr"], [-1, 1, 2, 3, np.inf],
                                         labels=["<1", "1-2", "2-3", ">3"])
    if "m15_trend_extent_atr" in df:
        df["m15_trend_bucket"] = pd.cut(df["m15_trend_extent_atr"], [-np.inf, 0, 2, 4, np.inf],
                                        labels=["<0", "0-2", "2-4", ">4"])
    return df


def breakdown(df: pd.DataFrame, by: str, r_col: str, iters: int, seed: int, min_n: int) -> pd.DataFrame:
    rows = []
    for key, g in df.groupby(by, observed=True, dropna=False):
        r = g[r_col].to_numpy(float)
        lo, hi = bootstrap_ci(r, iters=iters, seed=seed)
        rows.append({"factor": by, "value": str(key), "n": len(r), "win_rate": float((r > 0).mean()),
                     "avg_r": float(r.mean()), "ci_low": lo, "ci_high": hi,
                     "warning": "N<%d" % min_n if len(r) < min_n else ""})
    return pd.DataFrame(rows)


DEFAULT_FACTORS = [
    "mtf_last_closed", "mtf_forming", "path_major_pass", "path_normal_pass", "obstacle_bucket",
    "chikou_free_pass", "spread_bucket", "risk_bucket", "score_bucket", "hour_of_day", "weekday",
    "symbol_class", "m5_structure_against", "signal_candle_origin", "candle_atr_bucket",
    "m15_trend_bucket", "m15_kijun_flat_bars",
]


def all_breakdowns(main: pd.DataFrame, r_col: str, cfg) -> pd.DataFrame:
    df = bucketize(main)
    iters = cfg.get("analytics.bootstrap_iterations", 2000)
    seed = cfg.get("analytics.bootstrap_seed", 42)
    min_n = cfg.get("analytics.min_n_warning", 30)
    parts = [breakdown(df, f, r_col, iters, seed, min_n) for f in DEFAULT_FACTORS if f in df]
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
