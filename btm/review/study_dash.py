"""Persian dashboards for an evaluated batch: one overview page and one explorer per symbol.

    py -3.12 -m btm.review.study_dash build --study data/out/study-nov-dec
    py -3.12 -m btm.review.study_dash build --study data/out/study-nov-dec --page overview

Charts are drawn in the browser from a candle store of the price folder, so
each page is a single file that opens without a server. An explorer page
carries its data gzip-compressed and needs a browser from 2023 or later. The
overview is computed from a slim record per signal; the full record of one
symbol is read only while its own page is written, which keeps memory low.
"""
from __future__ import annotations

import argparse
import base64
import csv
import gzip
import json
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from btm.analytics.metrics import max_drawdown
from btm.data.loaders import load_symbol, load_symbol_specs
from btm.review.evaluator import PROFILES, compare_m15
from btm.review.study import ORDER, RAW, find_folder, publish

TEMPLATES = Path(__file__).with_name('templates')
MINUTES = {'M1': 1, 'M5': 5, 'M15': 15}
MODES = ('execution_simulated', 'chart')
SIMULATED, BASE = 'execution_simulated', PROFILES[2]
MAIN = ('BASE', 'BASE_RO_CLOSE', 'BASE_RO_BE', 'CORE')
KEEP = ('status', 'reason', 'hypothetical', 'entry_time', 'entry_price', 'exit_time', 'exit_price', 'exit_reason',
        'result_r', 'remaining', 'ambiguous', 'mfe_r', 'mae_r', 'result_r_bounds', 'exit_time_precision',
        'entry_spread', 'entry_spread_source', 'counterfactual')
SCORES = ((0, 59), (60, 69), (70, 79), (80, 89), (90, 100))
WEEKDAYS = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')
MIN_N = 30


def group_file(study: Path, item):
    return study / 'groups' / f"{item['symbol']}_{item['tf']}.jsonl.gz"


def rows_of(study: Path, item):
    """Full evaluated signals of one (symbol, timeframe), one line at a time."""
    path = group_file(study, item)
    if path.is_file():
        with gzip.open(path, 'rt', encoding='utf-8') as stream:
            for line in stream:
                if line.strip():
                    yield json.loads(line)


def load(study: Path):
    """Study header, every profile verdict, and a slim record per signal by (symbol, timeframe)."""
    header = json.loads((study / 'study.json').read_text(encoding='utf-8'))
    profiles = json.loads((study / 'profiles.json').read_text(encoding='utf-8'))
    groups = {}
    for item in header['groups']:
        rows = [slim(row, profiles[row['id']]) for row in rows_of(study, item)]
        if rows:
            groups[item['symbol'], item['tf']] = rows
    return header, profiles, groups


def coverage_rows(batch: Path):
    with (batch / 'coverage.csv').open(encoding='utf-8', newline='') as stream:
        rows = list(csv.DictReader(stream))
    for row in rows:
        for key in ('ticks', 'broker_ticks', 'gaps', 'anchors', 'ready', 'incomplete', 'calculation_failures', 'write_errors'):
            row[key] = int(row[key]) if row.get(key) not in (None, '') else None
    return rows


def minutes_between(leave, arrive):
    return (pd.Timestamp(arrive) - pd.Timestamp(leave)).total_seconds() / 60 if leave and arrive else None


def slim(row, view):
    """What every aggregate needs from one signal."""
    decision, mtf = row['decision'], row['decision']['mtf']
    confirmation = 'UNDEFINED' if not mtf.get('defined', True) else (mtf.get('last_closed') or {}).get('status')
    return {'id': row['id'], 'symbol': row['symbol'], 'tf': row['tf'],
            'time': decision.get('decision_time') or decision.get('as_of') or '',
            'views': [view[name]['status'] for name in PROFILES],
            'reasons': {name: view[name]['reason'] for name in PROFILES[2:]},
            'core': decision['core_status'], 'execution': decision['execution_status'], 'confirmation': confirmation,
            'coverage': row['outcome']['coverage'].get('status'), 'ready': bool(row.get('ready_time')),
            'direction': row['direction'], 'score': row.get('score'),
            'trade': {mode: {policy: (trade['status'], trade.get('result_r'), bool(trade.get('ambiguous')),
                                    minutes_between(trade.get('entry_time'), trade.get('exit_time')))
                             for policy, trade in policies.items()}
                      for mode, policies in row['outcome']['policies'].items()}}


def compact(row, view):
    """One signal for its explorer page, without the per-trade bookkeeping the page never shows."""
    def snapshot(snap):
        return {**{k: v for k, v in snap.items() if k != 'levels'},
                'levels': {k: v for k, v in snap['levels'].items() if k != 'lines'}}
    policies = {mode: {name: {k: trade.get(k) for k in KEEP} for name, trade in rows.items()}
                for mode, rows in row['outcome']['policies'].items()}
    return {**{k: row[k] for k in ('id', 'tf', 'signal_bar_open', 'first_seen_time', 'ready_time', 'direction',
                                   'score', 'entry', 'sl', 'tps') if k in row},
            'signal': snapshot(row['signal']), 'decision': snapshot(row['decision']),
            'outcome': {**{k: v for k, v in row['outcome'].items() if k != 'policies'}, 'policies': policies},
            'profiles': view}


def candles(prices, symbol, tf, digits, origin):
    """Bars known to the page: minutes since the study start, prices at the symbol's digits."""
    rates = load_symbol(prices, symbol, tf)
    if rates is None:
        return None
    minutes = ((rates.index - origin).total_seconds() // 60).astype(int)
    return {'tf': MINUTES[tf], 't': minutes.tolist(),
            **{key: [round(float(v), digits) for v in rates[column]]
               for key, column in zip('ohlc', ('open', 'high', 'low', 'close'))}}


def ordered(rows):
    """Decision order: when a signal could first be acted on, then id."""
    return sorted(rows, key=lambda r: (r['time'], r['id']))


def accepted(rows, index):
    return [r for r in ordered(rows) if r['views'][index] == 'ACCEPTED']


def closed(rows, mode, policy):
    """(decision time, net R, ambiguous, minutes held). An unresolved trade is dropped, never zero."""
    out = []
    for row in rows:
        status, value, ambiguous, hold = row['trade'][mode][policy]
        if status == 'CLOSED' and value is not None:
            out.append((row['time'], value, ambiguous, hold))
    return out


def trade_stats(rows, mode, policy):
    trades = closed(rows, mode, policy)
    values = np.asarray([value for _, value, _, _ in trades], float)
    wins, losses = values[values > 0], values[values < 0]
    holds = [hold for _, _, _, hold in trades if hold is not None]
    return {'signals': len(rows), 'closed': len(trades), 'unresolved': len(rows) - len(trades),
            'win_rate': len(wins) / len(values) if len(values) else None,
            'mean_r': float(values.mean()) if len(values) else None,
            'total_r': float(values.sum()) if len(values) else None,
            'max_dd': max_drawdown(values) if len(values) else None,
            'profit_factor': float(wins.sum() / -losses.sum()) if len(losses) and losses.sum() < 0 else None,
            'avg_hold_min': float(np.mean(holds)) if holds else None,
            'ambiguous': sum(flag for _, _, flag, _ in trades),
            'low_sample': len(values) < MIN_N}


def equity(rows, mode, policy, limit=150):
    """Cumulative net R and the fall from the running peak, in decision order, thinned to `limit` points."""
    trades = closed(rows, mode, policy)
    if not trades:
        return []
    values = np.asarray([value for _, value, _, _ in trades], float)
    total = np.cumsum(values)
    peak = np.maximum.accumulate(np.r_[0.0, total])[1:]
    step = max(1, -(-len(values) // limit))
    index = sorted(set(range(0, len(values), step)) | {len(values) - 1})
    return [[trades[i][0], round(float(total[i]), 3), round(float(peak[i] - total[i]), 3)] for i in index]


def breakdown(rows, policy, key):
    """Win rate and mean R of closed simulated trades grouped by `key(signal)`."""
    buckets = {}
    for row in rows:
        status, value, _, _ = row['trade'][SIMULATED][policy]
        if status == 'CLOSED' and value is not None:
            buckets.setdefault(key(row), []).append(value)
    return {name: {'n': len(v), 'win_rate': sum(x > 0 for x in v) / len(v), 'mean_r': sum(v) / len(v), 'total_r': sum(v)}
            for name, v in buckets.items()}


def score_bucket(row):
    for low, high in SCORES:
        if row['score'] is not None and low <= row['score'] <= high:
            return f'{low}–{high}'
    return 'نامعلوم'


def weekday(row):
    return WEEKDAYS[datetime.fromisoformat(row['time']).weekday()]


def counts(rows, get):
    out: dict = {}
    for row in rows:
        value = get(row)
        out[value] = out.get(value, 0) + 1
    return dict(sorted(out.items(), key=lambda item: str(item[0])))


def group_summary(rows):
    return {'signals': len(rows),
            'core': counts(rows, lambda r: r['core']),
            'execution': counts(rows, lambda r: r['execution']),
            'views': {view: counts(rows, lambda r, i=i: r['views'][i]) for i, view in enumerate(PROFILES)},
            'reasons': {view: counts(rows, lambda r, i=i: r['reasons'][view]) for i, view in enumerate(PROFILES) if i >= 2},
            'confirmation': counts(rows, lambda r: r['confirmation']),
            'coverage': counts(rows, lambda r: r['coverage']),
            'ready': sum(row['ready'] for row in rows)}


def every_view(rows, policies):
    """Statistics of the signals each view accepts, for both price models."""
    return {view: {mode: {policy: trade_stats(accepted(rows, i), mode, policy) for policy in policies}
                   for mode in MODES} for i, view in enumerate(PROFILES)}


def paired(groups, keys, profiles, policies):
    """The exit policy with and without the higher-timeframe confirmation, per timeframe."""
    result = {}
    for tf in ORDER:
        if tf == 'M15':
            continue    # no higher timeframe is defined for a signal drawn on M15 itself
        rows = ordered([row for key, members in groups.items() if key in keys and key[1] == tf for row in members])
        if not rows:
            continue
        cases = [{'id': row['id'], 'symbol': row['symbol']} for row in rows]
        result[tf] = {mode: {policy: compare_m15(cases, profiles, {
            row['id']: row['trade'][mode][policy][1] if row['trade'][mode][policy][0] == 'CLOSED' else None
            for row in rows}, min_n=MIN_N) for policy in policies} for mode in MODES}
    return result


def overview(header, profiles, groups, coverage):
    data = {'study': header, 'coverage': coverage, 'views': list(PROFILES), 'main': list(MAIN),
            'min_n': MIN_N, 'groups': {}, 'timeframes': {}, 'symbols': {},
            'symbol_pages': {symbol: f'{symbol}.html' for symbol in header['symbols']}}
    for (symbol, tf), rows in sorted(groups.items(), key=lambda item: (item[0][0], ORDER.get(item[0][1], 99))):
        data['groups'][f'{symbol}|{tf}'] = {**group_summary(rows), 'symbol': symbol, 'tf': tf, 'stats': every_view(rows, MAIN)}
    for tf in sorted({tf for _, tf in groups}, key=ORDER.get):
        rows = ordered([row for key, members in groups.items() if key[1] == tf for row in members])
        base = accepted(rows, PROFILES.index(BASE))
        data['timeframes'][tf] = {
            **group_summary(rows),
            'exit': {mode: {policy: trade_stats(base, mode, policy) for policy in header['strategies']} for mode in MODES},
            'equity': {view: {mode: {policy: equity(accepted(rows, i), mode, policy) for policy in MAIN}
                              for mode in MODES} for i, view in enumerate(PROFILES)},
            'score': {policy: breakdown(base, policy, score_bucket) for policy in MAIN},
            'hour': {policy: breakdown(base, policy, lambda r: int(r['time'][11:13])) for policy in MAIN},
            'weekday': {policy: breakdown(base, policy, weekday) for policy in MAIN},
            'direction': {policy: breakdown(base, policy, lambda r: r['direction']) for policy in MAIN}}
    data['paired'] = paired(groups, set(groups), profiles, MAIN)
    for symbol in header['symbols']:
        rows = ordered([row for key, members in groups.items() if key[0] == symbol for row in members])
        if rows:
            data['symbols'][symbol] = {'signals': len(rows), **every_view(rows, MAIN)}
    return data


def symbol_page(study, header, profiles, groups, coverage, prices, specs, symbol, origin):
    digits = int(specs[symbol]['digits']) if symbol in specs else 5
    keys = sorted((key for key in groups if key[0] == symbol), key=lambda key: ORDER.get(key[1], 99))
    items = {(item['symbol'], item['tf']): item for item in header['groups']}
    cases = [compact(row, profiles[row['id']]) for key in keys for row in rows_of(study, items[key])]
    return {'symbol': symbol, 'digits': digits, 'origin': str(origin), 'study': header, 'main': list(MAIN), 'min_n': MIN_N,
            'views': list(PROFILES), 'policies': list(header['strategies']), 'ichimoku': header['ichimoku'],
            'coverage': [row for row in coverage if row['symbol'] == symbol],
            'candles': {tf: candles(prices, symbol, tf, digits, origin) for tf in MINUTES},
            'cases': cases, 'paired': paired(groups, set(keys), profiles, header['strategies']),
            'pages': {'overview': 'index.html', **{name: f'{name}.html' for name in header['symbols']}}}


def page(template: str, payload, compressed=False) -> str:
    text = (TEMPLATES / template).read_text(encoding='utf-8')
    for marker, name in (('/*__COMMON_CSS__*/', 'common.css'), ('/*__COMMON_JS__*/', 'common.js')):
        text = text.replace(marker, (TEMPLATES / name).read_text(encoding='utf-8'))
    assert text.count('__DATA__') == 1, template
    blob = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    if compressed:
        data = base64.b64encode(gzip.compress(blob.encode(), 6)).decode('ascii')
    else:
        data = blob.replace('<', '\\u003c')
    return text.replace('__DATA__', data)


def batch_of(study: Path, header):
    """The batch a study was built from, also after the project moved to another machine."""
    return find_folder(header['batch'], study.parent, study.name.replace('study', 'harvest', 1))


def build(args):
    study = args.study.resolve()
    header, profiles, groups = load(study)
    batch = batch_of(study, header)
    coverage = coverage_rows(batch)
    queue = json.loads((batch / 'queue.json').read_text(encoding='utf-8'))
    prices = args.prices or find_folder(queue['prices'], RAW, header.get('prices', Path(queue['prices']).name))
    specs = load_symbol_specs(prices)
    origin = pd.Timestamp(header['start'])
    out = args.out or study.parent / 'dashboards' / study.name.removeprefix('study-')
    if args.page in (None, 'overview'):
        publish(out / 'index.html', page('overview.html', overview(header, profiles, groups, coverage)))
        print(f'overview: {len(groups)} captures, {sum(len(rows) for rows in groups.values())} signals', flush=True)
    for symbol in header['symbols']:
        if args.page not in (None, symbol):
            continue
        publish(out / f'{symbol}.html', page('symbol.html', symbol_page(
            study, header, profiles, groups, coverage, prices, specs, symbol, origin), compressed=True))
        print(f"{symbol}: {sum(len(groups[key]) for key in groups if key[0] == symbol)} signals", flush=True)
    print(f'Dashboards written to {out}', flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='action', required=True)
    run = commands.add_parser('build')
    run.add_argument('--study', type=Path, required=True)
    run.add_argument('--prices', type=Path)
    run.add_argument('--out', type=Path, help='Default: <study parent>/dashboards/<study name without "study-">')
    run.add_argument('--page', help='Write only the overview or only one symbol page')
    args = parser.parse_args(argv)
    build(args)


if __name__ == '__main__':
    main()
