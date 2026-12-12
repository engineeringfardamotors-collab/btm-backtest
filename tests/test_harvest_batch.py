import json
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from btm import harvest_batch as hb


@pytest.fixture
def capture(tmp_path, monkeypatch):
    # Bar tick_volume counts bid changes only; the broker history counts bid and ask changes.
    monkeypatch.setattr(hb, 'broker_tick_count', lambda symbol, first, last: 5)
    symbol, tag, run_id = 'EURUSD.st', 'unique', 'test-run'
    day = '2026-12-11 00:00:00'
    job = dict(symbol=symbol, tf='M5', replay_start=day, tester_end='2026-12-12 00:00:00',
               status='running', attempts=[{'tag': tag, 'log_offsets': {}}])
    batch = dict(server=hb.SERVER, start=day, until=job['tester_end'], pilot=False,
                 prices=str(tmp_path), common=str(tmp_path), terminal=str(tmp_path/'terminal64.exe'),
                 data=str(tmp_path), jobs=[job])
    (tmp_path/tag).mkdir()
    logs = tmp_path/'Tester'/'logs'; logs.mkdir(parents=True)
    (logs/'20261212.log').write_text('Tester EURUSD.st,M5 (ePlanet-MT5): visual testing of '
        'Experts\\btm\\SignalHarvesterArchive.ex5 from 2026.12.11 00:00 to 2026.12.12 00:00\n', encoding='utf-16')
    (tmp_path/f'{symbol}_M1.csv').write_text('time,tick_volume\n2026.12.11 09:00,3\n2026.12.11 09:01,2\n')
    base = dict(symbol=symbol, tf='M5', server=hb.SERVER, run_id=run_id, schema_version=1, source='tester_replay')
    health = dict(kind='coverage', ticks=5, observed_start='2026.12.11 09:00:02', observed_end='2026.12.11 09:01:45',
                  observed_at='2026.12.11 09:01:45', calculation_ok=True, panel_seen=True, panel_present=True,
                  max_bars_calculated=1500, calculation_failures=0, write_errors=0, gap_count=0)
    events = [dict(base, kind='coverage', event='start', ticks=0),
              dict(base, kind='frame', revision=1, observed_at=health['observed_start'], spread=.00002, objects=[]),
              dict(base, **health, event='status'), dict(base, **health, event='end')]
    journal = tmp_path/f'observations_{symbol}_M5_{tag}_{run_id}.jsonl'
    journal.write_text(''.join(json.dumps(e)+'\n' for e in events))
    return batch, job, journal, events


def test_closed_healthy_zero_and_repeat_export(tmp_path, capture):
    batch, job, journal, _ = capture
    hb.finish(tmp_path, batch, job)
    assert job['status'] == 'complete'
    assert job['attempts'][0]['summary']['anchors'] == 0
    assert (tmp_path/'unique'/journal.name).read_bytes() == journal.read_bytes()
    hb.exports(tmp_path, batch)
    assert hb.read(tmp_path/'signals.json') == []


@pytest.mark.parametrize('problem', ['early_end', 'missing_end', 'no_panel', 'no_frames', 'wrong_count',
                                    'unavailable_history', 'wrong_tag'])
def test_suspicious_or_mismatched_job_pauses(tmp_path, capture, problem, monkeypatch):
    batch, job, journal, events = capture
    if problem == 'early_end':
        for e in events[-2:]:
            e.update(observed_at='2026.12.11 09:00:59', observed_end='2026.12.11 09:00:59')
    elif problem == 'missing_end':
        events.pop()
    elif problem == 'no_panel':
        events[-2]['panel_present'] = False
    elif problem == 'no_frames':
        events.pop(1)
    elif problem == 'wrong_count':
        events[-1]['ticks'] = 6
    elif problem == 'unavailable_history':
        monkeypatch.setattr(hb, 'broker_tick_count', lambda symbol, first, last: None)
    elif problem == 'wrong_tag':
        journal = journal.rename(tmp_path / journal.name.replace('_unique_', '_replay_'))
    journal.write_text(''.join(json.dumps(e)+'\n' for e in events))
    hb.finish(tmp_path, batch, job)
    assert job['status'] == 'review'
    assert hb.read(tmp_path/'signals.json') == []


def test_saved_launch_is_reconciled_without_replay(tmp_path, capture, monkeypatch):
    if hb.os.name != 'nt':
        pytest.skip('Windows runner')
    batch, _, _, _ = capture
    hb.save(tmp_path/'queue.json', batch)
    monkeypatch.setattr(hb, 'queue_lock', lambda *args: nullcontext())
    monkeypatch.setattr(hb, 'verify_install', lambda batch: None)
    monkeypatch.setattr(hb, 'terminal_pids', lambda terminal: [])
    monkeypatch.setattr(hb.subprocess, 'Popen', lambda *a, **kw: pytest.fail('duplicate launch'))
    args = SimpleNamespace(batch=tmp_path, retry=False, idle_minutes=30, max_review=3)
    hb.run(args)
    hb.run(args)
    job = hb.read(tmp_path/'queue.json')['jobs'][0]
    assert job['status'] == 'complete' and len(job['attempts']) == 1


def test_long_batch_skips_a_review_but_pauses_after_several(tmp_path, capture, monkeypatch):
    if hb.os.name != 'nt':
        pytest.skip('Windows runner')
    batch, job, journal, events = capture
    events.pop()  # no end marker: the saved capture needs review
    journal.write_text(''.join(json.dumps(e) + '\n' for e in events))
    hb.save(tmp_path / 'queue.json', batch)
    monkeypatch.setattr(hb, 'queue_lock', lambda *args: nullcontext())
    monkeypatch.setattr(hb, 'verify_install', lambda batch: None)
    monkeypatch.setattr(hb, 'terminal_pids', lambda terminal: [])
    monkeypatch.setattr(hb.subprocess, 'Popen', lambda *a, **kw: pytest.fail('must not relaunch'))
    args = SimpleNamespace(batch=tmp_path, retry=False, idle_minutes=30, max_review=2)
    hb.run(args)
    state = hb.read(tmp_path / 'queue.json')
    assert state['jobs'][0]['status'] == 'review' and len(state['jobs'][0]['attempts']) == 1


def test_ini_uses_visual_archive_and_real_ticks(capture):
    batch, job, _, _ = capture
    ini = hb.tester_ini(batch, job, 'tag123').splitlines()
    for setting in ('Expert=btm\\SignalHarvesterArchive.ex5', 'Model=4', 'Visual=1', 'UseLocal=1',
                    'UseRemote=0', 'UseCloud=0', 'Optimization=0', 'Period=M5', 'InpFileTag=tag123',
                    'InpLegacyCsv=true||true||false||true||N'):
        assert setting in ini
    batch['expert'] = hb.EXPERTS['fast']
    ini = hb.tester_ini(batch, job, 'tag123').splitlines()
    assert 'Expert=btm\\SignalHarvesterFast.ex5' in ini
    assert 'InpLegacyCsv=false||true||false||true||N' in ini


@pytest.fixture
def terminal_api(monkeypatch):
    """A fake MetaTrader5 package that starts one terminal on initialize, as the real package does."""
    import sys
    import types

    import pandas as pd

    state = {'pids': [11], 'closes': [], 'stuck': None}
    api = types.ModuleType('MetaTrader5')
    api.COPY_TICKS_ALL = 1

    def initialize(path, timeout=0):
        state['pids'].append(22)
        return True

    api.initialize, api.shutdown = initialize, lambda: None
    api.copy_ticks_range = lambda symbol, start, stop, mode: [1, 2, 3, 4, 5]
    monkeypatch.setitem(sys.modules, 'MetaTrader5', api)
    monkeypatch.setattr(hb, 'terminal_pids', lambda terminal: list(state['pids']))

    def close(pid):
        state['closes'].append(pid)
        if pid == state['stuck']:
            return False
        state['pids'].remove(pid)
        return True

    monkeypatch.setattr(hb, 'close_terminal', close)
    state['count'] = lambda: hb.broker_tick_count(
        'EURUSD.st', pd.Timestamp('2026-11-02 10:00'), pd.Timestamp('2026-11-02 11:00'))
    return state


def test_tick_validation_closes_only_the_terminal_it_started(terminal_api):
    state = terminal_api
    assert state['count']() == 5
    # The user's terminal (11) stays open; the one started for the query (22) is closed.
    assert state['closes'] == [22] and state['pids'] == [11]


def test_tick_validation_reports_a_terminal_that_will_not_close(terminal_api):
    state = terminal_api
    state['stuck'] = 22
    with pytest.raises(ValueError, match='did not close'):
        state['count']()


def test_running_terminals_are_found_for_either_path_spelling(monkeypatch):
    calls = []
    monkeypatch.setattr(hb.subprocess, 'run',
                        lambda *a, **kw: calls.append(kw['env']['BTM_TESTER_EXE']) or SimpleNamespace(stdout='5\n'))
    assert hb.terminal_pids('C:/Program Files/Terminal/terminal64.exe') == [5]
    assert hb.terminal_pids(Path('C:/Program Files/Terminal/terminal64.exe')) == [5]
    assert calls == [str(Path('C:/Program Files/Terminal/terminal64.exe'))] * 2


def test_orphaned_agents_are_stopped_only_under_a_dead_parent(monkeypatch):
    from pathlib import Path

    calls = []
    monkeypatch.setattr(hb.subprocess, 'run',
                        lambda *a, **kw: calls.append((a, kw)) or SimpleNamespace(stdout=''))
    hb.reap_agents(Path('C:/Program Files/Terminal/terminal64.exe'), 4242)
    (command,), options = calls[0]
    script = command[-1]
    assert 'if (!(Get-Process -Id $env:BTM_PARENT' in script and 'Stop-Process' in script
    assert '$_.ParentProcessId -eq $env:BTM_PARENT' in script and '$_.ExecutablePath -ieq $env:BTM_AGENT' in script
    assert options['env']['BTM_PARENT'] == '4242'
    assert options['env']['BTM_AGENT'] == str(Path('C:/Program Files/Terminal/metatester64.exe'))


def test_archived_journals_are_packed_and_checked_against_the_recorded_hash(tmp_path, capture, capsys):
    batch, job, journal, _ = capture
    hb.finish(tmp_path, batch, job)
    hb.save(tmp_path / 'queue.json', batch)
    archived, packed = tmp_path / 'unique' / journal.name, tmp_path / 'unique' / (journal.name + '.gz')
    hb.main(['pack', '--batch', str(tmp_path)])
    assert not archived.exists() and packed.read_bytes()[:2] == b'\x1f\x8b'
    hb.main(['pack', '--batch', str(tmp_path)])
    assert capsys.readouterr().out.splitlines()[-1] == '0 journals packed, 0.0 MB to 0.0 MB'
    assert hb.load_archive([archived], batch['server']) == hb.load_archive([journal], batch['server'])
    hb.main(['verify', '--batch', str(tmp_path)])
    assert capsys.readouterr().out.splitlines()[-1] == '1 journals intact'
    packed.write_bytes(packed.read_bytes()[:-4])
    with pytest.raises(SystemExit) as stopped:
        hb.main(['verify', '--batch', str(tmp_path)])
    assert stopped.value.code == 1
    assert capsys.readouterr().err.strip().endswith('1 of 1 journals are not intact')
