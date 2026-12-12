"""Refuse to publish broker account numbers: scan files for the logins named in the terminal journal.

Usage: py -3.12 tools/no_account_leak.py [path ...]

Without paths, every file git tracks or lists as untracked is scanned. The
numbers themselves are never printed; only the files that contain one. The
tester agent command line carries a one-time password, so that is refused too.
Exit status is 1 when something must not be committed.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP = {'.ex5', '.png', '.jpg', '.jpeg', '.gif', '.parquet', '.sqlite', '.zip', '.pyc', '.pdf'}
# Built from two pieces so this file does not match its own pattern.
PASSWORD = re.compile(rb'/pass' rb'word:\S+')


def logins() -> set[bytes]:
    """Account numbers the terminal journal names, e.g. "'12345678': authorized on ..."."""
    appdata = Path(os.environ.get('APPDATA', '')) / 'MetaQuotes/Terminal'
    found: set[bytes] = set()
    for log in appdata.glob('*/logs/*.log'):
        try:
            text = log.read_bytes().decode('utf-16-le', errors='replace')
        except OSError:
            continue
        found.update(match.encode() for match in re.findall(r"'(\d{6,10})':\s", text))
    return found


def files(paths):
    for path in paths:
        if path.is_file():
            yield path
        else:
            for file in sorted(path.rglob('*')):
                if file.is_file() and file.suffix.lower() not in SKIP and '.git' not in file.parts:
                    yield file


def leaks(paths, numbers) -> list[str]:
    found = []
    for file in files(paths):
        try:
            data = file.read_bytes()
        except OSError:
            continue
        # Journals and reports are UTF-8 or UTF-16; decode both spellings of each number.
        wide = [number.decode().encode('utf-16-le') for number in numbers]
        if any(number in data for number in numbers) or any(number in data for number in wide) or PASSWORD.search(data):
            found.append(str(file))
    return found


def main(argv=None) -> int:
    paths = [Path(p) for p in (argv or sys.argv[1:])]
    tracked = subprocess.run(['git', 'ls-files', '-z', '--cached', '--others', '--exclude-standard'],
                             cwd=ROOT, capture_output=True, check=True).stdout
    numbers = logins()
    if not numbers:
        print('No terminal journal was found, so no account number is known to look for.', file=sys.stderr)
    found = leaks(paths or [ROOT / name.decode() for name in tracked.split(b'\0') if name], numbers)
    for name in found:
        print(f'Refusing to publish: {name}')
    print(f'{len(numbers)} account number(s) checked, {len(found)} file(s) flagged.')
    return 1 if found else 0


if __name__ == '__main__':
    raise SystemExit(main())
