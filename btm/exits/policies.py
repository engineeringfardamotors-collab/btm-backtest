"""Per-bar exit-rule conditions (Section 10). Each value at bar i uses only
data up to the close of bar i. The engine decides what to do with them.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from btm.data.market import Market
from btm.signals.loader import Signal

PHASE_A = ("A1", "A2", "A3", "A4")
PHASE_B = ("B1", "B2", "B3", "B4", "B5", "B6")
EVENT_CODES = ("A1", "A2", "A3", "A4", "B3", "B4", "B5", "B6")


@dataclass
class RuleArrays:
    close: np.ndarray
    tenkan: np.ndarray
    kijun: np.ndarray
    flat_count: np.ndarray     # consecutive flat-Tenkan bars ending at i
    gap_ratio: np.ndarray
    a1: np.ndarray
    a2: np.ndarray
    a3: np.ndarray             # == B5 condition (close beyond Kijun against)
    b2: np.ndarray
    b3: np.ndarray
    b6: np.ndarray             # reverse TK cross state


def rule_arrays(sig: Signal, mkt: Market, cfg) -> RuleArrays:
    m = mkt.m5
    c = m["close"].to_numpy(float)
    tk = m["tenkan"].to_numpy(float)
    kj = m["kijun"].to_numpy(float)
    atr = np.nan_to_num(m["atr"].to_numpy(float))
    s = sig.sign
    t0 = mkt.pos(sig.signal_time)

    eps = cfg.get("exits.tenkan_flat_eps_atr", 0.0) * atr
    dtk = np.abs(np.diff(tk, prepend=np.nan))
    flat = np.nan_to_num(dtk, nan=np.inf) <= eps
    # Consecutive flat bars ending at each bar; a non-flat bar (always bar 0) resets the count.
    index = np.arange(len(flat))
    flat_count = np.where(flat, index - np.maximum.accumulate(np.where(flat, -1, index)), 0).astype(int)

    gap = np.abs(tk - kj)
    g0 = gap[t0]
    gap_ratio = gap / g0 if g0 > 0 else np.full(len(c), np.nan)

    against_tk = (c - tk) * s < 0   # SELL: close > tenkan
    against_kj = (c - kj) * s < 0
    a1 = (flat_count >= cfg.get("exits.a1_flat_bars", 3)) & against_tk
    a2 = gap_ratio < cfg.get("exits.a2_gap_ratio", 0.5)

    slope_tk = np.diff(tk, prepend=np.nan) * s > 0
    slope_kj = np.diff(kj, prepend=np.nan) * s > 0
    widening = np.diff(gap, prepend=np.nan) > 0
    b2 = widening & slope_tk & slope_kj
    unit = atr if cfg.get("exits.b3_unit", "R") == "atr" else sig.R
    b3 = np.abs(c - kj) > cfg.get("exits.b3_kijun_mult", 2.0) * unit
    relative = (tk - kj) * s
    # Equality is neutral. Carry the previous nonzero side through a tie so
    # returning to the same side after touching is not counted as a cross.
    positions = np.flatnonzero(relative != 0)
    previous = np.full(len(c), np.nan)
    previous[positions[1:]] = relative[positions[:-1]]
    b6 = (relative < 0) & (previous > 0)
    return RuleArrays(c, tk, kj, flat_count, gap_ratio, a1, a2, against_kj, b2, b3, b6)


def cloud_location(mkt: Market, i: int, sig: Signal, level: float) -> str:
    top, bot = mkt.m5["cloud_top"].iloc[i], mkt.m5["cloud_bottom"].iloc[i]
    if np.isnan(top) or np.isnan(bot):
        return "UNKNOWN"
    if bot <= level <= top:
        return "INSIDE_CLOUD"
    signal_side = level < bot if sig.direction == "SELL" else level > top
    return "SIGNAL_SIDE" if signal_side else "OPPOSITE_SIDE"


def a4_condition(ra: RuleArrays, i: int, t0: int, tp1_hit: bool, bars: int) -> bool:
    return (not tp1_hit) and (i - t0 >= bars) and ra.flat_count[i] >= 1


def b4_condition(ra: RuleArrays, i: int, flat_bars: int, sign: int) -> bool:
    return ra.flat_count[i] >= flat_bars and (ra.close[i] - ra.tenkan[i]) * sign < 0
