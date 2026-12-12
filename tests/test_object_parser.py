"""Parser for the BTM PRO Level 4 chart-object dump (SignalExporter output).

Geometry confirmed from the XAUUSD.st dump (2026-12-11): entry 3715.57, SL 3711.90,
level_tp1..level_tp10 spaced exactly 1R (3.67) apart.
"""
from pathlib import Path

import pytest

from btm.signals.loader import from_objects

DUMP = Path(__file__).resolve().parent.parent / "reference" / "screenshots" / "objects_XAUUSD.st_M5.csv"
pytestmark = pytest.mark.skipif(not DUMP.exists(), reason="gold object dump not present")


def test_latest_signal_levels(cfg):
    sigs = from_objects(DUMP, cfg)
    assert len(sigs) == 1
    s = sigs[0]
    assert s.symbol == "XAUUSD.st"
    assert s.direction == "BUY"
    assert s.score == 82.0
    assert s.entry == pytest.approx(3715.57)
    assert s.sl == pytest.approx(3711.90)
    assert s.signal_time == s.arrow_time


def test_ten_tps_exactly_1r(cfg):
    s = from_objects(DUMP, cfg)[0]
    assert len(s.tps) == 10
    R = s.entry - s.sl
    for n, tp in enumerate(s.tps, start=1):
        assert (tp - s.entry) / R == pytest.approx(n, abs=1e-6)


def test_tp_text_labels_ignored(cfg):
    """level_tp_1..level_tp_10 are the TP<n> text labels and must not be read as levels."""
    s = from_objects(DUMP, cfg)[0]
    assert s.tps[0] == pytest.approx(3719.24)   # level_tp1 trend, not level_tp_1 text
