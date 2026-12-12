"""Sequential, resumable MT5 visual captures. See README for operator commands."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import subprocess
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from btm.data.loaders import load_symbol
from btm.review.archive import digest as journal_digest
from btm.review.archive import journal_path, load_archive, load_coverage, pack as pack_journal

ROOT = Path(__file__).resolve().parents[1]
PRICES = ROOT / 'data/raw/eplanet-2026-11-01_to_2026-12-12'
SYMBOLS = [name + '.st' for name in ('EURUSD', 'GBPUSD', 'USDJPY', 'USDCHF', 'USDCAD', 'AUDUSD',
                                     'NZDUSD', 'XAUUSD', 'WTISPOT', 'BRENTSPOT', 'DowJones')]
PERIODS = {'M1': 1, 'M5': 5, 'M15': 15}
WARMUP_BARS = 300
SERVER = 'ePlanet-MT5'
TERMINAL = 'C:/Program Files/ePlanet MetaTrader 5 Terminal/terminal64.exe'
# The fast EA reads chart objects once per new bar instead of on every tick; required for
# multi-month replays. The per-tick archive EA stays installed for reference captures.
EXPERTS = {'archive': r'btm\SignalHarvesterArchive.ex5', 'fast': r'btm\SignalHarvesterFast.ex5'}
PILOT_JOURNAL = 'observations_EURUSD.st_M5_replay_12345_2058400515_1434.jsonl'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def publish(path, text):
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(text, encoding='utf-8')
    os.replace(temp, path)


def save(path, obj):
    publish(path, json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + '\n')


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def binaries(data):
    return [data / 'MQL5/Experts' / name for name in EXPERTS.values()] + [data / 'MQL5/Indicators/BTM_PRO.ex5']


def verify_install(batch):
    terminal, data = Path(batch['terminal']), Path(batch['data'])
    origin = (data / 'origin.txt').read_bytes()
    encoding = 'utf-16-le' if b'\x00' in origin else 'utf-8-sig'
    mapped = Path(origin.decode(encoding).strip('\ufeff\x00\r\n ')).resolve()
    if not terminal.is_file() or mapped != terminal.parent:
        raise ValueError('Terminal binary and origin.txt do not match')
    for path in binaries(data):
        if digest(path) != batch['binaries'][path.name]:
            raise ValueError(f'Capture binary changed: {path}')


def prepare(args):
    pilot = args.pilot
    start = pd.Timestamp('2026-12-11' if pilot else args.start)
    stop = pd.Timestamp('2026-12-12' if pilot else args.until)
    if start >= stop or start.tz is not None or stop.tz is not None:
        raise ValueError('Use an increasing interval in naive broker time')
    data, terminal, prices = args.data.resolve(), args.terminal.resolve(), args.prices.resolve()
    chosen = getattr(args, 'expert', None) or ('archive' if pilot else 'fast')
    if chosen not in EXPERTS:
        raise ValueError(f'Unknown expert: {chosen}')
    batch = dict(version=2, server=SERVER, terminal=str(terminal), data=str(data), prices=str(prices),
                 common=str(args.common.resolve()), start=str(start), until=str(stop), pilot=pilot,
                 expert=EXPERTS[chosen],
                 binaries={p.name: digest(p) for p in binaries(data)}, jobs=[])
    verify_install(batch)
    if pilot:
        ref = args.reference or args.common / PILOT_JOURNAL
        batch['reference'] = str(ref.resolve())
        batch['reference_sha256'] = digest(ref)
    for sym in (['EURUSD.st'] if pilot else SYMBOLS):
        for tf in (['M5'] if pilot else PERIODS):
            rates = load_symbol(prices, sym, tf)
            if rates is None or rates.loc[(rates.index >= start) & (rates.index < stop)].empty:
                raise ValueError(f'Missing in-window price data: {sym} {tf}')
            prior = rates.index[rates.index < start]
            if not pilot and len(prior) < WARMUP_BARS:
                raise ValueError(f'Missing {WARMUP_BARS} warm-up bars for {sym} {tf}')
            replay = start.normalize() if pilot else prior[-WARMUP_BARS].normalize()
            batch['jobs'].append(dict(symbol=sym, tf=tf, replay_start=str(replay),
                                      tester_end=str(stop.ceil('D')), status='pending', attempts=[]))
    args.batch.mkdir(parents=True, exist_ok=False)
    save(args.batch / 'queue.json', batch)
    exports(args.batch, batch)
    print(f"Prepared {len(batch['jobs'])} jobs in {args.batch}", flush=True)


def tester_ini(batch, job, tag):
    def day(key):
        return pd.Timestamp(job[key]).strftime('%Y.%m.%d')
    legacy = batch.get('expert', EXPERTS['archive']) == EXPERTS['archive']
    # Use the saved tester preset's input serialization, including string inputs.
    return '\n'.join(['[Tester]', f"Expert={batch.get('expert', EXPERTS['archive'])}", f"Symbol={job['symbol']}", f"Period={job['tf']}",
        f"FromDate={day('replay_start')}", f"ToDate={day('tester_end')}", 'Model=4', 'Visual=1',
        'Optimization=0', 'ForwardMode=0', 'UseLocal=1', 'UseRemote=0', 'UseCloud=0',
        'ShutdownTerminal=1', 'ExecutionMode=0', 'Deposit=10000', 'Currency=USD', 'Leverage=100',
        f'Report={tag}.htm', 'ReplaceReport=0', '', '[TesterInputs]', 'InpSubdir=btm',
        f'InpFileTag={tag}', 'InpMaxTp=20||20||1||200||N', 'InpDebug=false||false||0||true||N',
        'InpFilterStrength=4||4||1||40||N', 'InpSignalType=2||2||1||20||N',
        'InpL4Mode=2||2||1||2||N', 'InpHistoryBars=300||300||1||3000||N',
        'InpAllowLiveCapture=false||false||0||true||N', 'InpRequestedFrom=0||0||1||10||N',
        'InpRequestedTo=0||0||1||10||N', 'InpGapSeconds=300||300||1||3000||N',
        f'InpLegacyCsv={str(legacy).lower()}||true||false||true||N', ''])


def terminal_pids(terminal):
    """PIDs of the terminals running from this installation, whatever the path spelling."""
    command = ("$ErrorActionPreference='Stop'; @(Get-CimInstance Win32_Process "
               "-Filter \"Name='terminal64.exe'\") | ForEach-Object { "
               "if (!$_.ExecutablePath) { throw 'Cannot identify a running terminal' }; "
               "if ($_.ExecutablePath -ieq $env:BTM_TESTER_EXE) { $_.ProcessId } }")
    result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', command],
                            # Windows reports backslashes; the MetaTrader5 package is given forward ones.
                            env={**os.environ, 'BTM_TESTER_EXE': str(Path(terminal))}, capture_output=True,
                            check=True, text=True, timeout=30)
    return [int(line) for line in result.stdout.splitlines() if line.strip()]


def close_terminal(pid):
    """Ask one terminal to exit normally; True once its process is gone."""
    command = (f"$p = Get-Process -Id {int(pid)} -ErrorAction SilentlyContinue; "
               "if ($p) { [void]$p.CloseMainWindow(); if ($p.WaitForExit(20000)) { 'closed' } else { 'open' } } "
               "else { 'closed' }")
    result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', command],
                            capture_output=True, check=True, text=True, timeout=60)
    return 'closed' in result.stdout


def reap_agents(terminal, parent):
    """Stop local tester agents orphaned by a terminal this queue launched (`parent` is its PID).

    Agents normally exit with their terminal. A leftover one keeps memory and a
    testing port; it is stopped only when its parent is gone and it belongs to
    this installation.
    """
    command = ("$ErrorActionPreference='Stop'; if (!(Get-Process -Id $env:BTM_PARENT -ErrorAction SilentlyContinue)) { "
               "@(Get-CimInstance Win32_Process -Filter \"Name='metatester64.exe'\") | ForEach-Object { "
               "if ($_.ParentProcessId -eq $env:BTM_PARENT -and $_.ExecutablePath -ieq $env:BTM_AGENT) { "
               "Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue } } }")
    subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', command],
                   env={**os.environ, 'BTM_PARENT': str(int(parent)),
                        'BTM_AGENT': str(Path(terminal).parent / 'metatester64.exe')},
                   capture_output=True, check=True, timeout=60)


@contextmanager
def queue_lock(folder, terminal):
    import msvcrt
    # Serialize launches across different batches using the same installation.
    key = hashlib.sha256(str(terminal).casefold().encode()).hexdigest()[:20]
    lockdir = Path(os.environ['LOCALAPPDATA']) / 'btm-harvest'
    lockdir.mkdir(parents=True, exist_ok=True)
    with (lockdir / f'{key}.lock').open('a+b') as installation, (folder / 'queue.lock').open('a+b') as queue:
        for stream in (installation, queue):
            stream.seek(0)
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise ValueError('A queue runner already holds the installation or batch') from exc
        yield


def wait_for_exit(terminal):
    pids = terminal_pids(terminal)
    if pids:
        print(f'Terminal is open (PID {pids}). Waiting for normal exit; Ctrl+C pauses the queue.', flush=True)
    while pids:
        time.sleep(5)
        pids = terminal_pids(terminal)


def signal_rows(path, batch, job):
    rows = []
    for case in load_archive([path], batch['server']):
        opened = case['signal_bar_open']
        closed = pd.Timestamp(opened) + pd.Timedelta(minutes=PERIODS[job['tf']])
        if not batch['start'] <= opened < batch['until'] or closed > pd.Timestamp(batch['until']):
            continue
        history = case['histories'][0]
        seen = [r for r in history['revisions'] if r['observed_at'] < batch['until']]
        if not seen:
            continue
        # Only use levels from the first ready revision within the frozen observation window.
        ready = next((r for r in seen if r['observed_at'] == case['ready_time']), None)
        state = ready or seen[0]
        rows.append(dict(id=case['id'], symbol=job['symbol'], tf=job['tf'], signal_bar_open=opened,
                         first_seen_time=seen[0]['observed_at'], ready_time=ready['observed_at'] if ready else None,
                         direction=state['direction'], score=state['score'], entry=state['entry'], sl=state['sl'],
                         tps=state['tps'], run_id=history['run_id']))
    return rows


def broker_tick_count(symbol, first_tick, last_tick):
    """Ticks in the broker's real tick history for the replayed interval, or None if unavailable.

    The MetaTrader5 package starts a terminal when none is running and leaves it
    open. That terminal holds the installation, so the next job would wait for it
    as if the user had opened it. A terminal started here is closed again; one
    that was already open is left alone.
    """
    import MetaTrader5 as mt
    running = terminal_pids(TERMINAL)
    def release():
        leftover = set(terminal_pids(TERMINAL)) - set(running)
        if not all(close_terminal(pid) for pid in leftover):
            raise ValueError('The terminal started for tick validation did not close. '
                             'Close it normally, then resume the queue.')
    if not mt.initialize(str(TERMINAL), timeout=20000):
        release()
        return None
    try:
        start = datetime.fromisoformat(first_tick.isoformat()).replace(tzinfo=timezone.utc)
        stop = datetime.fromisoformat(last_tick.isoformat()).replace(tzinfo=timezone.utc) + timedelta(seconds=1)
        ticks = mt.copy_ticks_range(symbol, start, stop, mt.COPY_TICKS_ALL)
        return None if ticks is None else len(ticks)
    finally:
        mt.shutdown()
        release()


def validate(path, batch, job, tag):
    reports = load_coverage([path], batch['server'])
    if len(reports) != 1:
        raise ValueError('Expected exactly one run identity')
    cov = reports[0]
    expected_name = f"observations_{job['symbol']}_{job['tf']}_{tag}_{cov['run_id']}.jsonl"
    if path.name != expected_name or (cov['symbol'], cov['tf'], cov['source']) != (
            job['symbol'], job['tf'], 'tester_replay'):
        raise ValueError('Journal identity does not match this job')
    issues = []
    frame_count = 0
    with path.open('rb') as stream:
        for number, line in enumerate(stream, 1):
            event = json.loads(line)
            if number == 1 and event.get('event') != 'start':
                raise ValueError('Missing initial coverage event')
            if (event.get('server'), event.get('symbol'), event.get('tf'), event.get('source'), event.get('run_id')) != (
                    batch['server'], job['symbol'], job['tf'], 'tester_replay', cov['run_id']):
                raise ValueError(f'Unexpected identity at journal line {number}')
            if event.get('kind') == 'frame':
                frame_count += 1
                if event.get('revision') != frame_count:
                    raise ValueError(f'Missing or repeated frame at journal line {number}')
    if not frame_count:
        issues.append('missing_initial_frame')
    if cov['status'] != 'closed' or not cov.get('ticks') or not cov.get('calculation_ok') or not cov.get('panel_seen'):
        issues.append('capture_incomplete')
    events = cov['events']
    unhealthy = [e for e in events if e.get('event') == 'status' and
                 (not e.get('calculation_ok') or not e.get('panel_present')) and
                 str(e.get('observed_at', '')).replace('.', '-') >= batch['start']]
    if unhealthy or cov.get('calculation_failures') or not cov.get('max_bars_calculated'):
        issues.append('indicator_health')
    rates = load_symbol(Path(batch['prices']), job['symbol'], 'M1')
    if rates is None:
        raise ValueError('Missing reference M1 rates')
    reference = rates.loc[(rates.index >= job['replay_start']) & (rates.index < job['tester_end'])]
    if reference.empty:
        raise ValueError('Empty M1 reference interval')
    first_tick, last_tick = pd.Timestamp(cov['observed_start']), pd.Timestamp(cov['observed_end'])
    if first_tick.floor('min') != reference.index[0] or last_tick.floor('min') != reference.index[-1]:
        issues.append('tick_bounds_mismatch')
    # Bar tick_volume counts bid changes only; the broker tick history holds bid and ask changes.
    expected_ticks = broker_tick_count(job['symbol'], first_tick, last_tick)
    if expected_ticks is None or expected_ticks != cov.get('ticks'):
        issues.append('tick_count_mismatch')
    for e in events:
        if e.get('event') == 'tick_gap':
            left = pd.Timestamp(str(e['previous_tick']).replace('.', '-')).floor('min')
            right = pd.Timestamp(str(e['observed_at']).replace('.', '-')).floor('min')
            if reference.index.searchsorted(left, side='right') < reference.index.searchsorted(right):
                issues.append('gap_over_traded_minutes')
                break
    rows = signal_rows(path, batch, job)
    if batch['pilot']:
        ref = Path(batch['reference'])
        if digest(ref) != batch['reference_sha256']:
            raise ValueError('Pilot reference changed')
        def signature(items):
            return [{k: v for k, v in r.items() if k != 'run_id'} for r in items]
        expected = signal_rows(ref, batch, job)
        if len(expected) != 8 or signature(rows) != signature(expected):
            issues.append('pilot_reference_mismatch')
    summary = dict(observed_start=cov['observed_start'], observed_end=cov['observed_end'],
                   ticks=cov.get('ticks'), broker_ticks=expected_ticks, gaps=cov.get('gap_count'),
                   calculation_failures=cov.get('calculation_failures'), write_errors=cov.get('write_errors'),
                   run_id=cov['run_id'], anchors=len(rows), ready=sum(bool(r['ready_time']) for r in rows),
                   incomplete=sum(not r['ready_time'] for r in rows), issues=issues)
    return summary, rows


def tester_logs(batch):
    return (Path(batch['data']) / 'Tester/logs').glob('*.log')


def launch_confirmed(batch, job, offsets):
    first = pd.Timestamp(job['replay_start']).strftime('%Y.%m.%d %H:%M')
    end = pd.Timestamp(job['tester_end']).strftime('%Y.%m.%d %H:%M')
    expected = (f"{job['symbol']},{job['tf']} ({batch['server']}): visual testing of "
                f"Experts\\{batch.get('expert', EXPERTS['archive'])} from {first} to {end}")
    for log in tester_logs(batch):
        with log.open('rb') as stream:
            stream.seek(offsets.get(log.name, 0))
            if expected.casefold() in stream.read().decode('utf-16-le', errors='replace').casefold():
                return True
    return False


def finish(folder, batch, job):
    attempt = job['attempts'][-1]
    target = folder / attempt['tag']
    common = Path(batch['common'])
    prefix = f"observations_{job['symbol']}_{job['tf']}_{attempt['tag']}_"
    files = list(common.glob(prefix + '*.jsonl'))
    try:
        if len(files) != 1:
            raise ValueError(f'Expected one new tagged journal, found {len(files)}')
        archived = target / files[0].name
        if not archived.exists():
            temp = archived.with_suffix('.copying')
            shutil.copyfile(files[0], temp)
            os.replace(temp, archived)
        if digest(archived) != digest(files[0]):
            raise ValueError('Archived journal differs from capture')
        attempt['journal'] = archived.name
        attempt['sha256'] = digest(archived)
        summary, rows = validate(archived, batch, job, attempt['tag'])
        attempt['summary'] = summary
        if not launch_confirmed(batch, job, attempt['log_offsets']):
            summary['issues'].append('visual_launch_not_confirmed')
        # Preserve the native report when available (some installations cannot write it).
        report_name = attempt['tag'] + '.htm'
        for directory in (Path(batch['data']), Path(batch['terminal']).parent):
            report = directory / report_name
            if report.is_file() and report.stat().st_size:
                shutil.copyfile(report, target / report_name)
                attempt['tester_report'] = report_name
                break
        save(target / 'signals.json', rows)
        job['status'] = 'review' if summary['issues'] else 'complete'
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        attempt['error'] = str(exc)
        job['status'] = 'review'
    save(folder / 'queue.json', batch)
    exports(folder, batch)
    print(job['symbol'], job['tf'], job['status'], attempt.get('error') or attempt.get('summary'), flush=True)


def exports(folder, batch):
    import io
    output = io.StringIO(newline='')
    fields = ['symbol','tf','status','tag','run_id','observed_start','observed_end','ticks','broker_ticks',
              'gaps','calculation_failures','write_errors','anchors','ready','incomplete','issues']
    writer = csv.DictWriter(output, fields, extrasaction='ignore'); writer.writeheader()
    signals = {}
    for job in batch['jobs']:
        attempt = job['attempts'][-1] if job['attempts'] else {}
        summary = attempt.get('summary', {})
        issues = ';'.join(summary.get('issues', [])) or attempt.get('error', '')
        writer.writerow({**job, **summary, 'tag': attempt.get('tag'), 'issues': issues})
        if job['status'] == 'complete':
            for row in read(folder / attempt['tag'] / 'signals.json'):
                signals[row['id']] = row
    publish(folder / 'coverage.csv', output.getvalue())
    save(folder / 'signals.json', list(signals.values()))


def archived(folder, batch):
    """The journal of every finished attempt, raw or packed."""
    for job in batch['jobs']:
        attempt = job['attempts'][-1] if job['attempts'] else {}
        if attempt.get('journal') and job['status'] != 'running':
            yield attempt, journal_path(folder / attempt['tag'] / attempt['journal'])


def journal_state(path, recorded) -> str | None:
    """None when a journal holds what its capture recorded, else what is wrong with it."""
    if not recorded:
        return 'has no hash recorded for its capture'
    if not path.is_file():
        return 'missing'
    try:
        return None if journal_digest(path) == recorded else 'differs from the hash recorded for its capture'
    except (OSError, EOFError) as exc:
        return f'cannot be read ({type(exc).__name__})'


def pack(args):
    """Gzip every archived journal: git would rewrite the line endings of the raw text."""
    folder = args.batch.resolve()
    batch = read(folder / 'queue.json')
    sizes, done = [0, 0], 0
    for attempt, path in archived(folder, batch):
        problem = journal_state(path, attempt.get('sha256'))
        if problem:
            raise ValueError(f"{attempt['journal']}: {problem}")
        if path.name.endswith('.gz'):
            continue
        sizes[0] += path.stat().st_size
        sizes[1] += pack_journal(path).stat().st_size
        done += 1
    print(f'{done} journals packed, {sizes[0] / 2**20:.1f} MB to {sizes[1] / 2**20:.1f} MB', flush=True)


def verify(args):
    """Read every archived journal and compare it with the hash its capture recorded."""
    folder = args.batch.resolve()
    batch = read(folder / 'queue.json')
    count = broken = 0
    for attempt, path in archived(folder, batch):
        problem = journal_state(path, attempt.get('sha256'))
        count += 1
        broken += bool(problem)
        print(attempt['journal'], problem or 'ok', flush=True)
    if broken:
        raise ValueError(f'{broken} of {count} journals are not intact')
    print(f'{count} journals intact', flush=True)


def run(args):
    folder = args.batch.resolve()
    path = folder / 'queue.json'
    terminal = Path(read(path)['terminal'])
    if os.name != 'nt':
        raise ValueError('Launching the tester requires Windows')
    with queue_lock(folder, terminal):
        batch = read(path)
        verify_install(batch)
        exports(folder, batch)
        consecutive_review = 0
        for job in batch['jobs']:
            if job['status'] == 'complete':
                continue
            wait_for_exit(terminal)
            if job['status'] == 'running':
                finish(folder, batch, job)
                if job['status'] == 'complete':
                    consecutive_review = 0
                    continue
            if job['status'] == 'review' and not args.retry:
                # A long batch keeps going past a suspicious capture; several in a row
                # usually mean a shared cause (connection, history) and pause the queue.
                consecutive_review += 1
                if consecutive_review >= args.max_review:
                    raise ValueError(f'{consecutive_review} captures in a row need review; queue paused')
                print(f"skip {job['symbol']} {job['tf']}: review (see coverage.csv)", flush=True)
                continue
            tag = 'btm-' + uuid.uuid4().hex
            target = folder / tag
            target.mkdir()
            ini = target / 'tester.ini'
            ini.write_text(tester_ini(batch, job, tag), encoding='utf-16')
            attempt = dict(tag=tag, started=datetime.now().isoformat(timespec='seconds'),
                           log_offsets={p.name: p.stat().st_size for p in tester_logs(batch)})
            job['attempts'].append(attempt)
            job['status'] = 'running'
            save(path, batch)
            print(f"Starting {job['symbol']} {job['tf']} ({tag})", flush=True)
            proc = subprocess.Popen([str(terminal), '/config:' + str(ini)], cwd=terminal.parent)
            attempt['pid'] = proc.pid
            save(path, batch)
            journal_mask = f"observations_{job['symbol']}_{job['tf']}_{tag}_*.jsonl"
            last_size, changed_at = None, time.monotonic()
            while proc.poll() is None:
                journals = list(Path(batch['common']).glob(journal_mask))
                size = sum(p.stat().st_size for p in journals) if journals else None
                if size != last_size:
                    changed_at, last_size = time.monotonic(), size
                    print(f'{tag}: {size} journal bytes', flush=True)
                elif time.monotonic() - changed_at > args.idle_minutes * 60:
                    raise ValueError(f'No journal progress for {args.idle_minutes:g} minutes. '
                                     'Inspect the visual tester; this attempt remains attached to the queue. '
                                     'After normal exit, resume to verify its capture.')
                time.sleep(5)
            attempt['exit_code'] = proc.returncode
            attempt['finished'] = datetime.now().isoformat(timespec='seconds')
            wait_for_exit(terminal)
            reap_agents(terminal, attempt['pid'])
            finish(folder, batch, job)
            consecutive_review = consecutive_review + 1 if job['status'] == 'review' else 0
        remaining = sum(job['status'] != 'complete' for job in batch['jobs'])
        print(f'Queue finished: {len(batch["jobs"]) - remaining} complete, {remaining} not complete', flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    prep = commands.add_parser('prepare')
    appdata = Path(os.environ.get('APPDATA', '.')) / 'MetaQuotes/Terminal'
    prep.add_argument('--data', type=Path, default=appdata / 'F768FD01673817E50AE451C8D34261DE')
    prep.add_argument('--terminal', type=Path, default=Path('C:/Program Files/ePlanet MetaTrader 5 Terminal/terminal64.exe'))
    prep.add_argument('--common', type=Path, default=appdata / 'Common/Files/btm')
    prep.add_argument('--prices', type=Path, default=PRICES)
    prep.add_argument('--start', default='2026-06-12')
    prep.add_argument('--until', default='2026-12-12', help='Exclusive broker-time cutoff')
    prep.add_argument('--pilot', action='store_true')
    prep.add_argument('--expert', choices=sorted(EXPERTS),
                      help='Capture EA: archive (per tick, the reference default) or fast (per bar)')
    prep.add_argument('--reference', type=Path)
    execute = commands.add_parser('run', aliases=['resume'])
    execute.add_argument('--idle-minutes', type=float, default=30, help='Pause on a stalled visual replay')
    execute.add_argument('--max-review', type=int, default=3,
                         help='Pause after this many captures in a row need review')
    execute.add_argument('--retry', action='store_true', help='Repeat a job marked for review with a fresh tag')
    status = commands.add_parser('status')
    store = commands.add_parser('pack', help='Gzip the archived journals; readers accept both forms')
    check = commands.add_parser('verify', help='Compare every archived journal with its recorded hash')
    for cmd in (prep, execute, status, store, check):
        cmd.add_argument('--batch', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == 'prepare':
            prepare(args)
        elif args.action == 'status':
            batch = read(args.batch / 'queue.json')
            for job in batch['jobs']:
                print(job['symbol'], job['tf'], job['status'], len(job['attempts']))
        elif args.action == 'pack':
            pack(args)
        elif args.action == 'verify':
            verify(args)
        else:
            run(args)
    except KeyboardInterrupt:
        parser.exit(130, 'Queue paused. An active visual test can finish normally; use resume afterwards.\n')
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f'{exc}\n')


if __name__ == '__main__':
    main()
