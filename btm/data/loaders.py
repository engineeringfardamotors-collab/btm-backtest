"""Price-data loading and time handling.

All times are broker server time (naive). Bars are indexed by OPEN time;
a bar is known only at open_time + tf (its close moment).
"""
from __future__ import annotations

from datetime import time
from pathlib import Path

import numpy as np
import pandas as pd

OHLC_COLS = ["open", "high", "low", "close"]


def read_rates_csv(path: str | Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    df["time"] = pd.to_datetime(df["time"], format="%Y.%m.%d %H:%M")
    df = df.set_index("time").sort_index()
    df = df[~df.index.duplicated(keep="last")]
    if "spread" not in df:
        df["spread"] = 0
    return df


def load_symbol(data_dir: str | Path, symbol: str, tf: str) -> pd.DataFrame | None:
    p = Path(data_dir) / f"{symbol}_{tf}.csv"
    return read_rates_csv(p) if p.exists() else None


def load_symbol_specs(data_dir: str | Path) -> dict[str, dict]:
    p = Path(data_dir) / "symbols_info.csv"
    if not p.exists():
        return {}
    df = pd.read_csv(p)
    return {r["symbol"]: r.to_dict() for _, r in df.iterrows()}


def list_symbols(data_dir: str | Path, tf: str = "M5") -> list[str]:
    suffix = f"_{tf}.csv"
    return sorted(p.name[: -len(suffix)] for p in Path(data_dir).glob(f"*{suffix}"))


def add_spread_price(df: pd.DataFrame, point: float) -> pd.DataFrame:
    """MT5 bars are Bid; spread is in points. Adds spread_price (Ask = Bid + spread_price)."""
    df = df.copy()
    df["spread_price"] = df["spread"].astype(float) * point
    return df


def resample_ohlc(m5: pd.DataFrame, minutes: int) -> pd.DataFrame:
    """Rebuild a higher TF from M5 bars (label = open time, left-closed)."""
    rule = f"{minutes}min"
    agg = {"open": "first", "high": "max", "low": "min", "close": "last"}
    if "spread" in m5:
        agg["spread"] = "max"
    out = m5.resample(rule, label="left", closed="left").agg(agg)
    return out.dropna(subset=["open"])


def htf_bar_open(t: pd.Timestamp, minutes: int) -> pd.Timestamp:
    return t.floor(f"{minutes}min")


def last_closed_htf(htf: pd.DataFrame, decision_time: pd.Timestamp, minutes: int) -> int | None:
    """Positional index of the last higher-TF bar whose CLOSE <= decision_time."""
    closes = htf.index + pd.Timedelta(minutes=minutes)
    pos = int(np.searchsorted(closes.values, np.datetime64(decision_time), side="right")) - 1
    return pos if pos >= 0 else None


def forming_htf_bar(m5: pd.DataFrame, signal_bar_time: pd.Timestamp, minutes: int) -> pd.Series:
    """The in-progress HTF bar as the trader saw it at the close of signal_bar_time:
    built only from M5 bars [htf_open .. signal_bar_time]."""
    start = htf_bar_open(signal_bar_time, minutes)
    part = m5.loc[start:signal_bar_time]
    return pd.Series({
        "open": part["open"].iloc[0], "high": part["high"].max(),
        "low": part["low"].min(), "close": part["close"].iloc[-1],
    }, name=start)


def in_window(t: time, start: time, end: time) -> bool:
    """[start, end) on a 24h clock, supporting windows that cross midnight."""
    if start <= end:
        return start <= t < end
    return t >= start or t < end


def load_sessions(data_dir: str | Path) -> dict[str, tuple[time, time]]:
    """Derive a rollover window per symbol from sessions.csv: the daily gap in trade sessions
    (largest gap between consecutive sessions on a weekday, Tue-Thu). Returns {} if absent."""
    p = Path(data_dir) / "sessions.csv"
    if not p.exists():
        return {}
    df = pd.read_csv(p)
    df = df[(df["kind"] == "trade") & (df["day_of_week"].isin([2, 3, 4]))]
    out: dict[str, tuple[time, time]] = {}
    for sym, g in df.groupby("symbol"):
        mins = []
        for _, r in g.iterrows():
            fh, fm = map(int, r["from"].split(":"))
            th, tm = map(int, r["to"].split(":"))
            mins.append((fh * 60 + fm, th * 60 + tm))
        mins = sorted(set(mins))
        # gap: the end of one session to the start of the next (wrapping midnight)
        gaps = []
        for i, (f, t) in enumerate(mins):
            nf = mins[(i + 1) % len(mins)][0]
            t_eff = t % 1440
            gap = (nf - t_eff) % 1440
            if gap > 0:
                gaps.append((gap, t_eff, nf))
        if gaps:
            _, s, e = max(gaps)
            out[sym] = (time(s // 60, s % 60), time(e // 60, e % 60))
    return out
