import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from btm.config import load_config  # noqa: E402


@pytest.fixture
def cfg():
    return load_config()


def make_bars(n=600, start="2026-12-07 00:00", seed=1, drift=0.0, vol=1.0, base=100.0, spread=2):
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start, periods=n, freq="5min")
    c = base + np.cumsum(rng.normal(drift, vol, n))
    o = np.r_[base, c[:-1]]
    h = np.maximum(o, c) + rng.uniform(0, vol, n)
    l = np.minimum(o, c) - rng.uniform(0, vol, n)
    return pd.DataFrame({"open": o, "high": h, "low": l, "close": c,
                         "tick_volume": 1, "spread": spread, "real_volume": 0}, index=idx).round(2)


@pytest.fixture
def bars():
    return make_bars()
