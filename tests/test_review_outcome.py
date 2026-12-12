import json

import numpy as np
import pandas as pd
import pytest

from btm.review.evaluator import snapshot
from btm.review.outcome import outcome
from btm.sim.events import scan_events
from btm.exits.policies import rule_arrays
from test_sim import _setup


def setup_case(cfg, bars, direction='BUY'):
    sig, market = _setup(cfg, bars, direction, spread=10)
    opened = sig.signal_time
    case = dict(id=sig.id, symbol=sig.symbol, tf='M5', direction=direction, entry=sig.entry,
                sl=sig.sl, tps=dict(enumerate(sig.tps, 1)), source='live_capture',
                signal_bar_open=str(opened), label_time=None, first_seen_time=str(opened), score=80,
                ready_time=str(opened+pd.Timedelta(minutes=5)), spread=.1)
    cfg.raw['sim']['max_holding_bars'] = len(bars)
    return case, market, sig


def run(case, market, cfg):
    snap = snapshot(case, market, cfg, 'decision', late_policy='reevaluate_at_ready_time')
    output = outcome(case, market, cfg, snap)
    json.dumps(output, allow_nan=False)
    return output


def test_retrospective_ambiguity_and_post_exit(cfg):
    case, market, _ = setup_case(cfg, [(100,101.5,98,100),(100,110,100,108)])
    case.update(source='retrospective_chart', ready_time=None)
    result = run(case, market, cfg)
    r = result['policies']['chart']['TP1_FULL']
    assert r['hypothetical'] and r['ambiguous'] and r['exit_reason'] == 'SL'
    assert (r['mfe_r'],r['mae_r']) == (0,-1)
    assert r['result_r_bounds'] == {'lower':-1, 'upper':1}
    assert result['policies']['execution_simulated']['TP1_FULL']['entry_price'] is None
    touches = {t['role']:t for t in result['market_path']['touches']}
    assert touches['TP1']['sl_order'] == 'same_interval_unknown'
    assert touches['TP3']['sl_order'] == 'after_sl'
    assert result['policies']['chart']['FULL']['reason'] == 'unconfigured_B3'


def test_late_fill_uses_new_open_and_new_spread(cfg):
    case, market, _ = setup_case(cfg, [(100,103,99.8,101),(100.4,101.5,100.3,101)])
    case['ready_time'] = str(pd.Timestamp(case['ready_time']) + pd.Timedelta(seconds=30))
    market.m5.loc[market.m5.index[302], 'spread_price'] = .25
    result = run(case, market, cfg)
    r = result['policies']['execution_simulated']['TP1_FULL']
    assert r['entry_time'] == str(market.m5.index[302]) and r['entry_price'] == 100.65
    assert r['result_r'] == pytest.approx(.35)
    assert result['policies']['chart']['TP1_FULL']['entry_time'] < r['entry_time']


def test_ticks_supply_both_sides_and_order(cfg):
    case, market, sig = setup_case(cfg, [(100,101.2,98.6,99.1)], 'SELL')
    start = pd.Timestamp(case['ready_time'])
    stamps = [start + pd.Timedelta(seconds=n) for n in (1,2,3,4)]
    market.ticks = pd.DataFrame({'bid':[100,98.6,101.2,99.1], 'ask':[100.1,99.05,101.4,99.2]}, index=stamps)
    result = run(case, market, cfg)
    assert result['coverage']['resolution_bars']['tick'] == 1
    assert result['policies']['chart']['TP1_FULL']['exit_time'] == str(stamps[1])
    r = result['policies']['execution_simulated']['TP1_FULL']
    assert r['entry_time'] == str(stamps[0]) and r['exit_time'] == str(stamps[2])
    assert r['exit_price'] == 101.4 and not r['ambiguous']
    assert r['mfe_r'] == pytest.approx(.95)
    case['ready_time'] = str(stamps[1])
    assert run(case, market, cfg)['policies']['execution_simulated']['TP1_FULL']['entry_time'] == str(stamps[1])


def test_missing_coverage_no_fabricated_close(cfg):
    case, market, _ = setup_case(cfg, [(100,100.1,99.9,100)]*3)
    market.m5 = market.m5.drop(market.m5.index[302])
    out = run(case, market, cfg)
    assert out['coverage']['reason'] == 'bar_gap'
    r = out['policies']['chart']['BASE']
    assert r['status'] == 'INCOMPLETE' and r['remaining'] == 1 and r['result_r'] is None
    assert r['exit_time'] is r['exit_price'] is None
    case['sl'] = np.nan
    case['tps'] = {3:103.}
    out = run(case, market, cfg)
    assert out['case_id'] == case['id'] and out['policies']['chart']['BASE']['status'] == 'UNAVAILABLE'
    assert outcome(case, None, cfg, {})['policies']['execution_simulated']['BASE']['result_r'] is None


def test_sparse_numbered_targets_and_revisions(cfg):
    case, market, _ = setup_case(cfg, [(100,103,99.5,102)])
    case['tps'] = {'1':101., '3':103.}
    ready = dict(case, observed_at=case['ready_time'], revision=1)
    amended = dict(ready, observed_at=str(pd.Timestamp(ready['observed_at'])+pd.Timedelta(minutes=10)),
                   revision=2, entry=105., sl=102., tps={1:108, 3:114})
    case.update(entry=105.,sl=102., tps=amended['tps'], revisions=[ready, amended])
    out = run(case, market, cfg)
    assert out['policies']['chart']['TP2_FULL']['reason'] == 'missing_observed_target'
    assert out['policies']['chart']['BASE']['exit_price'] == 103.
    assert out['policies']['execution_simulated']['BASE']['r_reference']['risk_price'] == 1.
    assert set(out['market_path']['tps']) == {'1','3'}


def test_kijun_events_and_reverse_transition(cfg):
    case, market, sig = setup_case(cfg, [(100,100.2,99.6,99.8),(100,101.1,99.5,99.8),
                                          (100,100.5,99.6,99.8),(100,100.5,99.6,99.8)])
    idx = market.m5.index
    market.m5.loc[idx[299:305], 'tenkan'] = [100.,100.,100.,100.,101.,100.]
    market.m5.loc[idx[299:305], 'kijun'] = [100.5]*6
    cfg.raw['exits']['a1_flat_bars'] = 3
    events = scan_events(sig, market, cfg)
    assert events['first_adverse_kijun_close_since_entry']['bar_open'] == idx[301]
    assert events['first_adverse_kijun_close_after_TP1']['bar_open'] == idx[302]
    assert events['B5']['time'] == idx[303]
    assert 'A1' not in events
    assert events['TK']['bar_open'] == idx[304]
    assert not rule_arrays(sig,market,cfg).b6[301]


def test_minute_path_resolves_order_and_rejects_partial_coverage(cfg):
    case, market, _ = setup_case(cfg, [(100, 102, 98, 100)])
    start = pd.Timestamp(case['ready_time'])
    minutes = pd.date_range(start, periods=5, freq='min')
    market.m1 = pd.DataFrame([(100,102,100,101), (101,101,98,99), (99,100,99,100),
                              (100,100,100,100), (100,100,100,100)],
                             columns=['open','high','low','close'], index=minutes)
    market.m1['spread_price'] = .05
    result = run(case, market, cfg)
    r = result['policies']['chart']['TP1_FULL']
    assert (r['exit_reason'], r['ambiguous'], r['exit_time_precision']) == ('TP1', False, 'M1')
    market.m1 = market.m1.drop(minutes[2])
    result = run(case, market, cfg)
    r = result['policies']['chart']['TP1_FULL']
    assert (r['exit_reason'], r['ambiguous'], r['exit_time_precision']) == ('SL', True, 'M5')
    assert result['coverage']['fallback_bars']['incomplete_m1'] == 1


def test_signal_spread_applies_only_at_matching_time(cfg):
    case, market, _ = setup_case(cfg, [(100,102,99.5,101)])
    case['spread'] = .2
    r = run(case, market, cfg)['policies']['execution_simulated']['TP1_FULL']
    assert r['entry_price'] == pytest.approx(100.2) and r['entry_spread_source'] == 'decision_observation'
    case['ready_time'] = str(pd.Timestamp(case['ready_time']) + pd.Timedelta(seconds=1))
    r = run(case, market, cfg)['policies']['execution_simulated']['TP1_FULL']
    assert r['status'] == 'UNAVAILABLE' and r['entry_time'] is None


def test_same_bar_stop_move_bounds(cfg):
    cfg.strategies['BE_ONLY'] = ['B1']
    case, market, _ = setup_case(cfg, [(100,104,99.5,102)])
    r = run(case, market, cfg)['policies']['chart']['BE_ONLY']
    assert r['ambiguous'] and r['result_r_bounds'] == {'lower':0., 'upper':3.}
    assert r['exit_reason'] == 'BE' and r['mfe_r'] == 1.
