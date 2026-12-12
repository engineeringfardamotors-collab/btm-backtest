"""Probe how far back the broker serves real ticks and bars (read-only)."""
from datetime import datetime, timezone

import MetaTrader5 as mt

TERMINAL = r'C:\Program Files\ePlanet MetaTrader 5 Terminal\terminal64.exe'
SYMBOLS = ('DowJones.st', 'EURUSD.st', 'GBPUSD.st', 'USDJPY.st', 'USDCHF.st', 'USDCAD.st',
           'AUDUSD.st', 'NZDUSD.st', 'XAUUSD.st', 'WTISPOT.st', 'BRENTSPOT.st')
PROBES = ('2026-06-15', '2026-08-17', '2026-10-19', '2026-11-02')

if not mt.initialize(TERMINAL, timeout=20000):
    raise SystemExit(mt.last_error())
try:
    for item in mt.symbols_get() or []:
        upper = item.name.upper()
        if any(word in upper for word in ('DOW', 'DJI', 'US30', 'WALL')):
            print('SYMBOL', item.name, '|', item.description, '|', item.path,
                  '| trade_mode', item.trade_mode, '| visible', item.visible, flush=True)
    start = datetime(2026, 6, 1, tzinfo=timezone.utc)
    stop = datetime(2026, 12, 12, tzinfo=timezone.utc)
    for symbol in SYMBOLS:
        if mt.symbol_info(symbol) is None:
            print(symbol, 'NOT SELECTABLE', mt.last_error(), flush=True)
            continue
        for timeframe, minutes in ((mt.TIMEFRAME_M1, 1), (mt.TIMEFRAME_M5, 5), (mt.TIMEFRAME_M15, 15)):
            rates = mt.copy_rates_range(symbol, timeframe, start, stop)
            if rates is None:
                print(symbol, f'M{minutes}', 'NO DATA', mt.last_error(), flush=True)
                continue
            first = datetime.fromtimestamp(int(rates[0][0]), timezone.utc)
            last = datetime.fromtimestamp(int(rates[-1][0]), timezone.utc)
            print(symbol, f'M{minutes}', 'bars', len(rates), 'first', first.strftime('%Y-%m-%d %H:%M'),
                  'last', last.strftime('%Y-%m-%d %H:%M'), flush=True)
        for day in PROBES:
            opening = datetime.fromisoformat(day).replace(tzinfo=timezone.utc)
            ticks = mt.copy_ticks_range(symbol, opening, opening.replace(hour=10), mt.COPY_TICKS_ALL)
            print('   probe', day, '00:00-10:00 ticks', None if ticks is None else len(ticks),
                  mt.last_error() if ticks is None else '', flush=True)
finally:
    mt.shutdown()
