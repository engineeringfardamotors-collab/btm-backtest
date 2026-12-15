"""Export the independent broker tick reference and publish the day-one review bundle."""
from __future__ import annotations

import argparse
import math
import ntpath
import os
import subprocess
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from . import archive

DAY = '2026-12-07'
RUN = 'btm-l1-gold-20261207-r01'
TERMINAL = r'C:\Program Files\ePlanet MetaTrader 5 Terminal\terminal64.exe'
START = datetime.fromisoformat(DAY + 'T06:30:00+00:00')
END = datetime.fromisoformat(DAY + 'T08:30:00+00:00')
START_MS = int(START.timestamp()) * 1000
END_MS = int(END.timestamp()) * 1000


def _shift(basis, offset):
    if basis not in ('utc', 'server') or not -840 <= offset <= 840 or (basis == 'utc' and offset != 0):
        raise ValueError('use a verified API clock basis; supply an offset only for server-clock API ticks')
    return offset * 60_000


def tick_lines(ticks, basis, offset):
    shift = _shift(basis, offset)
    rows = []
    previous = None
    for tick in ticks:
        stamp = int(tick['time_msc']) - shift
        if not START_MS <= stamp < END_MS:
            continue
        if previous is not None and stamp < previous:
            raise ValueError('broker ticks are out of order; reference not exported')
        previous = stamp
        bid, ask = float(tick['bid']), float(tick['ask'])
        if not (math.isfinite(bid) and math.isfinite(ask) and 0 < bid <= ask):
            raise ValueError('invalid broker quote in the requested window')
        prices = (format(Decimal(repr(price)).normalize(), 'f') for price in (bid, ask))
        rows.append(archive.row(stamp, *prices))
    if not rows:
        raise ValueError('no ticks in the day-one UTC window; check the broker history and API clock evidence')
    return ''.join(rows).encode('ascii')


def _same_windows_path(left, right):
    return ntpath.normcase(ntpath.normpath(str(left))) == ntpath.normcase(ntpath.normpath(str(right)))


def fetch(api, terminal, common, server, symbol, basis, offset):
    """Use the explicitly named local terminal; do not request credentials or place orders."""
    shift = _shift(basis, offset)
    if not api.initialize(terminal):
        raise ValueError('could not connect to the selected terminal')
    try:
        info = api.terminal_info()
        if info is None or not info.connected:
            raise ValueError('the selected terminal is not connected')
        if not _same_windows_path(info.path, ntpath.dirname(terminal)):
            raise ValueError('the API attached to another terminal installation')
        if not _same_windows_path(ntpath.join(info.commondata_path, 'Files'), common):
            raise ValueError('Common/Files path does not match the connected terminal')
        account = api.account_info()
        if account is None or account.server != server:
            raise ValueError('server does not match the requested broker')
        spec = api.symbol_info(symbol)
        if spec is None or spec.name != symbol:
            raise ValueError('symbol does not match the requested gold symbol')
        # Request in the verified API query/return epoch; exclude the upper edge again below.
        first = datetime.fromtimestamp((START_MS + shift) // 1000, tz=START.tzinfo)
        last = datetime.fromtimestamp((END_MS + shift) // 1000, tz=END.tzinfo)
        ticks = api.copy_ticks_range(symbol, first, last, api.COPY_TICKS_ALL)
        if ticks is None:
            raise ValueError('the broker tick request failed; no reference written')
        return tick_lines(ticks, basis, offset)
    finally:
        api.shutdown()


def require_running(terminal):
    if os.name != 'nt' or not Path(terminal).is_file():
        raise ValueError('supply the installed Windows terminal64.exe path')
    command = (
        '$ErrorActionPreference="Stop"; Get-CimInstance Win32_Process '
        '-Filter "Name=\'terminal64.exe\'" | ForEach-Object { '
        'if ($_.ExecutablePath -ieq $env:BTML1_EXPECTED_EXE) { $_.ProcessId } }'
    )
    result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', command],
                            env={**os.environ, 'BTML1_EXPECTED_EXE': terminal},
                            capture_output=True, text=True, timeout=30, check=True)
    if not result.stdout.strip():
        raise ValueError('open and connect the specified broker terminal before exporting')


def publish_checked(raw, evidence, reference, destination, *, expected_run=None):
    capture = archive.load_capture(raw, evidence)
    if capture.header[6] != DAY:
        raise ValueError('capture is not for day one')
    if expected_run is not None and capture.header[2:4] != [expected_run, 'tester']:
        raise ValueError('capture is not the selected day-one tester run')
    if not archive.compare_ticks(capture, reference):
        raise ValueError('reference ticks differ from capture; no reviewer bundle published')
    bundle = archive.publish(capture, destination, reference)
    manifest, _ = archive.verify(bundle)
    return manifest


def _common_files(path):
    if path is not None:
        return path.resolve(strict=True)
    appdata = os.environ.get('APPDATA')
    if not appdata:
        raise ValueError('APPDATA is not available; supply --common-files')
    return (Path(appdata) / 'MetaQuotes' / 'Terminal' / 'Common' / 'Files').resolve(strict=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--common-files', type=Path)
    parser.add_argument('--run', default=RUN)
    parser.add_argument('--evidence-id')
    actions = parser.add_subparsers(dest='action', required=True)
    ticks = actions.add_parser('ticks')
    ticks.add_argument('--terminal', default=TERMINAL)
    ticks.add_argument('--api-clock', choices=('utc', 'server'), required=True)
    actions.add_parser('publish')
    args = parser.parse_args()
    try:
        run = args.run
        if not archive.NAME.fullmatch(run) or run in ('.', '..'):
            raise ValueError('invalid run identifier')
        common = _common_files(args.common_files)
        root = common / 'btm_live'
        capture = root / run / 'capture.tsv'
        reference = root / run / 'broker_ticks.tsv'
        if not capture.is_file():
            raise ValueError(f'run the tester first; capture not found: {capture}')
        evidence_id = args.evidence_id or run
        if not archive.NAME.fullmatch(evidence_id) or evidence_id in ('.', '..'):
            raise ValueError('invalid evidence identifier')
        evidence = root / 'evidence' / (evidence_id + '.tsv')
        if args.action == 'ticks':
            loaded = archive.load_capture(capture, evidence)
            if loaded.header[2:4] != [run, 'tester'] or loaded.header[6] != DAY:
                raise ValueError('capture is not the selected day-one tester run')
            if reference.exists():
                raise ValueError(f'reference already exists; not overwriting: {reference}')
            terminal = str(Path(args.terminal).resolve())
            require_running(terminal)
            try:
                import MetaTrader5 as api
            except ImportError as exc:
                raise ValueError('install MetaTrader5 for the Python version running this command') from exc
            # The API clock choice is independent of the tester journal clock.
            offset = int(loaded.header[7]) if args.api_clock == 'server' else 0
            data = fetch(api, terminal, common, *loaded.header[4:6], args.api_clock, offset)
            with reference.open('xb') as stream:
                stream.write(data)
            print(f'{reference}: {data.count(bytes([10]))} ticks')
        else:
            destination = root / (run + '-review')
            manifest = publish_checked(capture, evidence, reference, destination, expected_run=run)
            print(f'{destination}: {manifest[8]} signals; coverage={manifest[7]}')
            print(f'Reviewer InpBundle={destination.name}')
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f'{exc}\n')


if __name__ == '__main__':
    main()
