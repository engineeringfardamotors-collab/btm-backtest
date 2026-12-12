"""Intrabar ordering of SL / TP touches inside one M5 bar.

Prices passed in are already on the EXIT side (Bid for BUY, Ask for SELL in
realistic mode). If SL and a TP are both touched in the same M5 bar, M1 bars
are used; if still inside one M1 bar, the configured rule decides and the
result is flagged ambiguous.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite

import numpy as np

import pandas as pd


@dataclass(frozen=True)
class QuoteBar:
    time: pd.Timestamp
    open: float
    high: float
    low: float
    close: float
    spread: float | None
    precision: str


@dataclass
class PathBar:
    pos: int
    close_time: pd.Timestamp
    quotes: list[QuoteBar]


@dataclass
class PricePath:
    bars: list[PathBar] = field(default_factory=list)
    coverage: dict = field(default_factory=dict)

    def first_quote(self, start):
        return next((q for bar in self.bars for q in bar.quotes if q.time >= start), None)


def load_ticks(path):
    ticks = pd.read_csv(path, usecols=['time_msc', 'bid', 'ask'])
    ticks.index = pd.to_datetime(ticks.pop('time_msc'), unit='ms')
    return ticks.sort_index(kind='stable')


def _matches_ohlc(values, row, tolerance):
    return np.allclose(values, row[:4], rtol=0, atol=tolerance)


def _valid_ohlc(rows):
    o, h, l, c = rows[:, :4].T
    return (np.isfinite(rows[:, :4]).all() and (l <= np.minimum(o, c)).all()
            and (h >= np.maximum(o, c)).all())


def _quote(t, row, precision):
    o, h, l, c, spread = row
    return QuoteBar(t, o, h, l, c, spread if isfinite(spread) and spread >= 0 else None, precision)


def price_path(market, cfg, opened, *, strict=True):
    """Finest verified sequence per M5 bar. Gaps censor a strict review.

    Lower-resolution fallbacks include the whole parent interval. Partial ticks
    or incomplete M1 bars cannot establish ordering across missing prices.
    """
    m5 = market.m5
    t0 = market.pos(opened)
    tf = int(cfg.get('time.base_tf_minutes', 5))
    delta = pd.Timedelta(minutes=tf)
    limit = int(cfg.get('sim.max_holding_bars', 576))
    cols = ['open', 'high', 'low', 'close', 'spread_price']
    rows = m5[cols].to_numpy(float)
    m1 = market.m1 if cfg.get('sim.use_m1', True) else None
    minute_rows = m1[cols].to_numpy(float) if m1 is not None else None
    ticks = getattr(market, 'ticks', None)
    tick_rows = ticks[['bid','ask']].to_numpy(float) if ticks is not None else None
    volume = m5['tick_volume'].to_numpy(float) if 'tick_volume' in m5 else None
    counts = {'tick':0, 'M1':0, 'M5':0}
    fallback = {'incomplete_ticks':0, 'incomplete_m1':0}
    path = PricePath()
    expected = opened + delta
    reason = 'end_of_data'
    tolerance = max(float(market.point) * .01, 1e-12)
    for i in range(t0 + 1, min(t0 + limit + 1, len(rows))):
        t, row = m5.index[i], rows[i]
        end = t + delta
        if strict and t != expected:
            reason = 'bar_gap'
            break
        if not _valid_ohlc(rows[i:i+1]):
            reason = 'invalid_ohlc'
            break
        quotes = None
        if ticks is not None:
            a, b = ticks.index.searchsorted([t, end])
            chunk = tick_rows[a:b]
            enough_ticks = volume is None or not np.isfinite(volume[i]) or len(chunk) >= volume[i]
            if len(chunk) and enough_ticks and np.isfinite(chunk).all() and (chunk[:, 0] > 0).all() and (chunk[:, 1] >= chunk[:, 0]).all():
                bid = chunk[:, 0]
                if _matches_ohlc([bid[0], max(bid), min(bid), bid[-1]], row, tolerance):
                    quotes = [QuoteBar(ts, x, x, x, x, y-x, 'tick')
                              for ts, (x, y) in zip(ticks.index[a:b], chunk)]
            if quotes is None:
                fallback['incomplete_ticks'] += 1
        if quotes is None and m1 is not None:
            a, b = m1.index.searchsorted([t, end])
            chunk = minute_rows[a:b]
            stamps = m1.index[a:b]
            if (b-a == tf and stamps[0] == t and (stamps[1:] - stamps[:-1] == pd.Timedelta(minutes=1)).all()
                    and _valid_ohlc(chunk) and _matches_ohlc([chunk[0,0], max(chunk[:,1]), min(chunk[:,2]), chunk[-1,3]], row, tolerance)):
                quotes = [_quote(ts, v, 'M1') for ts, v in zip(stamps, chunk)]
            if quotes is None:
                fallback['incomplete_m1'] += 1
        if quotes is None:
            quotes = [_quote(t, row, 'M5')]
        counts[quotes[0].precision] += 1
        path.bars.append(PathBar(i, end, quotes))
        expected = end
    full = len(path.bars) == limit
    path.coverage = dict(status='COMPLETE' if full else 'INCOMPLETE', reason=None if full else reason,
                         start=opened + delta, end=expected if path.bars else None,
                         observed_bars=len(path.bars), requested_bars=limit, resolution_bars=counts, fallback_bars=fallback)
    return path


@dataclass
class Touch:
    kind: str     # "SL" | "TP"
    k: int        # TP number (0 for SL)
    level: float
    fill: float   # fill price (gap-aware for SL)


def _touches_in_bar(o: float, h: float, l: float, sign: int, sl: float, tps: list[tuple[int, float]]):
    """Unordered touches in a bar. sign=+1 BUY (SL below, TPs above), -1 SELL."""
    sl_touch = None
    if sign > 0 and l <= sl:
        sl_touch = Touch("SL", 0, sl, min(o, sl))
    elif sign < 0 and h >= sl:
        sl_touch = Touch("SL", 0, sl, max(o, sl))
    tp_touch = [Touch("TP", k, lvl, lvl) for k, lvl in tps if (h >= lvl if sign > 0 else l <= lvl)]
    return sl_touch, tp_touch


def _gap_open(o: float, sign: int, sl: float) -> bool:
    return o <= sl if sign > 0 else o >= sl


def order_touches(o, h, l, sign, sl, tps, m1: pd.DataFrame | None, side_adj: float,
                  sub_spread: pd.Series | None, rule: str = "pessimistic") -> tuple[list[Touch], bool]:
    """Return (ordered touches, ambiguous). side_adj: spread added to Bid prices for M1 (SELL realistic)."""
    sl_t, tp_t = _touches_in_bar(o, h, l, sign, sl, tps)
    if sl_t is None:
        return tp_t, False
    if not tp_t or _gap_open(o, sign, sl):
        return [sl_t], False
    # both touched: try M1
    if m1 is not None and len(m1):
        out: list[Touch] = []
        remaining = list(tps)
        for j in range(len(m1)):
            adj = (sub_spread.iloc[j] if sub_spread is not None else side_adj)
            mo, mh, ml = m1["open"].iloc[j] + adj, m1["high"].iloc[j] + adj, m1["low"].iloc[j] + adj
            s1, t1 = _touches_in_bar(mo, mh, ml, sign, sl, remaining)
            if s1 and t1 and not _gap_open(mo, sign, sl):
                return out + _apply_rule(s1, t1, rule), True
            if s1:
                return out + [s1], False
            out += t1
            hit = {t.k for t in t1}
            remaining = [(k, v) for k, v in remaining if k not in hit]
        # M1 did not show the SL touch (data mismatch) -> fall through to rule
    return _apply_rule(sl_t, tp_t, rule), True


def _apply_rule(sl_t: Touch, tp_t: list[Touch], rule: str) -> list[Touch]:
    return tp_t + [sl_t] if rule == "optimistic" else [sl_t]
