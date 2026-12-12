import pandas as pd

from btm.cli import main
from btm.data.market import build_market
from btm.filters.cluster import cluster_signals
from btm.pipeline import run
from btm.signals.loader import Signal
from conftest import make_bars


def _sig(i, sym, direction, t, entry=100.0):
    s = 1 if direction == "BUY" else -1
    return Signal(f"S{i}", sym, direction, pd.Timestamp(t), entry=entry, sl=entry - s * 1, tps=[entry + s, entry + 2 * s, entry + 3 * s])


def test_cluster_leader(cfg):
    a = _sig(10, "US100.st", "SELL", "2026-12-11 10:55")
    b = _sig(11, "DowJones.st", "SELL", "2026-12-11 11:30")
    c = _sig(12, "DowJones.st", "BUY", "2026-12-11 11:30")
    cl = cluster_signals([a, b, c], cfg)
    assert not cl["S10"]["filtered"]
    assert cl["S11"]["filtered"] and cl["S11"]["cluster_leader_id"] == "S10"
    assert not cl["S12"]["filtered"]


def test_rollover_filter(cfg):
    from btm.filters.rollover import rollover_filter
    # C12: arrow bar 23:50 -> decision 23:55 inside [23:30, 00:30)
    assert rollover_filter(_sig(1, "CHFJPY.st", "SELL", "2026-12-10 23:50"), cfg)["filtered"]
    assert not rollover_filter(_sig(2, "CHFJPY.st", "SELL", "2026-12-10 22:00"), cfg)["filtered"]


def test_run_end_to_end(cfg, tmp_path):
    df = make_bars(n=1500)
    m = build_market("T", df, cfg, point=0.01)
    sigs = []
    for k, t in enumerate(range(200, 1400, 37)):
        c = df["close"].iloc[t]
        sigs.append(Signal(f"S{k}", "T", "SELL" if k % 2 else "BUY", df.index[t], entry=c,
                           sl=c + (1.5 if k % 2 else -1.5), tps=[c + (-1.5 if k % 2 else 1.5) * n for n in (1, 2, 3)]))
    out = run(sigs, {"T": m}, cfg)
    assert len(out["signals"]) == len(sigs)
    assert len(out["simulations"]) == len(sigs) * len(cfg.strategies) * 2
    # determinism
    out2 = run(sigs, {"T": m}, cfg)
    pd.testing.assert_frame_equal(out["simulations"], out2["simulations"])


def test_cli(cfg, tmp_path):
    df = make_bars(n=1200)
    data = tmp_path / "raw"
    data.mkdir()
    d = df.reset_index().rename(columns={"index": "time"})
    d["time"] = d["time"].dt.strftime("%Y.%m.%d %H:%M")
    d.to_csv(data / "T_M5.csv", index=False)
    rows = []
    for k, t in enumerate(range(200, 1100, 50)):
        c = df["close"].iloc[t]
        rows.append({"id": f"S{k}", "symbol": "T", "direction": "BUY", "arrow_time": df.index[t],
                     "label_time": None, "score": 80, "entry": c, "sl": c - 1.5})
    pd.DataFrame(rows).to_csv(tmp_path / "signals.csv", index=False)
    main(["run", "--signals", str(tmp_path / "signals.csv"), "--data-dir", str(data), "--out", str(tmp_path / "out")])
    assert (tmp_path / "out" / "report.html").exists()
    assert (tmp_path / "out" / "main_table.csv").exists()
