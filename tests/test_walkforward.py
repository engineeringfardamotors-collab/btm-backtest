import pandas as pd
import pytest

from btm.analytics.walkforward import (all_fold_reports, chronological_split, is_oos_split,
                                       walk_forward_folds)


def _sims(n=200, days=120):
    t0 = pd.Timestamp("2026-08-01")
    rows = []
    for i in range(n):
        rows.append({"id": f"S{i}", "strategy": "BASE", "mode": "indicator", "status": "ACCEPTED",
                     "signal_time": t0 + pd.Timedelta(days=days * i / n),
                     "result_r": 1.0 if i % 3 else -1.0, "holding_min": 30})
    return pd.DataFrame(rows)


def test_split_is_chronological():
    ins, oos = chronological_split(_sims(), 0.3)
    assert ins["signal_time"].max() <= oos["signal_time"].min()
    assert len(ins) + len(oos) == 200
    assert abs(len(oos) / 200 - 0.3) < 0.02


def test_folds_do_not_overlap(cfg):
    folds = walk_forward_folds(_sims(), 60, 20)
    assert folds
    for a, b in zip(folds, folds[1:]):
        assert a["test_end"] <= b["test_start"] + pd.Timedelta(seconds=1)
    for f in folds:
        assert f["train_end"] == f["test_start"]


def test_fold_report_has_pooled_row(cfg):
    rep = all_fold_reports(_sims(), cfg)
    assert not rep.empty
    assert "OOS_POOLED" in set(rep["fold"])
    assert {"strategy", "test_avg_r", "test_n"} <= set(rep.columns)


def test_is_oos_table(cfg):
    t = is_oos_split(_sims(), cfg)
    assert len(t) == 1
    row = t.iloc[0]
    assert row["is_n"] + row["oos_n"] == 200


def test_empty_input_is_safe(cfg):
    empty = pd.DataFrame(columns=["strategy", "mode", "status", "signal_time", "result_r"])
    assert all_fold_reports(empty, cfg).empty
    assert is_oos_split(empty, cfg).empty


def test_tiny_sample_is_flagged_not_hidden(cfg):
    """One trade must not look like a valid fold or a meaningful split."""
    tiny = _sims(n=1, days=1)
    wf = all_fold_reports(tiny, cfg)
    assert not wf.empty and wf.iloc[0]["fold"] == "INSUFFICIENT_DATA"
    io = is_oos_split(tiny, cfg)
    assert "N<20" in io.iloc[0]["warning"]
