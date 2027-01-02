# Model Store Layer

**Pipeline position:** Top of the stack — everything starts here; produces
`Model`, read by every layer below
**Status:** Built ✓
**Entry point:** `src/tassall/model_store/model_store.py` — `ModelStore` class
**Output contract:** `Model` (defined in `src/tassall/contracts.py`)
**Last synced with code:** 2026-08-17

---

## Responsibility

Resolve model names to INI sections, then load, validate, and hydrate those
sections into `Model` dataclass instances. All ticker-token parsing (source
prefixes, date bounds, backfill chains) happens here at parse time — no
downstream layer ever reads an INI file or applies a fallback.

The INI `name` annotation hydrates `Model.name` after whitespace trimming.
It uses the same section, file-local and global defaults cascade as `notes`.
An explicit blank clears an inherited label. With no label, or a blank one,
`Model` fills the name with the model key, so the name is never empty. The
section spelling supplies `Model.key` for resolution, execution and workbook
identity.

The INI `family` key hydrates `Model.family` using the same cascade.
A section can override or clear its file's display family. The store trims
the ends and preserves capitalization and inner spacing. The display family
groups models on the static site and has no effect on execution.

The reserved logical ticker `RISKFREE` is also resolved here, so downstream
layers receive only concrete `TickerConfig` values.

**Consumers:** the Orchestrator calls `load()` per run; the CLI calls
`resolve()` (+ `load_section()`) directly because it needs multi-match
behavior; `tests/fixtures.py` loads named test models from `configs/test/`.

---

## Files

```
src/tassall/model_store/
    __init__.py
    model_store.py          ← ModelStore: resolution + hydration (entry point)
    lbp_override_keys.py    <- flat LBP and scalar TAA override grammar
    lbp_weights.py          <- weight-symbol resolution and EV enumeration
    backfill_registry.py    ← BackfillRegistry: configured backfills.ini lookup
    riskfree_registry.py    ← RiskFreeRegistry: source-conditional RISKFREE lookup
```

---

## Contracts

### Input

This layer sits at the top of the pipeline — no upstream contract object.
Its inputs are:

- **A target string** — bare section name, `file.ini`, or `file.ini:SECTION`
  (grammar in § "Resolution" below), plus an optional `config_dir` scope.
- **INI files on disk** — `config_dir/defaults.ini` (global baseline),
  `config_dir/backfills.ini` (backfill registry), and the model files in the
  configured `config_dir` (layout in § "Config File Layout" below).
- **Risk-free registry** - built-in source mappings plus optional
  `config_dir/riskfree.ini` overrides.

### Output

This layer owns and hydrates five dataclasses — canonical definitions and
field docs live in their class docstrings in `src/tassall/contracts.py`:

- **`Model`** — the hydrated configuration (identity, ticker lists, window,
  strategy sub-configs).
- **`TickerConfig`** — one parsed ticker token, source always resolved.
- **`TaaConfig`** — possession mode/threshold + per-universe `LbpConfig`
  overrides; `TaaConfig.lbp(universe)` resolves override-over-default.
- **`PortfolioConfig`** — target weights + rebalance frequency.
- **`LbpConfig`** — lookback lengths/units/weights + weighting mode.

---

## Resolution — Multi-Section Grammar

Since 2026-07, resolution is scan-and-index, not filename matching. On first
lookup, `ModelStore` scans every top-level `config_dir/*.ini` (skipping
`defaults.ini`, `backfills.ini`, and `riskfree.ini`; the scan is deliberately
non-recursive), indexes every non-DEFAULT `[SECTION]`, and caches the index per
scan scope for the instance's lifetime. The default root is `configs/`,
injected by the CLI from `tassall.toml`.

Target grammar (all case-insensitive):

| Form               | Resolves to |
|--------------------|-------------|
| `VFINX`            | every section with that name, across all scanned files — 2+ matches is a supported case (each runs), not an error |
| `assets.ini`       | every section in that file |
| `assets.ini:VFINX` | exactly one section — always unambiguous |

API:

- `resolve(target, config_dir=None, with_excluded=True) -> list[(Path,
  section_name)]` uses the grammar above. A per-call `config_dir` scopes only
  that scan/lookup to one directory; it does not redirect support files.
  `with_excluded=False` filters only whole-file `.ini` expansion.
- `resolve_all(config_dir=None, with_excluded=True) -> list[(Path,
  section_name)]` returns the complete scan scope by default.
- `load_section(file_path, section_name, source_override=None) -> Model` - hydrate
  one section, optionally replacing the parse-time default source.
- `load(model_name, config_dir=None, source_override=None) -> Model` - thin
  wrapper: resolve, then
  load if exactly one match; zero or multiple matches raise `ModelError`
  pointing at the explicit forms.

The resolution-method default is deliberately non-filtering. Existing library
callers, including `load()`, receive every section because they omit
`with_excluded` and therefore use `True`. The CLI always passes its
`--with-excluded` flag value. With the flag absent, argparse supplies `False`,
so `resolve_all()` and whole-file `.ini` expansion skip only sections whose
effective normalized status is exactly `excluded`. Bare-name and
`file.ini:SECTION` resolution ignore the parameter and always return explicit
matches. The cached bare-name index remains complete and unfiltered.

**Critical parsing rule:** every file is parsed with its **own**
`ConfigParser` instance (`.read([defaults.ini, that_file])`). Sharing one
parser across files would leak one file's `[DEFAULT]` into another's sections.
The baseline, backfill registry, and risk-free registry always come from the `ModelStore`
constructor's configured `config_dir`, even during a per-call scan override.
Resolution captures each section's normalized status during this same parse,
using `raw.get("status", "").strip().lower()`. A cold `resolve_all()` reads each
scanned model INI once while populating both the unfiltered index and its
scope-keyed status cache. Resolution does not call `validate_model_status()`;
unrecognized values remain resolvable and fail later if hydration is attempted.
Inherited file-local or global `[DEFAULT]` status therefore behaves identically
during resolution and hydration.

The CLI encodes resolved matches into `RunSpec.target_model` as a
`file.ini:SECTION` lookup token. The run key comes from `RunSpec.key` when
set, or from the hydrated `Model.key`. If loading fails and no run key was
set, the failure record uses the lookup token. Report paths and summary rows
use the run key. Run IDs, per-model workbook filenames and loaded-run log
labels use the hydrated `Model.key`, never the lookup token: the token
contains `/` and `:`, which are invalid in Windows filenames. The
consolidated workbook uses the batch ID.

---

## Hydration Pipeline — `load_section()` / `_hydrate()`

1. **Defaults cascade:** section value, then file-local `[DEFAULT]`, then the
   configured global `defaults.ini`. (`interpolation=None`; `%` is literal.)
   The configured `defaults.ini` is ModelStore's sole source of shared defaults;
   there are no code-level fallback literals for its keys except the
   construction-scoped `end_date` fallback described below. Every other
   default-owned key must resolve to a non-empty value through the cascade or
   hydration raises `ModelError` naming the key and configured defaults path.
2. **Required fields:** `description` and `strategy` must be present;
   `start_date` must be present and parse as `YYYY-MM-DD`. A non-empty
   `end_date` must also parse as `YYYY-MM-DD`, but a missing or empty effective
   value defaults to the `ModelStore` instance's captured `date.today()`.
   `ModelStore(today=...)` injects that store-scoped date for deterministic
   callers and tests. A section-local or file-local `[DEFAULT] end_date =`
   intentionally shadows an inherited global value and selects this fallback.
   The resolved Model also carries derived `open_run = end_date >= today`, using
   that same captured date. The Orchestrator re-finalizes it after any CLI
   `end_date` override and rejects direct `open_run` overrides.
   Existing market-data coverage, effective-window, and CPI warnings remain
   unchanged for open-ended runs.
3. **Core fields:** ticker lists, `trading_frequency`, `trade_execution`,
   `num_assets`, `num_defensive_assets`,
   `start_balance`, `risk_free_ticker`, `benchmark_ticker`,
   `inflation_ticker`, `source`, `status`, `notes`, and `verify`. The current
   global baseline supplies `source: Tiingo`,
   `trading_frequency: ME`, `trade_execution: signal_close`, `num_assets: 1`,
   `risk_free_ticker: RISKFREE`, `benchmark_ticker: SPY`,
   and `inflation_ticker: FRED|CPIAUCSL>FRED|CPIAUCNS`.
   `source` is uppercased; `status` defaults to empty and is normalized to
   lowercase; `notes` defaults to empty and remains freeform. `verify` defaults
   to empty and is stored as a trimmed, unparsed raw string. Hydration never
   validates or consumes it, so malformed verification metadata cannot affect a
   normal backtest. `num_assets` and `num_defensive_assets` must both be
   integers greater than or equal to 1. `num_defensive_assets` defaults to 1
   when absent or blank. The same validation runs after CLI overrides so
   `--set` and `--sweep` cannot bypass hydration constraints.
   Bare `trading_frequency: W` is normalized to `W-FRI` during hydration.
   When `source_override` is present, it replaces the INI source before this
   step and is stripped and uppercased in `_hydrate`.
4. **Strategy dispatch** on the `strategy` key:
   - `ASSET` — no sub-config; `warmup_days = 0`.
   - `PORTFOLIO` — builds `PortfolioConfig` (weights must match `tickers`
     count and sum to 100; `rebalance_frequency` default `YE`).
   - `XDM` / `BAA` — builds `TaaConfig` (possession mode + up to four
     `LbpConfig`s); `warmup_days` is the maximum conservative calendar-day
     span across **all** default and per-universe terms: `(length + 1) × 31`
     for `M`, `(length + 1) × 2` for `D`, and `(length + 1) × 8` for
     `W`. The weekly margin covers a leading holiday week or short first
     bucket. Unknown units raise `ModelError`.
   - Anything else → `ModelError`, fail fast.
5. Once the `Model` is built, check each ticker list for repeated resolved
   names. This check runs before universe-role disjointness, period-loss
   validation and MODEL reference validation, including on constituents.
6. Return the frozen-shape `Model`.

### Per-universe INI LBP seeding

A non-empty possession, offensive, or defensive `lbp_lengths`, `lbp_units`,
`lbp_weights`, or `lbp_weighting` value materializes that universe's
`LbpConfig`. Effective values inherited through the ConfigParser `[DEFAULT]`
cascade count; blank values do not.

When a model-level default LBP exists, the universe config seeds from it and
replaces only the supplied fields. A weight symbol resolves after supplied or
inherited lengths and units establish the effective target. The finished
candidate then runs normal LBP validation, so changing a field's cardinality
without matching the other lists raises `ModelError`; it never falls back to
monthly units or equal weights.

Without a model-level default, a triggered universe must provide lengths. Its
remaining omitted fields retain the existing independent defaults: monthly
units, equal weights, and `PERF`. All three universes remain required when any
per-universe LBP is present without a model-level default.

### INI LBP weight symbols

During INI hydration, `lbp_weights` accepts either the existing
space-separated integer list or one of eight case-insensitive symbols:

| Symbol | Distribution |
|--------|--------------|
| `EQ` | Equal weights |
| `EX` | Exponential weights with a descending ratio of 2 |
| `LL` | Steep descending linear weights |
| `LS` | Gentle descending linear weights |
| `KW` | Keller weights proportional to inverse lookback length in months |
| `BC` | Symmetric bell from normalized binomial coefficients |
| `UC` | Symmetric U-curve from normalized reciprocal binomial coefficients |
| `FL` | Front-skewed bell from a binomial pmf with `p = 0.4` |

Symbols resolve to a concrete `list[int]` before normal LBP validation. `EQ`,
`EX`, `LL`, `LS`, `BC`, `UC`, and `FL` depend only on the number of lookback
lengths. `KW` depends on each length and unit, converting daily lengths with 21
trading days per month and weekly lengths as `length * 5 / 21` months. The
final rounded `BC` and `UC` vectors can be slightly
asymmetric because the last slot absorbs the rounding remainder. Resolution
applies to the default LBP config and to all three per-universe prefixes.

Any symbol may take one leading `-` to reverse the final resolved integer list.
For three slots, `-EX` is `[14, 29, 57]` and `-EQ` is `[34, 33, 33]`; the equal
weight remainder moves because reversal happens after distribution. For
lengths `[1, 3, 6]`, `-KW` is `[11, 22, 67]`, the reverse of KW's magnitudes,
not a new proportional-to-length formula. The prefix is a horizontal mirror:
`-BC` remains a bell, while the vertically inverted, end-heavy shape is the
separate `UC` symbol. `-FL` is the back-skewed mirror of `FL`. Outer whitespace
is tolerated, but the symbol must immediately follow the prefix. `-EV(...)` is
not a symbol.

The flat CLI override bridge reuses the same resolver. Symbols supplied by
`--set` or a symbol-set sweep resolve in the Orchestrator after other LBP
overrides have established the effective lengths and units. Hydrated
`LbpConfig` values remain concrete integer lists.

The same pure module owns `EV_STEPS` and `enumerate_ev_weights(step, arity)`.
EV enumeration produces every ordered strictly-positive composition of 100 for
steps `5`, `10`, `20`, or `25`, with every slot at least one step. It raises
when `arity * step > 100`, because no distribution can then keep every slot
positive. It has no dependency on CLI parsing or another application layer.

### Override-time LBP validation

The CLI and Orchestrator share the sixteen flat LBP projection aliases from
`lbp_override_keys.py`. They cover lengths, units, weights, and weighting for
the default, possession, offensive, and defensive LBP targets. The CLI coerces
`--set` values; the Orchestrator projects them onto the nested `TaaConfig`.
Weight symbols resolve against the effective target immediately before
replacement and normal validation.

INI seeding and override-time rebuilding share the Model Store-owned
`_seed_and_validate_lbp` core. It resolves a symbol against effective lengths
and units, performs one dataclass replacement, and reuses `_validate_lbp`.
Parsing and caller-specific error hints remain outside the helper. Therefore
length/unit/weight counts must match, weights must sum to 100 exactly, and each
`lbp_units` token must be `M`, `D`, or `W` in both paths - `_validate_lbp` is the parse
gate for the unit vocabulary, so an unknown unit is rejected there before warmup
derivation. An unset CLI per-universe target seeds from the effective default,
including a default changed in the same override batch. The rebuilt
configuration also reuses `_derive_warmup_days`, so `Model.warmup_days`
continues to reflect the effective unit-aware LBP configuration. The field is
derived and cannot be supplied as a direct CLI or sweep override.

A `W` unit also requires the final `trading_frequency` to be one of `W-MON`
through `W-FRI`. Hydration validates the fully resolved INI model, and every
return path from CLI override application validates the final composed model.
This catches frequency-only, LBP-only, and combined overrides without rejecting
a valid intermediate state. Bare `--set trading_frequency=W` normalizes to
`W-FRI` before this cross-field check.

INI hydration and weighting-alias application share
`_normalize_and_validate_weighting`. Present values are stripped, uppercased,
and restricted to `PERF` or `RANK`; invalid values raise `ModelError` naming the
actual default or per-universe field. Standalone configs default an absent or
blank value to `PERF`. A blank seeded per-universe value remains absent and
inherits the seed weighting. Presentation rejects an empty CLI token before
override application.

### Override-time scalar TAA validation

`lbp_override_keys.py` also owns `TAA_OVERRIDE_TYPES`, the shared grammar for
the flat `possession_mode` and `possession_breadth_threshold` projection aliases.
The CLI uses it for `--set` coercion and the Orchestrator uses it to route the
scalars onto `TaaConfig`.

INI hydration and override application share
`_normalize_and_validate_possession_fields`. It strips and uppercases the mode,
requires `ABSOLUTE` or `BREADTH`, and requires a breadth threshold of at least
one. `_validate_breadth_not_rank` remains the separate final cross-check after
the effective LBP config is known. The Orchestrator runs it once after the LBP
and scalar TAA override groups are fully composed. This covers mode-only,
weighting-only, and combined changes without validating an intermediate state.

---

## Ticker Token Grammar (parsed here)

```
[SOURCE|]TICKER[:VALID_FROM[:VALID_TO]][>BACKFILL_TOKEN]
```

- `|` separates source from ticker (`:` was taken by date bounds).
- The `>` split happens **before** `|` and `:` so backfill tokens can carry
  their own source prefixes and date bounds. Chains recurse to any depth:
  `IJH>VIMSX>YF|^MID`.
- Backfill resolution priority:
  1. inline `>CHAIN` — used as written, registry bypassed;
  2. inline trailing `>` — explicit suppression (`backfill=None`);
  3. no `>` — consult `BackfillRegistry` (`configs/backfills.ini`,
     `[BACKFILLS]` section, `PRIMARY = PRIMARY>TAIL`). Registry-supplied
     tails are parsed with a recursion guard so a ticker appearing in its
     own tail cannot loop.
- Missing source prefix → model-level `source`. Missing `backfills.ini` →
  empty registry, all lookups None (not an error).

### Model section names

An INI section header becomes the hydrated `Model.key`. At the start of
`_hydrate()`, ModelStore rejects names with leading or trailing whitespace and
the three forms xlsxwriter dispatches as formulas on workbook identity
surfaces: a leading `=`, a `{=...}` wrapper, or a chart cell-reference shape
matching `^=?[^!]+!\$?[A-Z]+\$?\d+`. The chart pattern deliberately mirrors
xlsxwriter 3.2.9: it is case-sensitive and not end-anchored. Other names,
including ordinary ticker names and near misses such as `GEM!note`, remain
valid.

This is a load-time validation gate, not a resolution-time rule. Target
resolution, dry-run, and the raw `verify:` metadata scan do not hydrate a
model and therefore do not run it. `Model.key` is also a non-overridable
identity field: the Orchestrator rejects a `key` entry in an override dict and
authors must rename the INI section instead. A `name` override is also refused because the display annotation is edited in the INI.

### `MODEL|Section-Name` pseudo-source

`MODEL` is legal in two placements: `tickers:` on a `strategy: PORTFOLIO`
model, and `benchmark_ticker:` on any strategy. It is not registered as a data
source: the named section is run by the Orchestrator and its equity curve
becomes a synthetic traded or benchmark column. MODEL tokens never consult
`backfills.ini` and reject inline backfills or validity bounds. They remain
illegal in possession, offensive, defensive, risk-free, and inflation fields.

References resolve from the same per-call catalog as the composite, always
through the single `resolve_reference()` helper (resolve + ambiguity check, one
error wording) - hydration-time validation and Orchestrator execution share it,
so reference-resolution behavior cannot drift between the two. V1 is flat:
self references, missing/ambiguous sections, and constituents containing another
MODEL token fail hydration. A host carrying any MODEL reference must use
`trade_execution: signal_close`; other execution modes fail hydration rather
than late in composite assembly. Composite and constituent cadences are
limited to `D`, `B`, matching `W-MON`..`W-FRI`, and `ME`; the composite must
be no finer than its referenced models. The general per-role check rejects
repeats within `tickers` before reference validation. Section names are then
casefold-checked against real tickers, unified output keys and the fixed
result-sheet names in `contracts.py`, and checked for Excel worksheet safety. A MODEL
benchmark may match a MODEL constituent only with identical spelling, allowing
one column to serve both roles. The same validator runs after CLI overrides.

### Source-conditional `RISKFREE` alias

`RISKFREE` is a reserved logical ticker token. Before normal `>` parsing,
ModelStore resolves it through `RiskFreeRegistry`, keyed by the explicit source
prefix or the model source. The built-in mappings are:

| Source | Replacement token |
|--------|-------------------|
| `PV` | `CASHX` |
| `TIINGO` | `BIL` |
| `YF` | `BIL` |

An optional `configs/riskfree.ini` `[RISK_FREE]` section overrides or extends
the built-ins. Values are source-less ticker tokens and may include an inline
backfill chain. The bare TIINGO/YF `BIL` mapping resolves through the
`BackfillRegistry`, so `RISKFREE` produces the same full backfill chain as an
explicit `BIL`.

Resolution preserves ticker date bounds. An inline tail on the logical token
replaces the mapped tail, while a trailing empty `>` suppresses it. Invalid
registry values, an unmapped source, `RISKFREE` anywhere in a mapped chain, or
a source-prefixed mapped head raise `ModelError`. The resolved concrete
`TickerConfig` is the only value downstream layers see.

The INI default is source-adaptive `RISKFREE`; the `Model` dataclass default
remains concrete `FRED|DTB3` for programmatic construction without source
context.

---

## Config File Layout

```
configs/
  defaults.ini      ← global [DEFAULT] baseline (committed; never scanned
                       as a model file)
  backfills.ini     ← backfill chain registry (committed; never scanned
                       as a model file)
  riskfree.ini      ← RISKFREE source-to-token overrides (committed; never
                       scanned as a model file)
  *.ini             ← committed; purpose-scoped multi-section model files
                       (assets.ini, lazy-portfolios.ini, tdm.ini, adm.ini,
                        baa.ini, blends.ini) plus standalone
                        single-model files (sector.ini, classic.ini,
                        vanguard.ini, fidelity-select.ini)
  test/             ← committed {STRATEGY}-TEST.ini; EXCLUDED from default
                       resolution scope; loaded via tests/fixtures.py
```

---

## Validation and Errors

Configuration and ticker failures raise `ModelError` with actionable context:

- A resolved ticker name may appear once in each of `tickers`,
  `offensive_tickers`, `defensive_tickers` and `possession_tickers`. At load
  and after CLI overrides, names are compared using `casefold()` regardless
  of source, date bounds, backfill or membership. Ignoring case is a
  deliberate input restriction: Market Data keys price columns by exact
  spelling, so `YF|spy CSV|SPY` could otherwise load as two columns.
  Ordinary cross-role reuse
  is legal subject to universe-member disjointness and MODEL reference rules.
  For example, repeats in two roles produce
  `Model 'TDM': a ticker may appear only once in a list - 'offensive_tickers' repeats SPY, VEU; 'defensive_tickers' repeats BND`.
  Each repeated name appears in order of first occurrence with its first spelling.
- unresolvable / ambiguous target (with pointer to explicit forms)
- missing `description` / `strategy` / dates; malformed dates
- unknown strategy key (supported: `ASSET`, `PORTFOLIO`, `XDM`, `BAA`)
- ASSET: not exactly one ticker (the traded asset); `ticker:` (singular)
  is accepted as an ASSET-only INI alias for `tickers:` — using it on
  another strategy, or alongside `tickers:`, is an error
- TAA (`XDM`/`BAA`): missing `indicators: LBP` (the Signal-layer crash
  guardrail, enforced at parse time)
- LBP: lengths/units/weights count mismatch; weights not summing to 100;
  weighting not `PERF` or `RANK`;
  per-universe overrides present with neither a default LBP nor complete
  per-universe coverage; a no-default universe field set without lengths
- PORTFOLIO: missing weights; weight/ticker count mismatch; sum ≠ 100
  (`portfolio_weights` overrides reuse this validation)
- execution timing: `trade_execution` must be `signal_close` or `next_close`.
  `next_close` is rejected for PORTFOLIO after its `PortfolioConfig` is hydrated;
  ASSET and TAA strategies support it. The Orchestrator repeats both enum and
  PORTFOLIO validation after CLI overrides, which bypass hydration.
- possession: mode not `ABSOLUTE`/`BREADTH`; breadth threshold < 1;
  `BREADTH` combined with `RANK` weighting on the possession universe
  (rank scores are always positive — the breadth count would always pass)
- status: empty is always valid; a non-empty value must be `excluded` or
  `benchmark`. Values are stripped and lowercased before validation, and an
  invalid value reports the complete allowed set. The generic `--set`
  override path calls the same validator, so it cannot bypass this check.
- ticker tokens: empty source prefix, empty symbol, malformed dates
- RISKFREE: unmapped source or invalid registry mapping

Absent `lbp_weights` defaults to an equal split summing to exactly 100
(remainder added to the last entry); absent `lbp_units` defaults to all-`"M"`;
`indicators` values are uppercased at parse time.

An INI `lbp_weights` symbol is resolved before these validation rules run.
Resolution uses explicit round-half-up for every slot except the last; the
last slot absorbs the remainder so the result sums to exactly 100. A resolved
weight below 1 is rejected.

`notes` has no validation. Multiline values are stored exactly as
`configparser` yields them: continuation indentation is removed and lines
are joined with `\n`.

`verify` is optional metadata for the CLI's explicit verification mode. Model
Store strips its surrounding whitespace but deliberately does not parse the
nine-field baseline. Parsing and validation occur only when `--verify` is used.
`raw_verify_values()` reads these trimmed strings for a set of resolved
(file, section) targets without hydrating any model — each file is parsed once —
so the `--verify` partition pass can decide which targets carry a baseline
without building (and potentially failing to build) an unrelated model.

---

## Period-loss threshold

A blank or absent `period_loss_threshold` disables the screen. A section
can explicitly blank an inherited value. Hydration and the final override
seam both run `validate_period_loss_threshold` on the resolved model.
The value must be a whole percent from 1 through 99. Screened models require
an XDM or BAA strategy and a TAA config. The general per-role ticker rule
applies to screened models as well.

For a screened model derive warmup from its final LBP configuration and impose
a floor of 93 calendar days for ME, 24 for weekly, or 10 for D/B (three
periods, so the close two periods before the first live label is fetched
even when `start_date` is itself a period end). Clearing
the screen restores the final LBP-derived warmup. Unscreened-to-unscreened
overrides retain their usual warmup behavior.

## Layer Decisions

Condensed from `docs/DECISIONS.md` (full rationale there) plus decisions that
so far live only in code/spec docs:

- **Distinct tickers per role (2026-12, #337).** Repeated names within a list
  can concentrate holdings in one asset. Model Store rejects them after
  resolving ticker tokens, including in CLI overrides.
- **Scan-and-index resolution (2026-07)** — supersedes the strict
  one-file-per-model mapping for committed model files; purpose-scoped
  multi-section files reduce file sprawl. "One giant INI with all models"
  remains rejected.
- **Flat `configs/` layout (2026-07)** — the former `configs/reference/`
  subfolder was dissolved; committed model files live directly in
  `configs/`, whose default scan is non-recursive so `configs/test/` (and
  any future subfolder) stays out of default resolution scope.
- **One parser instance per file** — file-local `[DEFAULT]` must never leak
  across files; never batch multiple model files into one `ConfigParser`.
- **Configured INI owns shared ModelStore defaults** - default-owned keys resolve
  through the section, file-local `[DEFAULT]`, or configured global
  `defaults.ini`. Missing or empty values fail with `ModelError` except
  `end_date`, whose missing or empty effective value uses the store-scoped
  `today` fallback. `start_date` remains required.
- **`RunSpec.target_model` is a lookup token.** Build per-model workbook
  paths from run IDs that use the hydrated `Model.key`. The lookup token
  may appear in a load failure record when no run key was supplied.
- **`TickerConfig.source` resolved at parse time** — never None downstream;
  the Fetcher just does `registry[config.source]`.
- **Model source is a load-time override input** - `source` is the one
  `RunSpec` override consumed during Model Store load because it controls
  ticker resolution. It becomes the default for every bare `Model.tickers`,
  universe, reference, and recursive backfill token. Explicit `SOURCE|`
  prefixes remain pinned.
- **`RISKFREE` is resolved at parse time** - the logical token maps through
  `RiskFreeRegistry` to a concrete source/ticker chain before normal ticker
  parsing, so downstream contracts and layers remain unchanged.
- **`SOURCE|TICKER` syntax** — `|` because `:` was taken by date bounds.
- **Strategy-specific sub-configs (2026-05 unification)** — TAA fields live
  on `TaaConfig`, portfolio fields on `PortfolioConfig`; at most one is
  non-None per model. Replaced the earlier flat `Model` with strategy fields
  mixed together. `Model.tickers` is the dedicated ASSET/PORTFOLIO traded
  list — distinct from the TAA universe lists.
- **`strategy` holds a registry key, not a class name** — keys are stable
  external contracts; unknown keys fail fast at hydration.
- **Excluded status filters only implicit CLI batches** - `status: excluded`
  is omitted from `--all` and whole-file `.ini` batches unless
  `--with-excluded` is passed. Explicit bare-name and `file.ini:SECTION`
  targets always run. `benchmark`, blank, and unrecognized resolution-time
  values do not filter. Hydration and CLI overrides retain the shared allowed
  value set and validator.
- **Per-universe LBP overrides are active** — all six `{universe}_lbp_*` INI
  prefixes parse into per-universe `LbpConfig`s; `TaaConfig.lbp(universe)`
  resolves them over the default. A partial per-universe INI definition seeds
  from the model-level default and strictly validates the finished config.
- **INI weight symbols resolve during hydration** - `EQ`, `EX`, `LL`, `LS`,
  `KW`, `BC`, `UC`, and `FL` become concrete integer lists before validation.
  The hydrated contract and downstream layers remain unchanged. A leading `-`
  reverses the final resolved list.
- **CLI weight symbols resolve during override application** - the same
  resolver consumes symbols after effective lengths and units are known.
  `EV_STEPS` and pure composition enumeration also live beside the resolver.
- **`warmup_days` derived at hydration** — the maximum unit-aware calendar-day
  span across default and per-universe LBP configs; 0 for buy-and-hold
  strategies. LBP CLI/sweep overrides rederive it after rebuilding the nested
  config; direct overrides are rejected.
- **Weekly LBP is anchor-coupled** - `W` is accepted only with `W-MON` through
  `W-FRI`; bare weekly frequency normalizes to Friday at both input seams.
- **Backfill chains parse here, splice in Market Data** — the grammar,
  registry lookup, and recursion guard are Model Store concerns; the
  resulting `TickerConfig.backfill` chain is consumed by the Fetcher.
- **`ModelConfig` → `Model`; `strategy_store` → `model_store`** — a model is
  a model; the store stores Models (see `docs/decisions/2026-03.md` naming log).

---

## Deferred / Future

### Point-in-time universe files (#199)

`universe_file` accepts a UTF-8 CSV whose data rows are
`YYYY-MM-DD,TICKER[,TICKER...]`. Blank lines and `#` comments are ignored;
dates must be strictly increasing and tickers must be unique bare symbols.
Each snapshot is knowable on its as-of date, so its members are active from
the following day through the next snapshot date. Consecutive presence merges
and the final snapshot is open-ended. The path is absolute or relative to the
Model Store configuration root.

For XDM/BAA the file owns `offensive_tickers`; for PORTFOLIO it owns `tickers`
and weights are implicitly equal. ASSET use, an explicit owned ticker list,
explicit portfolio weights, or reuse of a universe symbol in another role is
an error. The hydrated contract carries only expanded membership windows;
`universe_file` is not a Model field and cannot be overridden or swept.

- **DecisionProfile** — define decision switches/levers separately from model
  definitions so one model can run multiple ways without duplicate INI
  sections. Not started.
- **Model registry / DB migration** — replace the file-backed model catalog
  with a registry or database when its operational value justifies the added
  machinery. Not started.
