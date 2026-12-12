# Resuming on another machine

This repository holds the full state of the BTM_PRO signal-research project. Read this
before continuing anywhere other than the laptop where it was created.

## What is in the repository

- `btm/` — the Python package: price loading, Ichimoku evaluation, signal archive, simulation,
  exits, analytics, reporting, the review bundle, the Persian dashboard and the batch harvester.
- `mql5/` — `SignalHarvester.mq5/.ex5` (the archive capture EA) and the MT5 historical reviewer.
- `config/` — default, symbol and strategy configuration.
- `tests/` — the pytest suite (`python -m pytest -q tests`).
- `data/raw/` — broker price bars and raw signal captures. Never regenerate these by hand.
- `data/out/` — generated reports, review bundles and harvest batches. Large bitmaps are
  ignored and are rebuilt with `python -m btm.review.bundle`.
- `README.md` — commands, including the batch harvest commands. `OPEN_QUESTIONS.md` lists
  decisions that are still pending; do not invent answers for them.

## Not in the repository (install on the new machine)

- **MetaTrader 5 terminal for `ePlanet-MT5`** with a logged-in account. The harvester uses the
  installation at `C:\Program Files\ePlanet MetaTrader 5 Terminal` and its data folder; both can be
  overridden with `--terminal`, `--data` and `--common` (see "برداشت گروهی" in `README.md`).
- **`BTM_PRO.ex5`**, the purchased indicator, in `MQL5\Indicators`. It is licensed software and is
  not stored here. `btm\SignalHarvesterArchive.ex5` is the compiled capture EA; its source is
  `mql5\SignalHarvester.mq5` and the installed copy must match it.
- **Python 3.12** with `requirements.txt`, plus the `MetaTrader5` package (only that version
  worked for reading broker rates): `py -3.12 -m pip install -r requirements.txt MetaTrader5`.

The harvester verifies the terminal binary, the data folder and the capture binaries before it
starts a queue. If the company machine has a different installation path, pass the flags above.

## Where the work stands

1. Price bars for seven majors, gold, WTI and Brent in M1/M5/M15 were pulled from the broker into
   `data/raw/eplanet-2026-11-01_to_2026-12-12` (2026-10-23 to 2026-12-11).
2. Manual pilot captures for 11 December are in `data/raw/pilot-captures-dec11`. The automatic
   reference capture (EURUSD.st M5, eight signals identical to the manual run) is in
   `data/out/harvest-pilot-dec11`.
3. **Not started:** the full one-month batch for all 30 symbol/timeframe combinations:

       py -3.12 -m btm.harvest_batch prepare --batch data/out/harvest-nov-dec --start 2026-11-01 --until 2026-12-12
       py -3.12 -m btm.harvest_batch run --batch data/out/harvest-nov-dec
       py -3.12 -m btm.harvest_batch status --batch data/out/harvest-nov-dec

   The queue is resumable: `resume --batch <folder>` verifies a finished attempt without
   replaying it, and `--retry` repeats a job that was marked for review.

## Rules that must not be broken

- Price data is the source of truth; screenshots are reference material only.
- No look-ahead: a decision at bar `t` may only use data available at the close of bar `t`.
- Never print or commit private keys, account numbers or passwords.
- The reviewer and the harvester never send orders.

## Saving work

Commit and push at the end of every working session so the next machine can continue:

    git add -A
    git commit -m "<what changed>"
    git push
