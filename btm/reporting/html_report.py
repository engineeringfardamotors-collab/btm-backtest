"""HTML report: strategy comparison, equity curves (R), conditional tables, filters."""
from __future__ import annotations

import base64
import io
from html import escape
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
from jinja2 import Environment  # noqa: E402
from markupsafe import Markup  # noqa: E402

from btm.signals.validator import ACCEPTED  # noqa: E402

# The template is a constant in this file. Autoescape is on for every variable, so
# signal text (symbols, ids, ranges) can never be interpreted as HTML.
TEMPLATE = Environment(autoescape=True).from_string("""<!doctype html><html><head><meta charset="utf-8"><title>BTM backtest</title>
<style>body{font-family:system-ui,Segoe UI,sans-serif;margin:24px;color:#222}
table{border-collapse:collapse;font-size:12px;margin:8px 0 24px}
td,th{border:1px solid #ccc;padding:3px 6px;text-align:right}th{background:#f2f2f2}
.meta{color:#666;font-size:12px}</style></head><body>
<h1>BTM Ichimoku backtest</h1>
<p class="meta">run {{ meta.run_id }} · config {{ meta.config_hash }} · data {{ meta.data_range }} · signals {{ meta.n_signals }}</p>
<h2>Strategy comparison (accepted signals)</h2>{{ comparison }}
<h2>Equity curves (R)</h2>{% for m, img in curves.items() %}<h3>{{ m }}</h3><img src="data:image/png;base64,{{ img }}">{% endfor %}
<h2>Main table</h2>{{ main }}
<h2>Filtered / rejected signals</h2>{{ filtered }}
<h2>What filters saved or cost (BASE)</h2>{{ filter_value }}
<h2>Conditional analysis (BASE, indicator mode)</h2>{{ conditional }}
<h2>In-sample vs out-of-sample</h2>{{ is_oos }}
<h2>Walk-forward folds</h2>{{ walk_forward }}
{{ cards }}
</body></html>""")


def _fmt(df: pd.DataFrame) -> str:
    if df is None or df.empty:
        return "<p>(empty)</p>"
    return df.to_html(index=False, float_format=lambda v: f"{v:.3f}", na_rep="")


def equity_png(sims: pd.DataFrame, mode: str) -> str:
    acc = sims[(sims["status"] == ACCEPTED) & (sims["mode"] == mode)].sort_values("signal_time")
    fig, ax = plt.subplots(figsize=(10, 4))
    for strat, g in acc.groupby("strategy", sort=False):
        ax.plot(range(1, len(g) + 1), g["result_r"].cumsum().to_numpy(), label=strat)
    ax.set_xlabel("trade #"); ax.set_ylabel("cumulative R"); ax.grid(alpha=.3)
    ax.legend(fontsize=7, ncol=3)
    buf = io.BytesIO()
    fig.tight_layout(); fig.savefig(buf, format="png", dpi=90); plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode()


def write_report(path: str | Path, meta: dict, tables: dict[str, pd.DataFrame], modes: list[str],
                 cards: list | None = None) -> Path:
    sims = tables.get("simulations", pd.DataFrame())
    curves = {m: equity_png(sims, m) for m in modes} if not sims.empty else {}
    card_html = ""
    if cards:
        base = Path(path).parent
        imgs = []
        for c in cards:
            try:
                rel = Path(c).relative_to(base).as_posix()
            except ValueError:
                rel = Path(c).as_posix()
            imgs.append(f'<figure><img src="{escape(rel, quote=True)}" style="width:100%;max-width:1300px">'
                        f'<figcaption>{escape(Path(c).stem)}</figcaption></figure>')
        card_html = "<h2>Signal cards</h2>" + "\n".join(imgs)
    # Tables and chart images are HTML built here; every plain text value is escaped by the template.
    html = TEMPLATE.render(
        meta=meta, curves=curves, cards=Markup(card_html),
        comparison=Markup(_fmt(tables.get("strategy_comparison"))),
        main=Markup(_fmt(tables.get("main_table"))),
        filtered=Markup(_fmt(tables.get("filtered_table"))),
        filter_value=Markup(_fmt(tables.get("filter_value"))),
        conditional=Markup(_fmt(tables.get("conditional"))),
        is_oos=Markup(_fmt(tables.get("is_oos"))), walk_forward=Markup(_fmt(tables.get("walk_forward"))),
    )
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    return path
