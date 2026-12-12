"""No-lookahead tests: perturbing bars AFTER t must not change anything computed at t."""
import numpy as np

from btm.data.market import build_market
from btm.features.context import context_features
from btm.features.recording_checks import recording_checks
from btm.indicators.ichimoku import ichimoku
from btm.signals.loader import Signal
from btm.signals.validator import validate
from conftest import make_bars


def _future_perturbed(df, t):
    df2 = df.copy()
    rng = np.random.default_rng(99)
    noise = rng.normal(0, 50, len(df2) - t - 1)
    for col in ("open", "high", "low", "close"):
        df2.iloc[t + 1:, df2.columns.get_loc(col)] += noise
    df2["high"] = df2[["open", "high", "low", "close"]].max(axis=1)
    df2["low"] = df2[["open", "high", "low", "close"]].min(axis=1)
    return df2


def test_ichimoku_no_lookahead():
    df = make_bars()
    t = 400
    a = ichimoku(df).iloc[: t + 1]
    b = ichimoku(_future_perturbed(df, t)).iloc[: t + 1]
    assert a.equals(b)


def test_features_no_lookahead(cfg):
    df = make_bars(n=800)
    t = 500
    st = df.index[t]
    row = df.iloc[t]
    sig = Signal("X", "TEST", "SELL", st, entry=row["close"], sl=row["close"] + 2.0, tps=[row["close"] - 2, row["close"] - 4])
    m1 = build_market("TEST", df, cfg)
    m2 = build_market("TEST", _future_perturbed(df, t), cfg)
    v1, v2 = validate(sig, m1, 26), validate(sig, m2, 26)
    assert v1["conditions"] == v2["conditions"]
    assert repr(recording_checks(sig, m1, cfg)) == repr(recording_checks(sig, m2, cfg))
    assert repr(context_features(sig, m1, cfg)) == repr(context_features(sig, m2, cfg))


def test_pivots_confirmed_only(cfg):
    df = make_bars()
    m = build_market("TEST", df, cfg)
    p = m.piv_major
    assert (p["confirm_pos"] == p["pos"] + cfg.get("recording.path.major_order")).all()
