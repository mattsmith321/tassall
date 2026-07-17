# Single-Asset Ticker Missing From Unified DataFrames — BUGFIX

## Symptom

```
tassall gsg --generate-excel --debug
```

produces a workbook missing a tab for `GSG` — the asset actually under
test — while `DTB3` (risk-free) and `VFINX` (benchmark) both get tabs.

The `--debug` log confirms the root location:

```
Unified DataFrames: period_returns_df=['model', 'VFINX', 'DTB3'] cols
```

`GSG` is completely absent as a column — not present with NaN, not
present with zeros, just missing. Since `metrics.asset_metrics` (which
drives which tabs `excel.py` writes) is built by iterating
`result.period_returns_df.columns`, GSG never gets a `MetricsResult` and
never gets a tab.

## What's already confirmed (do not re-derive — verify against current
code, but this tracing already happened)

- `buy_and_hold.py`'s `BuyAndHoldAsset.run()` correctly resolves the
  traded ticker — debug log shows `BuyAndHoldAsset.run(): ticker=GSG,
  model=GSG`. So `GSG` exists on the hydrated `Model` object, correctly
  identified, somewhere.
- `simulation._compute_asset_returns()` (Step 3 of `SimulationLayer.run()`)
  and the raw-returns computation inside `simulation._compute_all_period_returns()`
  (Step 6) both derive from the exact same `period_prices` DataFrame via
  identical `pct_change(1)` + `reindex(..., method="ffill")` — no column
  filtering in either. Step 3's debug output (`Asset returns (head)`)
  shows a `GSG` column present with real (if partially NaN) data. This
  means `_compute_all_period_returns()`'s internal `aligned` DataFrame
  also has a `GSG` column — confirmed not the discrepancy.
- Inside `_compute_all_period_returns()`, the per-asset-ticker loop:
  ```python
  for ticker in asset_tickers:
      if ticker in aligned.columns and ticker not in data:
          data[ticker] = aligned[ticker]
  ```
  is confirmed working — `DTB3` makes it into the final columns via this
  exact loop. So the loop mechanism itself is not the bug.
- By elimination: `GSG` is not present in the `asset_tickers` list passed
  into `_compute_all_period_returns()` — i.e.
  `simulation._resolve_asset_tickers(model)` is not returning it, even
  though `buy_and_hold.py` independently identifies GSG as the model's
  traded ticker from some field on `Model`.

## Working hypothesis — verify before fixing

`_resolve_asset_tickers(model)` unions exactly five fields:
`risk_free_ticker`, `possession_tickers`, `offensive_tickers`,
`defensive_tickers`, `benchmark_ticker`. `buy_and_hold.py` is reading the
traded ticker from a `Model` field that is either:

(a) one of those five (most likely `offensive_tickers[0]`, per an earlier
    fix in this repo's history) — in which case something else is wrong
    and this hypothesis needs revisiting, or

(b) a field **not** covered by that union — possibly a dedicated
    single-asset field distinct from the TAA-oriented universe fields —
    in which case `_resolve_asset_tickers()` is simply out of date and
    needs to also include that field.

**First step: read the current `buy_and_hold.py` and confirm exactly
which `Model` field/attribute it reads the traded ticker from.** Then
confirm against the current `Model` dataclass in `contracts.py` whether
that field is part of `_resolve_asset_tickers()`'s union. Do not assume
(a) or (b) — check.

## Fix

Once the actual field mismatch is confirmed:

- If (b): add the missing field to `_resolve_asset_tickers()`'s union.
  Check whether `buy_and_hold.py`'s `Portfolio` sibling strategy (if one
  exists, for the `PORTFOLIO` strategy type) uses the same field or a
  different one — this bug may affect more than just single-asset `ASSET`
  models. Check `PORTFOLIO` strategy output for the same missing-tab
  symptom while in here.
- If (a): the bug is elsewhere in the chain between `buy_and_hold.py`
  correctly finding `offensive_tickers[0]` and `_resolve_asset_tickers()`
  failing to include it — re-trace rather than guessing; this doc's
  hypothesis was wrong and needs a fresh look at `Model.offensive_tickers`
  hydration for single-asset configs specifically (e.g. confirm it isn't
  empty at the point `_resolve_asset_tickers()` runs, despite being
  non-empty when `buy_and_hold.py` reads it earlier in the same run).

## Test Coverage

- Regression test reproducing this exact case: a single-asset `ASSET`
  strategy model where the traded ticker has a leading data gap (mirrors
  GSG's real situation — data starts partway through the simulation
  window). Assert the ticker appears as a column in `period_returns_df`
  and gets an entry in `metrics.asset_metrics`.
- If the fix touches `PORTFOLIO` strategy ticker resolution too, add
  equivalent coverage there.
- Add to whichever test file currently covers `_resolve_asset_tickers()`
  (`test_simulation.py`) and `_compute_asset_metrics()` (`test_analytics.py`).

## Out of scope

- Do not address the Possession tab suppression, DTB3 tab exclusion, or
  date-truncation issues in this doc — those are tracked separately and
  intentionally deferred until this one is resolved.
- Do not change `_compute_all_period_returns()`'s NaN-handling behavior
  for asset tickers (`NaN stays NaN` per its docstring) — that's correct
  as-is and unrelated to this bug.
