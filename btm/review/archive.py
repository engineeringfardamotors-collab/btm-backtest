"""Observed BTM signals, in broker server time. No OHLC or reconstructed levels.

load_archive accepts capture JSONL, SignalExporter object CSV and legacy harvest CSV.
Each revision is a full snapshot, not a patch. Frames contain every BTM object on
one chart, including unmatched objects. Only a level's first time anchor identifies
its signal. A chart dump's object creation timestamps are *not* observation times.
A journal is read raw (`*.jsonl`) or gzip-packed (`*.jsonl.gz`); pack() turns the
first into the second without changing a byte of its content.
"""
from __future__ import annotations

import csv
from collections import defaultdict
from datetime import datetime
import gzip
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import shutil
from urllib.parse import quote


_HIST = re.compile(r'l4_hist_(\d{4}\.\d\d\.\d\d \d\d:\d\d:\d\d)(_score)?$')
_LINE = re.compile(r'level_(ep|sl|tp([1-9]\d*))$')
_LEGACY = re.compile(r'harvest_(.+?)_(M\d+|H\d+|D1|W1|MN1)(?:_|$)')


def _time(value):
    if not value:
        return None
    return datetime.fromisoformat(str(value).strip().replace('.', '-', 2)).isoformat(' ', timespec='seconds')


def _num(value):
    if value is None or value == '':
        return None
    n = float(value)
    return n if math.isfinite(n) else None


def _object(raw):
    obj = dict(raw)
    for key in ('time1', 'time2', 'time3', 'create_time'):
        obj[key] = _time(obj.get(key))
    for key in ('price1', 'price2', 'price3'):
        obj[key] = _num(obj.get(key)) or None  # exporter uses zero for absent coordinates
    for key in ('color', 'arrow_code', 'subwindow', 'anchor', 'ray_right', 'style', 'width'):
        if obj.get(key) not in (None, ''):
            obj[key] = int(obj[key])
    return obj


def _level(name, price, obj=None):
    suffix, num = _LINE.fullmatch(name).groups()
    item = dict(obj or {})
    item.update(name=name, kind={'ep': 'entry', 'sl': 'sl'}.get(suffix, 'tp'),
                number=int(num) if num else None, price=price, price1=price,
                time1=item.get('time1'), time2=item.get('time2'), price2=item.get('price2'), source='observed')
    return item


def _snapshot(objects, levels, direction, score, label, issues):
    prices = {x['kind']: x['price'] for x in levels}
    return dict(direction=direction, score=score, label_time=label, entry=prices.get('entry'),
                sl=prices.get('sl'), tps={x['number']: x['price'] for x in levels if x['kind'] == 'tp'},
                levels=levels, objects=objects, issues=sorted(issues))


def _match(pattern, text):
    match = re.fullmatch(pattern, text.strip(), flags=re.I)
    return match.group(1) if match else None


def _chart(rows):
    """Return per-signal states, indexed by observed anchor (or panel time alone)."""
    hist = defaultdict(list)
    panel, lines, labels = {}, {}, {}
    for row in rows:
        name = row['name']
        match = _HIST.fullmatch(name)
        if match:
            hist[_time(match[1])].append(_object(row))
        elif name.startswith('l4_dash_'):
            panel[name] = _object(row)
        elif _LINE.fullmatch(name):
            lines[name] = _object(row)
        elif name in ('level_ep_', 'level_sl_') or re.fullmatch(r'level_tp_\d+', name):
            labels[name] = _object(row)
    text = lambda name: panel.get('l4_dash_' + name, {}).get('text', '')
    stamp = _match(r'Signal Time:\s*(\d{4}\.\d\d\.\d\d \d\d:\d\d(?::\d\d)?)', text('time'))
    label = _time(stamp)
    dash_dir = _match(r'Latest Qualified:\s*(BUY|SELL)', text('signal'))
    dash_score = _num(_match(r'Score:\s*(\d+(?:\.\d+)?)\s*/\s*100', text('score')))
    times = set(hist)
    if label:
        times.add(label)
    states = {}
    for bar in sorted(times):
        current = bar == label
        objects = list(hist[bar])
        issues = set()
        levels = []
        directions, scores = set(), set()
        for obj in objects:
            if obj['time1'] != bar:
                issues.add('history_anchor_mismatch')
                continue
            if obj['name'].endswith('_score'):
                match = re.fullmatch(r'([BS])\s+(\d+(?:\.\d+)?)', obj.get('text', '').strip(), flags=re.I)
                if match:
                    directions.add('BUY' if match[1].upper() == 'B' else 'SELL')
                    scores.add(float(match[2]))
        if current:
            objects.extend(panel.values())
            if dash_dir:
                directions.add(dash_dir.upper())
            if dash_score is not None:
                scores.add(dash_score)
        # A stale line can coexist with a new panel. Keep its unmatched geometry
        # in the raw frame only. A text label at the right endpoint cannot identify a signal.
        if current or (not panel and hist[bar]):
            for name, obj in sorted(lines.items()):
                if obj['time1'] != bar or obj['type'] != 'OBJ_TREND':
                    issues.add('unmatched_level:' + name)
                    continue
                objects.append(obj)
                if obj['price1'] is None or obj['price1'] <= 0:
                    issues.add('missing_price:' + name)
                    continue
                levels.append(_level(name, obj['price1'], obj))
                label_name = name.replace('level_tp', 'level_tp_') if 'tp' in name else name + '_'
                tip = labels.get(label_name)
                if tip and obj['time2'] and tip['time1'] == obj['time2'] and tip['price1'] == obj['price2']:
                    objects.append(tip)
        if len(directions) > 1:
            issues.add('direction_conflict')
        if len(scores) > 1:
            issues.add('score_conflict')
        states[bar] = _snapshot(sorted(objects, key=lambda o: o['name']), levels,
                                next(iter(directions)) if len(directions) == 1 else None,
                                next(iter(scores)) if len(scores) == 1 else None,
                                label if current else None, issues)
    return states


def _legacy(row):
    levels = []
    for key, val in row.items():
        if key not in ('entry', 'sl') and not re.fullmatch(r'tp[1-9]\d*', key):
            continue
        p = _num(val)
        if p is not None and p > 0:
            levels.append(_level('level_' + ('ep' if key == 'entry' else key), p))
    bar = _time(row['signal_time'])
    if not bar:
        raise ValueError('missing legacy signal_time')
    direction = row['direction'].strip().upper()
    state = _snapshot([], levels, direction if direction in ('BUY', 'SELL') else None,
                      _num(row.get('score')), None, ['legacy_geometry_and_anchors_unknown'])
    return bar, state


def _ready(row):
    if row['entry'] is None or row['sl'] is None or row['score'] is None:
        return False
    return ((row['direction'] == 'BUY' and row['entry'] > row['sl']) or
            (row['direction'] == 'SELL' and row['entry'] < row['sl']))


def _paths(paths):
    if isinstance(paths, (str, Path)):
        paths = [paths]
    return sorted({journal_path(Path(path).resolve()) for path in paths})


def journal_path(path) -> Path:
    """The journal itself, or its packed copy once the raw file has been removed."""
    path = Path(path)
    packed = path.with_name(path.name + '.gz')
    return packed if not path.is_file() and packed.is_file() else path


def open_journal(path):
    """Open a journal for reading, raw or gzip-packed."""
    path = journal_path(path)
    return gzip.open(path, 'rb') if path.name.endswith('.gz') else path.open('rb')


def digest(path) -> str:
    """SHA-256 of the content a journal holds, whatever its storage."""
    with open_journal(path) as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _zipped_digest(path) -> str:
    with gzip.open(path, 'rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def pack(path) -> Path:
    """Replace a raw journal with a byte-exact gzip copy, for storage in git.

    git rewrites the line endings of a text file; a compressed copy keeps the
    bytes the capture wrote. The header names no file and no time, so the same
    journal always packs to the same bytes. The copy is read back and compared
    with the original before the original is removed.
    """
    path = Path(path)
    target = path.with_name(path.name + '.gz')
    if not target.is_file():
        temp = target.with_name(target.name + '.copying')
        with path.open('rb') as source, temp.open('wb') as sink:
            with gzip.GzipFile(filename='', mode='wb', fileobj=sink, mtime=0, compresslevel=9) as zipped:
                shutil.copyfileobj(source, zipped, 1 << 20)
        if _zipped_digest(temp) != digest(path):
            temp.unlink()
            raise ValueError(f'{path}: the packed copy does not read back as the original')
        os.replace(temp, target)
    if _zipped_digest(target) != digest(path):
        raise ValueError(f'{path}: an older packed copy differs from the journal')
    path.unlink()
    return target


def _events(path, server):
    last = None
    with open_journal(path) as stream:
        for line_no, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                try:
                    event = json.loads(line)
                except (UnicodeDecodeError, json.JSONDecodeError):
                    # The writer commits newline-terminated frames. An interrupted
                    # final append must not discard earlier committed evidence.
                    if last is None or line.endswith(b'\n'):
                        raise
                    yield {**{k: last[k] for k in ('symbol', 'tf', 'source', 'run_id', 'server')},
                           'kind': 'coverage', 'event': 'truncated_append', 'line': line_no}
                    return
                if event['schema_version'] != 1 or event['kind'] not in ('coverage', 'frame'):
                    raise ValueError('unknown capture schema/event')
                if event['source'] not in ('tester_replay', 'live_capture'):
                    raise ValueError('unknown capture source')
                if event['server'] and event['server'] != server:
                    raise ValueError('capture server does not match requested server')
                if not all(event[k] for k in ('run_id', 'symbol', 'tf')):
                    raise ValueError('missing chart/run identity')
                last = event
                yield event
            except (ValueError, KeyError) as exc:
                raise ValueError(f'{path}:{line_no}: {exc}') from exc


def _run_key(e):
    return e['symbol'], e['tf'], e['source'], e['run_id']


def _revision(state, source, kind, when=None, run=None, revision=None, spread=None):
    return dict(state, source=source, evidence_kind=kind, observed_at=_time(when), run_id=run,
                revision=revision, spread=_num(spread))


def _collect(paths, server):
    records, frames = defaultdict(list), defaultdict(dict)
    for path in _paths(paths):
        if path.name.endswith(('.jsonl', '.jsonl.gz')):
            for e in _events(path, server):
                if e['kind'] == 'frame':
                    batch = frames[_run_key(e)]
                    seq = e['revision']
                    if seq in batch and e != batch[seq]:
                        raise ValueError(f'{path}: conflicting copies of frame {seq} in run {e["run_id"]}')
                    batch[seq] = e
            continue
        # FILE_ANSI is Windows' system code page. Object/signal identifiers are
        # ASCII; replacement characters in optional broker tooltips are avoided.
        try:
            text = path.read_text(encoding='utf-8-sig')
        except UnicodeDecodeError:
            text = path.read_text(encoding='mbcs' if os.name == 'nt' else 'cp1252')
        csv_rows = csv.DictReader(io.StringIO(text, newline=''))
        headers = set(csv_rows.fieldnames or ())
        if {'name', 'type', 'symbol', 'tf', 'time1', 'price1'} <= headers:
            charts = defaultdict(list)
            for row in csv_rows:
                charts[row['symbol'], row['tf']].append(row)
            for (sym, tf), rows in charts.items():
                for bar, state in _chart(rows).items():
                    records[sym, tf, bar].append(_revision(state, 'retrospective_chart', 'object_dump'))
        elif {'signal_time', 'direction', 'entry', 'sl'} <= headers:
            match = _LEGACY.match(path.stem)
            for row in csv_rows:
                sym = row.get('symbol') or (match[1] if match else None)
                tf = row.get('tf') or (match[2] if match else None)
                if not sym or not tf:
                    raise ValueError(f'{path}: missing symbol or timeframe')
                bar, state = _legacy(row)
                records[sym, tf, bar].append(_revision(state, 'tester_replay', 'legacy_harvest',
                                                      row.get('detected_at'), spread=row.get('spread_at_signal')))
        else:
            raise ValueError(f'{path}: unknown archive CSV schema')
    for (sym, tf, source, run), batch in frames.items():
        previous = {}
        for seq, frame in sorted(batch.items()):
            when = _time(frame['observed_at'])
            if not when:
                raise ValueError(f'{run}: missing frame observation time')
            states = _chart(frame['objects'])
            for bar in sorted(previous.keys() | states.keys()):
                state = states.get(bar)
                if state == previous.get(bar):
                    continue
                if state is None:
                    state = _snapshot([], [], None, None, None, ['signal_objects_removed'])
                records[sym, tf, bar].append(_revision(state, source, 'raw_observation', when, run, seq, frame['spread']))
            previous = states
    return records


def load_archive(paths, server) -> list[dict]:
    """Load observed snapshots. Nullable timestamps are naive ISO strings to seconds.

    `id` is independent of run, path, score and direction. `tps` uses integer TP
    numbers. Raw source/run histories are independent. Each distinct legacy row
    or retrospective snapshot is independent because it has no run identity.
    The deterministic default prefers raw, then legacy, then retrospective, with
    source/run identity breaking ties. Use `histories` to choose another run.
    `revisions` includes removals, and `latest_revision` is the current state.
    Top-level prices describe the last ready observation, falling back to the
    latest non-removed observation. Never use that projection for as-of analysis.
    """
    result = []
    rank = {'raw_observation': 0, 'legacy_harvest': 1, 'object_dump': 2}
    for (symbol, tf, bar), rows in _collect(paths, server).items():
        groups = defaultdict(dict)
        for row in rows:
            payload = json.dumps(row, sort_keys=True)
            identity = row['run_id'] or hashlib.sha256(payload.encode()).hexdigest()
            key = rank[row['evidence_kind']], row['source'], identity
            groups[key][payload] = row
        histories = []
        for (_, source, identity), distinct in sorted(groups.items()):
            revisions = sorted(distinct.values(), key=lambda r: r['revision'] or 0)
            last = revisions[-1]
            ready = [r for r in revisions if _ready(r)]
            nonremoved = [r for r in revisions if 'signal_objects_removed' not in r['issues']]
            first = revisions[0]['observed_at'] if last['evidence_kind'] == 'raw_observation' else None
            histories.append(dict(history_id=f'{source}/{identity}', source=source, run_id=last['run_id'],
                                  evidence_kind=last['evidence_kind'], first_seen_time=first,
                                  ready_time=ready[0]['observed_at'] if ready else None,
                                  last_ready_revision=ready[-1] if ready else None,
                                  last_signal_revision=nonremoved[-1], latest_revision=last, revisions=revisions))
        history = histories[0]
        sid = '|'.join(quote(part, safe='.-_') for part in (server, symbol, tf, bar))
        state = history['last_ready_revision'] or history['last_signal_revision']
        result.append(dict(state, **{k: history[k] for k in ('first_seen_time', 'ready_time', 'last_ready_revision',
                                                            'latest_revision', 'revisions')},
                           id=sid, server=server, symbol=symbol, tf=tf, signal_bar_open=bar,
                           selected_history=history['history_id'], histories=histories))
    return sorted(result, key=lambda r: (r['signal_bar_open'], r['symbol'], r['tf'], r['id']))


def load_coverage(paths, server) -> list[dict]:
    """Per-run observed tick bounds and capture health. An unclosed run is incomplete.

    Tick gaps may include market closures. Legacy/dump coverage and tick-model
    quality are unknown. Requested bounds are optional user-supplied metadata.
    """
    groups, bounds, legacy = defaultdict(dict), {}, []
    for path in _paths(paths):
        if not path.name.endswith(('.jsonl', '.jsonl.gz')):
            legacy.append(dict(path=str(path), data_quality='unknown', status='unknown',
                               requested_start=None, requested_end=None, observed_start=None, observed_end=None))
            continue
        for event in _events(path, server):
            key = _run_key(event)
            group = groups[key]
            if event['kind'] == 'coverage':
                group[json.dumps(event, sort_keys=True)] = event
            stamp = _time(event.get('observed_at'))
            if stamp:
                start, end = bounds.get(key, (stamp, stamp))
                bounds[key] = min(start, stamp), max(end, stamp)
    result = []
    for key, distinct in sorted(groups.items()):
        symbol, tf, source, run = key
        first_stamp, last_stamp = bounds.get(key, (None, None))
        # Read overlapping copies deterministically; 'end' follows status at the same tick.
        events = sorted(distinct.values(), key=lambda e: (e.get('ticks', 0), e['event'] == 'end', e.get('observed_at') or ''))
        last = events[-1] if events else {}
        end = last.get('event') == 'end'
        errors = any(e.get('write_errors', 0) or e['event'] in ('indicator_error', 'truncated_append')
                     for e in events)
        status = 'closed' if end and not errors else 'error' if errors else 'interrupted'
        result.append(dict(last, server=server, symbol=symbol, tf=tf, source=source, run_id=run, status=status,
                           requested_start=_time(last.get('requested_start')), requested_end=_time(last.get('requested_end')),
                           observed_start=_time(last.get('observed_start')) or first_stamp,
                           observed_end=max(filter(None, (_time(last.get('observed_end')), last_stamp)), default=None),
                           data_quality=last.get('data_quality', 'unknown'), events=events))
    return result + legacy
