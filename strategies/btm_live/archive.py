"""Validate a fresh Level 1 observation journal and publish a read-only review bundle."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

RAW = 'BTML1-RAW-1'
BUNDLE = 'BTML1-REVIEW-1'
DAYS = {f'2026-12-{day:02d}' for day in range(7, 12)}
TEHRAN = timezone(timedelta(minutes=210))
NAME = re.compile(r'[A-Za-z0-9._-]{1,100}\Z')
LEVEL = re.compile(r'(EN|SL|TP[1-9][0-9]*)\Z')
UTC = timezone.utc


def clocks(ms, offset, basis):
    if basis not in ('server', 'utc') or not -840 <= offset <= 840:
        raise ValueError('invalid clock basis or offset')
    utc = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(milliseconds=ms)
    if basis == 'server':
        utc -= timedelta(minutes=offset)
    return (utc.astimezone(timezone(timedelta(minutes=offset))).isoformat(timespec='milliseconds'),
            utc.isoformat(timespec='milliseconds').replace('+00:00', 'Z'),
            utc.astimezone(TEHRAN).isoformat(timespec='milliseconds'))


def in_window(ms, offset, basis):
    _, utc, local = clocks(ms, offset, basis)
    return local[:10] in DAYS and '06:30:00.000' <= utc[11:23] < '08:30:00.000'


def number(text):
    if text == '':
        return None
    if not re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', text):
        raise ValueError('invalid price')
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError('invalid price') from exc
    if not value.is_finite() or value <= 0:
        raise ValueError('invalid price')
    return value


def verdict(side, bid, a, b):
    missing = [key for key, value in (('BID', bid), ('A', a), ('B', b)) if value is None]
    if missing:
        return 'UNKNOWN', 'MISSING_' + '_'.join(missing)
    lo, hi = sorted((a, b))
    if bid in (lo, hi):
        return 'FAIL', 'EDGE'
    if lo < bid < hi:
        return 'FAIL', 'INSIDE'
    if side == 'BUY' and bid > hi:
        return 'PASS', 'ABOVE'
    if side == 'SELL' and bid < lo:
        return 'PASS', 'BELOW'
    return 'FAIL', 'WRONG_SIDE'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def row(*cells):
    return '\t'.join(map(str, cells)) + '\n'


@dataclass
class Signal:
    id: str
    seq: int
    seen_ms: int
    side: str
    bar_time: int
    arrow_time: int
    arrow_price: str
    arrow_code: int
    m5_time: int
    reference_time: int
    a: str
    b: str
    bid: str
    ask: str
    status: str
    reason: str
    levels: list = field(default_factory=list)


@dataclass
class Capture:
    header: list
    signals: list
    ticks: list
    quality: list
    raw: bytes
    evidence: bytes | None = None


def load_capture(path, evidence_path=None):
    raw = Path(path).read_bytes()
    lines = raw.decode('utf-8-sig').splitlines()
    rows = [line.split('\t') for line in lines]
    if not rows or len(rows[0]) != 14 or rows[0][:2] != ['H', RAW]:
        raise ValueError('invalid capture header')
    h = rows[0]
    _, _, run, source, server, symbol, day, off, basis, n, k, b, d, evidence = h
    if (source not in ('synthetic', 'tester') or day not in DAYS or
            not all(NAME.fullmatch(v) and v not in ('.', '..') for v in (run, server, symbol, evidence)) or
            (n, k, b, d) != ('9', '26', '52', '26')):
        raise ValueError('invalid capture identity or cloud settings')
    offset = int(off)
    clocks(0, offset, basis)
    if not raw.endswith(b'\n') or rows[-1][:1] != ['Z'] or len(rows[-1]) != 5:
        raise ValueError('missing completion footer')
    evidence_data = None
    start = 1
    if source == 'tester':
        if evidence_path is None:
            raise ValueError('tester capture requires its evidence receipt')
        evidence_data = Path(evidence_path).read_bytes()
        receipt = evidence_data.decode('utf-8').removesuffix('\n').split('\t')
        if (len(receipt) != 26 or receipt[:7] != ['E', evidence, server, symbol, day, off, basis] or
                receipt[24] != run or not all(receipt[i] for i in (20, 21, 22, 25)) or
                len(rows) < 3 or rows[1] != ['V', sha(evidence_data)]):
            raise ValueError('evidence receipt does not match capture')
        start = 2
    signals, ticks, quality = {}, [], []
    level_count = 0
    for fields in rows[start:-1]:
        kind, *vals = fields
        if kind == 'T' and len(vals) == 5:
            seq, ms, bid, ask, frame = vals
            ms = int(ms)
            if (int(seq) != len(ticks) + 1 or (ticks and ms < ticks[-1][0]) or
                    not in_window(ms, offset, basis) or clocks(ms, offset, basis)[2][:10] != day or
                    frame not in ('READY', 'NOT_READY', 'UNREADABLE')):
                raise ValueError('invalid tick sequence, frame or session')
            bv, av = number(bid), number(ask)
            if bv is not None and av is not None and av < bv:
                raise ValueError('crossed quote')
            ticks.append((ms, bv, av, frame, bid, ask))
        elif kind == 'S' and len(vals) == 12:
            seq, side, bar, arrow, price, code, display, ref, a, b, status, reason = vals
            seq, bar, arrow, code, display, ref = map(int, (seq, bar, arrow, code, display, ref))
            if not ticks or seq != len(ticks) or seq in signals or side not in ('BUY', 'SELL'):
                raise ValueError('invalid or duplicate signal reference')
            ms, bv, _, frame, bid, ask = ticks[-1]
            server_s = ms // 1000 + (offset * 60 if basis == 'utc' else 0)
            if (frame != 'READY' or min(bar, arrow, display, ref, code) < 0 or
                    max(bar, arrow, display, ref) > server_s or
                    (display and not display <= server_s < display + 300) or
                    (ref and (not display or ref >= display)) or
                    (a or b) and not (display and ref) or
                    (arrow == 0) != (price == '')):
                raise ValueError('invalid price or bar reference')
            number(price)
            if verdict(side, bv, number(a), number(b)) != (status, reason):
                raise ValueError('inconsistent cloud verdict')
            signals[seq] = Signal(f'{run}:{seq}', seq, ms, side, bar, arrow, price, code,
                                  display, ref, a, b, bid, ask, status, reason)
        elif kind == 'L' and len(vals) == 4:
            parent, seq, key, price = vals
            parent, seq = int(parent), int(seq)
            if (parent not in signals or seq != len(ticks) or parent > seq or
                    ticks[-1][3] != 'READY' or not LEVEL.fullmatch(key)):
                raise ValueError('invalid level reference')
            number(price)  # Empty is a withdrawal, not an available level.
            levels = signals[parent].levels
            if any(s == seq and k == key for s, k, _ in levels):
                raise ValueError('duplicate level observation')
            levels.append((seq, key, price))
            level_count += 1
        elif kind == 'Q' and len(vals) == 2:
            seq, reason = vals
            if not ticks or int(seq) != len(ticks) or not NAME.fullmatch(reason):
                raise ValueError('invalid quality reference')
            quality.append((int(seq), reason))
        else:
            raise ValueError(f'unknown or malformed capture record {kind!r}')
    if list(map(int, rows[-1][1:])) != [len(ticks), len(signals), level_count, len(quality)]:
        raise ValueError('incorrect footer counts')
    return Capture(h, list(signals.values()), ticks, quality, raw, evidence_data)


def compare_ticks(capture, path):
    """Independent reference TSV: UTC epoch milliseconds, Bid and Ask in original order."""
    offset = int(capture.header[7]) * 60_000 if capture.header[8] == 'server' else 0
    rows = []
    for line in Path(path).read_text(encoding='utf-8-sig').splitlines():
        ms, bid, ask = line.split('\t')
        rows.append((int(ms), number(bid), number(ask)))
    return bool(rows) and rows == [(ms - offset, b, a) for ms, b, a, *_ in capture.ticks]


def _server_clocks(seconds, offset):
    return tuple(text.replace('.000', '') for text in clocks(seconds * 1000, offset, 'server')) if seconds else ('', '', '')


def publish(capture, destination, reference=None):
    h = capture.header
    _, _, run, source, server, symbol, day, off, basis, n, k, b, d, evidence = h
    offset = int(off)
    if source == 'tester':
        if capture.evidence is None or reference is None:
            raise ValueError('tester publication requires the evidence receipt and a broker tick reference')
        if not compare_ticks(capture, reference):
            raise ValueError('broker tick sequence differs from observation; capture retained, bundle not published')
    quality = ('SYNTHETIC' if source == 'synthetic' else
               'INCOMPLETE' if not capture.ticks or capture.quality or any(t[3] != 'READY' or None in t[1:3] for t in capture.ticks) else
               'TICKS_MATCHED_IDENTITY_REVIEW_PENDING' if reference is not None else 'UNVERIFIED_TICKS')
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    review = row('H', BUNDLE, run, source, server, symbol, day)
    pending = []
    for s in capture.signals:
        server_time, utc, local = clocks(s.seen_ms, offset, basis)
        seen_server_ms = s.seen_ms + (offset * 60_000 if basis == 'utc' else 0)
        review += row('S', s.id, s.seq, s.side, s.bar_time, s.arrow_time, s.arrow_price, s.arrow_code,
                      seen_server_ms, server_time, utc, local, s.bid, s.ask, s.m5_time, s.reference_time,
                      s.a, s.b, s.status, s.reason)
        level_records = []
        for seq, key, price in s.levels:
            ms = capture.ticks[seq - 1][0]
            observed_ms = ms + (offset * 60_000 if basis == 'utc' else 0)
            review += row('L', s.id, seq, observed_ms, key, price)
            lt = clocks(ms, offset, basis)
            level_records.append(dict(level=key, price=price or None, tick_seq=seq, server=lt[0], utc=lt[1], tehran=lt[2]))
        values = {key: price for seq, key, price in s.levels if seq == s.seq}
        span = [number(v) for v in (s.a, s.b) if v]
        pending.append((run, evidence, day, server, symbol, 'M1', s.id, s.seq, s.side,
                        *_server_clocks(s.bar_time, offset), *_server_clocks(s.arrow_time, offset), s.arrow_price,
                        server_time, utc, local, '', '', '', 'TARGET_UNSELECTED', s.bid, s.ask, 'Bid', 'M5',
                        *_server_clocks(s.m5_time, offset), *_server_clocks(s.reference_time, offset), s.a, s.b,
                        max(span) if len(span) == 2 else '', min(span) if len(span) == 2 else '', s.status, s.reason,
                        values.get('EN', ''), values.get('SL', ''), 'NOT_EVALUATED',
                        json.dumps(level_records, separators=(',', ':'))))
    unresolved = []
    for i, (seq, reason) in enumerate(capture.quality, 1):
        ms, _, _, _, bid, ask = capture.ticks[seq - 1]
        observed = clocks(ms, offset, basis)
        review += row('Q', seq, observed[2], reason)
        if reason in ('IDENTITY_UNCERTAIN', 'IDENTITY_REUSED', 'BASELINE_OR_UNPROVED_START', 'PUBLICATION_FRAME_UNREADABLE'):
            unresolved.append(dict(run_id=run, settings_id=evidence, session_date=day, server=server,
                                   symbol=symbol, signal_tf='M1', tick_seq=seq, role='UNRESOLVED',
                                   bid=bid, ask=ask, publication_confirmed='false', event_id=f'{run}:Q{i}',
                                   reason=reason, observed_time_server=observed[0],
                                   observed_time_utc=observed[1], observed_time_tehran=observed[2]))
    review = (review + row('Z', len(capture.signals), sum(len(s.levels) for s in capture.signals), len(capture.quality))).encode()
    (destination / 'review.tsv').write_bytes(review)
    (destination / 'capture.tsv').write_bytes(capture.raw)
    if capture.evidence is not None:
        (destination / 'evidence.tsv').write_bytes(capture.evidence)
    if reference is not None and source == 'tester':
        (destination / 'broker_ticks.tsv').write_bytes(Path(reference).read_bytes())
    with (destination / 'signals.csv').open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream)
        times = lambda prefix: tuple(f'{prefix}_{v}' for v in ('server', 'utc', 'tehran'))
        columns = ('run_id', 'settings_id', 'session_date', 'server', 'symbol', 'signal_tf', 'signal_id', 'tick_seq',
                   'direction', *times('signal_bar_time'), *times('arrow_time'), 'arrow_price', *times('first_seen_time'),
                   *times('levels_ready_time'), 'levels_status', 'bid', 'ask', 'comparison_basis', 'cloud_tf',
                   *times('cloud_display_bar_time'), *times('cloud_reference_bar_time'), 'span_a', 'span_b',
                   'cloud_top', 'cloud_bottom', 'cloud_status', 'cloud_reason', 'BTM_reference_entry', 'initial_sl',
                   'role', 'observed_levels', 'publication_confirmed', 'event_id', 'reason', *times('observed_time'))
        receipt = capture.evidence.decode('utf-8').removesuffix('\n').split('\t') if capture.evidence else []
        mode = (receipt[7], receipt[8], receipt[9], receipt[20]) if receipt else ('', '', '', '')
        writer.writerow((*columns, 'mode_field', 'mode_label', 'mode_value', 'btm_version_hash_ref'))
        for s, record in zip(capture.signals, pending, strict=True):
            writer.writerow((*record, 'true', s.id, '', *clocks(s.seen_ms, offset, basis), *mode))
        for event in unresolved:
            writer.writerow((*(event.get(col, '') for col in columns), *mode))
    manifest = row('M', BUNDLE, run, source, server, symbol, day, quality, len(capture.signals),
                   sum(len(s.levels) for s in capture.signals), len(capture.quality), len(capture.ticks),
                   n, k, b, d, sha(review), sha(capture.raw), sha((destination / 'signals.csv').read_bytes()), evidence,
                   sha((destination / 'broker_ticks.tsv').read_bytes()) if (destination / 'broker_ticks.tsv').is_file() else '',
                   sha(capture.evidence) if capture.evidence is not None else '').encode()
    (destination / 'manifest.tsv').write_bytes(manifest)
    (destination / 'ready.tmp').write_bytes(row('R', BUNDLE, sha(manifest)).encode())
    (destination / 'ready.tmp').rename(destination / 'ready.tsv')
    verify(destination)
    return destination


def verify(destination):
    p = Path(destination)
    ready = (p / 'ready.tsv').read_bytes()
    manifest = (p / 'manifest.tsv').read_bytes()
    if ready != row('R', BUNDLE, sha(manifest)).encode():
        raise ValueError('manifest hash mismatch')
    m = manifest.decode().rstrip('\n').split('\t')
    if (len(m) != 22 or m[:2] != ['M', BUNDLE] or m[3] not in ('tester', 'synthetic') or
            (m[3] == 'tester') != bool(m[21]) or (m[3] == 'tester') != bool(m[20])):
        raise ValueError('invalid manifest')
    payload = (p / 'review.tsv').read_bytes()
    if (sha(payload) != m[16] or sha((p / 'capture.tsv').read_bytes()) != m[17] or
            sha((p / 'signals.csv').read_bytes()) != m[18] or
            (m[20] and sha((p / 'broker_ticks.tsv').read_bytes()) != m[20]) or
            (m[21] and sha((p / 'evidence.tsv').read_bytes()) != m[21])):
        raise ValueError('bundle hash mismatch')
    if ready != (p / 'ready.tsv').read_bytes():
        raise ValueError('bundle changed while reading')
    return m, payload.decode()


def combine(children, destination):
    """Publish an ordered index of daily bundles without rewriting their IDs."""
    sources = [(Path(p), verify(p)[0]) for p in children]
    if not sources or len(sources) > len(DAYS):
        raise ValueError('expected one to five daily bundles')
    if len({m[6] for _, m in sources}) != len(sources) or len({m[2] for _, m in sources}) != len(sources):
        raise ValueError('duplicate day or run')
    if len({tuple(m[3:6]) for _, m in sources}) != 1:
        raise ValueError('mixed sources, servers or symbols')
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    index = row('I', BUNDLE, len(sources))
    for path, m in sorted(sources, key=lambda x: x[1][6]):
        day = m[6]
        if day not in DAYS:
            raise ValueError('invalid session day')
        child = destination / day
        child.mkdir()
        for name in ('manifest.tsv', 'review.tsv', 'capture.tsv', 'signals.csv', 'ready.tsv',
                     *(['broker_ticks.tsv'] if m[20] else []), *(['evidence.tsv'] if m[21] else [])):
            shutil.copyfile(path / name, child / name)
        verify(child)
        index += row('D', day, sha((child / 'ready.tsv').read_bytes()))
    (destination / 'index.tsv').write_bytes(index.encode())
    (destination / 'ready.tmp').write_bytes(row('I', BUNDLE, sha(index.encode())).encode())
    (destination / 'ready.tmp').rename(destination / 'ready.tsv')
    verify_index(destination)
    return destination


def verify_index(destination):
    p = Path(destination)
    ready = (p / 'ready.tsv').read_bytes()
    payload = (p / 'index.tsv').read_bytes()
    if ready != row('I', BUNDLE, sha(payload)).encode():
        raise ValueError('index hash mismatch')
    head, *days = [line.split('\t') for line in payload.decode().splitlines()]
    if head != ['I', BUNDLE, str(len(days))] or not 1 <= len(days) <= len(DAYS):
        raise ValueError('invalid index header')
    children = []
    previous = ''
    for kind, day, digest in days:
        if kind != 'D' or day not in DAYS or day <= previous:
            raise ValueError('invalid or duplicate session day')
        child = p / day
        if sha((child / 'ready.tsv').read_bytes()) != digest:
            raise ValueError('child hash mismatch')
        manifest, data = verify(child)
        if manifest[6] != day or any(m[2] == manifest[2] or m[3:6] != manifest[3:6] for m, _ in children):
            raise ValueError('invalid or duplicate child manifest')
        children.append((manifest, data))
        previous = day
    if ready != (p / 'ready.tsv').read_bytes():
        raise ValueError('index changed while reading')
    return children


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmd = parser.add_subparsers(dest='action', required=True)
    make = cmd.add_parser('publish')
    make.add_argument('capture', type=Path)
    make.add_argument('destination', type=Path)
    make.add_argument('--broker-ticks', type=Path)
    make.add_argument('--evidence', type=Path)
    stack = cmd.add_parser('combine')
    stack.add_argument('destination', type=Path)
    stack.add_argument('daily', nargs='+', type=Path)
    cmd.add_parser('verify').add_argument('destination', type=Path)
    args = parser.parse_args()
    try:
        if args.action == 'publish':
            publish(load_capture(args.capture, args.evidence), args.destination, args.broker_ticks)
        elif args.action == 'combine':
            combine(args.daily, args.destination)
        if (args.destination / 'index.tsv').is_file():
            manifests = [m for m, _ in verify_index(args.destination)]
        else:
            manifests = [verify(args.destination)[0]]
        for m in manifests:
            print(f'{m[6]} {m[2]}: {m[8]} signals; coverage={m[7]}')
    except (OSError, ValueError) as exc:
        parser.exit(1, f'{exc}\n')


if __name__ == '__main__':
    main()
