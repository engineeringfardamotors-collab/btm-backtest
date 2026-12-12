"""Context features (Section 7) for diagnosing losers. All at decision_time,
using only closed M15 bars (last_closed) and M5 bars up to the signal bar."""
from __future__ import annotations

import numpy as np
import pandas as pd

from btm.data.loaders import last_closed_htf
from btm.data.market import Market
from btm.signals.loader import Signal
from btm.structure.swings import known_pivots


def context_features(sig: Signal, mkt: Market, cfg) -> dict:
    tf = cfg.get("recording.mtf.tf_minutes", 15)
    # The decision is the close of the signal bar on its own timeframe. A fixed
    # five-minute offset would let M1 signals see an M15 bar closed after it.
    dt = sig.decision_time(int(getattr(mkt, "base_minutes", cfg.get("time.base_tf_minutes", 5))))
    sell = sig.direction == "SELL"
    out: dict = {
        "hour_of_day": sig.signal_time.hour,
        "weekday": sig.signal_time.weekday(),
        "symbol_class": cfg.symbol_class(sig.symbol),
        "btm_score": sig.score,
    }

    lc = last_closed_htf(mkt.m15, dt, tf)
    if lc is not None:
        n = cfg.get("context.m15_trend_bars", 16)
        m15 = mkt.m15.iloc[: lc + 1]
        win = m15.iloc[-n:]
        a = m15["atr"].iloc[-1]
        travel = (win["open"].iloc[0] - win["close"].iloc[-1]) if sell else (win["close"].iloc[-1] - win["open"].iloc[0])
        out["m15_trend_extent_atr"] = float(travel / a) if a and not np.isnan(a) else None
        out["m15_trend_extent_r"] = float(travel / sig.R)

        # bars since the last bar that set a new extreme over the trend window
        w_ext = win["low"] if sell else win["high"]
        idx_ext = int(np.argmin(w_ext.to_numpy()) if sell else np.argmax(w_ext.to_numpy()))
        out["m15_bars_since_new_extreme"] = len(win) - 1 - idx_ext

        k = m15["kijun"].to_numpy()
        flat = 0
        for i in range(len(k) - 1, 0, -1):
            if k[i] == k[i - 1]:
                flat += 1
            else:
                break
        out["m15_kijun_flat_bars"] = flat

        tol = cfg.get("context.m15_range_tolerance_atr", 0.25) * (a if a and not np.isnan(a) else 0)
        # range duration: walk back while no bar breaks the window extreme by more than tol
        hi_ref, lo_ref = win["high"].max(), win["low"].min()
        bars = 0
        for i in range(len(m15) - 1, -1, -1):
            r = m15.iloc[i]
            if r["high"] > hi_ref + tol or r["low"] < lo_ref - tol:
                break
            bars += 1
        out["m15_range_hours"] = bars * tf / 60.0

    t = mkt.pos(sig.signal_time)
    # last confirmed swing structure against the signal:
    # SELL: last two confirmed lows form a Higher Low; BUY: last two highs form a Lower High.
    kind = "low" if sell else "high"
    piv = known_pivots(mkt.piv_major, t, None, kind).sort_values("pos").tail(2)
    if len(piv) == 2:
        a_, b_ = piv["price"].iloc[0], piv["price"].iloc[1]
        out["m5_structure_against"] = bool(b_ > a_) if sell else bool(b_ < a_)
    else:
        out["m5_structure_against"] = None

    bar = mkt.m5.iloc[t]
    rng = bar["high"] - bar["low"]
    out["signal_candle_size_atr"] = float(rng / bar["atr"]) if bar["atr"] and not np.isnan(bar["atr"]) else None
    near_k = cfg.get("context.signal_origin_kijun_atr", 0.5) * (bar["atr"] if not np.isnan(bar["atr"]) else 0)
    frac = cfg.get("context.signal_origin_extreme_frac", 0.2)
    opened_near_kijun = abs(bar["open"] - bar["kijun"]) <= near_k if not pd.isna(bar["kijun"]) else False
    if rng > 0:
        pos_in_rng = (bar["close"] - bar["low"]) / rng
        closed_at_ext = pos_in_rng <= frac if sell else pos_in_rng >= 1 - frac
    else:
        closed_at_ext = False
    out["signal_candle_origin"] = bool(opened_near_kijun and closed_at_ext)
    return out
