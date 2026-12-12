"""CLI: python -m btm.cli run --signals signals.csv [--config ...] [--data-dir ...]"""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

import pandas as pd

from btm.analytics.conditional import all_breakdowns
from btm.analytics.walkforward import all_fold_reports, is_oos_split
from btm.config import load_config
from btm.data.loaders import load_sessions, load_symbol_specs
from btm.data.market import load_market
from btm.pipeline import run
from btm.reporting.html_report import write_report
from btm.reporting.signal_card import card_for_signal
from btm.reporting.tables import filter_value, filtered_table, main_table, strategy_comparison
from btm.signals.loader import load_harvest_csv, load_signals_csv
from btm.storage.db import export_tables, save_run


def _load_signals(path, cfg):
    """Dispatch on file origin: harvest_*.csv (SignalHarvester) vs a plain signal CSV."""
    name = Path(path).name.lower()
    if name.startswith("harvest_") or "harvest" in name:
        return load_harvest_csv(path, cfg)
    return load_signals_csv(path, cfg)


def _as_list(v) -> list:
    """`tps` is a real list in memory but whatever the storage layer kept in a CSV."""
    if isinstance(v, list):
        return v
    if isinstance(v, str):
        try:
            import json
            out = json.loads(v)
            return out if isinstance(out, list) else []
        except ValueError:
            return []
    return []


def _write_mql_export(signals: pd.DataFrame, cfg, mql_dir: str | None) -> None:
    """Write MQL5/Files/btm/signals_export.csv for Annotator.mq5 (server-time strings)."""
    if not mql_dir:
        return
    exp = signals.copy()
    fmt = "%Y.%m.%d %H:%M"
    exp["signal_time"] = pd.to_datetime(exp["signal_time"], errors="coerce").dt.strftime(fmt)
    for c in ("ev_A1_time", "ev_B5_time", "ev_TK_time"):
        if c in exp:
            exp[c] = pd.to_datetime(exp[c], errors="coerce").dt.strftime(fmt)
    n_max = cfg.get("btm.n_tp_max", 10)
    lists = exp["tps"].apply(_as_list) if "tps" in exp else None
    for n in range(1, n_max + 1):
        if lists is not None:
            exp[f"tp{n}"] = lists.apply(lambda v, n=n: v[n - 1] if len(v) >= n else None)
    cols = [c for c in ("id", "symbol", "direction", "signal_time", "entry", "sl",
                        "ev_A1_time", "ev_B5_time", "ev_TK_time") if c in exp]
    cols += [f"tp{n}" for n in range(1, n_max + 1) if f"tp{n}" in exp]
    p = Path(mql_dir) / "signals_export.csv"
    p.parent.mkdir(parents=True, exist_ok=True)
    exp[cols].to_csv(p, index=False, float_format="%.5f")
    print(f"Annotator input -> {p}")


def cmd_run(args) -> None:
    cfg = load_config(args.config)
    data_dir = Path(args.data_dir) if args.data_dir else cfg.path("run.data_dir")
    out_dir = Path(args.out) if args.out else cfg.path("run.output_dir")
    signals = _load_signals(args.signals, cfg)
    specs = load_symbol_specs(data_dir)
    sessions = load_sessions(data_dir)
    markets = {}
    for sym in sorted({s.symbol for s in signals}):
        m = load_market(data_dir, sym, cfg, specs)
        if m is None:
            print(f"WARNING: no M5 data for {sym} in {data_dir}")
        else:
            markets[sym] = m
    tables = run(signals, markets, cfg, sessions)
    sims = tables["simulations"]
    tables["main_table"] = main_table(tables["signals"], sims)
    tables["filtered_table"] = filtered_table(tables["signals"], sims)
    tables["strategy_comparison"] = strategy_comparison(sims)
    tables["filter_value"] = filter_value(sims)
    tables["walk_forward"] = all_fold_reports(sims, cfg)
    tables["is_oos"] = is_oos_split(sims, cfg)
    if not sims.empty:
        base = sims[(sims["strategy"] == "BASE") & (sims["mode"] == "indicator")][["id", "result_r"]]
        joined = tables["signals"].merge(base, on="id")
        joined = joined[joined["status"] == "ACCEPTED"]
        tables["conditional"] = all_breakdowns(joined, "result_r", cfg)
    rng = [str(m.m5.index[0]) + " .. " + str(m.m5.index[-1]) for m in markets.values()]
    meta = {"run_id": datetime.now().strftime("%Y%m%d-%H%M%S"), "config_hash": cfg.hash,
            "data_range": "; ".join(sorted(set(rng)))[:500], "n_signals": len(signals),
            "signals_file": str(args.signals)}
    save_run(out_dir / "results.sqlite" if args.out else cfg.path("run.db_path"), meta, tables)
    export_tables(out_dir, tables)

    cards = []
    if not args.no_cards:
        by_id = tables["signals"].set_index("id")
        for sig in signals:
            mkt, row = markets.get(sig.symbol), by_id.loc[sig.id] if sig.id in by_id.index else None
            if mkt is None or row is None:
                continue
            try:
                cards.append(card_for_signal(out_dir, sig, mkt, row.to_dict(), cfg, sims))
            except Exception as e:  # a bad card must not lose the run
                print(f"card skipped for {sig.id}: {e}")
        print(f"cards: {len(cards)} written to {out_dir / 'cards'}")

    if not args.no_mql_export and not tables["signals"].empty:
        _write_mql_export(tables["signals"], cfg, args.mql_dir)

    rp = write_report(out_dir / "report.html", meta, tables, cfg.get("sim.modes", ["indicator"]),
                      cards=cards)
    print(f"run {meta['run_id']} config {meta['config_hash']} -> {rp}")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="btm")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="validate + simulate signals and write report")
    r.add_argument("--signals", required=True)
    r.add_argument("--config")
    r.add_argument("--data-dir")
    r.add_argument("--out")
    r.add_argument("--no-cards", action="store_true", help="skip per-signal chart cards")
    r.add_argument("--mql-dir", help="write signals_export.csv here for Annotator.mq5")
    r.add_argument("--no-mql-export", action="store_true")
    r.set_defaults(func=cmd_run)
    args = ap.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
