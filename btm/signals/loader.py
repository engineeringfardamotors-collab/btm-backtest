"""Signal loading.

Canonical signals CSV (one row per signal):
  id, symbol, direction (BUY|SELL), arrow_time, label_time, score, entry, sl, tp1..tpN
arrow_time = open time of the bar where the arrow / entry line originate.

BTM_PRO.ex5 ships without source, so the mapping from its chart objects to
signals is not known yet (Open Question 1). `from_objects` is a placeholder
that is filled once the object dump from SignalExporter is inspected.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd


@dataclass
class Signal:
    id: str
    symbol: str
    direction: str            # BUY | SELL
    signal_time: pd.Timestamp  # open time of signal bar (M5)
    entry: float
    sl: float
    tps: list[float] = field(default_factory=list)
    score: float | None = None
    label_time: pd.Timestamp | None = None
    source: str = "csv"
    arrow_time: pd.Timestamp | None = None
    bar_method: str = "as_given"     # how signal_time was resolved

    @property
    def sign(self) -> int:
        return 1 if self.direction == "BUY" else -1

    @property
    def R(self) -> float:
        return abs(self.entry - self.sl)

    def decision_time(self, tf_minutes: int = 5) -> pd.Timestamp:
        return self.signal_time + pd.Timedelta(minutes=tf_minutes)

    def to_r(self, price: float) -> float:
        """Signed distance from entry in R (positive = in the trade's favour)."""
        return (price - self.entry) * self.sign / self.R


def resolve_signal_time(arrow_time, label_time, rule: str) -> pd.Timestamp:
    if rule == "label_time" and pd.notna(label_time):
        return pd.Timestamp(label_time)
    if pd.notna(arrow_time):
        return pd.Timestamp(arrow_time)
    return pd.Timestamp(label_time)


def complete_tps(entry: float, sl: float, direction: str, tps: list[float], n_max: int,
                 spacing_r: float) -> list[float]:
    """Use exported TPs when present; missing higher TPs are TPn = entry +/- n * spacing * R."""
    R = abs(entry - sl)
    s = 1 if direction == "BUY" else -1
    return list(tps) + [entry + s * n * spacing_r * R for n in range(len(tps) + 1, n_max + 1)]


def load_signals_csv(path: str | Path, cfg) -> list[Signal]:
    df = pd.read_csv(path)
    rule = cfg.get("btm.signal_bar_rule", "arrow_bar")
    n_max = cfg.get("btm.n_tp_max", 3)
    spacing = cfg.get("btm.tp_spacing_r", 1.0)
    tp_cols = sorted([c for c in df.columns if c.lower().startswith("tp") and c[2:].isdigit()],
                     key=lambda c: int(c[2:]))
    out = []
    for _, r in df.iterrows():
        direction = str(r["direction"]).upper()
        tps = [float(r[c]) for c in tp_cols if pd.notna(r[c])]
        arrow = pd.to_datetime(r.get("arrow_time"))
        st = resolve_signal_time(arrow, pd.to_datetime(r.get("label_time")), rule)
        out.append(Signal(
            id=str(r["id"]), symbol=str(r["symbol"]), direction=direction, signal_time=st,
            entry=float(r["entry"]), sl=float(r["sl"]),
            tps=complete_tps(float(r["entry"]), float(r["sl"]), direction, tps, n_max, spacing),
            score=float(r["score"]) if "score" in r and pd.notna(r["score"]) else None,
            label_time=pd.to_datetime(r["label_time"]) if "label_time" in r and pd.notna(r["label_time"]) else None,
            source=str(r.get("source", "csv")),
            arrow_time=arrow if pd.notna(arrow) else None,
        ))
    return out


def load_harvest_csv(path: str | Path, cfg, symbol: str | None = None) -> list[Signal]:
    """Signals produced by mql5/SignalHarvester.mq5 (Strategy Tester replay).

    That file already carries real entry/SL/TP levels for every signal, so no
    reconstruction is needed. The EA writes no symbol column; pass it in, or it is
    taken from the file name harvest_<symbol>_<tf>_<tag>.csv.
    """
    df = pd.read_csv(path)
    if symbol is None:
        stem = Path(path).stem
        parts = stem.split("_")
        symbol = parts[1] if len(parts) > 1 else stem
    tp_cols = sorted([c for c in df.columns if c.startswith("tp") and c[2:].isdigit()],
                     key=lambda c: int(c[2:]))
    out: list[Signal] = []
    for _, r in df.iterrows():
        tps = [float(r[c]) for c in tp_cols if pd.notna(r[c]) and float(r[c]) > 0]
        t = pd.to_datetime(r["signal_time"])
        direction = str(r["direction"]).upper()
        out.append(Signal(
            id=f"{symbol}_{t:%Y%m%d-%H%M}",
            symbol=symbol, direction=direction, signal_time=t,
            entry=float(r["entry"]), sl=float(r["sl"]),
            tps=complete_tps(float(r["entry"]), float(r["sl"]), direction, tps,
                             cfg.get("btm.n_tp_max", 10), cfg.get("btm.tp_spacing_r", 1.0)),
            score=float(r["score"]) if "score" in r and pd.notna(r["score"]) else None,
            source="harvest", arrow_time=t, bar_method="as_given",
        ))
    return out


def _parse_score_text(text: str) -> tuple[str, float] | None:
    """'B 82' -> (BUY, 82), 'S 90' -> (SELL, 90)."""
    parts = str(text).split()
    if len(parts) != 2:
        return None
    d = parts[0].upper()
    direction = "BUY" if d.startswith("B") else "SELL" if d.startswith("S") else None
    try:
        return (direction, float(parts[1])) if direction else None
    except ValueError:
        return None


def from_objects(objects_csv: str | Path, cfg, symbol: str | None = None) -> list[Signal]:
    """Map a SignalExporter object dump (BTM PRO Level 4) to signals.

    The dump draws full entry/SL/TP lines only for the LATEST signal; past signals
    appear as l4_hist_<time> arrows plus a '<B|S> <score>' score text. This returns:
      * the latest signal with real entry/SL/TP levels, and
      * one lighter signal per historical arrow (time, direction, score; no levels).
    Historical levels are reconstructed later by resolve against price (entry = close of
    the signal bar); SL/TP spacing is unknown for past signals, so they carry levels=[]
    and entry=sl=NaN until that reconstruction runs. The caller should prefer rows that
    have real levels and treat level-less rows as candidates needing reconstruction.
    """
    m = cfg.get("btm.object_mapping") or {}
    df = pd.read_csv(objects_csv)
    if symbol is None and len(df):
        symbol = str(df["symbol"].iloc[0])
    by_name = {r["name"]: r for _, r in df.iterrows()}

    # latest signal levels
    def price1(name):
        r = by_name.get(name)
        return float(r["price1"]) if r is not None and pd.notna(r["price1"]) else None

    ep = price1(m.get("entry", "level_ep"))
    sl = price1(m.get("sl", "level_sl"))
    tp_prefix = m.get("tp_prefix", "level_tp")
    tps = []
    k = 1
    while True:
        r = by_name.get(f"{tp_prefix}{k}")
        if r is None or pd.isna(r["price1"]):
            break
        tps.append(float(r["price1"]))
        k += 1

    hist_pre = m.get("hist_arrow_prefix", "l4_hist_")
    sigs: list[Signal] = []
    latest_time = None
    ep_row = by_name.get(m.get("entry", "level_ep"))
    if ep_row is not None and pd.notna(ep_row["time1"]):
        latest_time = pd.to_datetime(ep_row["time1"])

    for name, r in by_name.items():
        if not name.startswith(hist_pre) or name.endswith(m.get("hist_score_suffix", "_score")):
            continue
        t = pd.to_datetime(name[len(hist_pre):], format="%Y.%m.%d %H:%M:%S", errors="coerce")
        if pd.isna(t):
            t = pd.to_datetime(r["time1"], errors="coerce")
        sc = _parse_score_text(by_name.get(f"{name}{m.get('hist_score_suffix', '_score')}", {}).get("text", ""))
        direction = sc[0] if sc else None
        score = sc[1] if sc else None
        is_latest = latest_time is not None and t == latest_time
        sigs.append(Signal(
            id=f"{symbol}_{t:%Y%m%d-%H%M}", symbol=symbol, direction=direction or "BUY",
            signal_time=t, entry=ep if is_latest else float("nan"),
            sl=sl if is_latest else float("nan"),
            tps=tps if is_latest else [], score=score, source="objects", arrow_time=t,
            bar_method="as_given",
        ))
    return sorted(sigs, key=lambda s: s.signal_time)
