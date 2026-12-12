"""The study cache and the dashboards built from it."""
import base64
import gzip
import hashlib
import json
import re
from datetime import time
from types import SimpleNamespace

import pandas as pd
import pytest

from btm.config import load_config
from btm.review import study
from btm.review import study_dash as dash
from btm.review import study_report as report
from btm.review.archive import digest, load_archive, pack

SERVER = 'ePlanet-MT5'
SYMBOLS = ('EURUSD.st', 'GBPUSD.st')


def signal(symbol, tf, minute, value, status='CLOSED', score=85):
    """One evaluated signal, stored the way the study cache stores it."""
    opened = f'2026-11-03 10:{minute:02d}:00'
    ready = f'2026-11-03 10:{minute + dash.MINUTES[tf]:02d}:00'
    left = f'2026-11-03 12:{minute:02d}:00'
    trade = {'status': status, 'reason': None if status == 'CLOSED' else 'bar_gap', 'result_r': value,
             'entry_time': ready, 'exit_time': left if status == 'CLOSED' else None, 'ambiguous': False,
             'mfe_r': 1., 'mae_r': -1., 'log': [(ready, 'RO_BE', 101.)]}
    return {'id': f'{SERVER}|{symbol}|{tf}|{opened}', 'symbol': symbol, 'tf': tf, 'signal_bar_open': opened,
            'first_seen_time': opened, 'ready_time': ready, 'direction': 'BUY', 'score': score, 'entry': 101.,
            'sl': 99., 'tps': {1: 103.}, 'source': 'tester_replay', 'evidence_kind': 'raw_observation',
            'signal': {'as_of': opened, 'core_status': 'PASS', 'decision_time': None,
                       'levels': {'entry': 101., 'sl': 99., 'tps': {'1': 103.}, 'lines': [{'name': 'level_ep'}], 'risk': 2.}},
            'decision': {'as_of': ready, 'decision_time': ready, 'core_status': 'PASS', 'execution_status': 'READY',
                         'levels': {'entry': 101., 'sl': 99., 'tps': {'1': 103.}, 'lines': [{'name': 'level_ep'}], 'risk': 2.},
                         'mtf': {'defined': tf != 'M15',
                                 'last_closed': {'status': 'PASS' if tf != 'M15' else 'UNKNOWN',
                                                 'bar_time': '2026-11-03 10:00:00' if tf != 'M15' else None},
                                 'forming': {'status': 'PASS'}}},
            'outcome': {'coverage': {'status': 'COMPLETE' if status == 'CLOSED' else 'INCOMPLETE'},
                        'events': {'A1': {'time': left, 'price': 100.5, 'before_sl': True}},
                        'market_path': {'touches': [{'role': 'SL', 'time': left, 'price': 99., 'before_sl': False}]},
                        'policies': {mode: {policy: dict(trade) for policy in dash.MAIN} for mode in dash.MODES}}}


def verdicts(tf):
    return {'ALL_BTM': {'status': 'ACCEPTED', 'reason': 'archived'},
            'CORE_4_ONLY': {'status': 'ACCEPTED', 'reason': 'core_pass'},
            'CORE_4_PLUS_BASE': {'status': 'ACCEPTED', 'reason': 'base_pass'},
            'CORE_4_PLUS_M15': ({'status': 'UNKNOWN', 'reason': 'htf_undefined'} if tf == 'M15'
                                else {'status': 'ACCEPTED', 'reason': 'm15_pass'})}


@pytest.fixture
def evaluated(tmp_path):
    """A study folder, its batch folder with coverage, and the price folder."""
    rows = {('EURUSD.st', 'M5'): [signal('EURUSD.st', 'M5', 1, 1.), signal('EURUSD.st', 'M5', 2, -1.),
                                  signal('EURUSD.st', 'M5', 3, 7., status='INCOMPLETE')],
            ('GBPUSD.st', 'M5'): [signal('GBPUSD.st', 'M5', 5, .5)],
            ('EURUSD.st', 'M15'): [signal('EURUSD.st', 'M15', 10, -1., score=92)]}
    study_dir, batch, prices = tmp_path / 'study-test', tmp_path / 'harvest-test', tmp_path / 'prices'
    prices.mkdir()
    groups = []
    for (symbol, tf), members in rows.items():
        target = study_dir / 'groups' / f'{symbol}_{tf}.jsonl.gz'
        target.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(target, 'wt', encoding='utf-8') as stream:
            for row in members:
                stream.write(json.dumps(row) + '\n')
        groups.append(dict(symbol=symbol, tf=tf, journal=f'observations_{symbol}_{tf}_run.jsonl', fingerprint='f' * 16))
        for frame in ('M1', 'M5', 'M15'):
            bars = pd.DataFrame({'open': 100., 'high': 101., 'low': 99., 'close': 100.5},
                                  index=pd.date_range('2026-11-02', periods=40, freq=f'{dash.MINUTES[frame]}min'))
            bars.to_csv(prices / f'{symbol}_{frame}.csv', index_label='time', date_format='%Y.%m.%d %H:%M')
    batch.mkdir()
    (batch / 'coverage.csv').write_text(
        'symbol,tf,status,tag,run_id,observed_start,observed_end,ticks,broker_ticks,gaps,calculation_failures,'
        'write_errors,anchors,ready,incomplete,issues\n'
        'EURUSD.st,M5,complete,a,r,2026-10-29 00:00:00,2026-12-11 23:58:00,10,10,1,0,0,3,3,0,\n'
        'EURUSD.st,M15,review,b,r,2026-10-27 00:00:00,2026-12-11 23:58:00,,,,,,,,,tick_count_mismatch\n', encoding='utf-8')
    (batch / 'queue.json').write_text(json.dumps({'prices': str(prices)}), encoding='utf-8')
    header = dict(schema_version=1, engine=study.ENGINE, config='cfg', base_config='base', batch=str(batch),
                  server=SERVER, start='2026-11-01 00:00:00', until='2026-12-12 00:00:00', symbols=list(SYMBOLS),
                  timeframes=['M5', 'M15'], correlation_groups={}, session_windows={'XAUUSD.st': ['23:29:00', '01:35:00']},
                  default_window=['23:30', '00:30'], strategies={policy: [policy] for policy in dash.MAIN}, final_tp=3,
                  ichimoku={'tenkan': 9, 'kijun': 26, 'senkou_b': 52, 'displacement': 26}, intrabar_rule='pessimistic',
                  late_policy=None, holding_hours=48, confirmation_minutes=15, cluster_minutes=60, accepted={},
                  groups=groups, built='2026-12-13T01:00:00')
    (study_dir / 'study.json').write_text(json.dumps(header), encoding='utf-8')
    (study_dir / 'profiles.json').write_text(json.dumps({
        row['id']: verdicts(row['tf']) for members in rows.values() for row in members}), encoding='utf-8')
    return SimpleNamespace(study=study_dir, batch=batch, prices=prices, rows=rows, header=header)


def test_daily_break_is_read_from_the_minute_bars_and_weekends_are_ignored(tmp_path):
    week = pd.bdate_range('2026-11-02', '2026-11-06')      # Monday to Friday, without the weekend
    minutes = pd.DatetimeIndex([stamp for day in week for stamp in pd.date_range(day, periods=1440, freq='1min')])
    with_break = minutes[~((minutes.hour == 1))]            # no bars from 01:00 to 01:59
    pd.DataFrame({'time': with_break.strftime('%Y.%m.%d %H:%M')}).to_csv(tmp_path / 'BREAK.st_M1.csv', index=False)
    pd.DataFrame({'time': minutes.strftime('%Y.%m.%d %H:%M')}).to_csv(tmp_path / 'FLAT.st_M1.csv', index=False)
    windows = study.daily_breaks(tmp_path, ['BREAK.st', 'FLAT.st', 'MISSING.st'])
    # The break runs from the close of the 00:59 bar to the 02:00 bar, plus half an hour on both sides.
    assert windows == {'BREAK.st': (time(0, 30), time(2, 30))}


def test_scope_and_correlation_groups(cfg):
    symbols = {'DowJones.st', 'WTISPOT.st', 'EURUSD.st'}
    scoped = study.scoped_config(cfg, symbols)
    assert scoped.correlation_group('DowJones.st') == 'US_INDICES' and scoped.correlation_group('EURUSD.st') is None
    assert all(members == [symbol] for symbol, members in
               [(members[0], members) for members in scoped.symbols['correlation_groups'].values()])
    queue = {'start': '2026-11-01 00:00:00', 'until': '2026-12-12 00:00:00'}
    assert study.in_scope({'signal_bar_open': '2026-11-01 00:00:00', 'tf': 'M15'}, queue)
    # A bar that opened before the cutoff but closed after it is not part of the research.
    assert not study.in_scope({'signal_bar_open': '2026-12-11 23:55:00', 'tf': 'M15'}, queue)
    assert not study.in_scope({'signal_bar_open': '2026-10-31 23:50:00', 'tf': 'M5'}, queue)


def journal(path):
    """A one-signal capture with the line endings a capture on this machine writes."""
    stamp = '2026.11.03 10:00:00'
    trend = lambda name, price: dict(name=name, type='OBJ_TREND', time1=stamp, price1=price)
    panel = lambda name, text: dict(name='l4_dash_' + name, type='OBJ_LABEL', text=text)
    base = dict(schema_version=1, server=SERVER, symbol='EURUSD.st', tf='M5', run_id='run1', source='tester_replay')
    events = [dict(base, kind='coverage', event='start'),
              dict(base, kind='frame', revision=1, observed_at='2026.11.03 10:05:00', spread=None,
                   objects=[trend('level_ep', 101.), trend('level_sl', 99.), trend('level_tp1', 103.),
                            panel('time', 'Signal Time: ' + stamp), panel('signal', 'Latest Qualified: BUY'),
                            panel('score', 'Score: 90 / 100')])]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'\r\n'.join(json.dumps(e).encode() for e in events) + b'\r\n')
    return path


def test_a_packed_journal_reads_and_fingerprints_like_the_raw_one(tmp_path, cfg):
    raw = journal(tmp_path / 'tag' / 'observations_EURUSD.st_M5_tag_run1.jsonl')
    content = raw.read_bytes()
    before = load_archive([raw], SERVER), study.fingerprint(raw, 'prices', cfg)
    assert before[0][0]['entry'] == 101. and before[0][0]['ready_time'] == '2026-11-03 10:05:00'
    packed = pack(raw)
    assert packed.name == raw.name + '.gz' and not raw.exists()
    assert digest(packed) == hashlib.sha256(content).hexdigest()
    # The readers follow the raw name to the packed copy; nothing else changes for them.
    assert (load_archive([raw], SERVER), study.fingerprint(raw, 'prices', cfg)) == before
    assert load_archive([packed], SERVER) == before[0]
    assert pack(journal(raw)) == packed          # packed again, it is the very same file


def test_the_price_folder_is_identified_by_its_content_not_its_location(tmp_path):
    for name in ('here', 'there'):
        (tmp_path / name).mkdir()
    left, right = tmp_path / 'here' / 'EURUSD.st_M5.csv', tmp_path / 'there' / 'EURUSD.st_M5.csv'
    left.write_bytes(b'time,open\n2026.11.03 10:00,1.1\n')
    right.write_bytes(b'time,open\r\n2026.11.03 10:00,1.1\r\n')      # as git may check it out
    assert study.folder_digest(left.parent) == study.folder_digest(right.parent)
    right.write_bytes(b'time,open\n2026.11.03 10:00,1.2\n')
    assert study.folder_digest(left.parent) != study.folder_digest(right.parent)


def test_a_folder_is_found_by_name_where_the_repository_keeps_it(tmp_path):
    (tmp_path / 'out' / 'study-test').mkdir(parents=True)
    (tmp_path / 'raw' / 'eplanet-test').mkdir(parents=True)
    # The path another machine recorded is only a hint; the layout of the project is what holds.
    assert study.find_folder('Z:/elsewhere/eplanet-test', tmp_path / 'raw', 'eplanet-test') == tmp_path / 'raw' / 'eplanet-test'
    assert study.find_folder(str(tmp_path / 'raw' / 'eplanet-test'), tmp_path / 'raw', 'other') == tmp_path / 'raw' / 'eplanet-test'
    assert dash.batch_of(tmp_path / 'out' / 'study-test', {'batch': 'Z:/elsewhere/harvest-test'}) == tmp_path / 'out' / 'harvest-test'


def test_report_tables_carry_the_numbers_of_the_overview(evaluated):
    out = evaluated.study.parent / 'reports'
    report.build(SimpleNamespace(study=evaluated.study, out=out))
    text = (out / 'tables.md').read_text(encoding='utf-8')
    numbers = json.loads((out / 'numbers.json').read_text(encoding='utf-8'))
    stats = numbers['groups']['EURUSD.st|M5']['stats']['CORE_4_PLUS_BASE']['execution_simulated']['BASE']
    assert (stats['signals'], stats['closed'], stats['win_rate']) == (3, 2, .5)
    # The same numbers, as Persian text; a value that does not exist stays a dash.
    assert '| EURUSD.st | پنج‌دقیقه | ۳ | ۲ | ۱ | ۵۰٪ | ۰٫۰۰۰ | ۰٫۰ | ۱٫۰ | ۱٫۰۰ | ۱۱۵ |' in text
    assert '| EURUSD.st | پنج‌دقیقه | تأییدشده |' in text and '| EURUSD.st | پانزده‌دقیقه | نیازمند بررسی |' in text
    # A timeframe pools its symbols: the two closed trades of EURUSD and the one of GBPUSD.
    assert numbers['timeframes']['M5']['views_stats']['CORE_4_ONLY']['execution_simulated']['BASE']['closed'] == 3


def test_report_labels_are_the_labels_of_the_dashboards():
    shared = re.search(r'const labels=\{(.*?)\};', (dash.TEMPLATES / 'common.js').read_text(encoding='utf-8'), re.S)[1]
    shown = dict(re.findall(r"(\w+):'([^']*)'", shared))
    assert all(shown[key] == value for key, value in report.LABELS.items())


def test_statistics_count_only_closed_trades_in_decision_order(evaluated):
    header, profiles, groups = dash.load(evaluated.study)
    assert set(groups) == set(evaluated.rows)
    rows = groups['EURUSD.st', 'M5']
    assert [row['time'] for row in rows] == ['2026-11-03 10:06:00', '2026-11-03 10:07:00', '2026-11-03 10:08:00']
    assert all('log' not in trade for row in rows for mode in rows[0]['trade'].values() for trade in mode.values())
    stats = dash.trade_stats(rows, 'execution_simulated', 'BASE')
    assert (stats['signals'], stats['closed'], stats['unresolved'], stats['win_rate']) == (3, 2, 1, .5)
    # +1 then -1: the total is zero and the equity fell one unit from its peak.
    assert (stats['total_r'], stats['max_dd'], stats['ambiguous']) == (0., 1., 0)
    # Entry at the first tick after the signal bar (10:06 for a bar opened at 10:01), exit at 12:01.
    assert stats['avg_hold_min'] == 115 and stats['low_sample'] and stats['profit_factor'] == 1.
    assert dash.equity(rows, 'execution_simulated', 'BASE') == [
        ['2026-11-03 10:06:00', 1., 0.], ['2026-11-03 10:07:00', 0., 1.]]
    assert dash.equity(groups['EURUSD.st', 'M15'], 'execution_simulated', 'BASE') == [['2026-11-03 10:25:00', -1., 1.]]
    assert dash.score_bucket(rows[0]) == '80–89' and dash.score_bucket(groups['EURUSD.st', 'M15'][0]) == '90–100'
    assert dash.weekday(rows[0]) == 'Tuesday'


def test_overview_pairs_each_timeframe_except_m15(evaluated):
    header, profiles, groups = dash.load(evaluated.study)
    data = dash.overview(header, profiles, groups, dash.coverage_rows(evaluated.batch))
    json.dumps(data, allow_nan=False)
    assert set(data['groups']) == {'EURUSD.st|M5', 'GBPUSD.st|M5', 'EURUSD.st|M15'}
    assert data['groups']['EURUSD.st|M5']['views']['CORE_4_PLUS_BASE'] == {'ACCEPTED': 3}
    assert data['timeframes']['M5']['exit']['execution_simulated']['BASE']['closed'] == 3
    assert data['timeframes']['M15']['confirmation'] == {'UNDEFINED': 1}
    assert set(data['paired']) == {'M5'} and set(data['paired']['M5']) == set(dash.MODES)
    # The signal still open at a gap has no outcome and is counted as missing, never as zero.
    paired = data['paired']['M5']['execution_simulated']['BASE']
    assert paired['groups']['PASS']['n_signals'] == 4 and paired['coverage']['missing_outcomes'] == 1
    assert data['symbols']['EURUSD.st']['signals'] == 4
    assert [row['status'] for row in data['coverage']] == ['complete', 'review']
    assert data['coverage'][0]['ticks'] == 10 and data['coverage'][1]['ticks'] is None
    assert data['coverage'][1]['issues'] == 'tick_count_mismatch'


def test_pages_are_single_files_with_their_data_inside(evaluated):
    header, profiles, groups = dash.load(evaluated.study)
    prices, specs = evaluated.prices, {}
    coverage = dash.coverage_rows(evaluated.batch)
    overview = dash.page('overview.html', dash.overview(header, profiles, groups, coverage))
    assert '__DATA__' not in overview and '/*__COMMON_CSS__*/' not in overview
    assert '<script type="application/json" id="data">{"study"' in overview
    origin = pd.Timestamp(header['start'])
    payload = dash.symbol_page(evaluated.study, header, profiles, groups, coverage, prices, specs, 'EURUSD.st', origin)
    json.dumps(payload, allow_nan=False)
    assert [case['tf'] for case in payload['cases']] == ['M5', 'M5', 'M5', 'M15']
    assert payload['candles']['M5']['tf'] == 5 and len(payload['candles']['M1']['t']) == 40
    assert payload['candles']['M5']['t'][0] == 24 * 60            # the day before the study start
    assert 'log' not in payload['cases'][0]['outcome']['policies']['chart']['BASE']
    assert set(payload['paired']) == {'M5'}
    page = dash.page('symbol.html', payload, compressed=True)
    assert '__DATA__' not in page and 'DecompressionStream' in page
    blob = page.split('<script type="text/plain" id="payload">')[1].split('</script>')[0]
    assert json.loads(gzip.decompress(base64.b64decode(blob)))['symbol'] == 'EURUSD.st'


def test_build_writes_the_overview_and_every_symbol_page(evaluated, monkeypatch, cfg):
    out = evaluated.study.parent / 'pages'
    monkeypatch.setattr(dash, 'TEMPLATES', dash.TEMPLATES)
    dash.build(SimpleNamespace(study=evaluated.study, prices=evaluated.prices, out=out, page=None))
    assert sorted(path.name for path in out.glob('*.html')) == ['EURUSD.st.html', 'GBPUSD.st.html', 'index.html']
    dash.build(SimpleNamespace(study=evaluated.study, prices=evaluated.prices, out=out, page='overview'))
    assert (out / 'index.html').is_file()


@pytest.fixture
def cfg():
    return load_config()
