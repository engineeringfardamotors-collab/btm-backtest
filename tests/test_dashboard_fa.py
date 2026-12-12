import json
from types import SimpleNamespace

import numpy as np
import pandas as pd

from btm.review.dashboard_fa import ORIGINAL, POLICIES, chart, comparison_scenarios, outcome_charts, select_cases


def test_selection_keeps_originals_and_first_seven_distinct_price_covered_signals():
    keys = sorted(ORIGINAL) + [('US100.st', f'2026-12-10 {hour:02}:00:00') for hour in range(9)]
    cases = [dict(id=f'{s}/{t}', symbol=s, signal_bar_open=t) for s, t in keys]
    idx = pd.DatetimeIndex([t for _, t in keys if t != '2026-12-10 00:00:00'])
    market = SimpleNamespace(m5=pd.DataFrame(index=idx))
    selected = select_cases(cases[::-1], {s:market for s, _ in keys})
    got = {(c['symbol'], c['signal_bar_open']) for c in selected}
    assert len(got) == 10 and ORIGINAL <= got
    assert sorted(t for s,t in got-ORIGINAL) == [f'2026-12-10 {h:02}:00:00' for h in range(1,8)]


def test_chart_allows_missing_prices_and_projects_only_observed_cloud(cfg, bars):
    frame = bars.iloc[:120].copy()
    frame.loc[frame.index[-2], 'high'] = np.nan
    data = chart(frame, cfg)
    json.dumps(data, allow_nan=False)
    assert data['bars'][-2][2] is None
    assert data['bars'][-1][0] == frame.index[-1].strftime('%Y-%m-%d %H:%M')
    assert max(i for i,_ in data['lines']['a']) <= len(data['bars'])-1+data['future']
    assert max(i for i,_ in data['lines']['chikou']) == len(data['bars'])-1-data['future']


def test_revealed_charts_keep_decision_in_view_and_stop_at_coverage(cfg, bars):
    market = SimpleNamespace(m5=bars.copy(), native_m15=None)
    boundary, end = bars.index[241], bars.index[335]
    result = outcome_charts(market, cfg, boundary, end)
    for key, minutes in [('M5', 5), ('M15', 15)]:
        plotted = result[key]
        opens = pd.to_datetime([row[0] for row in plotted['bars']])
        duration = pd.Timedelta(minutes=minutes)
        assert np.isclose(plotted['boundary'], 26 + (boundary - opens[26]) / duration)
        assert opens[-1] + duration <= end < opens[-1] + 2 * duration
        assert all(plotted['lines'][line] for line in ('a', 'b', 'tenkan', 'kijun', 'chikou'))
    assert len(result['M5']['bars']) > 58
    market.m5.loc[end:, ['open', 'high', 'low', 'close']] *= 10
    assert outcome_charts(market, cfg, boundary, end) == result
    assert outcome_charts(market, cfg, boundary, None) == {}
    assert outcome_charts(market, cfg, boundary, boundary) == {}


def test_comparisons_keep_symbol_cohort_and_policy_paired():
    cases, records, profiles = [], [], {}
    values = [('US100.st', '2026-12-11 06:45:00', 'ACCEPTED', 1, 'CLOSED'),
              ('US100.st', '2026-12-11 07:00:00', 'REJECTED', -2, 'CLOSED'),
              ('US100.st', '2026-12-11 07:15:00', 'REJECTED', 3, 'CLOSED'),
              ('US100.st', '2026-12-11 07:30:00', 'UNKNOWN', 9, 'INCOMPLETE'),
              ('USDJPY.st', '2026-12-11 05:25:00', 'ACCEPTED', 7, 'CLOSED')]
    for symbol, opened, status, net, trade_status in values:
        cid = f'{symbol}/{opened}'
        cases.append(dict(id=cid, symbol=symbol, signal_bar_open=opened))
        profiles[cid] = {'CORE_4_PLUS_BASE': {'status': 'ACCEPTED'},
                         'CORE_4_PLUS_M15': {'status': status}}
        policies = {}
        for mode, scale in [('chart', 1), ('execution_simulated', 2)]:
            policies[mode] = {p: dict(status=trade_status, result_r=net * scale + i)
                              for i, p in enumerate(POLICIES)}
        records.append({'id': cid, 'result': {'policies': policies}})

    reports = comparison_scenarios(cases[::-1], profiles, records, min_n=30)
    index = reports['US100.st']
    base = index['all']['chart/BASE']
    assert base['groups']['FAIL']['win_rate'] == .5
    assert base['groups']['FAIL']['mean_net_r'] == .5
    assert base['groups']['FAIL']['total_net_r'] == 1
    assert base['groups']['UNKNOWN']['n_signals'] == 1
    assert base['groups']['UNKNOWN']['n_outcomes'] == 0
    assert base['removed_losses']['sum_net_r'] == -2
    assert base['missed_profits']['sum_net_r'] == 3
    assert base['drawdown'] == {'CORE_4_PLUS_BASE': 2, 'CORE_4_PLUS_M15': 0}
    assert index['old']['chart/BASE']['groups']['PASS']['n_signals'] == 1
    assert index['new']['chart/BASE']['groups']['PASS']['n_signals'] == 0
    assert index['all']['execution_simulated/BASE_RO_CLOSE']['removed_losses']['sum_net_r'] == -3
    assert reports['USDJPY.st']['all']['chart/BASE']['groups']['PASS']['total_net_r'] == 7
