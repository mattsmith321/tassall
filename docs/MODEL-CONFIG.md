# Model Configuration Reference

## Point-in-time universe file

`universe_file` may replace `offensive_tickers` on XDM/BAA or `tickers` plus
`portfolio_weights` on PORTFOLIO. It points to an as-of CSV relative to the
configuration root:

```ini
universe_file: universes/example-top5.csv
```

Rows use `YYYY-MM-DD,TICKER[,TICKER...]`; the snapshot becomes active the day
after its date and stays active through the next snapshot date. The final row
is open-ended. Use consistent symbol spelling across snapshots. A member can
leave and re-enter with the same spelling. Case variants such as `aapl` and
`AAPL` produce a repeat error naming the role populated by the CSV
(`offensive_tickers` on XDM/BAA or `tickers` on PORTFOLIO).
`universe_file` is not a CLI override or sweep field.

Author's-eye reference for the `configs/*.ini` fields that define a **model**
(a parameterized instance of a strategy). It answers "what do I set, what are
the valid values, and what will surprise me" from the *config author's* side.

**This is a curated guide, not a complete field catalog.** It covers the
fields where authoring surprises actually live. The exhaustive, authoritative
sources remain:

- **Mechanism and validation** — `docs/layers/model-store.md` (parsing,
  hydration, validation rules, ticker-token grammar) and the individual
  `docs/layers/*.md` for runtime behavior. This doc links out rather than
  restating them.
- **Every field and its programmatic default** — the `Model`, `TaaConfig`,
  `LbpConfig`, and `PortfolioConfig` dataclasses in `src/tassall/contracts.py`.
- **How to *run* a model** (CLI flags, `--set`, `--sweep`, LBP weight symbols)
  — `docs/USAGE.md`.

## How defaults resolve

The **Default** column below is the value an author inherits when the field is
absent, which comes from `configs/defaults.ini` `[DEFAULT]`, not the dataclass
fallback (the two differ for a few fields, e.g. `source`). Precedence, lowest
to highest: `configs/defaults.ini` → the file's own `[DEFAULT]` section →
the model's `[SECTION]` → CLI `--set` / `--sweep` overrides.

A field left blank in the INI does not mean "empty" — it means "inherit."
`configs/defaults.ini` is the single source of shared defaults; do not
duplicate its values into individual models.

---

## Which fields apply to your strategy

Fields are **strategy-scoped**. The single biggest authoring gotcha is setting
a field the strategy ignores, or missing one it requires. `Model.strategy`
(registry key) selects the family:

| Strategy key | Family | Traded universe fields | Strategy sub-config |
|---|---|---|---|
| `ASSET` | Buy-and-hold single asset | `tickers` (exactly one) | none |
| `PORTFOLIO` | Static-weight rebalanced basket | `tickers` (N) | `weights`, `rebalance_frequency` |
| `XDM`, `BAA` | Dual-momentum TAA | `offensive_tickers`, `defensive_tickers`, `possession_tickers` | possession gate + LBP block |

- **`tickers` vs the three universe lists is either/or.** ASSET/PORTFOLIO use
  `tickers`; TAA strategies use the universe lists and leave `tickers` empty.
  Setting the wrong group for the strategy is silently ineffective, not an error.
- The `indicators` list (e.g. `LBP`) and the LBP block apply to TAA only; they
  are empty/ignored for ASSET/PORTFOLIO.

---

## Identity and annotation — all strategies

The INI section header is the model key. ModelStore rejects section names
with leading or trailing whitespace and names xlsxwriter would dispatch as a
formula: a leading `=`, a `{=...}` wrapper, or a chart cell-reference shape
such as `GEM!A1`. This validation runs when the model is loaded, not when a
target is merely resolved or shown by `--dry-run`. To change the identity, rename the INI
section. The engine rejects `--set key=...` for identity and `--set name=...`
for display annotation. Edit the INI `name` entry to change the label.

| Field | Values | Default | Impact / gotcha |
|---|---|---|---|
| `strategy` | `ASSET`, `PORTFOLIO`, `XDM`, `BAA` | — (required) | Registry key, not a class name. An unregistered key fails fast. Selects which fields above are live. |
| `name` | free text | the model key | Model name shown on the static site. Inherits through section, file and global defaults. A missing or blank value displays the model key. Edit the INI to change the name. |
| `family` | free text | empty | Display family on the static models page. Set it once in a file's `[DEFAULT]` or override it in a section. A blank section value clears it. Edit the INI to change it (`--set` and `--sweep` cannot override it). Independent of strategy family, with no effect on execution. |
| `description` | free text | — | Shown in summary output. |
| `link` | URL | none | Provenance only; no runtime effect. |
| `status` | `excluded`, `benchmark`, or blank | blank | `excluded` skips the model in implicit CLI batches (`--all` and filename expansion) unless `--with-excluded` is passed. Explicit bare-name and `file.ini:SECTION` targets always run. A `--sweep` follows its underlying target kind: implicit targets filter, explicit targets do not. `--verify` ignores this filter entirely — a baselined model is always verified regardless of `status` (the `verify:` line is the opt-in). The tag still color-codes summary/Excel output and documents that a variant was not carried forward. `benchmark` and blank never filter. Any other value is a hydration validation error. |
| `notes` | free text | blank | Freeform context for the `status` decision. No validation, no runtime effect. Conventionally also holds the provenance command and sweep results (see existing `configs/adm.ini`). |
| `verify` | nine comma-separated Run Summary fields | blank | Optional `start, end, initial, final, CAGR, MaxDD, Sortino, UPI, source` baseline consumed only by `--verify`. It is stored as trimmed, unparsed metadata and has no effect on ordinary backtests. Copy columns 5-13 from a successful Run Summary row. |

---

## Execution — all strategies

| Field | Values | Default | Impact / gotcha |
|---|---|---|---|
| `source` | source registry key: `YF`, `FRED`, `ND`, `PV`, `Tiingo`, … | `Tiingo` | Default source for ticker tokens lacking an explicit `SOURCE\|` prefix. Per-ticker prefixes override it. `ND` requires the optional `norgate` extra, a Norgate subscription, and the local NDU app. Note the *dataclass* fallback is `YF`; the INI default is `Tiingo`. |
| `trading_frequency` | pandas period alias; `ME` (month-end) | `ME` | The rebalance/decision cadence. Bare `W` is normalized to `W-FRI`; weekly `W` lookbacks require an explicit weekday alias from `W-MON` through `W-FRI`. Resampling to this frequency is owned by the Indicator layer (`docs/layers/indicators.md`). |
| `trade_execution` | `signal_close` or `next_close` | `signal_close` | `signal_close` preserves exact legacy period-end-close behavior. `next_close` realizes returns at the next genuine per-ticker session while retaining period-calendar labels. Supported by ASSET and TAA models; PORTFOLIO requires `signal_close`. |
| `off_calendar_sources` | space-separated `SOURCE\|SYMBOL` tokens | `FRED\|DTB3 YF\|GC=F` | Source-qualified chain segments that cannot define the canonical calendar used by daily- and weekly-unit LBP. Each token must contain exactly one `\|` with non-empty sides; bare symbols and globs are rejected. The setting has no effect when the model has neither unit. |
| `num_assets` | int ≥ 1 | 1 | Top-T offensive assets held each period. With fewer than T eligible tickers, remaining slots stay empty (not an error). Most Dual-Momentum models are `1`. |
| `num_defensive_assets` | int ≥ 1 | 1 | Top-TD defensive assets held each defensive period, independent of `num_assets`. TD=1 matches GEM/VAA and is the PV-validated default; Keller-style BAA may use TD=3 even when T=1. This flat integer is sweepable. |
| `period_loss_threshold` | whole percent, 1-99 | unset (off) | XDM/BAA offensive screen on ME, W-MON through W-FRI, D or B. An offensive candidate whose return over the trading period just ended is minus this percent or worse is ineligible; the model holds the highest-ranked eligible candidate, or the original pick when none passes. Possession and the defensive universe are never changed. Set on constituent sections. A shared default must be blanked for any ASSET or PORTFOLIO section that inherits it. `--set` cannot switch a configured screen off, so the unscreened baseline of a screened section needs its own section with the value blank or absent. |
| `start_date` | `YYYY-MM-DD` | `1998-01-01` | Simulation start. Rows before it are warmup (indicators still compute; see Simulation warmup truncation). Requesting earlier than the data supports flags an effective-window shortfall (asterisk in summary), it does not error. |
| `end_date` | `YYYY-MM-DD` or blank | blank | Simulation end. Blank (the shipped default) runs open-ended to the latest available data (see `docs/USAGE.md`); pin a date for reproducible windows. |
| `start_balance` | number | `1000` | Starting portfolio value. Cosmetic for ratio metrics (CAGR/UPI); only affects Final Balance scale. |

Reference tickers (used for math, never held):

| Field | Values | Default | Impact / gotcha |
|---|---|---|---|
| `risk_free_ticker` | ticker token, or `RISKFREE` | `RISKFREE` | The hurdle in ABSOLUTE possession mode and the cash/defensive floor. `RISKFREE` is a **source-adaptive alias** resolved per the model source via the risk-free registry — not a literal ticker (see `docs/layers/model-store.md` → "Source-conditional RISKFREE alias"). Dataclass fallback is concrete `FRED|DTB3`. |
| `benchmark_ticker` | ticker token | `SPY` | Comparison series in outputs. No effect on the strategy's own decisions. |
| `inflation_ticker` | ticker token (may chain) | `FRED\|CPIAUCSL>FRED\|CPIAUCNS` | Real-return series, a reference series not a tradeable asset. Its chain is spelled inline in `defaults.ini` on purpose — do **not** move it to `backfills.ini`. |

**Ticker token grammar** (source prefix `SOURCE|TICKER`, date bounds, `>`
backfill chains) is documented once, authoritatively, in
`docs/layers/model-store.md` → "Ticker Token Grammar." Not restated here.

**One ticker, once per list.** Each ticker list, including `tickers`, accepts
a resolved name only once, ignoring case, source, date bounds and backfill.
For example, `YF|SPY CSV|spy` repeats the same name and the model fails to
load. A ticker can serve in different roles, subject to the universe-file and
MODEL reference rules.

---

## Ticker roles — TAA strategies (XDM / BAA)

These three lists are distinct roles, not interchangeable universes. A ticker
may appear only once within any one of them (it may appear in more than one):

| Field | Role | Impact / gotcha |
|---|---|---|
| `offensive_tickers` | Risk-on universe | Top-`num_assets` are held when the possession gate says "offensive." Ranked among themselves by LBP score. |
| `defensive_tickers` | Risk-off universe | Top-`num_defensive_assets` are held when the gate says "defensive." Ranked among themselves by LBP score. A single ticker here (e.g. `TLT`) is the common "flight to safety" leg. |
| `possession_tickers` | The canary set for the gate | **Substituted into the gate comparison — not ranked among themselves and not held.** If left empty, the gate derives from `offensive_tickers` (stay offensive as long as at least one offensive asset clears the bar). This "derived possession" default is why many models leave it blank. |

---

## Possession gate — TAA strategies (XDM / BAA)

The gate decides offensive vs defensive each period. This is the field pair
that motivated this doc; full mechanism is in `docs/layers/signals.md`
(§"Possession — Gate 1") and its Layer Decisions.

| Field | Values | Default | Impact / gotcha |
|---|---|---|---|
| `possession_mode` | `ABSOLUTE`, `BREADTH` | `ABSOLUTE` | Sets the risk-on hurdle. **ABSOLUTE** = a canary must beat the **risk-free** LBP score (a rate-sensitive bar that rises when cash yields rise). **BREADTH** = a canary just needs **score > 0** (a zero bar); the risk-free score is ignored entirely. BREADTH with a low threshold stays invested far more of the time, lifting return capture without necessarily improving drawdown. Equal-to-rf ties go defensive (strict inequality) in ABSOLUTE. |
| `possession_breadth_threshold` | int ≥ 1 | 1 | **BREADTH only.** Minimum number of canaries with positive momentum required to stay offensive. `1` over 2 canaries means "either one positive"; higher is a stricter risk-on stance. Ignored in ABSOLUTE mode. |

**Validation gotcha:** `BREADTH` combined with `RANK` weighting on the
possession universe is rejected at load (`ModelError`) — a breadth count needs
a performance-signed score, not a rank.

**This threshold is not Keller's B.** In Keller's papers (VAA, DAA, BAA) the
breadth parameter B counts the BAD canaries that trigger defence: with B=1
the model goes defensive when at least one canary has negative momentum.
`possession_breadth_threshold` counts the canaries that must be POSITIVE to
stay offensive, so the two run in opposite directions. For N canaries the
conversion is `threshold = N - B + 1`: B=1 over four canaries is threshold
`4`, not `1`. Threshold `1` means "stay offensive while any one canary is
positive", which is the opposite rule. The shipped `configs/baa.ini` examples
carried that mistake until #356. The engine switches fully to defensive below
the threshold; it has no partial switch.

---

## LBP indicator block — TAA strategies (XDM / BAA)

The lookback-period momentum block (`lbp_lengths`, `lbp_units`, `lbp_weights`,
`lbp_weighting`, and the per-universe `possession_/offensive_/defensive_`
prefixed variants) drives the ranking scores. The **weight-symbol grammar**
(`EQ`, `LS`, bell-curve symbols, `EV()` sweep enumeration) is documented in
`docs/USAGE.md` and is not duplicated here. Field-level essentials:

| Field | Values | Default | Impact / gotcha |
|---|---|---|---|
| `lbp_lengths` | space-separated ints | — | One lookback per term (e.g. `1 3 6`). Must match `lbp_units`/`lbp_weights` in count. |
| `lbp_units` | `M`, `D`, or `W` per term | all `M` | Month, trading day, or rebalance-anchored week for each length. `W` inherits the weekday from `trading_frequency` and requires `W-MON` through `W-FRI`. |
| `lbp_weights` | ints summing to 100, or a weight symbol | equal split (remainder to last) | Blend weights across the lookback terms. Absent → equal split summing to exactly 100. For `KW`, a `W` term converts to approximate months as `length * 5 / 21`. |
| `lbp_weighting` | `PERF`, `RANK` | `PERF` | `PERF` ranks by performance (higher score wins); `RANK` ranks by rank position (lower wins). Interacts with the possession gate (see BREADTH+RANK rejection above). |

Per-universe overrides: a non-empty `possession_`, `offensive_`, or
`defensive_`-prefixed LBP field materializes that universe's own `LbpConfig`;
otherwise the universe inherits the unprefixed default block. See
`docs/layers/model-store.md` → "Per-universe INI LBP seeding."

---

## PORTFOLIO strategy

| Field | Values | Default | Impact / gotcha |
|---|---|---|---|
| `portfolio_weights` | ints summing to 100 | — (required) | Static target weights. Count must equal `tickers`; the two are positional. Sweepable as complete vectors. |
| `rebalance_frequency` | pandas period alias | `YE` (year-end) | How often the basket rebalances back to target weights. Independent of `trading_frequency` (which is a TAA concept). |

`tickers` may mix ordinary ticker tokens with `MODEL|Section-Name`. Each model
constituent runs over the composite's requested window and contributes its
equity curve as an asset. References are flat-only. Composite/constituent
frequencies are restricted to D/B, one matching weekly alias, or ME, with the
composite cadence no finer than a constituent. Model section names must also be
safe, non-colliding Excel sheet names. See the Model Store layer doc for the
full validation matrix. The shipped `configs/blends.ini` defines
`[Example-Blend]`, five example models at 20% each.

On any strategy, `benchmark_ticker` may also be `MODEL|Section-Name`. The
referenced model's simulated equity curve becomes the benchmark price column.
The same flat-reference and cadence rules apply, and the host must use
`trade_execution: signal_close`. If a PORTFOLIO uses the same MODEL reference
in both `tickers` and `benchmark_ticker`, spell the section name identically so
one synthetic column can serve both roles. For example, `configs/adm.ini`
defines `[ADM-MB]` with `benchmark_ticker: MODEL|TDM`.

---

## See also

- `docs/USAGE.md` — running models, CLI flags, LBP weight symbols, sweeps.
- `docs/layers/model-store.md` — authoritative parsing, validation, and
  ticker-token grammar.
- `docs/layers/signals.md` — possession gate and top-N selection mechanism.
- `src/tassall/contracts.py` — the `Model` / `TaaConfig` / `LbpConfig` /
  `PortfolioConfig` dataclasses (exhaustive field list and defaults).
