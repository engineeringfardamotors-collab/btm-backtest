"""SQLite storage + CSV/Parquet export. Tables are written from DataFrames
(one row per signal / per simulation / per event) with a runs table that
records config hash and data range for reproducibility."""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path

import pandas as pd

_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


def _sqlable(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    for c in out.columns:
        if out[c].dtype == object:
            out[c] = out[c].map(lambda v: json.dumps(v, default=str) if isinstance(v, (dict, list)) else v)
    return out


def _table_name(name: object) -> str:
    """Table names come from this package only; anything else is rejected."""
    if not isinstance(name, str) or not _IDENTIFIER.fullmatch(name) or name.upper() in {"SQLITE_MASTER"}:
        raise ValueError(f"invalid table name: {name!r}")
    return name


def _existing_cols(con, table: str) -> list[str] | None:
    """Stored column names, read through a table-valued function with a bound argument."""
    rows = con.execute("SELECT name FROM pragma_table_info(?)", (table,)).fetchall()
    return [r[0] for r in rows] or None


def _write_table(con, name: str, df: pd.DataFrame) -> None:
    """Append, or replace the table when its stored columns no longer match the frame.

    A run whose columns changed (e.g. a new signal field) must not fail on a database
    created by an older version; the old rows describe the same experiment and are
    still readable through CSV/Parquet exports, so the table is rebuilt for this run
    and the mismatch is reported instead of silently mixing schemas.
    """
    name = _table_name(name)
    cols = _existing_cols(con, name)
    if cols is not None and set(cols) != set(df.columns):
        print(f"db: schema of '{name}' changed ({len(cols)} -> {len(df.columns)} columns); "
              f"rebuilding that table for this run")
        cols = None
    # pandas quotes the identifier itself; "replace" drops a stale table before writing.
    df.to_sql(name, con, if_exists="append" if cols is not None else "replace", index=False)


def save_run(db_path: str | Path, run_meta: dict, tables: dict[str, pd.DataFrame]) -> str:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    run_id = run_meta.get("run_id") or datetime.now().strftime("%Y%m%d-%H%M%S")
    with sqlite3.connect(db_path) as con:
        meta_df = pd.DataFrame([{**{k: str(v) for k, v in run_meta.items()}, "run_id": run_id}])
        _write_table(con, "runs", meta_df)
        for name, df in tables.items():
            if df is None or df.empty:
                continue
            _write_table(con, name, _sqlable(df.assign(run_id=run_id)))
    return run_id


def export_tables(out_dir: str | Path, tables: dict[str, pd.DataFrame], parquet: bool = True) -> None:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, df in tables.items():
        if df is None or df.empty:
            continue
        df.to_csv(out_dir / f"{name}.csv", index=False)
        if parquet:
            try:
                _sqlable(df).to_parquet(out_dir / f"{name}.parquet", index=False)
            except Exception as e:  # pyarrow missing or mixed types: CSV is still written
                print(f"parquet export skipped for {name}: {e}")
