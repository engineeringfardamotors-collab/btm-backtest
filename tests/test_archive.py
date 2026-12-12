"""Archive contracts using real exporter geometry and legacy rows.

JSONL fixtures deliberately vary the real object's presence/order to exercise
transition logic. Their write times and test-only changes are not replay evidence.
"""
import csv
import json
from pathlib import Path

import pytest

from btm.review.archive import load_archive, load_coverage


ROOT = Path(__file__).resolve().parents[1]
DUMP = ROOT / 'reference/screenshots/objects_XAUUSD.st_M5.csv'
LEGACY = ROOT / 'data/raw/harvest_US100.st_M5_check1_unique.csv'
BAR = '2026-12-11 19:45:00'
SERVER = 'archive-test'


@pytest.fixture
def objects():
    with DUMP.open(encoding='utf-8-sig', newline='') as stream:
        return [r for r in csv.DictReader(stream) if r['name'].startswith(('level_', 'l4_'))]


def frame(seq, rows, stamp, run='replay1', source='tester_replay'):
    return dict(schema_version=1, server=SERVER, symbol='XAUUSD.st', tf='M5', run_id=run,
                source=source, revision=seq, kind='frame', observed_at=stamp, spread=None, objects=rows)


def capture(path, *events):
    path.write_text(''.join(json.dumps(e) + '\n' for e in events), encoding='utf-8')
    return path


def test_real_legacy_and_retrospective():
    cases = load_archive([DUMP, LEGACY, LEGACY], SERVER)
    assert len(cases) == 18
    us = next(r for r in cases if r['signal_bar_open'] == '2026-12-11 10:55:00')
    assert (us['entry'], us['sl'], us['score'], us['direction']) == (25681.73, 25777.09, 90, 'SELL')
    assert us['source'] == 'tester_replay' and us['evidence_kind'] == 'legacy_harvest'
    assert us['ready_time'] == '2026-12-11 11:00:00'
    assert us['first_seen_time'] is us['label_time'] is None
    assert set(us['tps']) == set(range(1, 11))
    assert us['objects'] == [] and all(level['time1'] is None for level in us['levels'])
    gold = next(r for r in cases if r['symbol'] == 'XAUUSD.st')
    assert gold['source'] == 'retrospective_chart'
    assert gold['signal_bar_open'] == gold['label_time'] == BAR
    assert gold['ready_time'] is gold['first_seen_time'] is gold['observed_at'] is None
    entry = next(level for level in gold['levels'] if level['kind'] == 'entry')
    assert (entry['price'], entry['time1'], entry['time2']) == (3715.57, BAR, '2026-12-11 20:50:00')
    assert all(level['source'] == 'observed' for level in gold['levels'])
    assert any(o['type'] == 'OBJ_ARROW' and o['arrow_code'] == 233 for o in gold['objects'])


def test_legacy_missing_targets_and_unknown_run_identity(tmp_path):
    with LEGACY.open(newline='') as f:
        reader = csv.DictReader(f)
        row = next(reader)
    row['tp2'] = ''
    row['detected_at'] = ''
    file = tmp_path / LEGACY.name
    with file.open('w', newline='') as out:
        w = csv.DictWriter(out, fieldnames=row)
        w.writeheader()
        w.writerows([row, row, {**row, 'sl': ''}])
    case, = load_archive(file, SERVER)
    assert len(case['histories']) == 2
    for h in case['histories']:
        r, = h['revisions']
        assert 2 not in r['tps'] and r['tps'][3] == float(row['tp3'])
        assert r['observed_at'] is h['first_seen_time'] is h['ready_time'] is h['run_id'] is None


def test_changed_removed_levels_and_idempotent_reimport(tmp_path, objects):
    arrow_panel = [r for r in objects if r['name'].startswith('l4_')]
    partial = [r for r in objects if r['name'] not in ('level_tp2', 'level_tp_2')]
    changed = [{**r, 'price1': '3715.56'} if r['name'] == 'level_ep' else r for r in partial]
    missing_entry = [r for r in changed if r['name'] != 'level_ep']
    inputs = [arrow_panel, partial, list(reversed(partial)), changed, missing_entry, []]
    stamps = [f'2026-12-11 19:50:0{i}' for i in range(len(inputs))]
    file = capture(tmp_path/'run.jsonl', *(frame(i+1, rows, t) for i, (rows, t) in enumerate(zip(inputs, stamps))))
    duplicate = tmp_path/'duplicate.jsonl'
    duplicate.write_bytes(file.read_bytes())
    case, = load_archive([file, duplicate], SERVER)
    revs = case['revisions']
    assert [r['revision'] for r in revs] == [1, 2, 4, 5, 6]
    assert case['first_seen_time'] == stamps[0] and case['ready_time'] == stamps[1]
    assert revs[0]['entry'] is None and revs[0]['tps'] == {}
    assert revs[1]['entry'] == 3715.57 and set(revs[1]['tps']) == set(range(1, 11)) - {2}
    assert revs[2]['entry'] == 3715.56
    assert revs[3]['entry'] is None and not any(l['kind'] == 'entry' for l in revs[3]['levels'])
    assert revs[4]['issues'] == ['signal_objects_removed']
    assert case['latest_revision'] == revs[-1] and case['last_ready_revision'] == revs[2]
    assert case['entry'] == 3715.56 and case['direction'] == 'BUY'
    assert load_archive(file, SERVER) == [case]


def test_new_panel_cannot_claim_a_previous_common_anchor(tmp_path, objects):
    relabel = [{**row, 'text': 'Signal Time: 2026.12.11 20:00'} if row['name'] == 'l4_dash_time' else row
               for row in objects]
    # A right endpoint coinciding with the panel does not establish ownership either.
    relabel = [{**r, 'time2': '2026.12.11 20:00:00'} if r['type'] == 'OBJ_TREND' else r for r in relabel]
    file = capture(tmp_path/'frames.jsonl', frame(1, objects, '2026-12-11 19:50:00'),
                   frame(2, relabel, '2026-12-11 20:05:00'))
    old, new = load_archive(file, SERVER)
    assert old['id'] != new['id']
    assert old['last_ready_revision']['entry'] == 3715.57
    assert new['entry'] is new['sl'] is new['ready_time'] is None
    assert new['tps'] == {} and new['levels'] == []
    assert 'unmatched_level:level_ep' in new['issues']
    assert not any(o['name'].startswith('level_') for o in new['objects'])


def test_separate_runs_sources_and_untimed_dump(tmp_path, objects):
    partial = [r for r in objects if r['name'] != 'level_ep']
    f = capture(tmp_path/'runs.jsonl', frame(1, partial, '2026-12-11 19:50:00', 'a'),
                frame(1, objects, '2026-12-11 20:05:00', 'b'),
                frame(1, objects, '2026-12-11 20:30:00', 'a', 'live_capture'))
    case, = load_archive([f, DUMP], SERVER)
    assert len(case['histories']) == 4
    assert len(case['revisions']) == 1
    for history in case['histories']:
        r, = history['revisions']
        assert history['source'] == r['source'] and history['run_id'] == r['run_id']
        if history['run_id'] == 'a' and history['source'] == 'tester_replay':
            assert history['ready_time'] is None
        if history['run_id'] == 'b':
            assert history['ready_time'] == history['first_seen_time'] == '2026-12-11 20:05:00'
    assert case['selected_history'] == case['histories'][0]['history_id']
    assert load_archive(DUMP, SERVER)[0]['id'] == case['id']
    assert load_archive(DUMP, 'another-server')[0]['id'] != case['id']
    with pytest.raises(ValueError, match='server'):
        load_archive(f, 'another-server')


def test_torn_final_append_retains_committed_frames_and_reports_error(tmp_path, objects):
    f = capture(tmp_path/'archive.jsonl', frame(1, objects, BAR))
    with f.open('ab') as stream:
        stream.write(b'{"kind":"frame"')
    case, = load_archive(f, SERVER)
    assert case['ready_time'] == BAR
    report, = load_coverage(f, SERVER)
    assert report['status'] == 'error' and report['events'][-1]['event'] == 'truncated_append'
    assert report['observed_start'] == BAR == report['observed_end']
    with f.open('ab') as stream:
        stream.write(b'\n')
    with pytest.raises(ValueError, match=r'archive.jsonl:2'):
        load_archive(f, SERVER)


def test_conflicting_frames_fail_with_context(tmp_path, objects):
    f = capture(tmp_path/'conflict.jsonl', frame(1, objects, BAR), frame(1, [], BAR))
    with pytest.raises(ValueError, match='conflicting copies of frame 1 in run replay1'):
        load_archive(f, SERVER)


def test_coverage_without_signals_and_interrupted_run(tmp_path):
    start = dict(schema_version=1, server=SERVER, symbol='XAUUSD.st', tf='M5', source='tester_replay',
                 run_id='r', kind='coverage', event='start', ticks=0, observed_at=None,
                 requested_start='2026.12.11 00:00:00', requested_end='2026.12.11 23:59:59',
                 observed_start=None, observed_end=None, data_quality='unknown')
    status = dict(start, event='status', ticks=1, observed_at=BAR, observed_start=BAR, observed_end=BAR,
                  calculation_ok=False, panel_seen=False, write_errors=0, gap_count=0)
    gap = dict(status, event='tick_gap', ticks=2, gap_count=1, previous_tick=BAR,
               observed_at='2026.12.11 20:00:00', observed_end='2026.12.11 20:00:00')
    f = capture(tmp_path/'coverage.jsonl', start, status, gap)
    assert load_archive(f, SERVER) == []
    report, = load_coverage(f, SERVER)
    assert report['status'] == 'interrupted' and report['gap_count'] == 1
    assert report['observed_start'] == BAR and report['observed_end'] == '2026-12-11 20:00:00'
    assert report['requested_start'] == '2026-12-11 00:00:00'
    assert report['calculation_ok'] is report['panel_seen'] is False
    f = capture(f, start, status, gap, dict(gap, event='end', write_errors=1))
    assert load_coverage(f, SERVER)[0]['status'] == 'error'
    assert load_coverage(DUMP, SERVER)[0]['status'] == 'unknown'
