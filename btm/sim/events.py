"""Event log (Section 10.6) and rollover state (Section 9.3).

Events are scanned on the raw bar path regardless of policy: first occurrence
of A1..A4, B3..B6 and the reverse TK cross, with R at that close (Bid) and
whether it happened before the baseline SL hit.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from btm.config import parse_hhmm
from btm.data.loaders import in_window
from btm.data.market import Market
from btm.exits.policies import a4_condition, b4_condition, cloud_location, rule_arrays
from btm.signals.loader import Signal
from btm.sim.intrabar import bar_minutes, holding_bars


def baseline_sl_pos(sig: Signal, mkt: Market, t0: int, last: int) -> int | None:
    lo = mkt.m5["low"].to_numpy(float); hi = mkt.m5["high"].to_numpy(float)
    for i in range(t0 + 1, last + 1):
        if (sig.sign > 0 and lo[i] <= sig.sl) or (sig.sign < 0 and hi[i] >= sig.sl):
            return i
    return None


def tp1_pos(sig: Signal, mkt: Market, t0: int, last: int) -> int | None:
    lo = mkt.m5["low"].to_numpy(float); hi = mkt.m5["high"].to_numpy(float)
    tp1 = sig.tps[0]
    for i in range(t0 + 1, last + 1):
        if (sig.sign > 0 and hi[i] >= tp1) or (sig.sign < 0 and lo[i] <= tp1):
            return i
    return None


def scan_events(sig: Signal, mkt: Market, cfg, *, numbered_tps=None, path=None, rules=None) -> dict:
    t0 = mkt.pos(sig.signal_time)
    last = (path.bars[-1].pos if path and path.bars else t0) if path is not None else min(
        len(mkt.m5) - 1, t0 + holding_bars(mkt, cfg))
    ra = rules if rules is not None else rule_arrays(sig, mkt, cfg)
    sl_known = np.isfinite(sig.sl)
    sl_i = baseline_sl_pos(sig, mkt, t0, last) if sl_known else None
    tp1 = (numbered_tps if numbered_tps is not None else dict(enumerate(sig.tps, 1))).get(1)
    tp_i = None
    if tp1 is not None:
        side = mkt.m5['high' if sig.sign > 0 else 'low'].to_numpy(float)
        tp_i = next((i for i in range(t0+1, last+1) if (side[i]-tp1)*sig.sign >= 0), None)
    delta = pd.Timedelta(minutes=bar_minutes(mkt, cfg))
    times = mkt.m5.index
    flat_n = cfg.get("exits.a1_flat_bars", 3)
    a4n = cfg.get("exits.a4_bars", 12)
    out: dict = {}

    def rec(code, i, extra=None):
        if code in out:
            return
        out[code] = {
            'time': times[i] + delta, 'bar_open': times[i],
            'phase': 'UNKNOWN' if tp1 is None else ('A' if tp_i is None or i < tp_i else 'B'),
            'bar_index': i - t0, 'price': float(ra.close[i]),
            'r_at_close': float(sig.to_r(ra.close[i])) if sig.R > 0 else None,
            'before_sl': (sl_i is None or i < sl_i) if sl_known else None, **(extra or {}),
        }

    for i in range(t0 + 1, last + 1):
        pre_tp1 = tp_i is None or i < tp_i
        if pre_tp1 and tp1 is not None and ra.a1[i]: rec("A1", i)
        if ra.a3[i]: rec('first_adverse_kijun_close_since_entry', i)
        if ra.a2[i]: rec("A2", i)
        if ra.a3[i]: rec("A3", i)
        if tp1 is not None and a4_condition(ra, i, t0, not pre_tp1, a4n): rec("A4", i)
        if not pre_tp1:
            if ra.b3[i]: rec("B3", i)
            if b4_condition(ra, i, flat_n, sig.sign): rec("B4", i)
            if ra.a3[i]:
                rec('B5', i)
                rec('first_adverse_kijun_close_after_TP1', i)
        if ra.b6[i]:
            rec("TK", i, {"cloud_location": cloud_location(mkt, i, sig, (ra.tenkan[i] + ra.kijun[i]) / 2)})
            if not pre_tp1: rec("B6", i)
    out["_baseline_sl_time"] = times[sl_i] if sl_i is not None else None
    out["_tp1_time"] = times[tp_i] if tp_i is not None else None
    return out


def rollover_state(sig: Signal, mkt: Market, cfg, ro_window) -> dict:
    """State at the pre-rollover close and what happened after (Bid path, baseline SL)."""
    tf = bar_minutes(mkt, cfg)
    pre = parse_hhmm(cfg.get("exits.pre_rollover_time", "23:30"))
    t0 = mkt.pos(sig.signal_time)
    last = min(len(mkt.m5) - 1, t0 + holding_bars(mkt, cfg))
    m = mkt.m5
    hi = m["high"].to_numpy(float); lo = m["low"].to_numpy(float); c = m["close"].to_numpy(float)
    s = sig.sign
    sl_i = baseline_sl_pos(sig, mkt, t0, last)
    stop = sl_i if sl_i is not None else last
    out = {"r_at_2330": None, "max_r_before_2330": None, "highest_tp_before_2330": 0,
           "max_r_after_rollover": None, "sl_in_rollover_window": False, "next_day_r": None}
    pre_i = None
    for i in range(t0 + 1, stop + 1):
        if (m.index[i] + pd.Timedelta(minutes=tf)).time() == pre:
            pre_i = i
            break
    if pre_i is None:
        return out
    fav = (hi - sig.entry) / sig.R if s > 0 else (sig.entry - lo) / sig.R
    out["r_at_2330"] = float(sig.to_r(c[pre_i]))
    out["max_r_before_2330"] = float(np.max(fav[t0 + 1:pre_i + 1]))
    out["highest_tp_before_2330"] = int(sum(out["max_r_before_2330"] >= sig.to_r(tp) - 1e-12 for tp in sig.tps))
    if pre_i < stop:
        out["max_r_after_rollover"] = float(np.max(fav[pre_i + 1:stop + 1]))
    if sl_i is not None:
        out["sl_in_rollover_window"] = in_window(m.index[sl_i].time(), *ro_window)
    nd = m.index[pre_i].normalize() + pd.Timedelta(days=1)
    nd_bars = np.flatnonzero((m.index >= nd) & (m.index < nd + pd.Timedelta(days=1)))
    nd_bars = nd_bars[nd_bars <= stop]
    if len(nd_bars):
        out["next_day_r"] = float(np.max(fav[nd_bars]))
    return out
