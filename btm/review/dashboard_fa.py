"""Build the ten-case Persian dashboard locally from the review engine's evidence."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from btm.config import ROOT, load_config
from btm.data.loaders import load_sessions, load_symbol, load_symbol_specs
from btm.data.market import load_market
from btm.indicators.ichimoku import from_config
from btm.review.archive import load_archive
from btm.review.evaluator import apply_profiles, compare_m15, snapshot
from btm.review.outcome import outcome
from btm.review.render import _history
from btm.sim.intrabar import load_ticks

ORIGINAL = {
    ('US100.st', '2026-12-11 10:55:00'), ('US100.st', '2026-12-11 06:45:00'),
    ('USDJPY.st', '2026-12-11 05:25:00'),
}
POLICIES = ('BASE', 'BASE_RO_CLOSE', 'BASE_RO_BE', 'CORE')


def select_cases(cases, markets):
    old, new = [], []
    for c in sorted(cases, key=lambda r: (r['signal_bar_open'], r['id'])):
        key = c['symbol'], c['signal_bar_open']
        if key in ORIGINAL:
            old.append(c)
            continue
        market = markets[c['symbol']]
        if market is not None and pd.Timestamp(key[1]) in market.m5.index and len(new) < 7:
            new.append(c)
    if len(old) != 3 or len(new) != 7 or len({c['id'] for c in old + new}) != 10:
        raise ValueError('Expected three original cases and seven distinct, price-covered additions')
    return sorted(old + new, key=lambda c: (c['signal_bar_open'], c['id']))


def chart(frame, cfg, count=58):
    """Use ordinal plot shifts. Unobserved projected slots have no future market times."""
    displacement = cfg['ichimoku']['displacement']
    bars = frame.tail(count + displacement).copy()
    if bars.empty:
        return {'bars': [], 'lines': {}, 'future': displacement}
    ich = from_config(frame, cfg).loc[bars.index]
    start = max(0, len(bars) - count)
    def points(series, shift=0):
        return [[i-start+shift, round(float(v), 7)] for i, v in enumerate(series)
                if i-start+shift >= 0 and pd.notna(v)]
    # Only observed candles feed both the current and the projected cloud.
    rows = [[t.strftime('%Y-%m-%d %H:%M'), *(float(v) if pd.notna(v) else None for v in vals)] for t, vals in
            zip(bars.index[start:], bars[['open','high','low','close']].iloc[start:].to_numpy())]
    return {'bars':rows, 'future':displacement, 'lines':{
        'tenkan':points(ich.tenkan), 'kijun':points(ich.kijun),
        'a':points(ich.span_a_raw,displacement), 'b':points(ich.span_b_raw,displacement),
        'chikou':points(bars.close,-displacement)}}


def outcome_charts(market, cfg, boundary, end):
    """Only revealed charts can use prices up to the end of observed coverage."""
    if not end or not boundary:
        return {}
    cutoff, boundary = pd.Timestamp(end), pd.Timestamp(boundary)
    if cutoff <= boundary:
        return {}
    m5, m15 = _history(market, cutoff, cfg)
    charts = {}
    for key, minutes, frame in [('M5', 5, m5), ('M15', 15, m15)]:
        duration = pd.Timedelta(minutes=minutes)
        frame = frame.loc[frame.index + duration <= cutoff]
        # Keep decision context even when the observed path is several days long.
        first = max(0, frame.index.searchsorted(boundary.floor(f'{minutes}min')) - 26)
        visible = frame.index[first:]
        if visible.empty or visible[-1] + duration <= boundary:
            continue
        data = chart(frame, cfg, count=len(visible))
        pos = visible.searchsorted(boundary, side='right') - 1
        if pos < 0:
            data['boundary'] = 0
        else:
            fraction = min(1.0, (boundary - visible[pos]) / duration)
            data['boundary'] = float(pos + fraction)
        charts[key] = data
    return charts


def comparison_scenarios(chosen, profiles, records, min_n):
    """Keep the paired baseline independent of the UI's profile/status filters."""
    results = {record['id']: record['result']['policies'] for record in records}
    comparisons = {}
    for symbol in sorted({case['symbol'] for case in chosen}):
        same_symbol = [case for case in chosen if case['symbol'] == symbol]
        by_cohort = comparisons[symbol] = {}
        for cohort in ('all', 'old', 'new'):
            subset = same_symbol
            if cohort != 'all':
                subset = [case for case in same_symbol
                          if ((symbol, case['signal_bar_open']) in ORIGINAL) == (cohort == 'old')]
            if not subset:
                continue
            scenarios = by_cohort[cohort] = {}
            for mode in ('chart', 'execution_simulated'):
                for policy in POLICIES:
                    net = {}
                    for case in subset:
                        trade = results[case['id']][mode][policy]
                        net[case['id']] = trade['result_r'] if trade['status'] == 'CLOSED' else None
                    scenarios[f'{mode}/{policy}'] = compare_m15(subset, profiles, net, min_n=min_n)
    return comparisons


def payload(cfg, data_dir):
    paths = [data_dir/'harvest_US100.st_M5_check1_unique.csv', ROOT/'reference/review_inputs/objects_USDJPY.st_M5.csv']
    cases = load_archive(paths, 'ePlanet-MT5')
    specs = load_symbol_specs(data_dir)
    markets = {}
    for symbol in {c['symbol'] for c in cases}:
        market = load_market(data_dir, symbol, cfg, specs)
        if market is not None:
            market.native_m15 = load_symbol(data_dir, symbol, 'M15')
            tick_path = data_dir / f'{symbol}_ticks.csv'
            if tick_path.is_file(): market.ticks = load_ticks(tick_path)
        markets[symbol] = market
    chosen = select_cases(cases, markets)
    decisions = {c['id']: snapshot(c, markets[c['symbol']], cfg, 'decision') for c in cases}
    profiles = apply_profiles(cases, decisions, cfg, session_windows=load_sessions(data_dir))
    records = []
    for c in chosen:
        cid, m = c['id'], markets[c['symbol']]
        signal = snapshot(c, m, cfg, 'signal_bar'); decision = decisions[cid]
        result = outcome(c, m, cfg, decision)
        result['policies'] = {mode:{p:result['policies'][mode][p] for p in POLICIES}
                              for mode in ('chart','execution_simulated')}
        charts = {}
        for snap in (signal, decision):
            if snap['as_of'] and snap['as_of'] not in charts:
                m5,m15 = _history(m,pd.Timestamp(snap['as_of']),cfg)
                charts[snap['as_of']] = {'M5':chart(m5,cfg), 'M15':chart(m15,cfg)}
        end = result['coverage'].get('end')
        result['charts'] = outcome_charts(m, cfg, decision['as_of'] or signal['as_of'], end)
        after = []
        if end:
            forward = m.m5.loc[pd.Timestamp(c['signal_bar_open']):pd.Timestamp(end)-pd.Timedelta(minutes=5)]
            after = [[str(t)[:16],float(row.close)] for t,row in forward.iterrows()]
        records.append({'id':cid,'symbol':c['symbol'],'open':c['signal_bar_open'],'side':c['direction'],
                        'score':c['score'],'new':(c['symbol'],c['signal_bar_open']) not in ORIGINAL,
                        'source':c['source'],'signal':signal,'decision':decision,'profiles':profiles[cid],
                        'charts':charts,'result':result,'after':after})
    comparisons = comparison_scenarios(chosen, profiles, records, cfg.get('analytics.min_n_warning', 30))
    return {'cases': records, 'comparisons': comparisons, 'hash': cfg.hash,
            'server': 'ePlanet-MT5', 'version': 2}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,default=ROOT/'data/out/داشبورد-بازبینی-سیگنال.html')
    args=parser.parse_args(argv); cfg=load_config(); report=payload(cfg,cfg.path('run.data_dir'))
    template=Path(__file__).with_name('dashboard_fa.html').read_text(encoding='utf-8')
    assert template.count('__REVIEW_DATA__')==1
    safe=json.dumps(report,ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<','\\u003c')
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(template.replace('__REVIEW_DATA__',safe),encoding='utf-8')
    print(f"{len(report['cases'])} signals -> {args.out}")


if __name__=='__main__': main()
