"""Warm the broker tick history for every symbol and report how far back it reaches.

The terminal downloads old ticks lazily: the first request for a month that is not
cached fails, the download starts, and later requests succeed. This tool requests
each symbol month by month, retries until the month is served, and records the
earliest month that has real ticks. Run it once before preparing a long harvest.

    py -3.12 tools/warm_tick_history.py --from 2026-06-01 --to 2026-12-12
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import MetaTrader5 as mt

TERMINAL = r'C:\Program Files\ePlanet MetaTrader 5 Terminal\terminal64.exe'
SYMBOLS = ('EURUSD.st', 'GBPUSD.st', 'USDJPY.st', 'USDCHF.st', 'USDCAD.st', 'AUDUSD.st',
           'NZDUSD.st', 'XAUUSD.st', 'WTISPOT.st', 'BRENTSPOT.st', 'DowJones.st')
ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / 'data/raw/probe/tick_history.json'


def month_starts(start: datetime, stop: datetime) -> list[datetime]:
    months, cursor = [], start.replace(day=1)
    while cursor < stop:
        months.append(cursor)
        cursor = (cursor.replace(day=28) + timedelta(days=4)).replace(day=1)
    return months


def probe(symbol: str, opening: datetime) -> int | None:
    """Ticks in a ten-minute window on the first weekday of the month, or None if not served."""
    day = opening
    while day.weekday() >= 5:
        day += timedelta(days=1)
    window = day.replace(hour=10)
    ticks = mt.copy_ticks_range(symbol, window, window + timedelta(minutes=10), mt.COPY_TICKS_ALL)
    return None if ticks is None else len(ticks)


def warm(symbols, start, stop, attempts, wait) -> dict:
    report = {}
    for symbol in symbols:
        if mt.symbol_info(symbol) is None and not mt.symbol_select(symbol, True):
            report[symbol] = {'error': str(mt.last_error())}
            continue
        months = month_starts(start, stop)
        served = {}
        for round_no in range(1, attempts + 1):
            pending = [m for m in months if m not in served]
            if not pending:
                break
            for month in pending:
                count = probe(symbol, month)
                if count:
                    served[month] = count
            print(f'{symbol}: round {round_no}, {len(served)}/{len(months)} months served', flush=True)
            if len(served) < len(months):
                time.sleep(wait)
        first = min(served) if served else None
        report[symbol] = {'first_month': first.strftime('%Y-%m-%d') if first else None,
                          'months': {m.strftime('%Y-%m-%d'): served.get(m) for m in months}}
        print(symbol, 'earliest served month', report[symbol]['first_month'], flush=True)
    return report


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--symbols', default=','.join(SYMBOLS))
    parser.add_argument('--from', dest='start', default='2026-06-01')
    parser.add_argument('--to', dest='stop', default='2026-12-12')
    parser.add_argument('--attempts', type=int, default=60)
    parser.add_argument('--wait', type=float, default=30)
    args = parser.parse_args(argv)
    if not mt.initialize(TERMINAL, timeout=20000):
        raise SystemExit(mt.last_error())
    try:
        start = datetime.fromisoformat(args.start).replace(tzinfo=timezone.utc)
        stop = datetime.fromisoformat(args.stop).replace(tzinfo=timezone.utc)
        report = warm([s.strip() for s in args.symbols.split(',') if s.strip()], start, stop,
                      args.attempts, args.wait)
    finally:
        mt.shutdown()
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(f'report -> {REPORT}', flush=True)


if __name__ == '__main__':
    main()
