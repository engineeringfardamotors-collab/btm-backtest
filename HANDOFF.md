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
- `data/out/` — generated reports, review bundles, harvest batches and the study cache. Large bitmaps
  are ignored and are rebuilt with `python -m btm.review.bundle`. Batch journals are stored
  gzip-packed; dashboards are ignored and are rebuilt from the study.
- `README.md` — commands, including the batch harvest, the study and the dashboards.
  `OPEN_QUESTIONS.md` lists decisions that are still pending; do not invent answers for them.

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

1. Price bars for seven majors, gold, WTI, Brent and Dow Jones in M1/M5/M15 were pulled from the
   broker into `data/raw/eplanet-2026-11-01_to_2026-12-12` (2026-10-23 to 2026-12-11).
2. Manual pilot captures for 11 December are in `data/raw/pilot-captures-dec11`. The automatic
   reference capture (EURUSD.st M5, eight signals identical to the manual run) is in
   `data/out/harvest-pilot-dec11`; the same day with the fast capture EA is in
   `data/out/harvest-pilot-fast-dec11`.
3. **One-month harvest, 2026-11-01 → 2026-12-12, 11 symbols × 3 timeframes:** the batch is
   `data/out/harvest-nov-dec`. It was 22 of 33 combinations complete when this was written and the
   queue was still running; none needed review, and every executed tick count equalled the
   broker's tick history. `coverage.csv` is the per-capture verdict and `signals.json` the list of
   unique signals. The journals are gzip-packed:

       py -3.12 -m btm.harvest_batch verify --batch data/out/harvest-nov-dec

   To repeat or extend a capture (it needs the terminal and the indicator, and takes about seven
   minutes per combination):

       py -3.12 -m btm.harvest_batch prepare --batch data/out/harvest-nov-dec --start 2026-11-01 --until 2026-12-12
       py -3.12 -m btm.harvest_batch run --batch data/out/harvest-nov-dec
       py -3.12 -m btm.harvest_batch status --batch data/out/harvest-nov-dec
       py -3.12 -m btm.harvest_batch pack --batch data/out/harvest-nov-dec

   The queue is resumable: `resume --batch <folder>` verifies a finished attempt without
   replaying it, and `--retry` repeats a job that was marked for review.
4. **Study:** every certified signal evaluated on its own timeframe, cached in
   `data/out/study-nov-dec` (`study.json` describes the settings, `profiles.json` holds the verdict
   of the four views per signal, `groups/` the evaluated rows). The cache is committed, so nothing
   has to be recomputed. Rebuild only when a journal, the price bars or the configuration changed:

       py -3.12 -m btm.review.study build --batch data/out/harvest-nov-dec
       py -3.12 -m btm.review.study status --study data/out/study-nov-dec

5. **Dashboards** are not in the repository. Build them from the study (seconds, no terminal):

       py -3.12 -m btm.review.study_dash build --study data/out/study-nov-dec

   Open `data/out/dashboards/nov-dec/index.html` (overview) and `<symbol>.html` (one explorer page
   per symbol). Each page is a single file with its data inside.
6. **Report:** not written yet. It goes to `reports/nov-dec`: the Persian report of this study,
   its screenshots and the numbers behind its tables.
7. **Not started:** the six-month window (2026-06-12 → 2026-12-12). Its M1 bars must be pulled in
   chunks shorter than 45 days (`btm.data.mt5_pull`); the folder
   `data/raw/eplanet-2026-06-12_to_2026-12-12` is ignored and incomplete. Tick history must be
   warmed first (`py -3.12 tools/warm_tick_history.py`); `data/raw/probe/tick_history.json` records
   how far back each symbol was served.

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
