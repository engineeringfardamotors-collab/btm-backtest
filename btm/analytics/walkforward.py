"""Walk-forward and in/out-of-sample splits (Section 11.3).

Threshold tuning must run only on in-sample data. This module only defines the
splits and reports per-fold results; it never rewrites config from out-of-sample
results, so the OOS numbers stay honest.
"""
from __future__ import annotations

import pandas as pd

from btm.analytics.metrics import summarize
from btm.signals.validator import ACCEPTED


def chronological_split(df: pd.DataFrame, oos_frac: float = 0.3,
                        time_col: str = "signal_time") -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split by time order: first (1-oos_frac) is in-sample, the rest out-of-sample."""
    if df.empty:
        return df, df
    d = df.sort_values(time_col).reset_index(drop=True)
    cut = int(len(d) * (1 - oos_frac))
    return d.iloc[:cut], d.iloc[cut:]


def walk_forward_folds(df: pd.DataFrame, train_days: int, test_days: int,
                       time_col: str = "signal_time") -> list[dict]:
    """Rolling anchors: train on train_days, then test on the following test_days,
    then advance by test_days. Returns fold descriptors (no overlap between folds)."""
    if df.empty:
        return []
    d = df.sort_values(time_col)
    start, last = d[time_col].min(), d[time_col].max()
    folds = []
    anchor = start
    while anchor < last:
        tr_end = anchor + pd.Timedelta(days=train_days)
        te_end = tr_end + pd.Timedelta(days=test_days)
        tr = d[(d[time_col] >= anchor) & (d[time_col] < tr_end)]
        te = d[(d[time_col] >= tr_end) & (d[time_col] < te_end)]
        if len(te):
            folds.append({"train_start": anchor, "train_end": tr_end,
                          "test_start": tr_end, "test_end": te_end,
                          "train": tr, "test": te})
        anchor = tr_end
    return folds


def fold_report(df: pd.DataFrame, cfg, r_col: str = "result_r",
                time_col: str = "signal_time") -> pd.DataFrame:
    """Per-fold train/test metrics for one strategy+mode slice.

    `df` should already be filtered to a single (strategy, mode) and accepted signals.
    The last row summarises the pooled out-of-sample result.
    """
    if df.empty:
        return pd.DataFrame()
    w = cfg.get("analytics.walk_forward", {})
    folds = walk_forward_folds(df, w.get("train_days", 60), w.get("test_days", 20), time_col)
    rows = []
    for i, f in enumerate(folds, start=1):
        tr, te = summarize(f["train"], r_col), summarize(f["test"], r_col)
        rows.append({
            "fold": i, "test_start": f["test_start"], "test_end": f["test_end"],
            "train_n": tr.get("n", 0), "train_avg_r": tr.get("avg_r"),
            "train_total_r": tr.get("total_r"), "test_n": te.get("n", 0),
            "test_avg_r": te.get("avg_r"), "test_total_r": te.get("total_r"),
            "test_win_rate": te.get("win_rate"),
        })
    if not rows:
        return pd.DataFrame()
    pooled = summarize(pd.concat([f["test"] for f in folds]), r_col) if folds else {}
    rows.append({"fold": "OOS_POOLED", "test_n": pooled.get("n", 0),
                 "test_avg_r": pooled.get("avg_r"), "test_total_r": pooled.get("total_r"),
                 "test_win_rate": pooled.get("win_rate")})
    return pd.DataFrame(rows)


def all_fold_reports(sims: pd.DataFrame, cfg, mode: str = "indicator") -> pd.DataFrame:
    if sims.empty:
        return pd.DataFrame()
    acc = sims[(sims["status"] == ACCEPTED) & (sims["mode"] == mode)]
    parts = []
    for strat, g in acc.groupby("strategy", sort=False):
        r = fold_report(g, cfg)
        if not r.empty:
            parts.append(r.assign(strategy=strat, mode=mode))
    if not parts:
        # Say so explicitly instead of vanishing from the report: a missing table
        # reads as "not computed", which hides that the sample is simply too small.
        return pd.DataFrame([{"strategy": "ALL", "mode": mode, "fold": "INSUFFICIENT_DATA",
                              "note": f"no walk-forward fold has a test window; "
                                      f"{len(acc)} accepted trade(s) across "
                                      f"{acc['strategy'].nunique()} strategies"}])
    return pd.concat(parts, ignore_index=True)


def is_oos_split(sims: pd.DataFrame, cfg, mode: str = "indicator") -> pd.DataFrame:
    """Pooled in-sample vs out-of-sample comparison per strategy."""
    if sims.empty:
        return pd.DataFrame()
    acc = sims[(sims["status"] == ACCEPTED) & (sims["mode"] == mode)]
    frac = cfg.get("analytics.oos_split", 0.7)
    min_n = cfg.get("analytics.min_n_split", 20)
    rows = []
    for strat, g in acc.groupby("strategy", sort=False):
        ins, oos = chronological_split(g, 1 - frac)
        row = {"strategy": strat, "mode": mode,
               "is_n": len(ins), "oos_n": len(oos),
               "is_avg_r": ins["result_r"].mean() if len(ins) else None,
               "is_total_r": ins["result_r"].sum() if len(ins) else None,
               "oos_avg_r": oos["result_r"].mean() if len(oos) else None,
               "oos_total_r": oos["result_r"].sum() if len(oos) else None,
               "warning": ""}
        if len(g) < min_n:
            row["warning"] = f"N<{min_n}: split is not meaningful"
        elif len(ins) == 0 or len(oos) == 0:
            row["warning"] = "one side is empty"
        rows.append(row)
    return pd.DataFrame(rows)
