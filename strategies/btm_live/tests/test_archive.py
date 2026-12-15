import hashlib
import pytest

from strategies.btm_live import archive


RUN = 'fixture-07'
DAY = '2026-12-07'
# Simulated server UTC+02:00: 08:47:23 server, 06:47:23 UTC, 10:17:23 Tehran.
T = 1796633243000


def journal(tmp_path, *, finish=True, replay_quote=None):
    p = tmp_path / 'capture.tsv'
    rows = [
        ('H', 'BTML1-RAW-1', RUN, 'synthetic', 'fixture-server', 'XAUUSD.fixture', DAY,
         120, 'server', 9, 26, 52, 26, 'evidence-fixture'),
        ('T', 1, T, '100', '101', 'READY'),
        ('S', 1, 'BUY', T // 1000 - 203, T // 1000 - 203, '99', 233,
         T // 1000 - 143, T // 1000 - 7943, '99', '101', 'FAIL', 'INSIDE'),
        ('L', 1, 1, 'EN', '100'), ('L', 1, 1, 'SL', '97'), ('L', 1, 1, 'TP1', '109'),
        ('T', 2, T, replay_quote or '102', '103', 'READY'),
        ('S', 2, 'BUY', T // 1000 - 23, T // 1000 - 23, '101', 233,
         T // 1000 - 143, T // 1000 - 7943, '99', '101', 'PASS', 'ABOVE'),
        ('L', 1, 2, 'TP3', '113'),
        ('Q', 2, 'IDENTITY_UNCERTAIN'),
    ]
    if finish:
        rows.append(('Z', 2, 2, 4, 1))
    p.write_text('\n'.join('\t'.join(map(str, row)) for row in rows) + '\n', encoding='utf-8')
    return p


def test_first_observation_and_same_time_ids_survive_round_trip(tmp_path):
    capture = archive.load_capture(journal(tmp_path))
    assert [s.id for s in capture.signals] == [f'{RUN}:1', f'{RUN}:2']
    assert [s.status for s in capture.signals] == ['FAIL', 'PASS']
    assert capture.signals[0].reason == 'INSIDE'
    assert capture.signals[0].arrow_time != capture.signals[0].seen_ms // 1000
    assert archive.clocks(T, 120, 'server') == (
        '2026-12-07T08:47:23.000+02:00', '2026-12-07T06:47:23.000Z',
        '2026-12-07T10:17:23.000+03:30',
    )
    bundle = archive.publish(capture, tmp_path / 'bundle')
    manifest, review = archive.verify(bundle)
    assert manifest[3] == 'synthetic'
    assert review.count(f'{RUN}:1') == 5
    assert '\tTP3\t113' in review and '\tTP2\t' not in review
    csv = (bundle / 'signals.csv').read_text(encoding='utf-8')
    assert 'TARGET_UNSELECTED' in csv and 'TP3' in csv and 'TP2' not in csv
    assert (bundle / 'ready.tsv').read_text().split('\t')[-1].strip() == hashlib.sha256(
        (bundle / 'manifest.tsv').read_bytes()).hexdigest()


def test_withdrawn_level_and_ambiguous_observation_are_visible(tmp_path):
    import csv
    import json

    p = journal(tmp_path)
    text = p.read_text(encoding='utf-8').replace('Q\t2\tIDENTITY_UNCERTAIN', 'L\t1\t2\tSL\t\nQ\t2\tIDENTITY_UNCERTAIN')
    p.write_text(text.replace('Z\t2\t2\t4\t1', 'Z\t2\t2\t5\t1'), encoding='utf-8')
    dest = archive.publish(archive.load_capture(p), tmp_path / 'bundle')
    with (dest / 'signals.csv').open(encoding='utf-8', newline='') as stream:
        published, _, unresolved = list(csv.DictReader(stream))
    changes = json.loads(published['observed_levels'])
    assert changes[-1]['level'] == 'SL' and changes[-1]['price'] is None
    assert unresolved['publication_confirmed'] == 'false' and unresolved['signal_id'] == ''
    assert unresolved['role'] == 'UNRESOLVED' and unresolved['reason'] == 'IDENTITY_UNCERTAIN'
    assert unresolved['first_seen_time_tehran'] == '' and unresolved['observed_time_tehran'].endswith('+03:30')


def test_interrupted_capture_cannot_publish(tmp_path):
    with pytest.raises(ValueError, match='footer'):
        archive.load_capture(journal(tmp_path, finish=False))
    assert not (tmp_path / 'bundle').exists()


def test_modified_bundle_is_not_valid(tmp_path):
    b = archive.publish(archive.load_capture(journal(tmp_path)), tmp_path / 'bundle')
    f = b / 'review.tsv'
    f.write_bytes(f.read_bytes().replace(b'INSIDE', b'ABOVE'))
    with pytest.raises(ValueError, match='hash'):
        archive.verify(b)


def test_cannot_relabel_a_later_quote_as_a_pass(tmp_path):
    with pytest.raises(ValueError, match='cloud verdict'):
        archive.load_capture(journal(tmp_path, replay_quote='101'))


def test_tick_boundaries_for_all_five_days():
    from datetime import datetime
    for day in range(7, 12):
        edge = int(datetime.fromisoformat(f'2026-12-{day:02d}T06:30:00+00:00').timestamp()) * 1000
        assert not archive.in_window(edge - 1, 120, 'utc')
        assert archive.in_window(edge, 120, 'utc')
        assert archive.in_window(edge + 7_200_000 - 1, 120, 'utc')
        assert not archive.in_window(edge + 7_200_000, 120, 'utc')
        assert archive.in_window(edge + 7_200_000, 120, 'server')


def test_complete_tick_claim_requires_exact_order_and_repeats(tmp_path):
    p = journal(tmp_path)
    ref = tmp_path / 'broker.tsv'
    ref.write_text(f'{T - 7200000}\t100\t101\n{T - 7200000}\t102\t103\n', encoding='utf-8')
    assert archive.compare_ticks(archive.load_capture(p), ref)
    ref.write_text(f'{T - 7200000}\t102\t103\n{T - 7200000}\t100\t101\n', encoding='utf-8')
    assert not archive.compare_ticks(archive.load_capture(p), ref)


def test_tester_bundle_requires_the_exact_receipt(tmp_path):
    p = journal(tmp_path)
    evidence = tmp_path / 'evidence.tsv'
    receipt = ('E', 'evidence-fixture', 'fixture-server', 'XAUUSD.fixture', DAY, '120', 'server',
               'Mode', 'First', '0', '0', 'i:0', 'key', 'dir', 'bar', 'arrow-{key}',
               'en-{key}', 'sl-{key}', 'tp-{key}-{n}', '20', 'version-fixture', 'inputs-fixture',
               'offset-fixture', 'BUY|SELL|', RUN, 'real-ticks-config-fixture')
    evidence.write_bytes(('\t'.join(receipt) + '\n').encode())
    raw = p.read_bytes().replace(b'\tsynthetic\t', b'\ttester\t', 1)
    h, rest = raw.split(b'\n', 1)
    p.write_bytes(h + b'\nV\t' + hashlib.sha256(evidence.read_bytes()).hexdigest().encode() + b'\n' + rest)
    with pytest.raises(ValueError, match='receipt'):
        archive.load_capture(p)
    capture = archive.load_capture(p, evidence)
    with pytest.raises(ValueError, match='reference'):
        archive.publish(capture, tmp_path / 'unverified')
    assert not (tmp_path / 'unverified').exists()
    ref = tmp_path / 'broker.tsv'
    ref.write_text(f'{T - 7200000}\t100\t101\n{T - 7200000}\t102\t103\n', encoding='utf-8')
    bundle = archive.publish(capture, tmp_path / 'test-bundle', ref)
    assert archive.verify(bundle)[0][21] == hashlib.sha256(evidence.read_bytes()).hexdigest()
    assert (bundle / 'evidence.tsv').read_bytes() == evidence.read_bytes()
    import csv
    with (bundle / 'signals.csv').open(encoding='utf-8', newline='') as stream:
        signal = next(csv.DictReader(stream))
    assert (signal['mode_field'], signal['mode_label'], signal['mode_value']) == ('Mode', 'First', '0')
    assert signal['btm_version_hash_ref'] == 'version-fixture'
    (bundle / 'evidence.tsv').write_bytes(b'unrelated receipt')
    with pytest.raises(ValueError, match='hash'):
        archive.verify(bundle)


def test_pilot_bundle_keeps_original_ids_and_orders_days(tmp_path):
    p = journal(tmp_path)
    early = archive.publish(archive.load_capture(p), tmp_path / 'early')
    lines = p.read_text().replace(RUN, 'fixture-08').replace(DAY, '2026-12-08').splitlines()
    for i, line in enumerate(lines):
        parts = line.split('\t')
        for col in {'T': (2,), 'S': (3, 4, 7, 8)}.get(parts[0], ()):
            parts[col] = str(int(parts[col]) + (86400000 if parts[0] == 'T' else 86400))
        lines[i] = '\t'.join(parts)
    p.write_text('\n'.join(lines) + '\n')
    late = archive.publish(archive.load_capture(p), tmp_path / 'late')
    combined = archive.combine([late, early], tmp_path / 'pilot')
    children = archive.verify_index(combined)
    assert [m[6] for m, _ in children] == [DAY, '2026-12-08']
    assert [m[2] for m, _ in children] == [RUN, 'fixture-08']
    with (combined / DAY / 'review.tsv').open('ab') as stream:
        stream.write(b'corrupt')
    with pytest.raises(ValueError, match='hash'):
        archive.verify_index(combined)
    with pytest.raises(ValueError, match='duplicate'):
        archive.combine([early, early], tmp_path / 'bad')
