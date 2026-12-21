# Strategies

**Pipeline position:** Third in the stack, after Market Data — consumes
`PriceData` + `Model`, produces `BacktestResult` via the layers it
dispatches (not a contract-transforming stage itself; `run()` owns the
pipeline slice below it)
**Status:** Built ✓ (XDM, BAA, ASSET, PORTFOLIO)
**Entry point:** `src/tassall/strategies/` — `STRATEGY_REGISTRY` in `__init__.py`
**Output contract:** `BacktestResult` (defined in `src/tassall/contracts.py`)
**Last synced with code:** 2026-08-17

---

## Responsibility

Define the algorithm for each strategy family and wire the pipeline for it:
`strategy.run(prices, model) -> BacktestResult`. The Orchestrator calls
`strategy.run()` and never calls individual layers directly — which layers
run, and in what order, is entirely the strategy's decision. The returned
`BacktestResult` is contractually identical regardless of family.

**Layer injection:** the Orchestrator constructs strategies via
`_build_strategy()`, passing all available layers as constructor
parameters; each strategy keeps only what it uses. Strategies never
instantiate layers themselves.

---

## Files

```
strategies/
├── __init__.py               ← STRATEGY_REGISTRY
├── base_strategy.py          ← BaseStrategy (root ABC) + TAABaseStrategy
├── dual_momentum.py          ← ExtendedDualMomentum ("XDM")
├── bold_asset_allocation.py  ← BoldAssetAllocation ("BAA")
└── buy_and_hold.py           ← BuyAndHoldAsset ("ASSET"), BuyAndHoldPortfolio ("PORTFOLIO")
```

---

## Contracts

### Input

- **`PriceData`** — defined in `contracts.py`; producing behavior in
  `market-data.md`. Passed through to the layers the strategy invokes.
- **`Model`** — defined in `contracts.py`; hydration behavior in
  `model-store.md`. `Model.strategy` holds the registry key that selected
  this strategy in the first place. Buy-and-hold families additionally read
  `Model.tickers` and `Model.portfolio_config`.

### Output

**`BacktestResult`** — produced by the Simulation layer
(`simulation.md`), which every family calls as its final step. The
strategy guarantees all pipeline contracts on it are populated — with
real layer output (TAA) or minimal stubs (buy-and-hold).

---

## Registry

`STRATEGY_REGISTRY` in `__init__.py` maps config keys to classes:

```
"XDM"       → ExtendedDualMomentum   (TAABaseStrategy)
"BAA"       → BoldAssetAllocation    (TAABaseStrategy)
"ASSET"     → BuyAndHoldAsset        (BaseStrategy)
"PORTFOLIO" → BuyAndHoldPortfolio    (BaseStrategy)
```

Registry keys are stable external contracts — never rename them. Class
names are internal — rename freely. An unregistered key fails fast in the
Orchestrator with a clear error listing the registered keys.

---

## Family: TAA (`TAABaseStrategy`)

`run()` wires the full pipeline:

```
indicators = indicator_layer.compute(prices, model)
signals    = compute_signals(indicators, model)     # abstract hook
decisions  = compute_decisions(signals, model)      # abstract hook
allocation = allocation_layer.compute(decisions, model)
return simulation_layer.run(allocation, prices, indicators, signals,
                            decisions, model)
```

Subclasses override the two hooks. Today **both `XDM` and `BAA` are pure
delegation** to the injected Signal/Decision layers — the behavioral
difference between them lives entirely in their INI configs:

- **XDM** — 12M-style LBP scoring, `possession_mode=ABSOLUTE` (asset vs
  risk-free).
- **BAA** — 13612W LBP scoring on the canary universe,
  `possession_mode=BREADTH` (count of canaries with a score above 0 against
  `possession_breadth_threshold`, default 1). BAA-Balanced and BAA-Aggressive
  are two Models pointing at the same class. The threshold counts positive
  canaries and is not Keller's B, which counts bad ones: his B=1 over four
  canaries is threshold 4, as the `configs/baa.ini` examples set it (#356).
  Conversion and warning: `docs/MODEL-CONFIG.md` -> "Possession gate". The
  examples follow the paper's universes, canary rule and fund counts; they
  rank on 12-month return where the paper uses SMA(12), and the engine has no
  swap of a weak defensive pick for BIL.

Gate/mode semantics: `signals.md`. Score computation: `indicators.md`.

---

## Family: Buy & Hold (`BuyAndHoldAsset`, `BuyAndHoldPortfolio`)

Both extend `BaseStrategy` directly and **bypass the Indicator, Signal,
Decision, and Allocation layers entirely** — they build their own
`AllocationSeries` plus minimal stub contracts and call
`SimulationLayer.run()` directly (the one layer no strategy bypasses).

Shared conventions:

- **Traded assets come from `Model.tickers`** (INI key `tickers:`), NOT
  from `offensive_tickers`. `Model.tickers` is also part of
  `_resolve_asset_tickers()`'s union in the Simulation layer — omitting it
  there was the 2026-07-16 missing-asset-tab bug.
- **No `shift(1)`** — look-ahead prevention only matters when a signal
  drives the allocation; a constant/target-weight series has no signal to
  lag.
- **Stub contracts** — `IndicatorData(by_universe={})`, minimal empty
  `SignalData` / `DecisionData` frames (all periods held, `"offensive"`).
  `DecisionData.universe_assets` and
  `AllocationSeries.chosen_universe_assets` are explicit empty dictionaries,
  so Simulation and Presentation omit the inapplicable universe sleeves.
  Required by the `BacktestResult` contract; ignored by Analytics. The
  Orchestrator's per-run logging block is guarded for strategies without a
  full signal pipeline.

### ASSET — single asset

100% weight in `model.tickers[0]` on every period of the trading-frequency
index. No rebalancing concept. ModelStore enforces exactly one ticker
(INI accepts `ticker:` singular as an ASSET-only alias — 2026-07-19).
ASSET supports `trade_execution = next_close` because its realized return is
computed through Simulation's standard execution sampler.

### PORTFOLIO — fixed-weight portfolio with rebalancing

Config: `tickers` + `portfolio_weights` (integers summing to 100, divided
by 100 at use) + `rebalance_frequency` — all carried on
`Model.portfolio_config`. `rebalance_frequency` (default `"ME"`) is used
only by this family; TAA strategies rebalance at `trading_frequency`.

PORTFOLIO requires `trade_execution = signal_close`. Its weight-drift path is
calculated from legacy period-end returns before Simulation, so shifting only
Simulation's realized return would make drift and execution disagree. Model
Store rejects `next_close` in INI hydration and the Orchestrator repeats the
rule after overrides.

Weight mechanics (PV-verified):

- **`weights[t]` = beginning-of-period weights** (append-before-update):
  reset to target on a rebalance date, record the row, then drift by this
  period's return to prepare next period's row. Simulation dots
  `weights[t]` against `asset_return[t]`, so recording pre-period state
  avoids double-counting drift.
- **Rebalance dates** = `index.resample(rebalance_frequency).first()` —
  the first trading date of each new rebalance period — plus `index[0]`
  always. With append-before-update this means January resets to target
  and December carries the full year's drift, matching PV exactly.
- **Drift** uses `pct_change(1)` on the same trading-frequency-resampled
  prices Simulation uses — weight drift and return calculation can never
  disagree.
- `rebalance_frequency = "none"` → start at target, drift forever.
- Weights renormalize to sum to 1.0 every period.
- `AllocationSeries.rebalance_due` records the scheduled resets on the trading
  index plus one label. An eligibility reset on re-entry is separate.
  `closing_weights` records each period after drift and before the next reset,
  including the last row. A composite gap is all-NaN. Membership portfolios
  leave closing weights unset.

PORTFOLIO tickers may be flat model references written as
`MODEL|Section-Name`, mixed with ordinary tickers. Orchestrator runs each
referenced model over the composite's unchanged requested window; Market Data
supplies its anchored equity curve as a synthetic price column. Composite-only
eligibility requires every traded synthetic and plain column to be genuinely
live in the period. The allocation loop emits an all-NaN row while ineligible,
does not advance drift, and resets to target on re-entry. Simulation clips only
leading/trailing all-NaN edges; an internal gap remains as a 0.0-return calendar
period. Note the internal-gap semantic honestly: the re-entry period's asset
returns are computed from ffilled prices and therefore span the gap, so any
market move during the gap is deferred into the re-entry period rather than
forfeited - total compounding matches having stayed invested; only the period
attribution shows a cash gap. (Reachable only via a plain ticker with a
sub-threshold internal data hole in a mixed basket; a model constituent's
synthetic series is contiguous by construction.) Plain ticker-only PORTFOLIO
behavior remains the legacy any-asset-live policy.

---

## Layer Decisions

- **`strategy.run()` owns the pipeline** — the Orchestrator calls it and
  receives `BacktestResult`; it never calls layers directly.
- **Layer injection over self-construction** — layers are singletons built
  once by the Orchestrator; strategies receive them. Do not instantiate
  layers inside strategy classes.
- **`TAABaseStrategy` hooks, not overrides of `run()`** — new TAA
  strategies implement `compute_signals()` / `compute_decisions()`;
  the pipeline wiring stays in one place.
- **Config over subclass** — when two strategies differ only in
  parameters (BAA-Balanced vs BAA-Aggressive), that difference belongs in
  Models, not in new classes.
- **B&H bypasses Allocation** — the Allocation layer computes equal
  weights only and has no target-weight concept; adding one was rejected
  in favor of `buy_and_hold.py` building its own `AllocationSeries`.

---

## Deferred / Future

### PORTFOLIO membership mode (#199)

A PORTFOLIO hydrated from `universe_file` ignores static target weights and
equal-weights the eligible set at canonical as-of snapshots. Each holding
period uses the prior period label's last canonical row; the initial row uses
its own last canonical row. Scheduled rebalance dates still reset drift, and
every eligibility-set transition also forces a reset, so annual, quarterly,
and mixed membership cadences rotate at the same time as TAA. Empty sets emit
all-NaN rows and the first recovery resets immediately. Between resets,
available weights drift with per-ticker NaN-tolerant returns.

- **Plugin system** — a future plugin would register itself into
  `STRATEGY_REGISTRY` at import time; the registry is deliberately the
  only extension point.
- New Keller-family strategies (PAA, VAA, ...) — expected to be
  `TAABaseStrategy` subclasses + configs; add a class and one registry
  line.
