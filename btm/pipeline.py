"""End-to-end run: signals -> validation/features/filters -> simulations -> tables."""
from __future__ import annotations

from dataclasses import replace

import pandas as pd

from btm.data.market import Market
from btm.exits.policies import rule_arrays
from btm.features.context import context_features
from btm.features.recording_checks import recording_checks
from btm.filters.cluster import FILTERED_CLUSTER, cluster_signals
from btm.filters.rollover import FILTERED_ROLLOVER, rollover_filter
from btm.signals.loader import Signal
from btm.signals.resolve import resolve_signal_bar
from btm.signals.validator import ACCEPTED, validate
from btm.sim.engine import simulate
from btm.sim.events import rollover_state, scan_events
from btm.sim.intrabar import price_path


def signal_row(sig: Signal, mkt: Market, cfg, session_windows) -> dict:
    """All per-signal analysis (no simulation) flattened into one row."""
    D = cfg["ichimoku"]["displacement"]
    t = mkt.pos(sig.signal_time)
    spread = float(mkt.m5["spread_price"].iloc[t])
    v = validate(sig, mkt, D)
    rc = recording_checks(sig, mkt, cfg)
    ctx = context_features(sig, mkt, cfg)
    ro = rollover_filter(sig, cfg, session_windows)
    row = {
        "id": sig.id, "symbol": sig.symbol, "direction": sig.direction,
        "signal_time": sig.signal_time, "decision_time": sig.decision_time(cfg.get("time.base_tf_minutes", 5)),
        "label_time": sig.label_time, "arrow_time": sig.arrow_time, "bar_method": sig.bar_method,
        "entry": sig.entry, "sl": sig.sl, "R": sig.R,
        "tps": sig.tps, "risk_pct": sig.R / sig.entry * 100,
        "spread_at_entry": spread, "spread_pct_of_risk": spread / sig.R * 100,
        "gate_status": v["gate_status"], "gate_failed": ",".join(v["failed"]), "gate_n_pass": v["n_pass"],
        "tenkan": v["tenkan"], "kijun": v["kijun"], "span_a_cur": v["span_a_cur"], "span_b_cur": v["span_b_cur"],
        "chikou_ref_time": v["chikou_ref_time"],
        "rollover_filtered": ro["filtered"], "rollover_window": ro["window"],
        "mtf_last_closed": rc["mtf"]["last_closed"]["status"], "mtf_forming": rc["mtf"]["forming"]["status"],
        "mtf_detail": rc["mtf"],
        "path_major_pass": rc["path_major"]["pass"], "path_major_nearest_r": rc["path_major"]["nearest_obstacle_r"],
        "path_major_count": rc["path_major"]["obstacle_count"],
        "path_major_obstacle_time": rc["path_major"]["nearest_obstacle_time"],
        "path_major_obstacle_price": rc["path_major"]["nearest_obstacle_price"],
        "path_normal_pass": rc["path_normal"]["pass"], "path_normal_nearest_r": rc["path_normal"]["nearest_obstacle_r"],
        "path_normal_obstacle_time": rc["path_normal"]["nearest_obstacle_time"],
        "path_normal_obstacle_price": rc["path_normal"]["nearest_obstacle_price"],
        "chikou_free_pass": rc["chikou_free"]["pass"], "chikou_free_clearance_r": rc["chikou_free"]["clearance_r"],
    }
    for c, d in v["conditions"].items():
        row[f"{c}_pass"] = d["pass"]
        row[f"{c}_margin"] = d["margin"]
        row[f"{c}_margin_r"] = d["margin_r"]
    row.update(ctx)
    row["btm_score"] = sig.score
    return row


def final_status(row: dict, cluster: dict | None) -> str:
    if row["gate_status"] != ACCEPTED:
        return row["gate_status"]
    if row["rollover_filtered"]:
        return FILTERED_ROLLOVER
    if cluster and cluster["filtered"]:
        return FILTERED_CLUSTER
    return ACCEPTED


def run(signals: list[Signal], markets: dict[str, Market], cfg, session_windows=None) -> dict[str, pd.DataFrame]:
    rows, events, sims = [], [], []
    usable = []
    for sig in signals:
        mkt = markets.get(sig.symbol)
        if mkt is not None and sig.bar_method == "as_given":
            res = resolve_signal_bar(sig, sig.arrow_time if sig.arrow_time is not None else sig.signal_time,
                                     sig.label_time, mkt, cfg)
            sig = replace(sig, signal_time=res["time"], bar_method=res["method"])
        if mkt is None or sig.signal_time not in mkt.m5.index:
            rows.append({"id": sig.id, "symbol": sig.symbol, "signal_time": sig.signal_time,
                         "status": "NO_DATA"})
            continue
        r = signal_row(sig, mkt, cfg, session_windows)
        ev = scan_events(sig, mkt, cfg)
        r.update({f"ro_{k}": v for k, v in rollover_state(sig, mkt, cfg, cfg.rollover_window(sig.symbol, session_windows)).items()})
        r["baseline_sl_time"] = ev.pop("_baseline_sl_time")
        r["tp1_time"] = ev.pop("_tp1_time")
        for code, e in ev.items():
            events.append({"id": sig.id, "event": code, **e})
            r[f"ev_{code}_time"] = e["time"]
            r[f"ev_{code}_r"] = e["r_at_close"]
            r[f"ev_{code}_before_sl"] = e["before_sl"]
            if code == "TK":
                r["ev_TK_cloud"] = e.get("cloud_location")
        rows.append(r)
        usable.append((sig, mkt, r))

    # cluster only among signals that passed gate + rollover
    eligible = [s for s, _, r in usable if r["gate_status"] == ACCEPTED and not r["rollover_filtered"]]
    clusters = cluster_signals(eligible, cfg)
    for sig, mkt, r in usable:
        c = clusters.get(sig.id)
        r["cluster_id"] = c["cluster_id"] if c else None
        r["cluster_leader_id"] = c["cluster_leader_id"] if c else None
        r["status"] = final_status(r, c)
        path = price_path(mkt, cfg, sig.signal_time, strict=False)
        rules = rule_arrays(sig, mkt, cfg)
        for name, codes in cfg.strategies.items():
            for mode in cfg.get("sim.modes", ["indicator", "realistic"]):
                t = simulate(sig, mkt, cfg, codes, mode=mode, strategy=name, path=path, rules=rules)
                sims.append({"id": sig.id, "symbol": sig.symbol, "signal_time": sig.signal_time,
                             "status": r["status"], **{k: v for k, v in t.__dict__.items() if k != "signal_id"}})

    signals_df = pd.DataFrame(rows)
    sims_df = pd.DataFrame(sims)
    return {"signals": signals_df, "simulations": sims_df, "events": pd.DataFrame(events)}
