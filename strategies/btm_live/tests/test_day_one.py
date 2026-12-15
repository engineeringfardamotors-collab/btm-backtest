from datetime import datetime
from types import SimpleNamespace

import pytest

from strategies.btm_live import day_one


def ms(iso):
    return int(datetime.fromisoformat(iso + '+00:00').timestamp()) * 1000


START = ms('2026-12-07T06:30:00')
END = ms('2026-12-07T08:30:00')
TERMINAL = r'C:\Program Files\ePlanet MetaTrader 5 Terminal\terminal64.exe'


@pytest.mark.parametrize('basis,offset', [('utc', 0), ('server', 120)])
def test_day_one_keeps_boundaries_and_same_time_quotes(basis, offset):
    shift = offset * 60_000
    ticks = [dict(time_msc=t + shift, bid=b, ask=a) for t, b, a in (
        (START - 1, 2000, 2001), (START, 2001, 2002), (START, 2002, 2003),
        (START, 2002, 2003), (END - 1, 2003, 2004), (END, 2004, 2005),
    )]
    assert day_one.tick_lines(ticks, basis, offset).decode().splitlines() == [
        f'{START}\t2001\t2002', f'{START}\t2002\t2003',
        f'{START}\t2002\t2003', f'{END - 1}\t2003\t2004',
    ]


def test_empty_and_reordered_reference_not_silently_repaired():
    with pytest.raises(ValueError, match='no ticks'):
        day_one.tick_lines([], 'utc', 0)
    with pytest.raises(ValueError, match='order'):
        day_one.tick_lines([dict(time_msc=t, bid=10, ask=11) for t in (START + 1, START)], 'utc', 0)


@pytest.mark.parametrize('server,symbol,match', [
    ('Other', 'XAUUSD.fixture', 'server'), ('Fixture', 'Wrong', 'symbol'),
])
def test_wrong_connection_stops_before_requesting_quotes(server, symbol, match, tmp_path):
    class Terminal:
        COPY_TICKS_ALL = 0
        def initialize(self, path):
            return path == TERMINAL
        def terminal_info(self):
            return SimpleNamespace(connected=True, path=TERMINAL.rsplit('\\', 1)[0], commondata_path=str(tmp_path))
        def account_info(self):
            return SimpleNamespace(server=server)
        def symbol_info(self, requested):
            return SimpleNamespace(name=symbol)
        def copy_ticks_range(self, *args):
            pytest.fail('must validate source before requesting ticks')
        def shutdown(self):
            self.closed = True

    api = Terminal()
    with pytest.raises(ValueError, match=match):
        day_one.fetch(api, TERMINAL, tmp_path / 'Files', 'Fixture', 'XAUUSD.fixture', 'utc', 0)
    assert api.closed


def test_fetch_uses_the_verified_query_clock_without_losing_duplicates(tmp_path):
    start = START + 120 * 60_000

    class Terminal:
        COPY_TICKS_ALL = 42

        def initialize(self, path):
            return path == TERMINAL

        def terminal_info(self):
            return SimpleNamespace(connected=True, path=TERMINAL.rsplit('\\', 1)[0], commondata_path=str(tmp_path))

        def account_info(self):
            return SimpleNamespace(server='Fixture')

        def symbol_info(self, requested):
            return SimpleNamespace(name='XAUUSD.fixture')

        def copy_ticks_range(self, symbol, first, last, flags):
            assert (symbol, flags) == ('XAUUSD.fixture', 42)
            assert first.isoformat() == '2026-12-07T08:30:00+00:00'
            assert last.isoformat() == '2026-12-07T10:30:00+00:00'
            return [dict(time_msc=start, bid=10.125, ask=11)] * 2

        def shutdown(self):
            self.closed = True

    api = Terminal()
    result = day_one.fetch(api, TERMINAL, tmp_path / 'Files', 'Fixture', 'XAUUSD.fixture', 'server', 120)
    assert result == (f'{START}\t10.125\t11\n' * 2).encode()
    assert api.closed


def test_publish_requires_a_matching_reference(tmp_path):
    from strategies.btm_live.tests.test_archive import journal

    raw = journal(tmp_path)
    ref = tmp_path / 'broker_ticks.tsv'
    ref.write_text(f'{START}\t100\t101\n', encoding='utf-8')
    dest = tmp_path / 'unused'
    with pytest.raises(ValueError, match='differ'):
        day_one.publish_checked(raw, None, ref, dest)
    assert not dest.exists()
