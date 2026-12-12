"""Signals from M1 and M15 charts are reviewed on the bars of their own timeframe."""
import json

import numpy as np
import pandas as pd
import pytest

from btm.data.loaders import resample_ohlc
from btm.data.market import build_market, load_tf_market
from btm.review.evaluator import PROFILES, apply_profiles, matches_tf, snapshot
from btm.review.outcome import outcome
from btm.sim.intrabar import holding_bars, price_path
from conftest import make_bars

SYMBOL = 'TEST.st'
MINUTES = {'M1': 1, 'M5': 5, 'M15': 15}


def frames(start='2026-11-02 00:00', n=4200, first=100.):
    """One-minute bars and their exact M5 / M15 aggregates."""
    rng = np.random.default_rng(5)
    idx = pd.date_range(start, periods=n, freq='1min')
    c = first + np.cumsum(rng.normal(0, .05, n))
    o = np.r_[first, c[:-1]]
    h = np.maximum(o, c) + rng.uniform(0, .05, n)
    low = np.minimum(o, c) - rng.uniform(0, .05, n)
    m1 = pd.DataFrame({'open': o, 'high': h.round(4), 'low': low.round(4), 'close': c.round(4),
                       'tick_volume': 1, 'spread': 2, 'real_volume': 0}, index=idx)
    return {'M1': m1, 'M5': resample_ohlc(m1, 5), 'M15': resample_ohlc(m1, 15)}


def write(folder, data):
    for tf, frame in data.items():
        frame.to_csv(folder / f'{SYMBOL}_{tf}.csv', index_label='time', date_format='%Y.%m.%d %H:%M')


def market_for(folder, cfg, tf):
    return load_tf_market(folder, SYMBOL, tf, cfg)


def case(opened, tf):
    opened = pd.Timestamp(opened)
    return dict(id=f'{SYMBOL}|{tf}|{opened}', symbol=SYMBOL, tf=tf, direction='BUY',
                entry=101., sl=99., tps={1: 103.}, spread=.0002, signal_bar_open=str(opened),
                ready_time=str(opened + pd.Timedelta(minutes=MINUTES[tf])),
                score=82, source='tester_replay', evidence_kind='raw_observation')


@pytest.fixture
def prices(tmp_path):
    write(tmp_path, frames())
    return tmp_path


def test_market_and_holding_time_per_timeframe(prices, cfg):
    counted = cfg.get('sim.max_holding_bars', 576)
    for tf, minutes, finer in (('M1', 1, 1), ('M5', 5, 1), ('M15', 15, 5)):
        market = market_for(prices, cfg, tf)
        assert (market.base_minutes, market.finer_minutes) == (minutes, finer)
        assert market.m5.index[1] - market.m5.index[0] == pd.Timedelta(minutes=minutes)
        # 576 base bars are 48 hours on every timeframe.
        assert holding_bars(market, cfg) == counted * 5 // minutes
        # Only a one-minute chart has no finer frame for intrabar ordering.
        assert (market.m1 is None) == (tf == 'M1')
    assert market_for(prices, cfg, 'M15').native_m15 is None
    assert market_for(prices, cfg, 'M5').native_m15 is not None


def test_price_path_resolves_each_timeframe_with_its_finer_bars(prices, cfg):
    m5, m15 = market_for(prices, cfg, 'M5'), market_for(prices, cfg, 'M15')
    opened = m15.m5.index[150]
    path = price_path(m15, cfg, opened)
    assert path.coverage['requested_bars'] == 192 and path.coverage['reason'] == 'end_of_data'
    assert path.coverage['resolution_bars'] == {'tick': 0, 'M5': len(path.bars), 'M15': 0}
    assert all(len(bar.quotes) == 3 for bar in path.bars)
    # The first quote of the next base bar starts when the signal bar closes.
    assert path.bars[0].quotes[0].time == opened + pd.Timedelta(minutes=15)
    path = price_path(m5, cfg, m5.m5.index[150])
    assert path.coverage['requested_bars'] == 576
    assert path.coverage['resolution_bars'] == {'tick': 0, 'M1': len(path.bars), 'M5': 0}


def test_signal_is_read_on_its_own_timeframe_only(prices, cfg):
    m1, m15 = market_for(prices, cfg, 'M1'), market_for(prices, cfg, 'M15')
    one, quarter = case('2026-11-03 10:11', 'M1'), case('2026-11-03 10:15', 'M15')
    assert matches_tf(one, m1, cfg) and not matches_tf(one, m15, cfg)
    assert not matches_tf(quarter, m1, cfg) and matches_tf(quarter, m15, cfg)
    assert not matches_tf(dict(one, symbol='OTHER.st'), m1, cfg)
    decision = snapshot(one, m1, cfg, 'decision')
    assert decision['as_of'] == '2026-11-03 10:12:00' and decision['execution_status'] == 'READY'
    assert decision['mtf']['defined'] and (decision['mtf']['base_minutes'], decision['mtf']['tf_minutes']) == (1, 15)
    # At 10:12 the M15 bar opened at 10:00 is still forming: 09:45 is the last closed one.
    assert decision['mtf']['last_closed']['bar_time'] == '2026-11-03 09:45:00'
    # An M5 market must not stand in for an M1 signal.
    foreign = snapshot(one, market_for(prices, cfg, 'M5'), cfg, 'decision')
    assert foreign['core_status'] == 'UNKNOWN' and foreign['bar_open'] is None
    assert foreign['indicators'] == {}
    result = outcome(one, market_for(prices, cfg, 'M5'), cfg, decision)
    assert result['coverage'] == {'status': 'UNAVAILABLE'}
    quarter_decision = snapshot(quarter, m15, cfg, 'decision')
    assert quarter_decision['as_of'] == '2026-11-03 10:30:00'
    certified = {SYMBOL: [('2026-11-02 00:00:00', '2026-11-06 00:00:00')]}
    view = apply_profiles([quarter], {quarter['id']: quarter_decision}, cfg, coverage=certified)[quarter['id']]
    assert view[PROFILES[2]]['status'] == 'ACCEPTED'
    assert quarter_decision['mtf']['defined'] is False
    assert view[PROFILES[3]]['status'] == 'UNKNOWN' and view[PROFILES[3]]['reason'] == 'htf_undefined'
    json.dumps(quarter_decision, allow_nan=False)


def test_outcome_counts_one_bar_of_the_signal_timeframe(prices, cfg):
    m15 = market_for(prices, cfg, 'M15')
    quarter = case('2026-11-03 10:15', 'M15')
    decision = snapshot(quarter, m15, cfg, 'decision')
    result = outcome(quarter, m15, cfg, decision)
    assert result['coverage']['start'] == '2026-11-03 10:30:00'
    assert result['coverage']['requested_bars'] == 192
    assert result['coverage']['resolution_bars']['M5'] == result['coverage']['observed_bars']
    assert result['coverage']['resolution_bars']['tick'] == 0
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize('tf,opened', [('M1', '2026-11-03 10:11'), ('M15', '2026-11-03 10:15')])
def test_decision_does_not_see_bars_closing_after_it(tmp_path, cfg, tf, opened):
    write(tmp_path, frames())
    before = snapshot(case(opened, tf), market_for(tmp_path, cfg, tf), cfg, 'decision')
    # A fixed five-minute offset would cross 10:15 and read the still-forming M15 bar.
    later = frames(first=100.)
    cut = pd.Timestamp(opened) + pd.Timedelta(minutes=1)
    for frame in later.values():
        frame.loc[frame.index >= cut, ['open', 'high', 'low', 'close']] *= 3
    write(tmp_path, later)
    after = snapshot(case(opened, tf), market_for(tmp_path, cfg, tf), cfg, 'decision')
    assert before == after
    # The M1 signal closes at 10:12, so the M15 bar opened at 09:45 is the last closed one.
    # No higher timeframe is defined for a signal drawn on M15 itself.
    assert before['context']['m15_bar_open'] == ('2026-11-03 09:45:00' if tf == 'M1' else None)


def test_chronology_uses_the_case_timeframe(cfg):
    one = case('2026-11-03 10:11', 'M1')
    assert pd.Timestamp(one['ready_time']) - pd.Timestamp(one['signal_bar_open']) == pd.Timedelta(minutes=1)
    assert pd.Timestamp(case('2026-11-03 10:15', 'M15')['ready_time']) == pd.Timestamp('2026-11-03 10:30')


def test_base_market_keeps_five_minute_defaults(cfg):
    market = build_market(SYMBOL, make_bars(n=600), cfg, point=.01)
    assert (market.base_minutes, market.finer_minutes) == (5, 1)
    assert holding_bars(market, cfg) == cfg.get('sim.max_holding_bars', 576)
