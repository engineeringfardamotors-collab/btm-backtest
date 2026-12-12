"""Evaluate every harvested signal of a batch on its own timeframe and cache the results.

    py -3.12 -m btm.review.study build --batch data/out/harvest-nov-dec
    py -3.12 -m btm.review.study status --study data/out/study-nov-dec

One result file per (symbol, timeframe) is kept under <study>/groups and reused
while the journal, the price folder and the configuration are unchanged, so a
running harvest is evaluated as its jobs complete. Signals of one timeframe are
profiled together: the cluster rule then compares signals drawn on one chart
size. Correlation groups are cut to the harvested symbols, and the rollover
window of an instrument with a daily break is read from its own M1 bars.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from btm.config import Config, load_config
from btm.data.loaders import load_symbol, load_symbol_specs
from btm.data.market import bar_minutes, load_tf_market
from btm.review.archive import journal_path, load_archive, load_coverage, open_journal
from btm.review.evaluator import PROFILES, apply_profiles, snapshot
from btm.review.outcome import outcome

# Bump when the engine changes what a cached result would hold.
ENGINE = '2'
ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / 'data' / 'raw'
FIELDS = ('id', 'symbol', 'tf', 'signal_bar_open', 'first_seen_time', 'ready_time', 'direction', 'score',
          'entry', 'sl', 'tps', 'source', 'evidence_kind')
ORDER = {'M1': 1, 'M5': 5, 'M15': 15}
_WORK: dict = {}


def find_folder(recorded, root: Path, name: str) -> Path:
    """A folder where the harvesting machine recorded it, else by name under `root`.

    Queues and studies are moved between machines, so a recorded absolute path
    is only a hint; the repository layout is what holds.
    """
    path = Path(recorded)
    return path if path.is_dir() else root / name


def scoped_config(cfg: Config, symbols) -> Config:
    """Correlation groups keep only the harvested symbols.

    A member outside the study has no certified coverage, which would make every
    signal of its group UNKNOWN. Signals of the missing members are never seen.
    """
    groups = {name: [s for s in members if s in symbols]
              for name, members in (cfg.symbols.get('correlation_groups') or {}).items()}
    groups = {name: members for name, members in groups.items() if members}
    return Config(raw=cfg.raw, symbols={**cfg.symbols, 'correlation_groups': groups},
                  strategies=cfg.strategies, root=cfg.root)


def daily_breaks(prices, symbols, margin=30, shortest=30, min_days=3) -> dict:
    """Rollover windows read from each symbol's own M1 bars.

    The window is the daily trading break plus `margin` minutes on either side,
    when one break of at least `shortest` minutes recurs on `min_days` weekdays.
    A symbol without such a break keeps the configured default window.
    """
    windows = {}
    for symbol in symbols:
        rates = load_symbol(prices, symbol, 'M1')
        if rates is None:
            continue
        # A break runs from the close of the last bar before a gap to the first bar after it.
        step = rates.index.to_series().diff().iloc[1:]
        gap = ((step >= pd.Timedelta(minutes=shortest)) & (step < pd.Timedelta(days=1))).to_numpy()
        before, after = rates.index[:-1][gap], rates.index[1:][gap]
        keep = (after.day_of_week < 5)
        days: dict = {}
        for first, last in zip(before[keep], after[keep]):
            days.setdefault(((first + pd.Timedelta(minutes=1)).time(), last.time()), set()).add(first.date())
        if not days:
            continue
        (start, end), seen = max(days.items(), key=lambda item: len(item[1]))
        if len(seen) >= min_days:
            first = datetime.combine(date(2000, 1, 2), start) - timedelta(minutes=margin)
            last = datetime.combine(date(2000, 1, 2), end) + timedelta(minutes=margin)
            windows[symbol] = (first.time(), last.time())
    return windows


def complete_jobs(folder: Path):
    """Finished, verified captures of a batch queue with their archived journals."""
    queue = json.loads((folder / 'queue.json').read_text(encoding='utf-8'))
    items = []
    for job in queue['jobs']:
        attempt = job['attempts'][-1] if job['attempts'] else {}
        if job['status'] == 'complete' and attempt.get('journal'):
            items.append(dict(job=job, path=journal_path(folder / attempt['tag'] / attempt['journal'])))
    return queue, sorted(items, key=lambda item: (item['job']['symbol'], ORDER.get(item['job']['tf'], 99)))


def in_scope(case, queue) -> bool:
    """Signals whose bar opened and closed inside the research window."""
    opened = pd.Timestamp(case['signal_bar_open'])
    closed = opened + pd.Timedelta(minutes=bar_minutes(case.get('tf')))
    return pd.Timestamp(queue['start']) <= opened < pd.Timestamp(queue['until']) and closed <= pd.Timestamp(queue['until'])


def folder_digest(folder: Path) -> str:
    """Identity of a price folder by its content, so a cache also holds on another machine.

    Line endings are ignored: git may check the same bars out with another one.
    """
    digest = hashlib.sha256()
    for path in sorted(folder.iterdir()):
        if path.is_file():
            digest.update(path.name.encode() + b'\n' + path.read_bytes().replace(b'\r\n', b'\n'))
    return digest.hexdigest()[:16]


def fingerprint(path: Path, prices: str, cfg: Config) -> str:
    """Changes when the engine, the configuration, the price bars or the journal change."""
    digest = hashlib.sha256()
    digest.update(f'{ENGINE}|{cfg.hash}|{prices}\n'.encode())
    with open_journal(path) as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()[:16]


def group_name(item) -> str:
    return f"{item['job']['symbol']}_{item['job']['tf']}"


def _init(queue, prices, cfg):
    _WORK.update(queue=queue, prices=prices, cfg=cfg, specs=load_symbol_specs(prices))


def _evaluate(item):
    """Both snapshots and every policy of one (symbol, timeframe) capture."""
    queue, cfg = _WORK['queue'], _WORK['cfg']
    job = item['job']
    cases = [case for case in load_archive([item['path']], queue['server']) if in_scope(case, queue)]
    market = load_tf_market(_WORK['prices'], job['symbol'], job['tf'], cfg, _WORK['specs'])
    if market is None:
        raise ValueError(f"No price bars for {job['symbol']} {job['tf']}")
    rows = []
    for case in cases:
        decision = snapshot(case, market, cfg, 'decision')
        signal = snapshot(case, market, cfg, 'signal_bar')
        rows.append({**{key: case.get(key) for key in FIELDS}, 'signal': signal, 'decision': decision,
                     'outcome': outcome(case, market, cfg, decision)})
    target: Path = item['target']
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix('.copying')
    with gzip.open(temp, 'wt', encoding='utf-8', newline='\n') as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False, separators=(',', ':')) + '\n')
    os.replace(temp, target)
    return len(rows)


def read_group(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    with gzip.open(path, 'rt', encoding='utf-8') as stream:
        return [json.loads(line) for line in stream if line.strip()]


def write_json(path: Path, value):
    publish(path, json.dumps(value, ensure_ascii=False, default=str, indent=1))


def publish(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.copying')
    temp.write_text(text, encoding='utf-8')
    os.replace(temp, path)


def profile_groups(study: Path, queue, items, cfg: Config, windows: dict) -> dict:
    """Apply the four views per timeframe and store every verdict by case id."""
    coverage: dict = {}
    for item in items:
        reports = [r for r in load_coverage([item['path']], queue['server']) if r['status'] == 'closed']
        spans = [(r['observed_start'], r['observed_end']) for r in reports if r['observed_start'] and r['observed_end']]
        if spans:
            coverage.setdefault(item['job']['tf'], {})[item['job']['symbol']] = spans
    result = {}
    for tf in ORDER:
        cases, snapshots = [], {}
        for item in items:
            if item['job']['tf'] == tf:
                for row in read_group(study / 'groups' / f"{group_name(item)}.jsonl.gz"):
                    cases.append({'id': row['id'], 'symbol': row['symbol']})
                    snapshots[row['id']] = row['decision']
        if cases:
            result.update(apply_profiles(cases, snapshots, cfg, coverage=coverage.get(tf, {}),
                                         session_windows=windows))
    write_json(study / 'profiles.json', result)
    return result


def build(args):
    folder = args.batch.resolve()
    study = (args.study or folder.parent / f"study-{folder.name.removeprefix('harvest-')}").resolve()
    queue, items = complete_jobs(folder)
    if not items:
        raise ValueError('The batch has no completed capture yet')
    prices = args.prices or find_folder(queue['prices'], RAW, Path(queue['prices']).name)
    identity = folder_digest(prices)
    base = load_config()
    symbols = {item['job']['symbol'] for item in items}
    windows = daily_breaks(prices, symbols)
    cfg = scoped_config(base, symbols)
    for item in items:
        item['name'] = group_name(item)
        item['target'] = study / 'groups' / f"{item['name']}.jsonl.gz"
        meta = study / 'groups' / f"{item['name']}.json"
        item['fingerprint'] = fingerprint(item['path'], identity, cfg)
        current = json.loads(meta.read_text(encoding='utf-8')) if meta.is_file() else {}
        item['current'] = (current.get('fingerprint') == item['fingerprint'] and item['target'].is_file()
                           and current.get('signals') == current.get('evaluated'))
    todo = [item for item in items if not item['current']]
    print(f"{len(items)} completed captures, {len(todo)} to evaluate in {study}", flush=True)
    if todo:
        with ProcessPoolExecutor(max_workers=args.workers, initializer=_init, initargs=(queue, prices, cfg)) as pool:
            for item, count in zip(todo, pool.map(_evaluate, todo)):
                # The stored count proves that the file was written to its end.
                write_json(study / 'groups' / f"{item['name']}.json",
                           dict(fingerprint=item['fingerprint'], signals=count, evaluated=count))
                print(f"{item['name']}: {count} signals evaluated", flush=True)
    profiles = profile_groups(study, queue, items, cfg, windows)
    accepted = {name: sum(view[name]['status'] == 'ACCEPTED' for view in profiles.values()) for name in PROFILES}
    header = dict(schema_version=1, engine=ENGINE, config=cfg.hash, base_config=base.hash,
                  batch=str(folder), server=queue['server'], start=queue['start'], until=queue['until'],
                  prices=prices.name, prices_digest=identity,
                  symbols=sorted(symbols), timeframes=sorted({item['job']['tf'] for item in items}, key=ORDER.get),
                  correlation_groups=cfg.symbols.get('correlation_groups') or {},
                  session_windows={symbol: [t.isoformat() for t in window] for symbol, window in windows.items()},
                  default_window=cfg.get('filters.rollover.default_window'),
                  strategies=cfg.strategies, final_tp=cfg.get('sim.final_tp'), ichimoku=cfg['ichimoku'],
                  intrabar_rule=cfg.get('sim.intrabar_rule'), late_policy=cfg.get('review.late_policy'),
                  holding_hours=cfg.get('sim.max_holding_bars', 576) * 5 / 60,
                  confirmation_minutes=cfg.get('recording.mtf.tf_minutes'),
                  cluster_minutes=cfg.get('filters.cluster.window_minutes'), accepted=accepted,
                  groups=[dict(symbol=item['job']['symbol'], tf=item['job']['tf'], journal=item['path'].name,
                               fingerprint=item['fingerprint']) for item in items],
                  built=datetime.now().isoformat(timespec='seconds'))
    write_json(study / 'study.json', header)
    print(f"Study written to {study} ({len(profiles)} signals)", flush=True)


def status(args):
    study = args.study.resolve()
    header = json.loads((study / 'study.json').read_text(encoding='utf-8'))
    profiles = json.loads((study / 'profiles.json').read_text(encoding='utf-8'))
    print(header['start'], '->', header['until'], 'config', header['config'])
    rows = {}
    for cid, view in profiles.items():
        _, symbol, tf, _ = cid.split('|')
        rows.setdefault((symbol, tf), []).append(view)
    for (symbol, tf), views in sorted(rows.items(), key=lambda item: (item[0][0], ORDER.get(item[0][1], 99))):
        accepted = [sum(view[name]['status'] == 'ACCEPTED' for view in views) for name in PROFILES]
        print(f"{symbol:14} {tf:3} signals {len(views):5}  accepted per view {accepted}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='action', required=True)
    run = commands.add_parser('build')
    run.add_argument('--batch', type=Path, required=True)
    run.add_argument('--study', type=Path, help='Default: data/out/study-<batch name without "harvest-">')
    run.add_argument('--prices', type=Path)
    run.add_argument('--workers', type=int, default=2, help='A visual harvest keeps running beside this')
    show = commands.add_parser('status')
    show.add_argument('--study', type=Path, required=True)
    args = parser.parse_args(argv)
    build(args) if args.action == 'build' else status(args)


if __name__ == '__main__':
    main()
