"""SignalHarvester output -> engine (Strategy Tester replay path)."""
import tempfile
from pathlib import Path

import pandas as pd
import pytest

from btm.signals.loader import load_harvest_csv


def _write(rows, tmp, name="harvest_US100.st_M5_replay.csv"):
    p = Path(tmp) / name
    pd.DataFrame(rows).to_csv(p, index=False)
    return p


def test_harvest_roundtrip(cfg, tmp_path):
    ep, sl, R = 25681.73, 25778.0, 96.27
    rows = [{"signal_time": "2026.12.11 10:55", "direction": "SELL", "score": 90,
             "entry": ep, "sl": sl, "R": R, "risk_pct": 0.37,
             **{f"tp{i}": ep - R * i for i in range(1, 11)}, "tp_count": 10,
             "spread_at_signal": 2.0, "detected_at": "2026.12.12 10:00:00"}]
    sigs = load_harvest_csv(_write(rows, tmp_path), cfg)
    assert len(sigs) == 1
    s = sigs[0]
    assert s.symbol == "US100.st"
    assert s.direction == "SELL"
    assert s.score == 90.0
    assert s.entry == pytest.approx(ep)
    assert s.sl == pytest.approx(sl)
    assert len(s.tps) == 10
    assert s.tps[0] == pytest.approx(ep - R)
    assert s.R == pytest.approx(R)


def test_harvest_symbol_from_filename(cfg, tmp_path):
    rows = [{"signal_time": "2026.12.11 09:00", "direction": "BUY", "score": 75,
             "entry": 100.0, "sl": 99.0, "tp1": 101.0}]
    p = _write(rows, tmp_path, "harvest_CHFJPY.st_M5_run.csv")
    assert load_harvest_csv(p, cfg)[0].symbol == "CHFJPY.st"


def test_harvest_fills_missing_tps(cfg, tmp_path):
    """A partial TP list is completed as 1R steps, without dropping the real ones."""
    rows = [{"signal_time": "2026.12.11 09:00", "direction": "BUY", "score": 75,
             "entry": 100.0, "sl": 99.0, "tp1": 101.0, "tp2": 102.0}]
    s = load_harvest_csv(_write(rows, tmp_path), cfg)[0]
    assert s.tps[:2] == pytest.approx([101.0, 102.0])
    assert len(s.tps) == cfg.get("btm.n_tp_max")
    assert s.tps[2] == pytest.approx(103.0)
