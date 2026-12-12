"""Point-in-time MT5 review cards. Market bars are indexed by broker open time."""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import numpy as np
import pandas as pd
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.collections import LineCollection, PolyCollection
from matplotlib.figure import Figure
from PIL import Image

from btm.data.loaders import OHLC_COLS
from btm.review.evaluator import _htf_frames, snapshot as evaluate_snapshot
from btm.indicators.ichimoku import from_config as ichimoku

INK = '#203245'
MUTED = '#536779'
GRID = '#dce4ea'
PAPER = '#f5f8fa'
COLORS = {'Tenkan': '#0064a8', 'Kijun': '#b54028', 'Chikou': '#7b46a0',
          'Span A': '#32825a', 'Span B': '#b07820'}
MARKERS = {'Signal': '#285ac1', 'Decision': '#ae415c', 'Ref': '#7b46a0'}


def _time(value):
    return None if value is None or pd.isna(value) else pd.Timestamp(value)


def _stamp(value):
    return value.strftime('%Y-%m-%d %H:%M:%S') if value is not None else 'unavailable'


def _number(value):
    if value is None or pd.isna(value):
        return '-'
    return np.format_float_positional(float(value), precision=7, trim='-')


def _history(market, cutoff, cfg):
    """Drop unfinished bars and *all* cached indicators before any calculation."""
    tf = int(getattr(market, 'base_minutes', cfg.get('time.base_tf_minutes', 5)))
    end = market.m5.index.searchsorted(cutoff - pd.Timedelta(minutes=tf), side='right')
    m5 = market.m5.iloc[:end][OHLC_COLS]
    if m5.empty:
        return m5, m5.copy()
    # Use the evaluator's native completed M15 bars and partial M5 prefix. This
    # also preserves incomplete historical buckets as NaN in the M5 fallback.
    closed, forming, _ = _htf_frames(market, m5.index[-1], cfg)
    minutes = cfg.get('recording.mtf.tf_minutes', 15)
    current = cutoff.floor(f'{minutes}min')
    return m5, pd.concat([closed, forming.loc[forming.index >= current]])


def _candles(ax, x, frame):
    o, h, low, c = frame[OHLC_COLS].to_numpy().T
    colors = np.where(c >= o, '#187b72', '#364458')
    ax.add_collection(LineCollection(np.stack([np.c_[x, low], np.c_[x, h]], axis=1),
                                     colors=colors, linewidths=.8, zorder=3))
    vertices = np.stack([np.c_[x-.30, o], np.c_[x-.30, c],
                         np.c_[x+.30, c], np.c_[x+.30, o]], axis=1)
    ax.add_collection(PolyCollection(vertices, facecolors=colors, edgecolors=colors,
                                     linewidths=.7, zorder=3))


def _chart(ax, history, cfg, *, count, markers=None, levels=()):
    """Project by bar ordinal. Future slots never borrow real future timestamps."""
    ax.set_facecolor('white')
    ax.tick_params(colors=MUTED, labelsize=8, length=0, pad=3)
    ax.grid(axis='y', color=GRID, linewidth=.55)
    ax.ticklabel_format(axis='y', useOffset=False, style='plain')
    for edge in ax.spines.values():
        edge.set_color(GRID)
    if history.empty:
        ax.text(.5, .5, 'No completed price bars', ha='center', transform=ax.transAxes)
        ax.set_xticks([])
        ax.set_yticks([])
        return

    d = cfg['ichimoku']['displacement']
    last = len(history) - 1
    first = max(0, last - max(count - 1, d + 4))
    # Include the full indicator warmup and the displaced cloud's source bars.
    warmup = max(cfg['ichimoku'][k] for k in ('tenkan', 'kijun', 'senkou_b'))
    start = max(0, first - d - warmup)
    bars = history.iloc[start:]
    lines = ichimoku(bars, cfg)
    x = np.arange(start, last + 1)
    visible = x >= first
    _candles(ax, x[visible], bars.loc[visible])
    for key in ('Tenkan', 'Kijun'):
        ax.plot(x[visible], lines[key.lower()].to_numpy()[visible], color=COLORS[key], lw=1.1)
    lag = x - d >= first
    ax.plot(x[lag] - d, bars.close.to_numpy()[lag], color=COLORS['Chikou'], lw=1, ls='-.')
    lead = x + d >= first
    slots = x[lead] + d
    a = lines.span_a_raw.to_numpy()[lead]
    b = lines.span_b_raw.to_numpy()[lead]
    ax.fill_between(slots, a, b, color='#b6caba', alpha=.52, lw=0)
    ax.plot(slots, a, color=COLORS['Span A'], lw=1)
    ax.plot(slots, b, color=COLORS['Span B'], lw=1, ls='--')
    ax.axvspan(last + .5, last + d + .5, color='#ecf0f3', alpha=.52, zorder=0)
    for name, pos in (markers or {}).items():
        if pos is not None and first <= pos <= last + 1:
            ax.axvline(pos, color=MARKERS[name], ls=':' if name != 'Decision' else '--', lw=1.5)
            if name == 'Ref':
                ax.scatter([pos], [history.high.iloc[pos]], marker='v', color=MARKERS[name], s=22, zorder=5)
    # Archive targets can be tens of R away. Bound the viewport by visible
    # candles, then list out-of-range levels numerically in the evidence panel.
    low, high = history.low.iloc[first:].min(), history.high.iloc[first:].max()
    if np.isfinite(low) and np.isfinite(high):
        pad = max((high-low) * .12, abs(high) * .00005, 1e-9)
        ax.set_ylim(low-pad, high+pad)
    ymin, ymax = ax.get_ylim()
    for name, price in levels:
        if ymin <= price <= ymax:
            color = '#a63a34' if name == 'SL' else '#227364' if name.startswith('TP') else '#335d8b'
            ax.axhline(price, color=color, lw=.8, ls='--', alpha=.85)
    ticks = np.unique(np.linspace(first, last, 4, dtype=int))
    labels = [history.index[i].strftime('%H:%M') for i in ticks]
    if d > 0:
        ticks = np.append(ticks, last + d)
        labels.append(f'+{d} bars')
    ax.set_xticks(ticks, labels)
    ax.set_xlim(first - 1, last + d + 1)
    ax.autoscale_view(scalex=False)
    ax.margins(y=.09)


def _status(record):
    if isinstance(record, str):
        return record
    if not record:
        return 'unknown'
    if record.get('status'):
        return record['status']
    passed = record.get('pass')
    return 'unknown' if passed is None else 'PASS' if passed else 'FAIL'


def _label(fig, x, y, text, size=9, color=INK, *, bold=False, mono=False):
    artist = fig.text(x, y, text, va='top', fontsize=size, color=color,
                      family='DejaVu Sans Mono' if mono else 'DejaVu Sans',
                      fontweight='bold' if bold else 'normal', parse_math=False)
    # Price precision varies by instrument. Fit exceptionally wide rows using
    # the actual font metrics for the fixed MT5 viewport.
    width = artist.get_window_extent(fig.canvas.get_renderer()).width
    available = fig.bbox.width * (.987 - x)
    if width > available:
        artist.set_fontsize(size * available / width)
    return artist


def _legend(fig):
    x = .069
    for label, color in COLORS.items():
        _label(fig, x, .519, label, size=8.3, color=color, bold=True)
        x += .070
    _label(fig, .43, .519, 'Shading = cloud', size=8.3, color=MUTED)
    for label, x in [('Signal', .069), ('Decision', .144), ('Ref', .241)]:
        _label(fig, x, .487, label, size=8.3, color=MARKERS[label], bold=True)
    _label(fig, .305, .487, 'Ref = Chikou comparison candle', size=8.3, color=MUTED)


def _marks(history, case, snap, cutoff, displacement):
    signal = _time(case.get('signal_bar_open'))
    decision = _time(snap.get('decision_time'))
    bar = _time(snap.get('bar_open'))
    marks = {}
    if signal in history.index:
        marks['Signal'] = int(history.index.get_loc(signal))
    if decision is not None and decision <= cutoff:
        marks['Decision'] = int(history.index.searchsorted(decision))
    if bar in history.index:
        pos = int(history.index.get_loc(bar)) - displacement
        if pos >= 0:
            marks['Ref'] = pos
    return marks


def _observed_levels(snapshot):
    """Use the evaluator's as-of observation, never final/revised case levels."""
    observed = snapshot.get('levels') or {}
    prices = []
    for name in ('entry', 'sl'):
        value = observed.get(name)
        if value is not None and pd.notna(value):
            prices.append((name.upper(), float(value)))
    for n, value in (observed.get('tps') or {}).items():
        if value is not None and pd.notna(value):
            prices.append((f'TP{n}', float(value)))
    return prices


def _gate_panel(fig, snap, cutoff, levels, ylim):
    x = .606
    _label(fig, x, .885, 'CORE GATE', bold=True, color=MUTED)
    _label(fig, .723, .885, str(snap.get('core_status') or 'Unavailable'), bold=True)
    sell = snap.get('direction') == 'SELL'
    operands = [('C1', 'Close / cloud floor' if sell else 'Close / cloud top'),
                ('C2', 'Tenkan / Kijun'), ('C3', 'Close / ref low' if sell else 'Close / ref high'),
                ('C4', 'Span A / B (raw)')]
    for i, (key, role) in enumerate(operands):
        cond = (snap.get('conditions') or {}).get(key) or {}
        y = .837 - .076*i
        ref = _time(cond.get('reference_time'))
        ref_time = ref.strftime('%m-%d %H:%M') if ref is not None and ref <= cutoff else '-'
        _label(fig, x, y, f'{key}   {role}', bold=True)
        _label(fig, .795, y, f'ref {ref_time}', size=8.3, color=MUTED)
        _label(fig, .935, y, _status(cond), size=7.8, color=MUTED)
        op = cond.get('comparator') or '?'
        expr = f"{_number(cond.get('lhs'))} {op} {_number(cond.get('rhs'))}"
        mr = cond.get('margin_r')
        relative = f'{mr:.3g}R' if mr is not None else '-'
        margin = f"{_number(cond.get('margin'))} ({relative})"
        _label(fig, x, y-.030, f'{expr}   margin {margin}', size=8.5)

    _label(fig, x, .516, 'CONTEXT CHECKS', bold=True, color=MUTED)
    _label(fig, .785, .516, 'Forming / path = info only', size=8, color=MUTED)
    mtf = snap.get('mtf') or {}
    for i, name in enumerate(('last_closed', 'forming')):
        row = mtf.get(name) or {}
        dt = _time(row.get('bar_time'))
        when = dt.strftime('%H:%M') if dt is not None and dt <= cutoff else '-'
        _label(fig, x, .473-i*.034,
               f"M15 {name.replace('_', ' ')}  {when}    {_status(row)}    "
               f"C1 {_status(row.get('C1'))}   C2 {_status(row.get('C2'))}", size=8.6)
    for i, key in enumerate(('path_major', 'path_normal', 'chikou_free')):
        row = snap.get(key) or {}
        value = row.get('clearance_r') if key == 'chikou_free' else row.get('nearest_obstacle_r')
        field = 'clearance' if key == 'chikou_free' else 'nearest'
        _label(fig, x, .398-i*.030,
               f"{key.replace('_', ' ').title()}    {_status(row)}    {field} {_number(value)}R", size=8.6)
    spread = snap.get('spread')
    if isinstance(spread, Mapping):
        spread = spread.get('price', spread.get('spread_price'))
    _label(fig, x, .301, f"Spread  {_number(spread)}     Opposite M15  {_status(snap.get('opposite_m15'))}", size=8.6)
    context = snap.get('context') or {}
    _label(fig, x, .275, f"M15 travel  {_number(context.get('m15_trend_travel'))}    "
           f"TK gap  {_number(context.get('tk_gap_r'))}R    {_status(snap.get('rollover'))} rollover", size=8.2)
    _label(fig, x, .250, 'OBSERVED LEVELS', bold=True, color=MUTED)
    _label(fig, .784, .250, '↑ / ↓ outside price scale', size=8, color=MUTED)
    words = [f"{key} {_number(price)}{'↑' if price > ylim[1] else '↓' if price < ylim[0] else ''}"
             for key, price in levels]
    lines = ['    '.join(words[i:i+3]) for i in range(0, len(words), 3)]
    _label(fig, x, .211, '\n'.join(lines) or 'No levels observed by cutoff', size=8.5)


def _outcome_panel(fig, outcome, mode, policy):
    x = .606
    row = ((outcome.get('policies') or {}).get(mode) or {}).get(policy) or {}
    path = outcome.get('market_path') or {}
    ex = outcome.get('excursions') or {}
    _label(fig, x, .885, 'POST-DECISION OUTCOME', bold=True, color=MUTED)
    _label(fig, x, .830, f'{mode}  /  {policy}', size=12, bold=True)
    _label(fig, x, .778, str(row.get('status') or 'No policy result'), bold=True)
    basis = 'Hypothetical chart fill' if row.get('hypothetical', mode in ('chart', 'indicator')) else 'Simulated execution'
    _label(fig, .755, .778, basis, size=8.7)
    _label(fig, x, .718, 'MARKET PATH  /  LEVEL TOUCHES', bold=True, color=MUTED)
    touches = path.get('touches') or []
    roles = [f"{v['role']}  {v.get('time', '-')}    @ {_number(v.get('price'))}   ({v.get('precision', '-')})"
             for v in touches[:3]]
    if len(touches) > 3:
        roles.append(f'+{len(touches)-3} further touches')
    _label(fig, x, .677, '\n'.join(roles) or 'No recorded touches', size=8.7)
    _label(fig, x, .541, 'EXCURSIONS', bold=True, color=MUTED)
    _label(fig, x, .500, f"MFE  {_number(ex.get('mfe_r'))}R      MAE  {_number(ex.get('mae_r'))}R")
    _label(fig, x, .460, f"Horizon  {ex.get('horizon') or '-'}    {ex.get('status') or ''}", size=8.4)
    _label(fig, x, .39, 'POLICY EXIT', bold=True, color=MUTED)
    for i, (key, desc) in enumerate((('entry', 'Entry'), ('exit', 'Exit'))):
        _label(fig, x, .346-i*.040,
               f"{desc}  {_stamp(_time(row.get(key+'_time')))}   @ {_number(row.get(key+'_price'))}")
    _label(fig, x, .25, str(row.get('exit_reason') or row.get('reason') or 'No exit recorded'), bold=True)
    _label(fig, x, .207, f"Realized  {_number(row.get('result_r'))}R    Remaining  {_number(row.get('remaining'))}")
    _label(fig, x, .166, f"Ambiguous  {row.get('ambiguous', '-')}", size=8.7)


def _annotate(ax, history, when, price, label, marker, color, offset):
    if when is None or history.empty:
        return
    opened = when.floor('5min')
    if opened not in history.index:
        return
    pos = int(history.index.get_loc(opened))
    if not ax.get_xlim()[0] <= pos <= ax.get_xlim()[1]:
        return
    price = history.close.iloc[pos] if price is None else price
    lo, hi = ax.get_ylim()
    if not lo <= price <= hi:
        return
    ax.scatter([pos], [price], marker=marker, s=35, color=color, edgecolors='white', linewidths=.5, zorder=6)
    ax.annotate(label, (pos, price), xytext=(2, offset), textcoords='offset points', color=color,
                fontsize=8.2, weight='bold', zorder=7, bbox=dict(facecolor='white', edgecolor='none', alpha=.8, pad=.4))


def _path_chart(fig, market, case, cfg, snap, outcome, mode, policy, cutoff, levels):
    """Review the verified post-signal Bid path, including bars after policy exit."""
    end = _time((outcome.get('coverage') or {}).get('end'))
    opened = _time(case.get('signal_bar_open'))
    ax = fig.add_axes([.069, .574, .495, .265])
    path = pd.DataFrame(columns=OHLC_COLS, index=pd.DatetimeIndex([]))
    if market is not None and end is not None and opened is not None:
        size = pd.Timedelta(minutes=int(getattr(market, 'base_minutes', cfg.get('time.base_tf_minutes', 5))))
        path = market.m5.loc[:end-size, OHLC_COLS]
    count = len(path) - path.index.searchsorted(opened) + 10 if len(path) else 52
    marks = _marks(path, case, snap, cutoff, cfg['ichimoku']['displacement']) if cutoff is not None else {}
    _chart(ax, path, cfg, count=count, markers=marks, levels=levels)
    subtitles = f"{str(case.get('tf', 'M5')).replace('PERIOD_', '')}     Retrospective Bid path"
    if end is not None:
        subtitles += f'   /   through {_stamp(end)}'
    _label(fig, .069, .876, subtitles, bold=True)
    events = outcome.get('events') or {}
    for code, color, offset in [('A1', '#643aa1', 6), ('B5', '#be5400', -13), ('TK', '#364458', 14)]:
        event = events.get(code) or {}
        _annotate(ax, path, _time(event.get('bar_open')), None, code, 'o', color, offset)
    row = ((outcome.get('policies') or {}).get(mode) or {}).get(policy) or {}
    for role, marker, color, offset in [('entry', '^', '#076a69', 7), ('exit', 'X', '#ad3250', -14)]:
        when = _time(row.get(role+'_time'))
        price = row.get(role+'_price')
        if when is not None and price is not None:
            # A bar-close event belongs to the preceding candle. Tick/M1 fills
            # use the candle containing their quote time.
            if role == 'exit' and (when == end or row.get('exit_time_precision') == 'close'):
                when -= pd.Timedelta(nanoseconds=1)
            _annotate(ax, path, when, price, role.title(), marker, color, offset)
    return ax


def render_card(path, case, market, cfg, snapshot, *, outcome=None, mode=None, policy=None, profile=None):
    """Write a 1000x650 RGB bitmap (or PNG by suffix) and return its path.

    ``snapshot`` is an evaluator.snapshot result. Only an explicit outcome adds
    hindsight to a card. Chart geometry always describes the indicated cutoff.
    """
    path = Path(path)
    formats = {'.bmp': 'BMP', '.png': 'PNG'}
    if path.suffix.lower() not in formats:
        raise ValueError('review card filename must end in .bmp or .png')
    if market is not None and market.symbol != case['symbol']:
        raise ValueError('market symbol does not match review case')
    if snapshot is not None and snapshot.get('case_id', case['id']) != case['id']:
        raise ValueError('snapshot does not match review case')
    snap = snapshot or {}
    decision_missing = snap.get('at', 'decision') == 'decision' and _time(snap.get('as_of')) is None
    if decision_missing:
        snap = evaluate_snapshot(case, market, cfg, at='signal_bar')
    cutoff = _time(snap.get('as_of'))
    if cutoff is not None and market is not None and str(case.get('tf', 'M5')).upper() in ('5', 'M5', 'PERIOD_M5'):
        m5, m15 = _history(market, cutoff, cfg)
    else:
        m5 = m15 = pd.DataFrame(columns=OHLC_COLS, index=pd.DatetimeIndex([]))
    levels = _observed_levels(snap)
    marks = _marks(m5, case, snap, cutoff, cfg['ichimoku']['displacement']) if cutoff is not None else {}

    fig = Figure(figsize=(10, 6.5), dpi=100, facecolor=PAPER)
    canvas = FigureCanvasAgg(fig)
    title = 'Signal bar' if snap.get('at') == 'signal_bar' else 'Decision'
    if decision_missing:
        title = 'Decision unavailable  /  signal-bar reconstruction'
    if outcome is not None:
        title = 'Outcome review  /  ' + title
    direction = snap.get('direction') or 'Direction unknown'
    _label(fig, .026, .98, f"{case['symbol']}   {direction}   |   {title}", size=14, bold=True)
    _label(fig, .027, .929, f"Broker cutoff  {_stamp(cutoff)}     |     "
           f"Signal open  {_stamp(_time(case.get('signal_bar_open')))}", size=9, color=MUTED)
    if outcome is None:
        _label(fig, .069, .876, 'M5     Price and Ichimoku', bold=True)
        ax = fig.add_axes([.069, .574, .495, .265])
        count = max(52, len(m5) - marks.get('Signal', len(m5)) + 5)
        _chart(ax, m5, cfg, count=count, markers=marks, levels=levels)
        for kind, offset in [('major', 7), ('normal', -13)]:
            check = snap.get('path_' + kind) or {}
            t = _time(check.get('nearest_obstacle_time'))
            p = check.get('nearest_obstacle_price')
            if t is not None and p is not None and cutoff is not None and t <= cutoff:
                _annotate(ax, m5, t, p, f'{kind} swing', 'D', '#96550d', offset)
    else:
        if outcome.get('case_id', case['id']) != case['id']:
            raise ValueError('outcome does not match review case')
        mode = mode or 'chart'
        policy = policy or 'BASE'
        ax = _path_chart(fig, market, case, cfg, snap, outcome, mode, policy, cutoff, levels)
    _legend(fig)
    forming = bool(len(m15) and m15.index[-1] + pd.Timedelta(minutes=15) > cutoff)
    suffix = 'last candle forming' if forming else 'closed bars'
    _label(fig, .069, .421, f'M15     Context   /   {suffix}', bold=True)
    ax15 = fig.add_axes([.069, .163, .495, .216])
    _chart(ax15, m15, cfg, count=42)
    if outcome is None:
        _gate_panel(fig, snap, cutoff, levels, ax.get_ylim())
    else:
        _outcome_panel(fig, outcome, mode or 'chart', policy or 'BASE')
    detail = 'Decision time unverified; showing the signal candle at its close.' if decision_missing else (
        f"Decision  {_stamp(_time(snap.get('decision_time')))}    |    {snap.get('execution_status') or 'UNKNOWN'}")
    _label(fig, .027, .102, detail, size=9, bold=True)
    _label(fig, .027, .062, f"Score  {_number(snap.get('score'))}    |    {snap.get('timing_reason') or 'timing unavailable'}",
           size=8.6, color=MUTED)
    if profile is not None:
        status = profile.get('status') if isinstance(profile, Mapping) else None
        name = profile.get('name') if isinstance(profile, Mapping) else profile
        if outcome is None and (decision_missing or not snap.get('decision_time')):
            status = None  # a verdict derived at a later decision is not visible here
        text = '   '.join(str(v) for v in (name, status) if v)
        if outcome is not None and status in ('REJECTED', 'FILTERED', 'UNKNOWN'):
            text = 'Counterfactual   ' + text
        _label(fig, .606, .067, text, size=9, bold=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    canvas.draw()
    image = Image.fromarray(np.asarray(canvas.buffer_rgba())).convert('RGB')
    image.save(path, format=formats[path.suffix.lower()])
    return path
