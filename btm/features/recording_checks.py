"""Recording conditions (Section 6): MTF, path to TP1, chikou free space.
Informational only - never gates. Everything uses data known at decision_time.
"""
from __future__ import annotations

import pandas as pd

from btm.data.loaders import forming_htf_bar, htf_bar_open, last_closed_htf
from btm.data.market import Market
from btm.indicators.ichimoku import from_config as ichi_from_config
from btm.signals.loader import Signal
from btm.structure.swings import known_pivots


def _mtf_eval(row: pd.Series, sell: bool, R: float, marginal_r: float, marginal_price: float | None) -> dict:
    out = {"bar_time": row.name}
    status = "PASS"
    for name, lhs, rhs in (("C1", row["close"], row["cloud_bottom"] if sell else row["cloud_top"]),
                           ("C2", row["tenkan"], row["kijun"])):
        if pd.isna(lhs) or pd.isna(rhs):
            out[name] = {"pass": False, "margin": None, "margin_r": None}
            status = "FAIL"
            continue
        margin = (rhs - lhs) if sell else (lhs - rhs)
        mr = margin / R
        out[name] = {"pass": margin > 0, "margin": margin, "margin_r": mr}
        if margin <= 0:
            status = "FAIL"
        elif status == "PASS" and (mr < marginal_r or (marginal_price is not None and margin < marginal_price)):
            status = "MARGINAL"
    out["status"] = status
    return out


def mtf_check(sig: Signal, mkt: Market, cfg) -> dict:
    tf = cfg.get("recording.mtf.tf_minutes", 15)
    mr = cfg.get("recording.mtf.marginal_r", 0.1)
    mp = cfg.get("recording.mtf.marginal_price")
    sell = sig.direction == "SELL"
    dt = sig.decision_time(cfg.get("time.base_tf_minutes", 5))

    # last_closed: last HTF bar with close <= decision_time
    res = {}
    lc = last_closed_htf(mkt.m15, dt, tf)
    if lc is None:
        res["last_closed"] = {"status": "FAIL", "note": "no closed HTF bar"}
    else:
        res["last_closed"] = _mtf_eval(mkt.m15.iloc[lc], sell, sig.R, mr, mp)

    # forming: HTF bar in progress, rebuilt from M5 up to and including the signal bar,
    # appended to the fully closed HTF bars before it.
    f_open = htf_bar_open(sig.signal_time, tf)
    forming = forming_htf_bar(mkt.m5, sig.signal_time, tf)
    need = max(cfg["ichimoku"]["senkou_b"], cfg["ichimoku"]["kijun"]) + cfg["ichimoku"]["displacement"] + 2
    hist = mkt.m15.loc[mkt.m15.index < f_open, ["open", "high", "low", "close"]].iloc[-need:]
    frame = pd.concat([hist, forming.to_frame().T])
    ich = ichi_from_config(frame.astype(float), cfg)
    row = frame.join(ich).iloc[-1]
    res["forming"] = _mtf_eval(row, sell, sig.R, mr, mp)
    return res


def path_check(sig: Signal, mkt: Market, piv: pd.DataFrame, lookback: int) -> dict:
    """Obstacles between entry and TP1 among confirmed swings (confirm_pos <= t).
    The nearest swing beyond the entry is reported even if it lies past TP1."""
    t = mkt.pos(sig.signal_time)
    sell = sig.direction == "SELL"
    kind = "low" if sell else "high"
    known = known_pivots(piv, t, lookback, kind)
    tp1 = sig.tps[0]
    if sell:
        ahead = known[known["price"] < sig.entry]
        obst = ahead[ahead["price"] > tp1]
    else:
        ahead = known[known["price"] > sig.entry]
        obst = ahead[ahead["price"] < tp1]
    nearest = None
    if not ahead.empty:
        d = (ahead["price"] - sig.entry).abs()
        i = d.idxmin()
        nearest = {"price": float(ahead.at[i, "price"]), "time": ahead.at[i, "time"],
                   "dist_r": float(d[i] / sig.R)}
    return {
        "pass": obst.empty,
        "obstacle_count": int(len(obst)),
        "nearest_obstacle_r": nearest["dist_r"] if nearest else None,
        "nearest_obstacle_time": nearest["time"] if nearest else None,
        "nearest_obstacle_price": nearest["price"] if nearest else None,
    }


def chikou_free(sig: Signal, mkt: Market, D: int, k: int) -> dict:
    t = mkt.pos(sig.signal_time)
    lo, hi = t - D - k, t - D + k
    if lo < 0:
        return {"pass": False, "clearance": None, "clearance_r": None, "k": k, "note": "insufficient history"}
    hi = min(hi, t)  # never beyond t
    win = mkt.m5.iloc[lo:hi + 1]
    close = mkt.m5["close"].iloc[t]
    if sig.direction == "SELL":
        clearance = float(win["low"].min() - close)
    else:
        clearance = float(close - win["high"].max())
    return {"pass": clearance > 0, "clearance": clearance, "clearance_r": clearance / sig.R, "k": k}


def recording_checks(sig: Signal, mkt: Market, cfg) -> dict:
    D = cfg["ichimoku"]["displacement"]
    lb = cfg.get("recording.path.lookback_bars", 48)
    return {
        "mtf": mtf_check(sig, mkt, cfg),
        "path_major": path_check(sig, mkt, mkt.piv_major, lb),
        "path_normal": path_check(sig, mkt, mkt.piv_normal, lb),
        "chikou_free": chikou_free(sig, mkt, D, cfg.get("recording.chikou_free.k", 5)),
    }
