# CLAUDE.md — Tassall Agent Context

Read `docs/AGENTS.md` before touching any code — it holds the development
workflow, build status, guardrails, and testing conventions. This file is
only the always-in-context essentials; everything here reflects deliberate
architectural decisions. Violating these rules silently is worse than
stopping to ask.

---

## What This Project Is

TASSALL (Tactical ASSet ALLocation) is a Python backtesting engine for
Tactical Asset Allocation strategies, specifically Dual Momentum variants.
It is a **single CLI-driven application**, not a library and not a web
service. `tassall/market_data/` is an internal package (absorbed from the
prior `fin-ds` library), not an external dependency.

The maintainer's research workspace is the private sibling repo
**`tassall-lab`** (`../tassall-lab`), the usual run root: personal model INIs,
proprietary data, and research artifacts live there, never here. This repo's
`configs/` are frozen examples; the lab catalog deliberately diverges. Do not
add personal/research artifacts to this repo.

---

## Critical Terminology — Not Interchangeable

**Strategy** = the algorithm (code, stable). **Model** = a parameterized
instance of a strategy (INI config, variable). *Strategy is the class;
Model is the constructor arguments.* `Model.strategy` holds a registry key
(e.g. `"XDM"`), not a class name; `STRATEGY_REGISTRY` in
`src/tassall/strategies/__init__.py` maps keys to classes.

**Model key** = the INI section header, held in `Model.key` (#377). It is
the model's identity: lookups, `MODEL|` references, run ids and workbook
file names use it. **Model name** = the label a person reads, held in
`Model.name` (#378). It is the INI `name:` value, or the key when there is
none, and is never empty: `Model` fills it when it is built. Show
`Model.name` as it is and never work out a fallback for it.

A run carries its own `key` (#379), on `RunSpec`, `RunSummaryRecord` and
`VerifyResult`: the model's key, with the file added when a batch holds
that key more than once. Summary rows, report page addresses and
`[publish] trading` use the run's key. `RunSpec.target_model` says which
model to load and is only a lookup token. One run of a sweep is a
**variant** (`RunSpec.variant`).

These are the only words. Never use `name` for an identity or `title` for a
label, and do not coin another term for a key or a name ("summary name",
"display name"): say `key` or `name`, and qualify it if it needs context.

**App config** = non-secret operational settings in root `tassall.toml`
(paths, cache policy, default logging, and the optional `[publish]` table). It is distinct from `configs/*.ini`,
which define models. The CLI loads app config once and injects values inward.

---

## Where Documentation Lives

| Topic | Document |
|-------|----------|
| Workflow, build status, guardrails, testing conventions | `docs/AGENTS.md` |
| Big picture: layer stack, contracts, invariants, orchestration | `docs/ARCHITECTURE.md` |
| Layer internals (authoritative) | `docs/layers/<layer>.md` |
| Strategy families and registry | `docs/layers/strategies.md` |
| Decision log index and monthly rationale shards | `docs/DECISIONS.md`, `docs/decisions/YYYY-MM.md` |
| Running backtests (CLI) | `docs/USAGE.md` |
| Authoring models (INI field reference) | `docs/MODEL-CONFIG.md` |
| Model exploration workflow (greedy passes) | `docs/MODEL-EXPLORATION.md` |
| Contract fields and semantics | docstrings in `src/tassall/contracts.py` |

**Keep docs in sync:** a change to a layer's behavior updates that layer's
doc in the same session. For an architectural change, append an entry to the
current `docs/decisions/YYYY-MM.md` shard and add its line to
`docs/DECISIONS.md`; never edit old entries.

---

## Hard Rules — Do Not Violate Without Explicit Instruction

- **contracts.py** — ALL dataclasses live in `src/tassall/contracts.py`
  and nowhere else; never split it.
- **Layer boundaries** — each layer consumes the contract above and
  produces the one below; no skipping or reaching across.
- **`shift(1)`** (look-ahead prevention) is applied in the Allocation
  layer only. **Warmup truncation** happens in the Simulation layer only.
  **Resampling** to `trading_frequency` is owned by the Indicator layer.
  **Daily-unit LBP** counts `PriceData.trading_calendar` (the Market
  Data-owned canonical trading day set), never the raw outer-join index —
  reverting the daily branch to bare `pct_change` reintroduces the
  calendar-mismatch contamination (#223). **Monthly-unit LBP** likewise
  derives its bucket values and anchors from `trading_calendar` rows with
  every BME bucket relabeled to its last canonical row - reverting to bare
  BME labels resurfaces the stale holiday-month-end scores (#203) - and its
  sub-monthly-trading window counts `length * 21` calendar rows, never raw
  outer-join rows (#232). **Weekly-unit LBP** is anchor-coupled: it buckets
  canonical `trading_calendar` rows on the model's own weekly trading alias
  (bare `W` normalizes to `W-FRI` at the input seams), requires a weekly
  `trading_frequency` and an explicit calendar (`compute_lbp` rejects
  `trading_calendar=None` for W configs before its legacy fallback), and
  relabels every bucket to its last canonical row (#222).
  **Presentation does zero
  computation** — anything that needs calculating belongs in Analytics. The
  one named exception is the blend allocation calculator (#370), stated in
  the publish bullet below.
- **`validate_frequency_compatibility(prices, model)`** is called immediately
  after `market_data.fetch()` or the composite `fetch_composite()` assembly
  seam in the Orchestrator — never move or remove it.
- **`trade_execution` execution basis** — the signal frame `PriceData.prices`
  stays bounded by `end_date`; the `next_close` execution tail is a *separate*
  Market Data surface and must never feed the Indicator or reporting (extending
  `prices` past `end_date` leaks future data into signals). Execution-price
  sampling lives in the Simulation layer; `signal_close` runs the verbatim
  legacy path.
- **Period-loss screen (#335)** - the one-period return lives in
  `indicators/period_return.py` and counts `trading_calendar` rows; it
  deliberately does NOT reuse the LBP period-performance code (three review
  rounds showed that gives wrong returns), and a later price must never change
  an earlier period's return. The Decision layer screens from `SignalData`
  only (Signal carries the full offensive ranking and the returns), never from
  `IndicatorData` or prices. With `period_loss_threshold` unset every output
  must stay identical.
- **Publish folder safety (#346)** - `tassall --publish` deletes only inside a
  folder that is missing, empty or carries the `.tassall-site` marker, never
  follows a symlink or junction at or below a checked root, and establishes
  the marker before it removes or copies anything. The root checks run before
  the run, before the build folder is cleared and before the copy. Do not
  reorder or drop these steps; the full list is in
  `docs/layers/presentation.md` -> "Folder safety". The site pages obey the
  zero-computation rule too: `web.py` and `site.js` only arrange, format,
  colour and scale. One named exception: the blend allocation calculator
  (#370) is the one place the report page does arithmetic. It adds,
  subtracts, multiplies and divides only figures the reader typed, using
  shares the engine published, and lists the resulting trades in words. It
  computes no model figure. The page stores and sends nothing; the reader can
  copy the result as text with a button. `web.py` still computes nothing.
- **Report signals (#357)** - a period is finished by the calendar, judged
  against the as-of date (the earlier of the model's end date and the run
  date), and the Signals tab and the Model Trades tab share that one test
  (`_period_finished`). The two report signals are read from the decision
  index, by label: never from the last live return, and never from "the last
  row" of a frame, because the frames do not all end at the same month. The
  workbook's `current_signal` is a separate, unchanged record. Card text is
  composed in `web.py` and states only what the engine recorded. A blend's
  sleeve rows (#360) are built from the sleeve runs the blend already made,
  carried forward from price assembly: never resolve or run a sleeve again
  for the report. The blend shows each sleeve as the blend ran it and does
  not reconcile that with the sleeve's own report. The calculator's shares
  (#370) come from Analytics, built from those same sleeve runs, and the
  rebalance schedule and closing weights come from the PORTFOLIO strategy's
  own output: never work either out again in Analytics or on the page.
  Details: `docs/layers/analytics.md`, the two 2026-12-16 decision entries
  and the 2026-12-20 entry.
- **Registry keys are stable external contracts** — strategy keys
  (`"XDM"`, `"BAA"`, `"ASSET"`, `"PORTFOLIO"`) and source keys (`"YF"`,
  `"FRED"`, `"PV"`, ...) are never renamed; class names are internal. An
  unregistered key must fail fast.
- **`.tassall_cache/` and `output/`** are fully gitignored — never commit
  their contents. The one tracked copy of publish output is
  **`examples/site/`** (#373): a snapshot of the engine examples' report
  site, refreshed on purpose by the steps in `examples/README.md`. Build it
  from the engine root only, never from a research workspace. **`data/`** is the
  tracked home of CSV return-series files under `data/CSV/` (user-source data
  lives in workspaces, not here).
- **Naming** — `snake_case` source files/functions, `PascalCase` dataclasses,
  `UPPER_CASE` constants/registry keys. No `camelCase` anywhere. Content docs
  use lowercase kebab-case (see `docs/AGENTS.md` → "Type Vocabulary & Naming").
- **Deferred features stay deferred** — the list lives in
  `docs/ARCHITECTURE.md` → "Deferred / Future" (DD indicator, discretionary
  Decision override logic, hosted Web UI, rule-driven dynamic universes, plugins,
  ...). Static HTML publishing landed via #346. Point-in-time membership-file universes and the membership
  empty-offensive fallback landed via #199, and the one-period offensive
  loss screen landed via #335; everything beyond them stays deferred,
  including every other discretionary Decision override. Do not implement
  any of them without explicit instruction.

---

## Development Commands (Windows / PowerShell)

```powershell
.venv\Scripts\Activate.ps1            # activate venv
python -m pytest tests/ -v            # run all tests
python -m pip install <package>       # always python -m pip on Windows
tassall TDM --excel-results           # run a backtest (see docs/USAGE.md)
```

There is no `python -m tassall.orchestrator` entry point — the `tassall`
CLI is the only command-line entry.
