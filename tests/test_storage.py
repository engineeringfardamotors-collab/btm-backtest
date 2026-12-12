"""Storage: appending must survive a schema change between runs."""
import sqlite3

import pandas as pd
import pytest

from btm.storage.db import _table_name, _write_table, save_run


def test_schema_change_rebuilds_table(tmp_path):
    db = tmp_path / "r.sqlite"
    old = {"signals": pd.DataFrame([{"id": "A", "entry": 1.0}])}
    save_run(db, {"run_id": "r1", "config_hash": "h"}, old)

    new = {"signals": pd.DataFrame([{"id": "B", "entry": 2.0, "arrow_time": "2026-12-11 10:55"}])}
    save_run(db, {"run_id": "r2", "config_hash": "h"}, new)

    with sqlite3.connect(db) as con:
        cols = [r[1] for r in con.execute('PRAGMA table_info("signals")')]
        rows = con.execute('SELECT id, arrow_time, run_id FROM signals').fetchall()
    assert "arrow_time" in cols
    assert rows == [("B", "2026-12-11 10:55", "r2")]


def test_stable_schema_appends(tmp_path):
    db = tmp_path / "r.sqlite"
    t = {"signals": pd.DataFrame([{"id": "A", "entry": 1.0}])}
    save_run(db, {"run_id": "r1", "config_hash": "h"}, t)
    save_run(db, {"run_id": "r2", "config_hash": "h"}, t)
    with sqlite3.connect(db) as con:
        n = con.execute("SELECT COUNT(*) FROM signals").fetchone()[0]
        runs = con.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
    assert n == 2
    assert runs == 2


def test_table_names_cannot_inject_sql(tmp_path):
    assert _table_name("signals") == "signals"
    for bad in ('signals"; DROP TABLE runs; --', "runs; --", "a b", "", "tbl`x", "1abc", None, 5):
        with pytest.raises(ValueError):
            _table_name(bad)
    with sqlite3.connect(tmp_path / "t.sqlite") as con:
        frame = pd.DataFrame({"a": [1]})
        _write_table(con, "runs", frame)
        with pytest.raises(ValueError):
            _write_table(con, 'runs"; DROP TABLE runs; --', frame)
        assert con.execute("SELECT count(*) FROM runs").fetchone()[0] == 1
