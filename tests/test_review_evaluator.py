import json

import numpy as np
import pandas as pd
import pytest

from btm.data.market import build_market
from btm.review.evaluator import PROFILES, apply_profiles, compare_m15, snapshot
from btm.signals.loader import Signal
from btm.signals.validator import validate
from conftest import make_bars


def case(t='2026-12-11 08:55', **overrides):
    return dict({'id': 'a', 'symbol': 'US100.st', 'tf': 'M5', 'direction': 'BUY',
                 'entry': 105., 'sl': 103., 'tps': {1: 107., 3: 110.}, 'spread': .12,
                 'signal_bar_open': str(t), 'ready_time': str(pd.Timestamp(t) + pd.Timedelta(minutes=5)),
                 'score': 82, 'source': 'tester_replay', 'evidence_kind': 'legacy_harvest'}, **overrides)


@pytest.fixture
def history(cfg):
    bars = make_bars(n=630, start='2026-12-09 09:00')
    return bars, build_market('US100.st', bars, cfg, point=.01)


def test_core_reuses_engine_and_displaces_by_bar_count(cfg):
    bars = make_bars(n=400).drop(make_bars(n=400).index[300:305])
    market = build_market('US100.st', bars, cfg, point=.01)
    t = bars.index[312]
    c = case(t)
    out = snapshot(c, market, cfg)
    engine = validate(Signal('a', c['symbol'], 'BUY', t, 105, 103), market, 26)
    for name, condition in engine['conditions'].items():
        actual = out['conditions'][name]
        for key in ('lhs', 'rhs', 'pass', 'margin', 'margin_r'):
            assert actual[key] == condition[key]
    assert out['conditions']['C3']['reference_time'] == str(bars.index[312-26])
    assert out['conditions']['C3']['reference_time'] != str(t - pd.Timedelta(minutes=26*5))
    assert out['path_normal']['status'] == 'NOT_CONFIGURED'
    json.dumps(out, allow_nan=False)


def test_late_snapshot_revision_and_future_invariance(cfg, history):
    bars, market = history
    c = case(ready_time='2026-12-11 09:10:00', source='live_capture', evidence_kind='raw_observation')
    early = dict(observed_at='2026-12-11 08:59:58', direction='BUY', score=81, entry=None,
                 sl=None, tps={1:108}, spread=.15, revision=1, levels=[])
    ready = dict(early, observed_at=c['ready_time'], revision=2, entry=105., sl=103.,
                 tps={3:111}, levels=[{'name':'level_tp3','price':111,'source':'observed'}])
    c['revisions'] = [ready, early]
    bar = snapshot(c, market, cfg)
    assert bar['decision_time'] is None and bar['levels']['entry'] is None
    assert bar['conditions']['C1']['margin'] is not None and bar['conditions']['C1']['margin_r'] is None
    assert bar['spread'] == {'price': .15, 'source': 'live_capture', 'observed_at': early['observed_at'], 'pct_of_risk': None}
    assert bar['levels']['tps'] == {'1':108} and bar['as_of'] == '2026-12-11 09:00:00'
    decision = snapshot(c, market, cfg, 'decision')
    assert decision['execution_status'] == 'PENDING_LATE_POLICY'
    assert decision['bar_open'] == '2026-12-11 09:05:00'
    assert decision['levels']['tps'] == {'3':111} and decision['path_major']['status'] == 'UNKNOWN'
    assert snapshot(c, market, cfg, 'decision', late_policy='reject_late')['execution_status'] == 'REJECTED_LATE'
    assert snapshot(c, market, cfg, 'decision', late_policy='reevaluate_at_ready_time')['execution_status'] == 'REEVALUATED'
    future = bars.copy()
    future.loc['2026-12-11 09:10':, ['high','open','low','close']] += 10000
    c['revisions'].append(dict(ready, observed_at='2026-12-11 09:11', entry=9000., tps={}, revision=3))
    assert decision == snapshot(c, build_market('US100.st', future, cfg, point=.01), cfg, 'decision')
    future.loc['2026-12-11 09:00':, ['high','open','low','close']] -= 20000
    assert bar == snapshot(c, build_market('US100.st', future, cfg, point=.01), cfg)


def test_retrospective_ready_missing_and_signal_bar_explanation(cfg, history):
    _, market = history
    c = case(source='retrospective_chart', evidence_kind='object_dump', ready_time=None,
             revisions=[{'observed_at': None, 'direction': 'BUY', 'entry': 105., 'sl': 103., 'tps': {1:107}}])
    out = snapshot(c, market, cfg)
    assert out['core_status'] in ('FAIL','PASS') and out['timing_reason'] == 'retrospective_bar_reconstruction'
    assert out['levels']['entry'] is None and out['score'] is None
    assert out['spread'] == {'price': None, 'observed_at': None, 'source': None, 'pct_of_risk': None}
    assert apply_profiles([c], {'a':out}, cfg)['a'][PROFILES[1]]['timing_reason'] == out['timing_reason']
    decision = snapshot(c, market, cfg, 'decision')
    assert decision['as_of'] is None and decision['core_status'] == 'UNKNOWN'
    assert snapshot(c, None, cfg)['core_status'] == 'UNKNOWN'


def test_strict_equality_insufficient_history_and_invalid_risk(cfg):
    bars = make_bars(n=300)
    bars[['high','low','close','open']] = 100.
    market = build_market('US100.st', bars, cfg, point=.01)
    c = case(bars.index[-1], sl=106.)
    out = snapshot(c, market, cfg)
    assert out['core_status'] == 'FAIL'
    assert all(v['pass'] is False and v['margin'] == 0 and v['margin_r'] is None for v in out['conditions'].values())
    assert out['execution_status'] == 'UNKNOWN' and out['levels']['risk'] is None
    assert out['mtf']['last_closed']['status'] == 'FAIL'
    early = snapshot(case(bars.index[8]), market, cfg)
    assert early['core_status'] == early['mtf']['last_closed']['status'] == 'UNKNOWN'
    assert early['path_major']['status'] == early['chikou_free']['status'] == 'UNKNOWN'
    json.dumps(early, allow_nan=False)


def test_incomplete_htf_and_current_bucket_prefix(cfg, history):
    bars, _ = history
    t = pd.Timestamp('2026-12-11 09:05')
    c = case(t)
    # 08:45 bucket lacks its middle bar and 09:00 bucket lacks its opening bar.
    market = build_market('US100.st', bars.drop([t-pd.Timedelta(minutes=15), t-pd.Timedelta(minutes=5)]), cfg, point=.01)
    mtf = snapshot(c, market, cfg)['mtf']
    assert mtf['last_closed']['status'] == mtf['forming']['status'] == 'UNKNOWN'
    assert mtf['last_closed']['bar_time'] == '2026-12-11 08:45:00'
    assert mtf['forming']['bar_time'] == '2026-12-11 09:00:00'
    # Even a complete current bucket cannot use a partial bucket in its Kijun history.
    later = snapshot(case(t+pd.Timedelta(minutes=20)), market, cfg)
    assert later['mtf']['last_closed']['C2']['status'] == 'UNKNOWN'


def test_opposite_m15_availability(cfg, history):
    _, market = history
    c = case(opposite_m15={'direction':'SELL', 'source':'tester_replay', 'observed_at':'2026-12-11 09:00:01'})
    assert snapshot(c, market, cfg)['opposite_m15']['status'] == 'UNKNOWN'
    c['opposite_m15']['observed_at'] = '2026-12-11 09:00:00'
    assert snapshot(c, market, cfg)['opposite_m15']['status'] == 'OBSERVED'


def fake(c, m15):
    return {'case_id':c['id'], 'direction':c['direction'], 'as_of':c['ready_time'], 'decision_time':c['ready_time'],
            'execution_status':'READY','core_status':'PASS','mtf':{'last_closed':{'status':m15},'forming':{'status':'PASS'}}}


def test_cluster_requires_verified_member_coverage_and_freezes_leader(cfg):
    a = case()
    b = case('2026-12-11 09:25', symbol='DowJones.st', id='b')
    cases = [b,a]
    snaps = {'a':fake(a,'FAIL'),'b':fake(b,'PASS')}
    intervals = [('2026-12-11 07:59','2026-12-11 09:00'),('2026-12-11 09:00','2026-12-11 09:30')]
    coverage = {sym:intervals for sym in ['US100.st','DowJones.st','US500.st']}
    result = apply_profiles(cases, snaps, cfg, coverage=coverage)
    assert result['a'][PROFILES[2]]['status'] == 'ACCEPTED'
    assert result['a'][PROFILES[3]]['status'] == 'REJECTED'
    assert result['b'][PROFILES[3]]['status'] == 'FILTERED' and result['b'][PROFILES[3]]['cluster_leader_id'] == 'a'
    coverage['US500.st'] = [('2026-12-11 07:59','2026-12-11 08:15'),('2026-12-11 08:16','2026-12-11 09:30')]
    result = apply_profiles(cases, snaps, cfg, coverage=coverage)
    assert result['a'][PROFILES[2]]['reason'] == 'cluster_coverage_incomplete'
    assert result['b'][PROFILES[2]]['reason'] == 'cluster_leader_unverified'
    del coverage['US500.st']
    assert apply_profiles(cases,snaps,cfg,coverage=coverage)['b'][PROFILES[2]]['status'] == 'UNKNOWN'


def test_paired_metrics_and_missing_outcomes(cfg):
    cfg.raw['filters']['cluster']['enabled'] = False
    statuses = ['PASS', 'FAIL', 'FAIL', 'MARGINAL', 'UNKNOWN', 'FAIL', 'FAIL']
    cases = [case(pd.Timestamp('2026-12-11 09:00')+pd.Timedelta(minutes=5*i), id=str(i)) for i in range(len(statuses))]
    snaps = {c['id']:fake(c,s) for c,s in zip(cases,statuses)}
    profiles = apply_profiles(cases,snaps,cfg)
    outcomes = dict(zip((c['id'] for c in cases), [2.,-3.,1.,-1.,2.,0.,np.nan]))
    paired = compare_m15(reversed(cases), profiles, outcomes)
    assert paired['groups']['FAIL'] == {'ids':['1','2','5','6'], 'n_signals':4,'n_outcomes':3,'win_rate':1/3,
                                        'mean_net_r':-2/3,'total_net_r':-2.,'low_sample':True}
    assert paired['groups']['UNKNOWN']['n_outcomes'] == 1
    assert paired['removed_losses']['sum_net_r'] == -3 and paired['missed_profits']['sum_net_r'] == 1
    assert paired['breakevens']['ids'] == ['5']
    assert paired['drawdown'] == {PROFILES[2]:3.,PROFILES[3]:1.}
    assert paired['coverage'] == {'unknown_base':0,'unknown_m15':1,'missing_outcomes':1,'incomplete':True}
    json.dumps(paired, allow_nan=False)


def test_native_m15_last_closed_forming_and_render_are_cutoff_safe(cfg, history, tmp_path):
    from btm.review.render import render_card

    bars, full = history
    t = pd.Timestamp('2026-12-11 09:05')
    market = build_market('US100.st', bars.drop(t-pd.Timedelta(minutes=15)), cfg, point=.01)
    native = full.m15[['open','high','low','close']].copy() + 7
    market.native_m15 = native
    c = case(t)
    out = snapshot(c, market, cfg, 'decision')
    closed = out['mtf']['last_closed']
    assert closed['source'] == 'native_m15' and closed['bar_time'] == '2026-12-11 08:45:00'
    assert closed['C1']['lhs'] == native.at[pd.Timestamp(closed['bar_time']), 'close']
    assert out['mtf']['forming']['C1']['lhs'] == bars.at[t, 'close']
    assert out['context']['m15_trend_travel'] == pytest.approx(native.loc[:closed['bar_time']].iloc[-1].close - native.loc[:closed['bar_time']].iloc[-16].open)
    assert out['context']['m15_trend_extent_r'] == out['context']['m15_trend_travel'] / 2
    assert out['context']['tk_gap'] == abs(market.m5.at[t,'tenkan'] - market.m5.at[t,'kijun'])
    assert out['spread']['pct_of_risk'] == 6
    image = render_card(tmp_path/'before.png', c, market, cfg, out).read_bytes()
    native.loc[t.floor('15min'):, :] = 999999
    market.m5.loc[t+pd.Timedelta(minutes=5):, ['open','high','low','close']] = -999999
    c.update(ready_time=c['ready_time'], result_r=99999, realized_profit=99999)
    again = snapshot(c, market, cfg, 'decision')
    assert out == again
    assert render_card(tmp_path/'after.png', c, market, cfg, again).read_bytes() == image


def test_rejected_case_retains_observed_rollover_and_cluster_evidence(cfg):
    a = case('2026-12-11 23:20')
    b = case('2026-12-11 23:25', symbol='DowJones.st', id='b')
    snaps = {'a':fake(a,'PASS'), 'b':dict(fake(b,'PASS'), core_status='FAIL')}
    coverage = {s:[('2026-12-11 22:00','2026-12-12 01:00')] for s in cfg.symbols['correlation_groups']['US_INDICES']}
    base = apply_profiles([b,a], snaps, cfg, coverage=coverage)['b'][PROFILES[2]]
    assert base['status'] == 'REJECTED' and base['reason'] == 'core_fail'
    assert base['rollover']['in_window'] is True and base['cluster']['coverage_verified'] is True
    assert base['cluster']['observed_peer_ids'] == ['a'] and base['cluster_leader_id'] is None


def test_real_us100_native_candle_and_recorded_spread(cfg):
    from btm.data.loaders import load_symbol
    from btm.data.market import load_market
    from btm.review.archive import load_archive

    data = cfg.path('run.data_dir')
    c = next(c for c in load_archive(data/'harvest_US100.st_M5_check1_unique.csv','fixture')
             if c['signal_bar_open'] == '2026-12-11 10:55:00')
    market = load_market(data, c['symbol'], cfg)
    market.native_m15 = load_symbol(data, c['symbol'], 'M15')
    s = snapshot(c, market, cfg, 'decision')
    assert s['core_status'] == 'PASS' and s['mtf']['last_closed']['status'] != 'UNKNOWN'
    assert s['mtf']['last_closed']['bar_time'] == '2026-12-11 10:45:00'
    assert s['spread']['price'] == c['spread'] and s['spread']['source'] == 'tester_replay'
    assert s['context']['m15_trend_extent_r'] is not None
