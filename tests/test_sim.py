import pandas as pd

from btm.data.market import build_market
from btm.signals.loader import Signal
from btm.sim.engine import simulate
from conftest import make_bars


def _flat_then(df, t, path):
    """Overwrite bars after t with given (o,h,l,c) tuples."""
    df = df.copy()
    for j, (o, h, l, c) in enumerate(path, start=1):
        df.iloc[t + j, :4] = [o, h, l, c]
    return df


def _setup(cfg, path, direction="SELL", spread=0):
    df = make_bars(n=400, spread=spread)
    t = 300
    df.iloc[t, :4] = [100, 100.5, 99.5, 100]
    df = _flat_then(df, t, path)
    df.iloc[t + len(path) + 1:, :4] = [100, 100.2, 99.8, 100]
    s = 1 if direction == "BUY" else -1
    sig = Signal("S", "T", direction, df.index[t], entry=100.0, sl=100 - s * 1.0,
                 tps=[100 + s * 1.0, 100 + s * 2.0, 100 + s * 3.0])
    return sig, build_market("T", df, cfg, point=0.01)


def test_sell_tp3(cfg):
    path = [(100, 100.2, 99.4, 99.5), (99.5, 99.6, 98.5, 98.6), (98.6, 98.7, 96.9, 97.0)]
    sig, m = _setup(cfg, path)
    r = simulate(sig, m, cfg, ["BASE"])
    assert r.exit_reason == "TP3" and abs(r.result_r - 3.0) < 1e-9
    assert r.highest_tp == 3


def test_sell_sl(cfg):
    sig, m = _setup(cfg, [(100, 101.2, 99.9, 101.0)])
    r = simulate(sig, m, cfg, ["BASE"])
    assert r.exit_reason == "SL" and abs(r.result_r + 1.0) < 1e-9


def test_same_bar_ambiguous_pessimistic(cfg):
    sig, m = _setup(cfg, [(100, 101.5, 98.5, 100)])
    r = simulate(sig, m, cfg, ["BASE"])
    assert r.exit_reason == "SL" and r.ambiguous


def test_tp1_full(cfg):
    sig, m = _setup(cfg, [(100, 100.2, 98.9, 99.0)])
    r = simulate(sig, m, cfg, ["TP1"])
    assert r.exit_reason == "TP1" and abs(r.result_r - 1.0) < 1e-9


def test_b1_breakeven(cfg):
    path = [(100, 100.2, 98.9, 99.0), (99.0, 100.3, 98.95, 100.2)]
    sig, m = _setup(cfg, path)
    r = simulate(sig, m, cfg, ["B1"])
    assert r.exit_reason == "BE" and abs(r.result_r) < 1e-9


def test_realistic_spread_costs(cfg):
    # Bid touches TP1 (99.0) exactly; Ask (Bid + 0.10) does not -> only indicator mode wins
    sig, m = _setup(cfg, [(100, 100.2, 99.0, 99.5)], spread=10)
    ri = simulate(sig, m, cfg, ["TP1"], mode="indicator")
    rr = simulate(sig, m, cfg, ["TP1"], mode="realistic")
    assert ri.exit_reason == "TP1"
    assert rr.exit_reason != "TP1" or rr.exit_time > ri.exit_time


def test_ro_close(cfg):
    df = make_bars(n=400, spread=0, start="2026-12-07 22:00")
    t = 10   # 22:50
    sig = Signal("S", "T", "SELL", df.index[t], entry=df["close"].iloc[t], sl=df["close"].iloc[t] + 1000,
                 tps=[df["close"].iloc[t] - 1000])
    m = build_market("T", df, cfg, point=0.01)
    r = simulate(sig, m, cfg, ["BASE", "RO_CLOSE"])
    assert r.exit_reason == "RO_CLOSE"
    assert r.exit_time == pd.Timestamp("2026-12-07 23:30")
