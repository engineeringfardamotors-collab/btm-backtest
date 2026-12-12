"""Read-only pull of rates from a running MT5 terminal via the MetaTrader5 package.
Writes the same CSV format as mql5/DataExporter.mq5 (server time, Bid OHLC, spread in points).

  py -3.12 -m btm.data.mt5_pull --symbols US100.st,DowJones.st --from 2026-11-01 --to 2026-12-12
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

TFS = {"M1": "TIMEFRAME_M1", "M5": "TIMEFRAME_M5", "M15": "TIMEFRAME_M15"}


def rates_range(sym: str, tf: str, start: datetime, end: datetime, chunk: int = 45) -> pd.DataFrame | None:
    """Bars in [start, end). Long ranges are requested in `chunk`-day slices: the
    terminal rejects a single multi-month M1 request ("Invalid params")."""
    import MetaTrader5 as mt5
    if start.tzinfo is None:
        start, end = start.replace(tzinfo=timezone.utc), end.replace(tzinfo=timezone.utc)
    frames = []
    cursor = start
    while cursor < end:
        stop = min(cursor + timedelta(days=chunk), end)
        r = mt5.copy_rates_range(sym, getattr(mt5, TFS[tf]), cursor, stop)
        if r is None:
            print(f"{sym} {tf}: no data for {cursor:%Y-%m-%d} .. {stop:%Y-%m-%d} ({mt5.last_error()})")
        elif len(r):
            frames.append(pd.DataFrame(r))
        cursor = stop
    if not frames:
        return None
    df = pd.concat(frames, ignore_index=True)
    return df.drop_duplicates("time", keep="last").sort_values("time", ignore_index=True)


def pull(symbols: list[str], start: datetime, end: datetime, out: Path, tfs: list[str]) -> None:
    import MetaTrader5 as mt5
    if not mt5.initialize():
        raise SystemExit(f"MT5 initialize failed: {mt5.last_error()}")
    out.mkdir(parents=True, exist_ok=True)
    specs = []
    try:
        for sym in symbols:
            if not mt5.symbol_select(sym, True):
                print(f"skip {sym}: not available ({mt5.last_error()})")
                continue
            info = mt5.symbol_info(sym)
            specs.append({"symbol": sym, "digits": info.digits, "point": info.point,
                          "tick_size": info.trade_tick_size, "tick_value": info.trade_tick_value,
                          "contract_size": info.trade_contract_size, "currency_base": info.currency_base,
                          "currency_profit": info.currency_profit, "path": info.path})
            for tf in tfs:
                # MetaTrader5 treats naive datetimes as UTC-stamped server time; rates times are server time.
                df = rates_range(sym, tf, start, end)
                if df is None or len(df) == 0:
                    print(f"{sym} {tf}: no data ({mt5.last_error()})")
                    continue
                df["time"] = pd.to_datetime(df["time"], unit="s").dt.strftime("%Y.%m.%d %H:%M")
                df = df[["time", "open", "high", "low", "close", "tick_volume", "spread", "real_volume"]]
                df.to_csv(out / f"{sym}_{tf}.csv", index=False, float_format=f"%.{info.digits}f")
                print(f"{sym} {tf}: {len(df)} bars {df['time'].iloc[0]} .. {df['time'].iloc[-1]}")
        if specs:
            p = out / "symbols_info.csv"
            old = pd.read_csv(p) if p.exists() else pd.DataFrame()
            new = pd.DataFrame(specs)
            if not old.empty:
                new = pd.concat([old[~old["symbol"].isin(new["symbol"])], new])
            new.to_csv(p, index=False)
    finally:
        mt5.shutdown()


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", required=True)
    ap.add_argument("--from", dest="start", required=True)
    ap.add_argument("--to", dest="end", required=True)
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[2] / "data" / "raw"))
    ap.add_argument("--tfs", default="M1,M5,M15")
    a = ap.parse_args(argv)
    pull([s.strip() for s in a.symbols.split(",") if s.strip()], datetime.fromisoformat(a.start),
         datetime.fromisoformat(a.end), Path(a.out), a.tfs.split(","))


if __name__ == "__main__":
    main()
