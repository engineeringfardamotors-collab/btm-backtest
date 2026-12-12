"""Per-signal chart card (Section 11.4): M5 panel with entry/SL/TPs, Ichimoku,
obstacles and A1/B5/TK markers, plus an M15 context strip."""
from __future__ import annotations

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.patches as mpatches  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from btm.data.market import Market  # noqa: E402
from btm.signals.loader import Signal  # noqa: E402
from btm.structure.swings import known_pivots  # noqa: E402

LOOKBACK = 180
FORWARD = 120


def _cloud(ax, df, idx):
    x = np.arange(len(idx))
    a, b = df["span_a_cur"].to_numpy()[idx], df["span_b_cur"].to_numpy()[idx]
    top, bot = np.fmax(a, b), np.fmin(a, b)
    ok = ~(np.isnan(top) | np.isnan(bot))
    if ok.sum() > 1:
        ax.fill_between(x, top, bot, where=ok, color="#9fd3c7", alpha=0.35, lw=0, label="cloud")
    ax.plot(x, a, color="#2e8b57", lw=0.9, label="SpanA")
    ax.plot(x, b, color="#b22222", lw=0.9, label="SpanB")


def signal_card(path: str | Path, sig: Signal, mkt: Market, analysis: dict, cfg,
                simulation: dict | None = None) -> Path:
    t0 = mkt.pos(sig.signal_time)
    lo, hi = max(0, t0 - LOOKBACK), min(len(mkt.m5) - 1, t0 + FORWARD)
    idx = np.arange(lo, hi + 1)
    m5 = mkt.m5.iloc[lo:hi + 1]
    x = np.arange(len(idx))
    p0 = t0 - lo

    fig = plt.figure(figsize=(15, 9))
    gs = fig.add_gridspec(3, 2, height_ratios=[3, 1, 1], hspace=0.28, wspace=0.15)
    ax = fig.add_subplot(gs[0, :])

    w = 0.6
    for i, (_, r) in enumerate(m5.iterrows()):
        up = r["close"] >= r["open"]
        ax.vlines(i, r["low"], r["high"], color="#2f2f2f" if up else "#2f2f2f", lw=0.7)
        ax.add_patch(mpatches.Rectangle((i - w / 2, min(r["open"], r["close"])), w,
                                        max(abs(r["close"] - r["open"]), mkt.point * 0.6),
                                        facecolor="#ffffff" if up else "#2f2f2f",
                                        edgecolor="#2f2f2f", lw=0.6))
    _cloud(ax, m5, np.arange(len(m5)))
    ax.plot(x, m5["tenkan"].to_numpy(), color="#1f77b4", lw=1.1, label="Tenkan")
    ax.plot(x, m5["kijun"].to_numpy(), color="#d62728", lw=1.1, label="Kijun")

    ax.axhline(sig.entry, color="#32768f", lw=1.8, label=f"entry {sig.entry:g}")
    ax.axhline(sig.sl, color="#ff0000", lw=1.8, ls="--", label=f"SL {sig.sl:g}")
    for n, tp in enumerate(sig.tps, start=1):
        ax.axhline(tp, color="#00a000", lw=0.9, alpha=0.75 if n == 1 else 0.45)
        ax.text(x[-1], tp, f" TP{n}", va="center", fontsize=7, color="#006400")
    ax.axvline(p0, color="#333333", lw=1.0, ls=":", label="signal bar")

    # obstacles between entry and TP1 (confirmed swings only). signal_row flattens
    # these to path_<kind>_obstacle_<field>, so read the flat keys.
    for kind in ("path_major", "path_normal"):
        t = (analysis or {}).get(f"{kind}_obstacle_time")
        p = (analysis or {}).get(f"{kind}_obstacle_price")
        if t is None or p is None or pd.isna(t) or pd.isna(p):
            continue
        pos = mkt.m5.index.get_indexer([pd.Timestamp(t)])[0]
        if lo <= pos <= hi:
            ax.scatter([pos - lo], [p], marker="v" if sig.direction == "SELL" else "^",
                       s=110, color="#ff8c00", zorder=6, label=f"obstacle {kind}")
            ax.annotate(f"{kind} {(sig.entry - p) * sig.sign / sig.R:.2f}R",
                        (pos - lo, p), xytext=(6, 0), textcoords="offset points",
                        fontsize=7, color="#b35c00", va="center")
            break

    # event markers: A1, B5, TK
    for code, colour in (("A1", "#8a2be2"), ("B5", "#ff4500"), ("TK", "#111111")):
        ev = (analysis or {}).get(f"ev_{code}_time")
        if ev is None or pd.isna(ev):
            continue
        pos = mkt.m5.index.get_indexer([pd.Timestamp(ev)])[0]
        if lo <= pos <= hi:
            i = pos - lo
            ax.annotate(code, (i, m5["low"].iloc[i]), xytext=(0, -16),
                        textcoords="offset points", ha="center", fontsize=8, color=colour,
                        arrowprops=dict(arrowstyle="-|>", color=colour, lw=1.2))

    status = (analysis or {}).get("status", "?")
    ax.set_title(f"{sig.id}  {sig.symbol} {sig.direction}  score={sig.score}  "
                 f"R={sig.R:.4g}  status={status}", fontsize=11)
    ax.legend(fontsize=7, ncol=4, loc="upper left")
    ax.grid(alpha=0.2)

    # M15 context
    ax2 = fig.add_subplot(gs[1, :])
    dt15 = sig.decision_time(cfg.get("time.base_tf_minutes", 5))
    pos15 = mkt.m15.index.searchsorted(dt15)
    l15, h15 = max(0, pos15 - 60), min(len(mkt.m15), pos15 + 40)
    part = mkt.m15.iloc[l15:h15]
    if len(part):
        ax2.plot(np.arange(len(part)), part["close"].to_numpy(), color="#333", lw=1.0, label="M15 close")
        ax2.plot(np.arange(len(part)), part["tenkan"].to_numpy(), lw=0.8, color="#1f77b4")
        ax2.plot(np.arange(len(part)), part["kijun"].to_numpy(), lw=0.8, color="#d62728")
        ax2.axvline(pos15 - l15, color="#333", ls=":", lw=1.0)
        ax2.set_title(f"M15 context  (mtf last_closed={analysis.get('mtf_last_closed')} "
                      f"forming={analysis.get('mtf_forming')})", fontsize=9)
        ax2.grid(alpha=0.2)

    # summary panel
    ax3 = fig.add_subplot(gs[2, :])
    ax3.axis("off")
    lines = [
        f"gate: {analysis.get('gate_status')}  failed={analysis.get('gate_failed') or '-'}",
        f"risk={analysis.get('risk_pct', float('nan')):.3f}%  spread/risk={analysis.get('spread_pct_of_risk', float('nan')):.1f}%",
        f"path major pass={analysis.get('path_major_pass')} nearest={analysis.get('path_major_nearest_r')}  "
        f"normal pass={analysis.get('path_normal_pass')}",
        f"chikou free={analysis.get('chikou_free_pass')} clearance={analysis.get('chikou_free_clearance_r')}",
        f"ro: R@23:30={analysis.get('ro_r_at_2330')} max_before={analysis.get('ro_max_r_before_2330')} "
        f"max_after={analysis.get('ro_max_after_rollover')}",
        f"events: A1={analysis.get('ev_A1_r')} B5={analysis.get('ev_B5_r')} TK={analysis.get('ev_TK_r')} "
        f"({analysis.get('ev_TK_cloud')})",
    ]
    if simulation:
        lines.append(f"sim {simulation.get('strategy')}/{simulation.get('mode')}: "
                     f"{simulation.get('exit_reason')} @ {simulation.get('exit_time')} "
                     f"result={simulation.get('result_r')}R  MFE={simulation.get('mfe_r')}R")
    ax3.text(0.01, 0.95, "\n".join(lines), va="top", family="monospace", fontsize=9)

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=105, bbox_inches="tight")
    plt.close(fig)
    return path


def card_for_signal(out_dir: str | Path, sig: Signal, mkt: Market, analysis: dict, cfg,
                    simulations: pd.DataFrame | None = None, strategy: str = "BASE",
                    mode: str = "indicator") -> Path:
    sim = None
    if simulations is not None and not simulations.empty:
        s = simulations[(simulations["id"] == sig.id) & (simulations["strategy"] == strategy)
                        & (simulations["mode"] == mode)]
        if len(s):
            sim = s.iloc[0].to_dict()
    return signal_card(Path(out_dir) / "cards" / f"{sig.id}.png", sig, mkt, analysis, cfg, sim)