# Running TASSALL

Task-oriented quick reference for running backtests. `tassall --help` is
always the authoritative flag reference (the parser epilog includes the
full grammar and format tables) — this doc exists so common invocations
don't have to be re-derived each time.

Where detail lives: CLI internals and output products in
`docs/layers/presentation.md`; target resolution grammar and config layout
in `docs/layers/model-store.md`.

---

## Entry Point

`tassall` is a console script (`[project.scripts]` in `pyproject.toml` →
`tassall.presentation.cli:main`). It exists after an editable install:

```powershell
.venv\Scripts\Activate.ps1
python -m pip install -e .[dev]     # once per environment
tassall --help
```

There is no `python -m tassall.orchestrator` entry point — the CLI is the
only way to run from the command line.

---

## Application Config — `tassall.toml`

TASSALL reads non-secret operational settings from `tassall.toml` in the
process CWD. Discovery is CWD-only and relative paths remain CWD-relative, so
the directory you run from IS the run root: any directory holding a
`tassall.toml` (plus the configs and data it points at) is a valid workspace -
the repository root is simply the default one. A missing file uses built-in
defaults; a malformed or wrongly typed present file stops with a clean error.

The operational surface is:

```toml
[paths]
output_dir = "output"
cache_dir = ".tassall_cache"
config_dir = "configs"
data_dir = "data"

[cache]
max_age_hours = 12

[logging]
default_level = "quiet"  # quiet | info | debug

[output]
timestamp_format = "%Y%m%dT%H%M%S"

[batch]
workers = 4  # optional; omit for half the CPU count (minimum 1)
```

The optional `[publish]` table configures the report site for this run root.
All four keys may be omitted.

```toml
[publish]
dir = "published-reports"
pages = "site-pages"
set = ["start_date=1996-01-01"]
trading = ["Core"]
```

`dir` names a dedicated destination. `pages` names the folder of caller HTML
and supporting files. `set` accepts the same override strings as `--set` and
applies them to every published model. `trading` contains unique, exact
summary names. On the models page each named model is tagged "Trading" and
its published sleeves are tagged with their weight. Tagged rows sort with
every other row. When a model qualifies for two tags, the name listed first
decides. Where two files share a section name, use the displayed
`Section (file.ini)` spelling.

Filter the models table by Type or search by name, summary name, type or model
family. Set `family:` under a config file's `[DEFAULT]` to show a Family
column and dropdown on the models page. This display label has no runtime effect.

Explicit CLI logging flags and `TASSALL_DEBUG` override the configured logging
default. `config_dir` supplies standard models plus `defaults.ini` and
`backfills.ini`; `data_dir` is the root containing tracked CSV return-series
files under `CSV/` (default `data/`). Secrets remain in their existing
environment variables.
Stale keys from older `tassall.toml` files are warned as unknown and ignored:
`pv_dir`/`lzp_dir` (moved out with the user-sources package - see "Optional
user sources" below), `custom_data_dir` (renamed to `data_dir`), and
`private_dir` (the dedicated personal-model root was removed).

`output.timestamp_format` uses `datetime.strftime` syntax and controls the
timestamp component in per-run and batch run IDs, which in turn name Excel and
debug artifacts. The default preserves the historical
`YYYYMMDDTHHMMSS` filenames. The loader best-effort validates the configured
string by rendering a fixed probe datetime at load time. A non-string is a
configuration error; a probe result that is empty, whitespace-only, or contains
a Windows-illegal filename character warns and falls back to the default.
Locale-dependent directives such as `%c` are validated only for that probe and
the locale active at load time, not proven safe for every future locale or date.
The loader does not police granularity: a coarse format with no time-of-day
component (for example `%Y-%m-%d`) gives separate invocations on the same day
identical run IDs, and a later run silently overwrites the earlier run's Excel
and debug artifacts. Keep at least seconds granularity unless overwriting is
intended.

`--workers N` overrides `[batch].workers`. An explicit `1` forces the serial
loop. Windows values are capped at the process-pool platform limit of 61.
Non-integer TOML values are configuration errors; non-positive TOML values warn
and fall back to automatic selection. `--workers` is rejected with `--verify`,
which remains serial.

### Workspaces (run roots)

Because discovery is CWD-based, two working styles fall out naturally:

- **In place** - clone the repo, activate the venv, run from the repo root.
  The repo is a complete workspace with example configs you can edit freely.
  Untracked model `.ini` files placed directly in `configs/` participate in
  the default scan.
- **Separate workspace** - keep a directory outside the repo with its own
  `tassall.toml`, `configs/`, data dirs, `output/`, and cache, and run from
  there with the same venv-installed `tassall` command. Useful when you also
  commit to the engine repo and want your research (personal model INIs,
  proprietary data, outputs) out of its working tree. The engine never writes
  to or copies configs, so a workspace's catalog is fully its own; when the
  INI schema changes, workspace configs are updated by hand (validation fails
  fast on stale fields).

The maintainer's own research workspace is the private sibling repo
`tassall-lab` (see `docs/decisions/2026-08.md`).

---

## Publishing the site

Run `tassall --publish --dry-run` to see the selected models, build and copy
locations, page count, overrides and trading list. Run `tassall --publish`
to build `<output_dir>/site`. A clean run then opens the site: the
destination copy when a destination is configured, otherwise the local
`index.html`. A failed run opens nothing, so an open browser tab means the
site readers see was updated. Publish never opens Excel: a summary workbook
is still written when asked for, or at 50 or more runs, and its path is
printed. The engine
root has no `[publish]` table, so each example uses the dates in its own
config and the site stays local. The published examples share a July 2008
start, set in their configs. The models page lists the start years when they
differ. A committed copy of the engine examples' site is in `examples/site/`
(see `examples/README.md`).
Every page's header shows when the run started, for example "Run of December
17, 2026 at 7:16 AM Central Standard Time": the build machine's local time
and its zone name.

On a monthly blend with a monthly tactical sleeve, the Signals tab shows each
sleeve's target weight and decision over the blend's date range. Select a
linked sleeve to open its own published report.

On a monthly tactical report, follow **See the Signals tab** from Summary.
The final card shows the finished month's decision and the month it applies
to. The current card shows what the model would pick from the available
prices. That decision can change through calendar month-end. If prices are
pending, the card names the missing assets and withholds the pick.

Publish selects every non-excluded model. It accepts `--all`, `--workers`,
`--config-dir`, `--force-refresh`, logging flags and Excel output flags.
Positional targets, sweeps, `--verify`, `--with-excluded` and CLI `--set`
conflict with publish mode. A model failure leaves a linked placeholder in
the local site, skips the destination copy, opens nothing and returns exit
status 1.

Choose separate build, destination and caller-page folders. None may contain
another. The build and destination must be missing, empty, or contain the
regular marker file `.tassall-site` at the top level. Publish establishes the
marker before replacing content. It deletes stale entries, including files
added manually. Linked parents of the chosen roots are trusted. Publish
deletes only inside a marked folder, and never follows a symlink or junction
at or below a checked root. A filesystem mounted on a subfolder by other
means, such as a Linux bind mount, appears as part of the site. Publish can
delete what that mount contains, whoever made the mount.

A root or marker failure at copy time reports `Site NOT published`. An I/O
failure while copying or pruning reports `Site NOT fully published` and can
leave a partially updated destination. Both return status 1 and open
nothing; the completed local site stays in `<output_dir>/site`. Run publish
again to finish an interrupted copy.

Top-level caller HTML files supply trusted page bodies. A caller `index.html`
becomes the home page and moves the models list to `models.html`. Other files
and subfolders copy verbatim. Use unique page filenames containing letters,
digits, dots, hyphens or underscores. The names `assets`, `models`,
`models.html` and `.tassall-site` are reserved. Caller content must be free of
symlinks and junctions. The engine's own assets load locally.

## Targets

```
NAME              bare section name — ambiguous matches across files all
                  run, each tagged with its source file
file.ini          every section in that file
file.ini:SECTION  exactly one model, always unambiguous
--all             every model in every scanned config file
```

`--all` cannot be combined with explicit targets. Resolution scans the
configured top-level `config_dir/*.ini`, skipping `defaults.ini`,
`backfills.ini`, and `riskfree.ini`. The non-recursive default scan also
excludes `configs/test/`.

Implicit batches, meaning `--all` and whole-file `.ini` targets, skip sections
whose effective `status` is `excluded`. Pass `--with-excluded` to restore the
complete batch. Bare `NAME` and `file.ini:SECTION` targets are explicit and
always resolve excluded models. A `--sweep` follows its target: filtering runs
before the single-resolved-model check for implicit targets, while explicit
targets are never filtered.

---

## Common Recipes

```powershell
# Single model / several models
tassall TDM
tassall TDM ADM

# Everything in one file / one exact section
tassall assets.ini
tassall assets.ini:VFINX

# Preview what would run, without running it
tassall --all --dry-run

# Check a model against its pinned verify: baseline
tassall TDM --verify

# Include status: excluded models in an implicit batch
tassall --all --with-excluded

# Formatted Excel workbook per run
tassall TDM --excel-results
# Opens automatically for single or individually named model targets.

# Include a performance tab for every universe asset
tassall TDM --excel-results-with-assets
# Implies --excel-results; routine workbooks omit those tabs to stay small.

# One consolidated summary workbook for the whole batch (one row per run)
tassall tdm.ini --excel-summary
# The summary always opens automatically, including batch and sweep runs.
# The one exception is --publish, which writes the summary and never opens it.

# Bypass the market data cache (force fresh fetch)
tassall TDM --force-refresh

# Choose batch process count (1 preserves the serial path)
tassall tdm.ini --workers 4
tassall tdm.ini --workers 1

# Pipeline narrative / full debugging
tassall TDM --info
tassall TDM --debug

# Layer DataFrames dumped to an audit workbook
tassall TDM --excel-dump
# Market Data tabs use the trading calendar; prices_off_calendar preserves drops.
# Opens automatically under the same target rule as --excel-results.
```

In the debug workbook, the `prices`, `returns`, `availability`, and optional
`source_tickers` tabs contain only `PriceData.trading_calendar` rows. The
`prices_off_calendar` tab preserves the raw price rows omitted from that view and
is absent when there are none. When a clean calendar is determinable, use the
filtered `prices` tab when extracting daily series for external tools. A
non-daily model that has no safe calendar source falls back to the full price
index, so validate that exceptional model's calendar before exporting it.

The batch summary includes an Excel-only `Score` column: the equal-weight sum
of descending competition ranks for CAGR, Sortino, and UPI. Lower is better,
and rows are initially sorted by Score descending so the minimum-Score tie
group is at the bottom. Failed or incomplete rows have no Score and stay at the
top. The metric set and weights are fixed in this version; there is no config
value or CLI flag. Editing metrics or the formula recalculates Score but does
not physically re-sort the Table; re-sort Score descending manually afterward.

---

## Verify Mode

`tassall MODEL --verify` checks live end-to-end results against the optional
`verify:` baseline stored on each model. The baseline is the contiguous
Run Summary slice in columns 5-13:

```ini
verify: start,end,initial,final,CAGR,MaxDD,Sortino,UPI,source
```

To bless a model, run it normally, copy those nine displayed fields from its
Run Summary row, and paste them after `verify:`. Verify mode pins the run to the
stored start date, end date, and initial balance through the ordinary
`RunSpec.overrides` path. The pinned end replaces either an INI `end_date` or
the Model Store's `date.today()` fallback. The source is never overridden or
used to select another adapter; it is compared with the source resolved from
the model configuration.

Both expected and actual values use the Run Summary display formats before
comparison: whole dollars for balances, four decimals for CAGR, MaxDD, Sortino,
and UPI, plain ISO dates for the baseline, and the record's possibly decorated
effective-window dates. A new shortfall therefore fails verification. A failed
model run also reports `FAIL` with its underlying error.

Explicitly named models without a baseline print a note. Missing baselines found
through `--all` or whole-file expansion are skipped silently. Verify resolution
always includes `status: excluded` models — the `verify:` baseline is itself the
opt-in, so a baselined model kept out of normal `--all` runs (for example a PV
cross-check) is still checked without needing `--with-excluded`. A malformed
baseline aborts the complete verify invocation before any model executes.
`--verify` cannot be combined with `--set`, `--sweep`, or `--dry-run`; these are
usage errors with exit code 2. All passes and an empty verify set exit 0. Any
mismatch or failed run exits 1. Excel output flags remain available.

---

## Console Verbosity

The built-in default log level is **WARNING** (`quiet` in `tassall.toml`): normal runs show the per-model heartbeat,
the final Run Summary, the batch "N workbook(s) written" note, and any warnings or error one-liners. Batches of 50+
runs flip to big-sweep mode: the per-run heartbeat lines are replaced by a compact rolling progress/ETA indicator
(updated in place on an interactive terminal, periodic lines when redirected), the inline Run Summary is suppressed,
and the batch summary workbook is written as if `--excel-summary` were passed, with a notice line pointing at it.
Error one-liners always print immediately in both modes. Per-workbook
"written -> path" confirmations are INFO-level (with auto-open the file appearing is the confirmation), so they are
hidden at the quiet default. Diagnostic logging is opt-in:

| Invocation | Level | Additional output |
|---|---|---|
| `tassall TDM` | WARNING | Quiet product output plus warnings/errors |
| `tassall TDM --info` | INFO | Pipeline summaries and the market-data cache/window narrative |
| `tassall TDM --debug` | DEBUG | Per-ticker plumbing, DataFrame diagnostics, and failure tracebacks |

`--debug` takes precedence over `--info`. A truthy `TASSALL_DEBUG` environment
variable also selects DEBUG and cannot be downgraded by `--info`.

Every run also loads the `inflation_ticker` reference, sourced live from FRED
(default `FRED|CPIAUCSL>FRED|CPIAUCNS`: seasonally-adjusted CPI back to 1947,
spliced over the non-seasonally-adjusted series to 1913). This needs a
`FRED_API_KEY` and network access, the same as the DTB3 risk-free rate. Run
Summary appends Real End Balance and Real CAGR.
Per-run workbooks show the same pair on Metrics and a precomputed Inflation
column on every Annual Returns table. These are reference readouts only:
strategy execution and all existing nominal metrics remain nominal. If CPI does
not cover the requested window, nominal results still complete, the real pair
renders `n/a`/blank, and a warning names the shortfall.

---

## INI / LBP Configuration

### Open-ended model dates

Omit `end_date` throughout the configuration cascade, or set it explicitly to
an empty value, to run a model through today's date:

```ini
[MODEL]
end_date =
```

The committed `configs/defaults.ini` currently pins an explicit `end_date`, so
a model must use the empty section value above to shadow that inherited pin, or
the owner must separately blank the global value. `start_date` remains required.
Open-ended runs retain the existing DATA GAP, effective-window, and CPI coverage
warnings when current-period source data is not available.

Point-in-time universe models summarize membership-explained trailing and
leading data gaps in one WARNING per run. Current-member, no-data, and
never-usable gaps remain individual WARNINGs. Run with `--info` to restore the
per-ticker detail for explained gaps.

### LBP configuration

In model INI files, `lbp_weights` accepts either a space-separated integer
list or one of eight case-insensitive shortcuts:

| Symbol | Meaning |
|--------|---------|
| `EQ` | Equal weights |
| `EX` | Exponential weights with a descending ratio of 2 |
| `LL` | Steep descending linear weights |
| `LS` | Gentle descending linear weights |
| `KW` | Keller weights proportional to inverse lookback length in months |
| `BC` | Symmetric bell from normalized binomial coefficients |
| `UC` | Symmetric U-curve from normalized reciprocal binomial coefficients |
| `FL` | Front-skewed bell from a binomial pmf with `p = 0.4` |

For example, the classic 1/3/6/12-month Keller distribution:

```ini
lbp_lengths: 1 3 6 12
lbp_units:   M M M M
lbp_weights: KW
```

hydrates to weights `[63, 21, 11, 5]`. `KW` uses the configured lengths and
units; daily lengths convert at 21 trading days per month. The other symbols,
including formula-based `BC`, `UC`, and `FL`, depend only on the number of
lookback lengths. Those three use normalized binomial, reciprocal-binomial, and
skewed-binomial formulas respectively. Explicit integer lists such as
`lbp_weights: 60 25 10 5` remain supported.

Per-universe LBP fields seed from the model-level default. Specify only the
fields that differ:

```ini
lbp_lengths:   3 6 12
lbp_units:     M M M
lbp_weights:   50 30 20
lbp_weighting: PERF

offensive_lbp_lengths: 1 3 6
```

The offensive config inherits `M M M`, `50 30 20`, and `PERF`. Any non-empty
per-universe lengths, units, weights, or weighting value triggers the override,
including a value inherited from `[DEFAULT]`; blank values are absent. Counts
remain strict: changing the number of lengths also requires matching units and
weights unless the inherited counts already match. A model with no default LBP
must provide lengths for every per-universe config; omitted units and weights
then retain the independent monthly/equal defaults.

Prefix any symbol with `-` to reverse its final resolved distribution. For
example, `-EX` on three lookback slots resolves to `[14, 29, 57]`, the reverse
of `EX` `[57, 29, 14]`. `-KW` on lengths `[1, 3, 6]` resolves to
`[11, 22, 67]`, which reverses the normal KW magnitudes rather than making
weights proportional to length. Reversal happens after rounding and remainder
assignment, so `-EQ` on three slots is `[34, 33, 33]`. The prefix is a
horizontal mirror: it turns down-sloping symbols such as `EX`, `LL`, `LS`, and
`KW` into up-sloping shapes, but it cannot turn the symmetric `BC` bell into the
end-heavy `UC` trough. `UC` is a separate symbol. `-FL` is the back-skewed
mirror of `FL`; for three slots, `FL` `[36, 48, 16]` becomes
`-FL` `[16, 48, 36]`.

The same symbols are accepted by the `--set` and `--sweep` LBP override paths.
CLI symbols resolve against the effective lengths and units after all overrides
for that run have been applied.

---

## Parameter Overrides — `--set`

Applies a fixed override to every run in the batch. Repeatable. Model fields
are coerced to their declared type. Sixteen flat LBP aliases project onto the
nested default/possession/offensive/defensive LBP configs. Two scalar aliases
project onto the nested TAA possession config:

See "INI / LBP Configuration" above for the weight-symbol shortcuts accepted
by all four weight aliases.

```
date        start_date=1872-01-01
float       start_balance=50000
int         num_assets=2
str         trade_execution=next_close
str         trading_frequency=ME
list[int]   lbp_lengths=3,6,12
list[str]   lbp_units=M,M,M
list[int]   lbp_weights=50,30,20
symbol      lbp_weights=-EX
str         lbp_weighting=RANK
str         possession_mode=BREADTH
int         possession_breadth_threshold=2
```

```powershell
tassall TDM --set start_date=1872-01-01 --set start_balance=50000
tassall TDM --set trade_execution=next_close
tassall TDM --set lbp_lengths=3,6,12 --set lbp_units=M,M,M --set lbp_weights=50,30,20
tassall TDM --set lbp_weights=-KW
tassall TDM --set lbp_weighting=RANK
tassall TDM --set possession_lbp_lengths=6
tassall TDM --set possession_lbp_weights=EQ
tassall TDM --set offensive_lbp_weighting=RANK
tassall ADM-MJS --set possession_mode=ABSOLUTE
tassall ADM-MJS --set possession_breadth_threshold=2
tassall TDM --set source=PV
tassall configs/test/assets-test.ini:SPY-Test --set tickers=VFINX
tassall CSV-Blend-Test --config-dir configs/test --set "portfolio_weights=60 40"
```

`source` is the one load-time override. It replaces the model source before
Model Store parses any ticker, so every bare traded, universe, benchmark,
risk-free, inflation, and backfill-chain token uses the effective source. An explicitly
prefixed token such as `FRED|DGS10` remains pinned. Ticker overrides may be bare
symbols (which inherit the effective model source) or explicit
`SOURCE|TICKER` values.

`inflation_ticker` is a normal single-ticker field and may be overridden
directly:

```powershell
tassall TDM --set inflation_ticker=FRED|CPIAUCNS
```

It is not the `RISKFREE` indirection token and has no source-conditional
resolution path.

LBP lengths, units, and weights must have matching counts, and weights must sum
to 100. Partial count changes are not auto-filled. An unset per-universe target
seeds from the effective default. LBP overrides fail on non-TAA models and
rederive the internal, non-overridable `warmup_days` span. Weight symbols such
as `EQ` and `KW` are not accepted as a comma-separated list: exactly one symbol
must be supplied for each weight alias.

The four weighting aliases are `lbp_weighting`,
`possession_lbp_weighting`, `offensive_lbp_weighting`, and
`defensive_lbp_weighting`. Each accepts one case-insensitive `PERF` or `RANK`
value. Values are stored in canonical uppercase form, and anything else raises
a clear error during override application. `PERF` is the standalone default.

`possession_mode` is stripped, uppercased, and restricted to `ABSOLUTE` or
`BREADTH`. `possession_breadth_threshold` must be an integer of at least one.
Both reuse the same validation as INI hydration, including rejection of
BREADTH possession when the effective possession LBP weighting is `RANK`.
To screen offensive candidates after a one-period loss, set a whole percent
or sweep several thresholds:

```powershell
tassall TDM --set period_loss_threshold=10 --excel-dump
tassall TDM --sweep 'period_loss_threshold={5,10,15}' --excel-summary
```

The debug workbook includes per-ticker returns in `ind_offensive`,
the original rank order in `sig_offensive_ranking` and the compared picks,
skipped names and retained failures in `dec_offensive_screen`.

Scalar possession overrides do not change or rederive `warmup_days`.

`trade_execution` selects when period returns are realized while retaining the
existing period-calendar labels. `signal_close` is the default and exact legacy
path; `next_close` uses the next genuine close for each ticker. ASSET and TAA
strategies support both values; PORTFOLIO requires `signal_close`.

For a model-of-models PORTFOLIO, use explicit `MODEL|Section-Name` tokens in
`tickers:`. The referenced sections must live in the same catalog passed by
`--config-dir`; ordinary tickers may be mixed into the same basket.

Any strategy may use `benchmark_ticker: MODEL|Section-Name` to benchmark
against that referenced model's simulated equity curve. MODEL references are
flat, must use compatible D/B, matching weekly, or ME cadences, and require the
host to use `trade_execution: signal_close`. A PORTFOLIO may use the same
identically spelled MODEL reference as both a constituent and its benchmark;
the two roles share one synthetic column. The shipped `[ADM-MB]` section is a
working example using `benchmark_ticker: MODEL|TDM`.

---

## Parameter Sweeps — `--sweep`

Expands one model into many runs, one per value combination. Repeatable
(multiple `--sweep` args, or multiple globs in one, produce the cross
product). Requires the resolved target set to contain **exactly one**
model — use `file.ini:SECTION` to disambiguate.

Glob formats:

```
[lo-hi]       inclusive integer range, step 1
[lo-hi:step]  inclusive integer range with step
{a,b,c}       explicit integer value list
{t1, t2, ...} explicit lbp_lengths tuple-set; spaces within, commas between
source={A,B}  one run per source key; braces are required
possession_mode={ABSOLUTE,BREADTH} one run per possession mode
trade_execution={signal_close,next_close} one run per execution timing
portfolio_weights={50 50,60 40} one run per complete PORTFOLIO weight vector
lbp_weighting={PERF,RANK} one run per LBP weighting mode
{EQ,-EX,...}  one run per LBP weight symbol
FIELD={A B,C} ticker-list variants; spaces join one multi-ticker universe
FIELD={A,B}   single-ticker-field variants; one ticker per element
EV(A B C)     every non-empty subset of a ticker-list pool
EV([glob] ...) strictly-increasing model-level LBP length combinations
EV(x)         model-level LBP weight distributions with all slots non-zero
```

The existing integer grammar supports flat int-typed Model fields
(`num_assets`) as well as the `lbp_lengths` and integer `lbp_weights`
aliases. Flat Model fields that are not int-typed are rejected as not
sweepable; use `--set` for a single value. All four weight aliases also accept symbol sets such as
`{EX,-EX,KW,-KW}`. String-valued `lbp_units` sweeps remain unsupported.
Single-length LBP sweeps retain the existing one unit and `[100]` weight, so
they remain consistent.

```powershell
tassall TDM --sweep lbp_lengths=[1-12]
tassall TDM --sweep "num_assets={1,2,3}"
tassall TDM --sweep "trade_execution={signal_close,next_close}"
tassall TDM --sweep "lbp_lengths=EV([1-12] [1-12])"
tassall TDM --sweep "lbp_lengths={1 3 6,3 6 9}" --sweep lbp_weights=EV(25)
tassall TDM --sweep lbp_lengths=[1-12] --set start_date=1872-01-01
tassall TDM --sweep "source={TIINGO,PV}"
tassall TDM --sweep "lbp_weighting={PERF,RANK}"
tassall TDM --sweep "possession_lbp_weighting={PERF,RANK}"
tassall ADM-MJS --sweep "possession_mode={ABSOLUTE,BREADTH}"
tassall ADM-MJS --sweep "possession_breadth_threshold={1,2}"
tassall TDM --sweep lbp_weights={EX,-EX,KW,-KW}
tassall TDM --sweep possession_lbp_weights={EQ,-KW}
tassall TDM --sweep lbp_weights=EV(25)
tassall TDM --set source=PV --sweep lbp_weights=EV(25)
tassall TDM --sweep "offensive_tickers={SPY VEU,SPY VXUS}"
tassall TDM --sweep "possession_tickers={SPY,}"
tassall TDM --sweep "offensive_tickers=EV(SPY VEU VTI)"
```

Source sweeps use a strict brace-only scalar grammar. Empty members, unmatched
braces, comma-separated values without braces, and bare space-separated values
are rejected. Use `--set source=PV` for a single source. Source values normalize
to uppercase during Model Store hydration; sweep labels preserve the casing
entered on the command line.

Possession-mode sweeps use the same strict brace-only scalar grammar, but mode
tokens and labels are canonicalized to uppercase. Breadth-threshold sweeps use
the integer glob grammar; each variant stores one scalar integer. Multiple
positional globs for the threshold are rejected because they would produce a
list rather than a scalar.

LBP weighting sweeps also use the strict brace-only scalar grammar. Tokens and
labels are canonicalized to uppercase, and each generated `RunSpec` stores a
scalar string rather than a list. On a single-length LBP config, `PERF` and
`RANK` are behaviorally identical because rank is only a monotonic relabeling of
the one return. Weighting sweeps are useful when multiple lookback lengths are
combined.

Ticker sweeps also use a strict brace grammar. For list fields (`tickers`,
`offensive_tickers`, `defensive_tickers`, `possession_tickers`), commas separate
variants and whitespace within one element forms a multi-ticker universe:
`offensive_tickers={SPY VEU,SPY VXUS}` produces two two-ticker variants. Only
`possession_tickers` permits a blank element; for example `{SPY,}` adds an empty
possession variant, which retains the model's downstream derived-possession
behavior. A ticker set must contain at least one non-blank element, so `{}`,
`{ }`, and `{,}` are rejected. Blank elements on every other ticker field are
also rejected.

Single-ticker fields (`risk_free_ticker`, `benchmark_ticker`, and
`inflation_ticker`) require the same brace form, but every element must contain
exactly one ticker and none may be blank. Bare ticker sweep values are no longer
accepted; use `--set` for one value.

`EV(SPY VEU VTI)` on a ticker-list field enumerates all `2^n - 1` non-empty,
unordered subsets of its explicit, whitespace-separated pool. Identical tokens are
deduplicated in first-seen order. If a brace element or EV subset contains
a repeated resolved ticker name, that variant fails and its siblings still
run. For example, `EV(SPY YF|SPY)` produces two valid singletons and a pair
that fails because both tokens resolve to SPY. Comma-separated pools, reversal, empty
pools, and ticker EV on a single-ticker field are rejected. Ticker EV expands
immediately and may be combined with `lbp_lengths` overrides; it has no model
arity dependency and no variant-count cap.

Length `EV([glob] [glob] ...)` is available only for model-level
`lbp_lengths`. Each whitespace-separated integer glob defines one positional
slot. The pools are deduplicated and sorted ascending, then their Cartesian
product is filtered to strictly-increasing tuples, so duplicate and reversed
length combinations are removed and output is lexicographic. A single group is
allowed. Malformed syntax, reversal, use on another numeric field, and a filter
that produces no combinations are rejected instead of falling through to the
ordinary numeric sweep grammar. Length EV expands immediately, has no
variant-count cap, and does not trigger weight-EV model preflight.

An explicit model-level length tuple-set uses one no-nested-brace value such as
`lbp_lengths={1 3 6, 1 2 4}`. Commas separate complete tuple variants and
whitespace separates slots within each tuple. Every tuple must have the same
arity; mixed arities are rejected at parse time. Duplicate tuples remain duplicate
runs. Comma-only braces retain the legacy pool meaning, so `{1,3,6}` is three
single-length variants, while `{1 3 6}` is one three-length tuple. Multi-group
numeric syntax such as `{1,3} {4,6}` also retains its Cartesian-product meaning.
The tuple-set form is supported only for model-level `lbp_lengths`; per-universe
length aliases reject it explicitly.

Weight `EV(x)` is available only for model-level `lbp_weights`. Its step must
be one of `5`, `10`, `20`, or `25`. It enumerates every ordered distribution
of 100 over the loaded model's default LBP length count in which every slot is
at least one step, so no lookback period drops out. A step too coarse to keep
every slot positive (`LBP length count * step > 100`) is rejected with an
error. EV normally cannot be combined with a model-level `lbp_lengths` override.
The sole exception is one explicit, uniform-arity tuple-set with no competing
`--set` or second length sweep; its arity supplies the weight-EV slot count without
preflight-loading the model. This produces the bounded cross-product of the
user-enumerated length tuples and all weight distributions for that arity.
Glob-products, length EV, comma-pools, `--set`, and repeated length sweeps remain
blocked. There is intentionally no variant-count cap; counts grow combinatorially
with the number of lookback slots. EV cannot be reversed; `-EV(x)` is rejected.

Each weight alias may appear in at most one `--sweep` argument. A symbol-set
sweep may be combined with an `lbp_lengths` override because its symbol is
resolved later against that run's effective lengths and units.

---

## Flags at a Glance

| Flag | Effect |
|------|--------|
| `--publish` | Build the static report site for the non-excluded catalog and copy it when a destination is configured and every model succeeds. |
| `--all` | Run every non-excluded model in every scanned config file |
| `--with-excluded` | Include `status: excluded` models in `--all` and whole-file `.ini` batches; explicit targets are unaffected |
| `--dry-run` | Resolve and print the run list without executing |
| `--config-dir DIR` | Directory to search for model INI files |
| `--force-refresh` | Bypass the market data cache |
| `--workers N` | Batch worker processes; `1` forces serial; CLI overrides `[batch].workers`, then auto selects half the CPU count; incompatible with `--verify` |
| `--info` | INFO-level pipeline narrative |
| `--debug` | DEBUG-level logging |
| `--excel-dump` | Layer audit DataFrames -> `output/{model}_debug_{timestamp}.xlsx`; Market Data tabs use the trading-calendar view and `prices_off_calendar` preserves omitted price rows; auto-opens only for single or individually named model targets |
| `--excel-results` | Presentation workbook -> `output/{model}_Results_{timestamp}.xlsx`; auto-opens only for single or individually named model targets |
| `--excel-results-with-assets` | As `--excel-results`, plus one performance tab per asset in the model's universes; implies `--excel-results` |
| `--excel-summary` | Batch summary workbook with a live composite-rank `Score` formula -> `output/{batch_run_id}_Summary.xlsx`; always auto-opens on the CLI, except under `--publish`; auto-enabled for batches of 50+ runs, replacing the inline Run Summary |
| `--set PARAM=VALUE` | Fixed override for all runs (repeatable) |
| `--sweep PARAM=GLOB` | Expand one model into a parameter sweep (repeatable) |

All Excel output lands in `output/` (gitignored). Per-model auto-open is
suppressed for `--all`, `--sweep`, whole-file `.ini` targets, and ambiguous
bare names; the CLI prints the number of workbooks written instead. Direct
Orchestrator API calls never open files unless their explicit open parameters
are enabled. Presentation workbooks omit per-universe-asset tabs by default to
keep files small; the benchmark tab and the risk-free tab under its existing
gate remain. Use `--excel-results-with-assets` to restore every eligible asset
tab.

---

## Optional User Sources

The `PV` (PortfolioVisualizer export) and `LZP` (LazyPortfolioETF workbook)
source keys are provided by a separately installed package,
`tassall_user_sources`, which the engine imports optionally at registry
build. Absence is not an error - the keys simply do not resolve, and a
model referencing `PV|...`/`LZP|...` fails fast with the unregistered-source
error.

Each user source declares a registry KEY that drives its paths by
convention: data dir `data/<KEY>` relative to the run root (override with
the `TASSALL_<KEY>_DIR` environment variable), cache under
`.tassall_cache/<KEY>/` like any other source. The package is installed
editable into the same venv as the engine, engine first.

---

## Environment Variables

| Variable | Purpose |
|----------|---------|
| `FRED_API_KEY` | FRED source (read by the `fredapi` library) |
| `TIINGO_API_KEY` | Tiingo source (free tier at tiingo.com) |
| `TASSALL_DEBUG=1` | Select DEBUG logging; `0`, empty, `false`, `no`, and `off` disable it |

PowerShell syntax for setting/persisting env vars: see
`docs/CHEATSHEET.md`.
