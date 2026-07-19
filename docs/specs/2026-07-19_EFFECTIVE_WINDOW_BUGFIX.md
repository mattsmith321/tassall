# 2026-07-19 — Effective Window Reporting (BUGFIX)

## Context

Two related defects were found via real runs (GSG single-asset model,
TDM-PV XDM model), both dated 2026-07-19:

1. **GSG (ASSET, TIINGO)** — GSG's fund inception is mid-2006 but the model
   window is 1998-01-01 → 2026-06-30. The run summary showed
   `1998-01-01` / `2026-06-30` with **no flag at all**, while the simulation
   produced 103 flat zero-return months (1998-01 … 2006-07) at $10,000.
   Root causes:
   - `market_data._check_coverage()` builds its checked-universe set from
     `possession + offensive + defensive` tickers only. ASSET/PORTFOLIO
     models carry tickers in `Model.tickers`, so no `CoverageGap` was ever
     produced → no warning log, no `*` decoration, no Excel highlight.
   - The Simulation layer's "NaN live return → 0.0" rule (DECISIONS.md
     "NaN period returns in live window treated as 0.0") converts the
     pre-inception dead zone into flat periods. Analytics then computes
     every metric over the full 28.5-year window: CAGR −1.99% reported
     vs −2.84% over the fund's actual life; Stdev/Sharpe/Sortino/Ulcer/
     market correlation all diluted by ~30% zero-return periods.

2. **TDM-PV (XDM, PV)** — source data ends 2026-04-30 but the summary
   showed `2026-06-30*`. The gap was detected and flagged, but the
   reported End Date is the requested config date, not the effective one.
   (The simulation index genuinely ends 2026-04-30 — no zero-padding at
   the trailing edge — so metrics were computed correctly here.)

## Decisions

**D1 — Coverage check includes `Model.tickers`.**
`_check_coverage()`'s universe set becomes
`tickers ∪ possession ∪ offensive ∪ defensive`. Benchmark and risk-free
remain excluded. Additionally, a ticker with **no valid rows inside the
window** now emits BOTH a leading and a trailing gap (it is short at both
edges), using the ticker's actual data range from the unclipped series
when one exists (data entirely inside the warmup region), falling back to
window bounds when the column is entirely NaN.

**D2 — "Asset joins late" ≠ "model doesn't exist yet".**
The late-join feature (a ticker becoming available while the model is
otherwise running) is preserved unchanged. But a leading or trailing run
of live periods in which the **entire traded universe** is dark is not a
backtest period. The Simulation layer — already the pipeline's single
truncation point — clips those leading/trailing dead runs (new step 3b).
A period is dead when no weights-column ticker has any genuine data in it
per **`PriceData.availability`** (the pre-ffill mask), or the weights row
itself is all-NaN. Availability — not asset returns — is the dead signal:
a leading NaN return can also mean "no warmup anchor for pct_change" (a
normal condition that must not clip), and a trailing stale-ffilled price
yields 0.0 returns, not NaN. Internal dead periods are NOT clipped; the
existing NaN→0.0 + WARNING behavior still applies to them. If **every**
live period is dead, `SimulationLayer.run()` raises `ValueError` (fail
fast; the orchestrator records a failed run) instead of producing a flat,
meaningless series.

**D3 — `BacktestResult` carries the effective window.**
New fields (defaults keep old constructions valid):

```python
effective_start: date | None = None   # first simulated period (post-clip)
effective_end:   date | None = None   # last simulated period
start_shortfall: bool = False         # effective_start later than model.start_date
end_shortfall:   bool = False         # effective_end earlier than model.end_date
```

Shortfall comparison is trading-frequency aware (same convention as
`_check_coverage`): ME compares (year, month); W-* compares ISO
(year, week); D/B flags only when the difference exceeds 4 calendar days
(weekend/holiday tolerance). Simulation computes these; downstream layers
only read them (Presentation stays zero-computation).

**D4 — Summary dates are effective dates; `*` means "fell short of the
requested window".**
`_build_summary_record()` (stdout CSV + batch summary workbook) and the
per-run workbook's Performance Summary section report:
- Start Date: `*<effective_start>` when `start_shortfall`, else
  `model.start_date`.
- End Date: `<effective_end>*` when `end_shortfall`, else `model.end_date`.

This **supersedes** the previous decoration semantics where `*` meant
"some universe ticker has a leading/trailing gap". A single late-joining
ticker in an otherwise-covered model no longer decorates the summary
dates (the model genuinely ran the full window); per-ticker gaps are
still logged as WARNINGs and highlighted yellow in the workbook.
The shared formatter is `presentation.excel.format_effective_window()`,
used by both the orchestrator and the workbook writer.

**D5 — Exception highlight in Excel outputs.**
New style `exception_date` (background `#FFC7CE`, font `#9C0006`):
- `write_batch_summary()` (`--summary-excel`): any Start Date / End Date
  cell whose value contains `*` gets the style.
- Per-run workbook Performance Summary: Start/End Date cells get the
  style when the corresponding shortfall flag is set; the yellow
  `warn_bg` remains for per-ticker gaps without a model-level shortfall.

## Scope

**In scope:** `contracts.py` (BacktestResult fields, docstring updates),
`market_data._check_coverage`, `simulation.py` (dead-zone clip, effective
window), `orchestrator._build_summary_record`, `presentation/excel.py`
(styles, batch summary highlight, hub Performance Summary dates), tests
for all of the above, layer docs, DECISIONS.md addenda.

**Out of scope / explicitly deferred:**
- A strict-coverage mode that fails runs whose leading gap exceeds a
  threshold (discussed as "fix 4", not requested).
- Per-asset spoke tabs keep their nominal date columns.

(Note: because the dead signal is availability-based, the mixed-source
stale-tail case — PV tickers going flat via price ffill while a daily
benchmark extends the index — is covered by the trailing clip for free.)

## Test Coverage

- `tests/market_data/test_coverage.py`: ASSET-model `tickers` and
  PORTFOLIO `tickers` produce leading/trailing gaps; no-valid-rows ticker
  emits leading+trailing pair; existing all-NaN test updated.
- `tests/simulation/test_simulation.py`: new `TestDeadZoneClipping` —
  leading clip, trailing clip, no-clip on full data, internal gap NOT
  clipped, all-dead raises, effective_* fields and shortfall flags,
  ME granularity no-false-positive.
- `tests/test_orchestrator.py`: `_build_summary_record` decoration from
  shortfall flags; mocks updated for the new signature.
- `tests/presentation/test_excel.py`: batch summary red highlight
  round-trip via openpyxl (asterisked cells styled, plain cells not);
  `format_effective_window` unit tests.

## Acceptance (manual, real CLI)

- GSG run: summary row shows `*2006-07-31` (first period with data) as
  Start Date; metrics computed from that period (CAGR −2.83% vs the
  previously diluted −1.99%); batch summary cell red. VERIFIED 2026-07-19.
- TDM-PV run: summary row shows `2026-04-30*` as End Date; batch summary
  and workbook Model-tab cells red. VERIFIED 2026-07-19.
