"""Per-symbol market bundle: M5 bars + Ichimoku + ATR, M15 (rebuilt from M5), M1, specs."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from btm.data.loaders import add_spread_price, load_symbol, resample_ohlc
from btm.indicators.atr import atr
from btm.indicators.ichimoku import from_config as ichi_from_config
from btm.structure.swings import pivots


def infer_point(df: pd.DataFrame) -> float:
    """Fallback when symbols_info.csv is missing: smallest decimal step in prices."""
    s = df["close"].astype(str).str.split(".").str[1].fillna("")
    digits = int(s.str.len().max() or 0)
    return 10.0 ** -digits


@dataclass
class Market:
    symbol: str
    m5: pd.DataFrame          # ohlc + spread_price + ichimoku cols + atr
    m15: pd.DataFrame         # rebuilt from m5 + ichimoku cols + atr
    m1: pd.DataFrame | None
    point: float
    piv_major: pd.DataFrame
    piv_normal: pd.DataFrame
    native_m15: pd.DataFrame | None = None  # Optional broker export for point-in-time review.
    base_minutes: int = 5                  # Length of one base bar (`m5` holds the base bars).
    finer_minutes: int = 1                 # Length of the finer bars in the `m1` slot.

    def pos(self, t: pd.Timestamp) -> int:
        """Positional index of the M5 bar opening at t (KeyError if missing)."""
        return int(self.m5.index.get_loc(t))

    @property
    def times(self) -> np.ndarray:
        return self.m5.index.values


def build_market(symbol: str, m5: pd.DataFrame, cfg, m1: pd.DataFrame | None = None,
                 point: float | None = None) -> Market:
    point = point or infer_point(m5)
    m5 = add_spread_price(m5, point)
    m5 = m5.join(ichi_from_config(m5, cfg))
    m5["atr"] = atr(m5, cfg.get("atr.period", 14))
    tf = cfg.get("recording.mtf.tf_minutes", 15)
    m15 = resample_ohlc(m5[["open", "high", "low", "close", "spread"]], tf)
    m15 = m15.join(ichi_from_config(m15, cfg))
    m15["atr"] = atr(m15, cfg.get("atr.period", 14))
    if m1 is not None:
        m1 = add_spread_price(m1, point)
    return Market(
        symbol=symbol, m5=m5, m15=m15, m1=m1, point=point,
        piv_major=pivots(m5, cfg.get("recording.path.major_order", 3)),
        piv_normal=pivots(m5, cfg.get("recording.path.normal_order", 1)),
    )


def load_market(data_dir: str | Path, symbol: str, cfg, specs: dict | None = None) -> Market | None:
    m5 = load_symbol(data_dir, symbol, "M5")
    if m5 is None:
        return None
    m1 = load_symbol(data_dir, symbol, "M1") if cfg.get("sim.use_m1", True) else None
    point = None
    if specs and symbol in specs:
        point = float(specs[symbol]["point"])
    return build_market(symbol, m5, cfg, m1=m1, point=point)


BAR_MINUTES = {'M1': 1, 'M5': 5, 'M15': 15, 'M30': 30, 'H1': 60}


def bar_minutes(tf: str | None, default: int = 5) -> int:
    """Length of one bar of a timeframe label, in minutes."""
    label = str(tf or 'M5').upper().replace('PERIOD_', '')
    if label not in BAR_MINUTES:
        raise ValueError(f'unsupported timeframe: {tf!r}')
    return BAR_MINUTES[label]


def load_tf_market(data_dir: str | Path, symbol: str, tf: str, cfg,
                   specs: dict | None = None) -> Market | None:
    """A Market whose base bars are the bars of `tf` (M1, M5 or M15).

    The evaluator reads base bars from `Market.m5` and derives every higher timeframe
    from them, so one object per (symbol, timeframe) reuses the whole engine unchanged.
    A bar one step finer than the base is loaded for intrabar exit simulation.
    """
    minutes = bar_minutes(tf)
    base = load_symbol(data_dir, symbol, tf)
    if base is None:
        return None
    finer = {'M15': 'M5', 'M5': 'M1'}.get(tf)
    detail = load_symbol(data_dir, symbol, finer) if finer and cfg.get("sim.use_m1", True) else None
    point = float(specs[symbol]["point"]) if specs and symbol in specs else None
    market = build_market(symbol, base, cfg, m1=detail, point=point)
    market.base_minutes = minutes
    market.finer_minutes = bar_minutes(finer) if detail is not None else 1
    market.native_m15 = None
    if tf != 'M15':
        market.native_m15 = load_symbol(data_dir, symbol, 'M15')
    return market
