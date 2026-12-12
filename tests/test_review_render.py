"""Raster-level regressions for blind MT5 review cards."""
from copy import deepcopy
import struct

import numpy as np
import pandas as pd
import pytest
from matplotlib.figure import Figure
from PIL import Image

from btm.data.market import build_market
from btm.indicators.ichimoku import from_config
from btm.review.evaluator import snapshot
from btm.review.render import COLORS, _chart, _history, render_card


@pytest.fixture
def review_case(bars):
    t = bars.index[333]
    ready = t + pd.Timedelta(minutes=11, seconds=7)
    observed = {'direction': 'BUY', 'entry': 100., 'sl': 98., 'score': 76., 'spread': .1,
                'tps': {1: 102., 3: 107.}, 'observed_at': ready.isoformat()}
    return dict(observed, id='s1', symbol='DEMO', tf='M5', signal_bar_open=t.isoformat(),
                source='live_capture', ready_time=ready.isoformat(), revisions=[observed])


@pytest.mark.parametrize('at', ['signal_bar', 'decision'])
def test_future_changes_leave_entire_bmp_identical(tmp_path, review_case, bars, cfg, at):
    def draw(name, case, prices):
        market = build_market('DEMO', prices, cfg, point=.01)
        snap = snapshot(case, market, cfg, at)
        return render_card(tmp_path / name, case, market, cfg, snap).read_bytes()

    baseline = draw('before.bmp', review_case, bars)
    cutoff = pd.Timestamp(review_case['ready_time']) if at == 'decision' else bars.index[334]
    altered = bars.copy()
    # Includes the in-progress M5 and M15 candles, and removes future bar ordinals.
    future = altered.index + pd.Timedelta(minutes=5) > cutoff
    altered.loc[future, ['open', 'high', 'low', 'close']] *= 1e4
    altered = altered.drop(altered.index[future][3::2])
    case = deepcopy(review_case)
    late = dict(case['revisions'][-1], observed_at=(cutoff + pd.Timedelta(hours=2)).isoformat(),
                direction='SELL', score=999., entry=9012., sl=9150., tps={1: 1234.})
    case['revisions'].append(late)
    case.update(late, label_time=late['observed_at'])
    assert draw('after.bmp', case, altered) == baseline
    assert baseline[:2] == b'BM'
    assert struct.unpack_from('<iiHHI', baseline, 18) == (1000, 650, 1, 24, 0)
    # Positive control: the rendered card really responds to an available candle.
    altered.loc[bars.index[333], 'high'] *= 1.4
    assert draw('visible.bmp', case, altered) != baseline


def test_cloud_and_chikou_project_by_ordinal_across_weekend(bars, cfg, review_case):
    bars.index = pd.DatetimeIndex([t if i < 313 else t + pd.Timedelta(days=2) for i, t in enumerate(bars.index)])
    market = build_market('DEMO', bars, cfg, point=.01)
    end = bars.index[337] + pd.Timedelta(minutes=2)
    m5, m15 = _history(market, end, cfg)
    assert m5.index[-1] == bars.index[336]
    bucket = bars.loc[end.floor('15min'):m5.index[-1]]
    assert m15.iloc[-1].high == bucket.high.max()
    # A native M15 close can differ from the M5 reconstruction. Use native
    # history only for finished buckets and never its complete forming candle.
    market.native_m15 = market.m15.copy()
    market.native_m15.loc[:, ['open', 'high', 'low', 'close']] += 12
    _, native_view = _history(market, end, cfg)
    assert native_view.close.iloc[-2] == market.native_m15.loc[native_view.index[-2], 'close']
    assert native_view.iloc[-1].high == bucket.high.max()
    market.m5['span_a_raw'] = 1e9  # cached lines must never be drawn
    fig = Figure()
    ax = fig.subplots()
    _chart(ax, m5, cfg, count=52)
    d = cfg['ichimoku']['displacement']
    lines = {line.get_color(): line for line in ax.lines}
    raw = from_config(m5, cfg)
    for label, source, shift in [('Span A', raw.span_a_raw, d), ('Span B', raw.span_b_raw, d),
                                 ('Chikou', m5.close, -d)]:
        line = lines[COLORS[label]]
        x = line.get_xdata()
        assert x[-1] == len(m5) - 1 + shift
        np.testing.assert_allclose(line.get_ydata(), source.iloc[x-shift], equal_nan=True)


def test_missing_decision_uses_labeled_signal_history(tmp_path, bars, cfg, review_case, monkeypatch):
    case = dict(review_case, ready_time=None, revisions=[], direction='SELL', source='retrospective_chart')
    market = build_market('DEMO', bars, cfg, point=.01)
    snap = snapshot(case, market, cfg, 'decision')
    assert snap['as_of'] is None
    texts = []
    original = Figure.text
    def record(self, x, y, text, **kwargs):
        texts.append(text)
        return original(self, x, y, text, **kwargs)
    monkeypatch.setattr(Figure, 'text', record)
    path = render_card(tmp_path / 'missing.png', case, market, cfg, snap)
    with Image.open(path) as image:
        assert image.format == 'PNG' and image.mode == 'RGB'
    assert any('Decision unavailable' in t for t in texts)
    assert any('signal candle at its close' in t for t in texts)
    assert not any('OUTCOME' in t or 'MFE' in t for t in texts)


def test_extreme_target_keeps_same_candle_scale_and_is_listed(tmp_path, bars, cfg, review_case, monkeypatch):
    market = build_market('DEMO', bars, cfg, point=.01)
    snap = snapshot(review_case, market, cfg, 'decision')
    figures = []
    original = Figure.draw
    def collect(self, renderer):
        figures.append(self)
        return original(self, renderer)
    monkeypatch.setattr(Figure, 'draw', collect)
    marker = bars.index[330]
    snap['path_major'] = dict(status='FAIL', nearest_obstacle_time=marker.isoformat(),
                              nearest_obstacle_price=bars.loc[marker, 'high'])
    render_card(tmp_path / 'normal.bmp', review_case, market, cfg, snap)
    ylim = figures[-1].axes[0].get_ylim()
    snap['levels']['tps']['10'] = 1000000.
    render_card(tmp_path / 'wide.bmp', review_case, market, cfg, snap)
    fig = figures[-1]
    assert fig.axes[0].get_ylim() == ylim
    assert any(t.get_text() == 'major swing' for t in fig.axes[0].texts)
    assert any('TP10 1000000↑' in t.get_text() for t in fig.texts)
    for cond in snap['conditions'].values():
        stamp = pd.Timestamp(cond['reference_time']).strftime('%m-%d %H:%M')
        assert any(t.get_text() == 'ref '+stamp for t in fig.texts)


@pytest.mark.parametrize('mode', ['chart', 'execution_simulated'])
def test_revealed_card_plots_reported_events_and_forward_bars(tmp_path, bars, cfg, review_case, monkeypatch, mode):
    market = build_market('DEMO', bars, cfg, point=.01)
    snap = snapshot(review_case, market, cfg, 'decision')
    reported = {'case_id': review_case['id'], 'coverage': {'end': bars.index[352]},
                'events': {key: {'bar_open': bars.index[pos]} for key, pos in [('A1', 341), ('B5', 342), ('TK', 343)]},
                'market_path': {'touches': [{'role': 'TP1', 'time': bars.index[340], 'price': 100, 'precision': 'M5'}]},
                'excursions': {'mfe_r': 3.2, 'mae_r': -.3, 'horizon': 'chart_BASE', 'status': 'CLOSED'},
                'policies': {mode: {'BASE': dict(status='CLOSED', entry_time=bars.index[337],
                    entry_price=bars.open.iloc[337], exit_time=bars.index[347], exit_price=bars.close.iloc[346],
                    exit_reason='TK', exit_time_precision='close', result_r=.5, remaining=0, ambiguous=False)}}}
    figures = []
    draw = Figure.draw
    def capture(self, renderer):
        figures.append(self)
        return draw(self, renderer)
    monkeypatch.setattr(Figure, 'draw', capture)
    path = render_card(tmp_path / 'result.bmp', review_case, market, cfg, snap, outcome=reported,
                       mode=mode, policy='BASE', profile={'name':'CORE_4_ONLY', 'status':'REJECTED'})
    fig = figures[-1]
    labels = {t.get_text():t for t in fig.axes[0].texts}
    assert set(labels) == {'Entry', 'Exit', 'A1', 'B5', 'TK'}
    assert labels['Exit'].xy[0] == 346
    legend = '\n'.join(t.get_text() for t in fig.texts)
    assert 'Counterfactual' in legend and 'MFE  3.2R' in legend and mode in legend
    assert 'TP1' in legend and 'Realized  0.5R' in legend
    first = path.read_bytes()
    market.m5.loc[bars.index[349], 'high'] += 12
    assert render_card(path, review_case, market, cfg, snap, outcome=reported, mode=mode, policy='BASE',
                       profile={'name':'CORE_4_ONLY', 'status':'REJECTED'}).read_bytes() != first
