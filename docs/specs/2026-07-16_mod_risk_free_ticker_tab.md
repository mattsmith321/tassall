# Conditional Risk-Free Ticker Tab — MODIFICATION

## Context

The risk-free ticker (`model.risk_free_ticker`, e.g. `DTB3`) currently
always gets its own tab in the generated Excel workbook, because
`_resolve_asset_tickers()` always includes it (needed for Sharpe/Sortino
computation on every strategy) and `excel.py`'s asset-tab-writing loop
writes a tab for every key in `metrics.asset_metrics` unconditionally.

For `ASSET` and `PORTFOLIO` strategies, the risk-free ticker never
participates in the strategy's own decision-making — it's purely a
metrics-layer input to Sharpe/Sortino, computed identically regardless of
strategy type, after the fact, on whatever return series already exists.
Its tab there is noise.

For TAA strategies running Gate 1 (`_compute_possession_signal()` in
`signals.py`) in `ABSOLUTE` mode — TDM's default — the risk-free ticker
IS a genuine decision-layer input: each offensive candidate's LBP score
is compared directly against the risk-free ticker's own LBP score to
determine offensive/defensive possession. Confirmed directly against a
real TDM output workbook: `DTB3` appears there as its own scored column
on the Possession tab, alongside the actual offensive candidates
(`VFINX`, `VGTSX`, `VBMFX`) — it is not a member of
`offensive_tickers`/`defensive_tickers`/`possession_tickers`, but it is
unambiguously part of the model's live decision mechanics. Its tab there
is legitimate and should stay.

In `BREADTH` mode (BAA/VAA-style), `signals.py`'s own docstring is
explicit: "Risk-free score is NOT used in this comparison" — so even
within TAA strategies that run the full decision pipeline, `BREADTH` mode
should NOT show the risk-free ticker's tab.

**An earlier draft of this doc proposed gating on whether the risk-free
ticker also appears in `possession_tickers`/`offensive_tickers`/
`defensive_tickers`. That was wrong — confirmed against real TDM output,
DTB3 is never a member of those lists despite being genuinely used in
Gate 1. Do not implement that version.**

## Read current files first

`excel.py`, `signals.py`, and `contracts.py` may have moved since the
last known-good copy — verify current structure before implementing.
This doc describes the target behavior and cites the mechanism, not exact
line numbers.

## Decision

Show the risk-free ticker's tab **only if both**:

1. **The strategy actually ran the signal/decision pipeline** for this
   run — i.e. this is not a buy-and-hold-style strategy where
   `IndicatorData`/`SignalData`/`DecisionData` are empty/N-A. Reuse
   whatever check already distinguishes this elsewhere (e.g.
   `orchestrator.py`'s existing `if indicators.by_universe: ... else:
   ... "N/A (buy-and-hold strategy)"` pattern) — do not invent a new
   strategy-type lookup table.
2. **`model.possession_mode == "ABSOLUTE"`** (the default) — not
   `"BREADTH"`, per `signals.py`'s own documented behavior that
   `BREADTH` mode does not use the risk-free score.

This is fully data/config-driven, not a per-strategy special case — a
future strategy that runs the decision pipeline in `ABSOLUTE` mode gets
the tab automatically; one that doesn't, or that uses `BREADTH`, doesn't.
No per-strategy bookkeeping needed as new strategies are added.

The benchmark ticker's tab behavior is unrelated and unaffected — it
already always gets a tab regardless of candidacy, and that's correct
as-is; do not change it.

## Scope

### In scope
- Gate the risk-free ticker's tab in `excel.py`'s per-ticker tab-writing
  loop (in `render()`, or wherever the loop currently lives — check
  current file) on the two-part rule above.
- This is a presentation-layer-only change: `metrics.asset_metrics` still
  computes the risk-free ticker's metrics as it does today for every
  strategy (Sharpe/Sortino still need it) — do not remove it from
  `asset_metrics` itself, only gate whether a tab gets written for it.

### Out of scope
- No changes to `_resolve_asset_tickers()` — the risk-free ticker should
  continue to always be included there; Sharpe/Sortino calculations for
  every strategy still need it.
- No changes to `_compute_asset_metrics()` in `analytics.py`.
- No changes to the benchmark ticker's tab-writing behavior.
- No changes to `signals.py`'s Gate 1 logic itself — this doc only
  consumes `model.possession_mode`, it doesn't touch how it's used.
- This doc does not address the Possession tab suppression or
  date-truncation issues — tracked separately.

## Test Coverage

Add to `test_excel.py`:
- A TDM-style model (`possession_mode="ABSOLUTE"`, decision pipeline
  runs) — assert the risk-free ticker DOES get a tab.
- A BAA/VAA-style model (`possession_mode="BREADTH"`, decision pipeline
  runs) — assert the risk-free ticker does NOT get a tab.
- A plain `ASSET` or `PORTFOLIO` config (no decision pipeline runs,
  regardless of `possession_mode`'s default value) — assert the
  risk-free ticker does NOT get a tab.
- Confirm `metrics.asset_metrics` still contains an entry for the
  risk-free ticker in all three cases (the metrics computation is
  unaffected — only tab-writing is gated).

