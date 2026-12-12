"""main_table / filtered_table / strategy comparison (Section 11.4)."""
from __future__ import annotations

import pandas as pd

from btm.analytics.metrics import summarize
from btm.signals.validator import ACCEPTED


def _sim_r(sims: pd.DataFrame, strategy: str, mode: str) -> pd.Series:
    s = sims[(sims["strategy"] == strategy) & (sims["mode"] == mode)]
    return s.set_index("id")["result_r"]


def main_table(signals: pd.DataFrame, sims: pd.DataFrame, mode: str = "indicator") -> pd.DataFrame:
    acc = signals[signals["status"] == ACCEPTED].copy()
    cols = ["id", "symbol", "direction", "signal_time", "btm_score", "risk_pct", "spread_pct_of_risk",
            "mtf_last_closed", "mtf_forming", "path_normal_pass", "path_major_pass", "path_major_nearest_r",
            "chikou_free_pass", "chikou_free_clearance_r", "ro_r_at_2330", "ro_max_r_before_2330",
            "ev_A1_time", "ev_A1_r", "ev_B5_time", "ev_B5_r", "ev_TK_time", "ev_TK_r",
            "ev_TK_before_sl", "ev_TK_cloud"]
    out = acc[[c for c in cols if c in acc]].copy()
    if not sims.empty:
        out["result_base_r"] = out["id"].map(_sim_r(sims, "BASE", mode))
        out["result_ro_close_r"] = out["id"].map(_sim_r(sims, "BASE_RO_CLOSE", mode))
        out["result_ro_be_r"] = out["id"].map(_sim_r(sims, "BASE_RO_BE", mode))
    return out.sort_values("signal_time")


def filtered_table(signals: pd.DataFrame, sims: pd.DataFrame, mode: str = "indicator") -> pd.DataFrame:
    f = signals[signals["status"] != ACCEPTED].copy()
    cols = ["id", "symbol", "direction", "signal_time", "status", "gate_failed", "rollover_window",
            "cluster_id", "cluster_leader_id"]
    out = f[[c for c in cols if c in f]].copy()
    if not sims.empty:
        out["would_have_base_r"] = out["id"].map(_sim_r(sims, "BASE", mode))
    return out.sort_values("signal_time")


def strategy_comparison(sims: pd.DataFrame) -> pd.DataFrame:
    if sims.empty:
        return pd.DataFrame()
    acc = sims[sims["status"] == ACCEPTED].sort_values("signal_time")
    rows = []
    for (strat, mode), g in acc.groupby(["strategy", "mode"], sort=False):
        rows.append({"strategy": strat, "mode": mode, **summarize(g)})
    return pd.DataFrame(rows)


def filter_value(sims: pd.DataFrame, mode: str = "indicator") -> pd.DataFrame:
    """What each filter saved or cost (BASE strategy)."""
    if sims.empty:
        return pd.DataFrame()
    b = sims[(sims["strategy"] == "BASE") & (sims["mode"] == mode)]
    return b.groupby("status")["result_r"].agg(["count", "sum", "mean"]).reset_index()
