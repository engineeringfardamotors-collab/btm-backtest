"""Ichimoku (Section 4). Matches MT5 iIchimoku conventions:
Tenkan/Kijun/SpanB_raw are midpoints of rolling windows ending at bar t.
The cloud visible at bar t was computed D bars earlier.
"""
from __future__ import annotations

import pandas as pd


def _mid(df: pd.DataFrame, n: int) -> pd.Series:
    return (df["high"].rolling(n, min_periods=n).max() + df["low"].rolling(n, min_periods=n).min()) / 2


def ichimoku(df: pd.DataFrame, tenkan: int = 9, kijun: int = 26, senkou_b: int = 52,
             displacement: int = 26) -> pd.DataFrame:
    out = pd.DataFrame(index=df.index)
    out["tenkan"] = _mid(df, tenkan)
    out["kijun"] = _mid(df, kijun)
    out["span_a_raw"] = (out["tenkan"] + out["kijun"]) / 2
    out["span_b_raw"] = _mid(df, senkou_b)
    # shift(D) uses only past values -> no look-ahead
    out["span_a_cur"] = out["span_a_raw"].shift(displacement)
    out["span_b_cur"] = out["span_b_raw"].shift(displacement)
    out["cloud_top"] = out[["span_a_cur", "span_b_cur"]].max(axis=1, skipna=False)
    out["cloud_bottom"] = out[["span_a_cur", "span_b_cur"]].min(axis=1, skipna=False)
    # chikou reference: bar t - D
    out["ref_high"] = df["high"].shift(displacement)
    out["ref_low"] = df["low"].shift(displacement)
    return out


def from_config(df: pd.DataFrame, cfg) -> pd.DataFrame:
    c = cfg["ichimoku"]
    return ichimoku(df, c["tenkan"], c["kijun"], c["senkou_b"], c["displacement"])
