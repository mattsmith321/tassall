# DECISIONS.md — Architectural Decision Log

This file records key architectural decisions made during the design and development
of TASSALL. Each entry captures what was decided, why, and what was explicitly rejected.

Entries are in reverse chronological order (newest first), dated `YYYY-MM-DD`.

## [2026-08-29] Output timestamp format is application configuration (#260)

**Decision:** `timestamp_format` moves from the model INI surface to
`tassall.toml` as `output.timestamp_format` and is now honored by both batch and
per-run IDs. The CLI loads it once and injects it into the Orchestrator;
`OrchestratorConfig` carries it when worker processes rebuild their local
Orchestrators. `Model` no longer has the field, ModelStore no longer hydrates or
requires it, and stale INI values are inert.

The shipped default is `%Y%m%dT%H%M%S`, preserving the Orchestrator's actual
historical filenames. It deliberately differs from the old INI value
`%Y%m%d_%H%M%S`, which was never consumed. Present non-string TOML values fail
fast; strings that do not probe-render to a usable filename component warn and
fall back to the shipped default.

**Rationale:** Artifact naming describes how the application operates, not what
a model backtests. Moving the setting completes the application/model config
boundary while preserving fresh-install behavior and ensuring serial and
parallel batches use the same format.

**Supersedes:** The [2026-07-30] "ModelStore shared defaults come only from
configured INI" entry remains authoritative for its other listed fields, but
its inclusion of `timestamp_format` in the required model-default set is
superseded here.

## [2026-08-29] Default YF risk-free chain unsuppressed (#268)

**Decision:** `configs/riskfree.ini` maps YF to bare `BIL` instead of `BIL>`,
so the default risk-free inherits BIL's registered `FRED|DTB3` chain and
history extends from BIL's 2007 inception back to DTB3's 1954 start. The
explicit `YF = BIL` line stays in the file (it now matches the built-in code
default) so all three source mappings remain documented in one place. TIINGO
(already bare `BIL`) and PV (`CASHX`) are unchanged, as is `banking.ini`'s
2008 start date (kept for metric comparability; only its floor rationale was
rewritten).

**Rationale:** The #70-era suppression kept the no-key default YF-only and
avoided a dependency on the gitignored LZP data. Both halves are dead: #261
removed the LZP tail from BIL's engine chain, and a FRED key is already
mandatory for any default run because every model unconditionally fetches the
`FRED|CPIAUCSL` inflation reference (#121). Meanwhile the 2007 floor made the
1998-window shelf portfolios (DS-Lazy, FA-Ultimate) fail on a clean checkout
with missing risk-free periods. Behavior change is confined to pre-2007
windows: splice keeps primary BIL data where present, so post-2007 results
are unchanged.

**Supersedes:** Narratively supersedes the `YF = BIL>` suppression recorded
in the [2026-08-28] #70 inversion work and completes the reversal begun by
the [2026-07-26] "RISKFREE inherits the risk-free ticker's full backfill
chain" entry, whose bare-BIL intent the #70 carve-out had re-suppressed for
YF.

## [2026-08-29] Missing risk-free period errors summarize the gap (#269)

**Decision:** When Analytics finds missing risk-free execution returns, the
`ValueError` reports the missing-period count and first/last missing dates. The
full date list moves to a self-describing DEBUG record that includes the model
name. The raise-on-NaN behavior and exception type are unchanged.

**Rationale:** A long gap previously expanded into a full Python list of
`datetime.date` objects in both the per-run ERROR line and the Run Summary.
Count plus range preserves the actionable signal without flooding normal
output, while DEBUG retains the complete diagnostic detail. This extends the
2026-07-22 "Quieter default logging for expected data gaps" precedent: keep the
exception concise and log bulky detail separately at DEBUG.

## [2026-08-29] Engine backfill catalog names engine-shipped sources only (#261)

**Decision:** The engine's `configs/backfills.ini` carries no `LZP|` segments:
the 21 chains with LZP tails were truncated to their YF/FRED segments, and the
seven entries whose only tail was LZP (BNDX, CWB, EFV, EMB, LQD, PFF, VT) were
deleted outright, leaving 38 entries. The header no longer names the now
lab-resident `docs/AssetBackfills.xlsx` workbook as this file's source of
truth: the engine catalog is a frozen example set naming only sources the
engine ships (YF, FRED), while the lab's own catalog deliberately diverges,
keeping its LZP tails and the workbook linkage.

**Rationale:** #246 removed all PV/LZP code and config-key knowledge from the
engine; catalog references to LZP should have left with it. Until they did, on
a clean checkout every bare-ticker config (the assets.ini and portfolios.ini
shelves, anything inheriting the bare defaults benchmark) died at fetch time
on `Source 'LZP' is not registered`. Simple truncation, not chain rework: the
YF fund/index middles carry the example-grade history, and deep monthly
history is a lab concern.

**Supersedes:** Narratively supersedes the LZP-tail reasoning in the
[2026-07-26] "RISKFREE inherits the risk-free ticker's full backfill chain"
entry: BIL's registered chain is now `BIL>FRED|DTB3`, so the "nearly every
chain ends in an LZP tail" premise no longer holds. The `YF = BIL>`
suppression itself is unchanged here; whether to lift it is #268. Companion
follow-up: #269 (compact the missing-risk-free-periods error surfaced by the
close-out verification).

## [2026-08-28] PORTFOLIO model constituents use anchored synthetic equity curves (#245)

**Decision:** Extend the existing `PORTFOLIO` strategy with explicit
`MODEL|Section-Name` constituents rather than add a strategy key. References
are flat-only and catalog-scoped. Each constituent runs as its own validated
model over the composite's unchanged requested window; its normalized equity
curve, with a calculation-only prior-composite-bucket anchor, becomes a
synthetic price column assembled by Market Data.

Composite allocation requires every synthetic and plain traded column to be
live. Ineligible rows carry all-NaN weights, hold cash for a 0.0 internal-period
return, skip drift, and reset to target on re-entry; Simulation retains ownership
of warmup truncation, dead-edge clipping, and effective-window flags. Partial
terminal synthetic buckets clamp to `end_date`, never extending the signal
frame. V1 also adds complete-vector `portfolio_weights` sweeps and a per-batch,
worker-local constituent-result memo. Nested blends, constituent overrides,
dynamic weights, benchmark-as-model, and comparison output remain deferred.

---

## [2026-08-28] CUSTOM source renamed to CSV at every layer (#254)

**Decision:** Rename the tracked return-series adapter from `CustomSource` to
`CsvSource`, its module from `custom_source.py` to `csv_source.py`, and its
registry key from `CUSTOM` to `CSV`. The owner explicitly authorized this break
from the stable-source-key rule. No `CUSTOM` compatibility alias remains, so
stale model tokens fail fast through the existing unregistered-source error.

**Data layout:** The four tracked return-series files move from the `data/` root
to `data/CSV/`. Application `data_dir` keeps its existing root semantics;
`CsvSource` appends its own `CSV/` key segment. Disk caching remains keyed by the
model's source token and therefore naturally moves to `.tassall_cache/CSV/`;
old `CUSTOM/` cache entries are not migrated.

This entry narratively supersedes the source, class, module, and loose-file
naming in the 2026-07-22 CUSTOM-source decision and the 2026-08-28 `data/`
follow-up. Their historical text remains unchanged.

## [2026-08-28] Dedicated private model root removed (#252)

**Decision:** Remove `private_dir` from application and worker configuration,
delete the second ModelStore scan root, and remove the `configs/private/`
gitignore convention. The owner's models are first-class files in the
`tassall-lab` workspace after #70, so the dedicated root and its recursive scan
no longer justify an engine config surface. A stale `private_dir` in an older
`tassall.toml` is warned as unknown and ignored. In-place users may keep
untracked model INIs directly in `configs/`.

**Scan behavior:** This is a pure removal. ModelStore's configured/default
`config_dir` scan remains top-level-only, while an explicit per-call
`config_dir` override remains recursive. The repository utility that
synchronizes `assets.ini` no longer treats a directory named `private` as a
special exclusion.

**Configuration arc:** Together, #246, #251, and #252 leave `[paths]` with
exactly `output_dir`, `cache_dir`, `config_dir`, and `data_dir`. This decision
narratively supersedes the `private_dir`, `configs/private/`, and in-place
gitignore language in the earlier #70 workspace-inversion entry; historical
entries remain unchanged.

## [2026-08-28] data/ becomes the tracked CUSTOM home (#251)

**Decision:** `custom_data/` renamed to `data/` and the config key
`custom_data_dir` to `data_dir` (default `data`). The separate folder
existed only because `data/` was historically the blanket-gitignored home
of user-supplied data and the legacy cache; that constraint dissolved via
#70 (data migrated to the tassall-lab workspace, legacy `data/cache/`
deleted) and #246 (`pv_dir`/`lzp_dir` removed). The `.gitignore` blanket
`data/` entry is removed with no carve - the invariant is that no engine
runtime output writer targets `data/` (cache goes to `.tassall_cache/`,
results to `output/`); readers (`CustomSource`, the optional user-sources
`data/<KEY>` convention) deliberately default there, which is why the
directory is tracked. A stale `custom_data_dir` in an older `tassall.toml`
is warned as unknown and ignored. No CUSTOM behavior changed; the `CUSTOM`
registry key is untouched. Narratively supersedes the earlier decision that
split `data/cache/` from `data/custom/` under a gitignored `data/`.

## [2026-08-28] User-sources extraction: PV/LZP adapters leave the engine (#246)

**Decision:** The PV/LZP local-file adapters (formerly
`src/tassall/market_data/sources/private/`, tracked by oversight) move to
the `tassall-lab` workspace as the pip-installable `tassall_user_sources`
package, imported optionally by `build_registry()` through a narrow
`ModuleNotFoundError` guard. The engine retains zero configuration
knowledge of PV/LZP: `pv_dir`/`lzp_dir` left `AppConfig`,
`OrchestratorConfig`, `tassall.toml`, and every pass-through; a stale key in
an older `tassall.toml` is warned as unknown and ignored. The `"PV"`/`"LZP"`
registry keys remain stable external contracts, now provided from outside.

**Key-driven convention:** each user-source class declares its registry
`KEY`, which drives registration (`registry[KEY]`), its CWD-relative data
dir default (`data/<KEY>` - the lab layout), and its env override
(`TASSALL_<KEY>_DIR`). Caching was already per-key engine-side
(`.tassall_cache/<KEY>/`). A future user source picks a key and inherits
the whole pattern with no engine change.

**Vocabulary:** the seam renamed from "private sources" to "user sources"
(`register_user_sources`). "Private" overstated the intent - these assets
are git-excluded, not off-limits - and the word caused recurring
agent-workflow friction. This narratively supersedes the private-package
language in the #70 entry below.

**Dependency contract:** the lab distribution deliberately declares no
dependencies. The engine exists only as a local editable install; declaring
`tassall` would send pip to an index where the name could resolve to an
unrelated package. Engine-first install order is documented instead.

**Rejected:** entry-points/plugin-discovery machinery (stays deferred; a
named optional import suffices for one owner-authored consumer); engine
pass-through of plugin paths (kept proprietary names in the engine config
surface for no gain). Follow-ups: #251 reshapes `custom_data_dir`; #252
removes `private_dir`.

## [2026-08-28] tassall-lab inversion: private workspace repo as run root (#70)

**Decision:** The maintainer's private research assets move to a sibling
private repo, `tassall-lab`, which becomes the usual run root; `tassall`
is re-scoped to the engine. The lab holds the living config catalog
(including the former `configs/private/` models, promoted to first-class
files), the PV/LZP data (former `data/custom/`), lab copies of the
`custom_data/` CSVs, research docs, and promoted baseline outputs. This
works with zero engine code: `tassall.toml` is discovered at the process
CWD and all its paths resolve against CWD, so any directory holding one is
a valid workspace (documented in `docs/USAGE.md` -> Workspaces).

**Two-persona model:** a user clones `tassall` and works in place (the repo
is a complete runnable workspace with example configs); the lab pattern is
the optional discipline for anyone who also commits to the engine repo and
wants research out of its diff.

**Configs are copy-and-diverge:** the lab catalog was seeded from the
working tree and is the living truth; the public `configs/` were cleaned to
frozen examples and the two deliberately drift (public = documentation,
lab = desk). No layering, no sync, no scaffolding; the engine never writes
or copies configs. Public examples satisfy a behavior bar: the designated
models (`TDM`, `SAVINGS`) hydrate and run from a fresh clone with no
private sources and no optional keys (the free FRED key remains the one
documented requirement - the always-collected inflation reference uses
it). Registry backfill chains bearing optional-source tails are suppressed
in the example configs via the ticker grammar's trailing `>`; the
`configs/backfills.ini` registry itself is unchanged. YF inceptions floor
the example windows (~2008); deeper history requires the optional sources.

**Deliberately unchanged:** `.gitignore` (`data/`, `output/`,
`configs/private/` stay ignored for the in-place persona), root
`tassall.toml`, `configs/test/`, engine `custom_data/` (the lab holds
copies), all engine source, contracts, and registry keys. `private_dir`
and the other special-purpose `AppConfig` path entries stay untouched;
their cleanup is recorded on #246 (PV/LZP adapter extraction, the
follow-up that moves the adapter code to a lab-provided package).

**Rejected:** git submodule / nested checkout (fiddly, unnecessary - the
shared venv links the repos); config layering (merge semantics for ~900
INI lines saved once); `tassall init` scaffolding (would create overwrite
semantics the copy-once model avoids); tracking lab outputs (only
deliberate by-hand promotions to the lab's `docs/reference/` are
tracked). Making the inflation reference optional/suppressible is
deferred as a likely future engine change. A longer-term engine/cli/web
repo split was recorded on #70 as a deferred direction only; it would
supersede the "single CLI-driven application" stance and happens, if
ever, as its own decision.

## [2026-08-25] Big-sweep mode: threshold-gated batch console output

**Decision:** Batch console rendering is gated by one constant,
`BIG_SWEEP_THRESHOLD` (50 runs). Below it, output is the unchanged
small-batch behavior (per-run `[k/total] label` lines, inline Run Summary
block). At or above it the batch flips to big-sweep mode as one package:
a TTY-aware rolling progress/ETA indicator (`_BatchProgress`) replaces the
per-run lines - in-place carriage-return updates on an interactive
terminal, throttled periodic lines (every 5% or 30 s) when redirected -
the inline Run Summary is suppressed, and the consolidated `--excel-summary`
workbook is auto-enabled with a notice line pointing at its path. ETA uses
the overall average completion rate with a 10-run warm-up floor. ERROR
one-liners print immediately in both modes. Decided on #189, following the
38,760-run sweep that motivated #162's chunksize cap.

Supporting decisions:
- **Rejected: requiring `--excel-summary` on large batches.** Failing fast
  at launch is safe (run count is known upfront) but pure friction; the
  workbook is one small gitignored file, so auto-enable costs nothing and
  a sweep always ends with a usable summary.
- **Rejected: EWMA ETA smoothing.** Sweep runs are near-homogeneous, so
  the overall average is naturally smooth and self-correcting; EWMA adds a
  tuning knob with no customer.
- **Rejected: a verbose flag to keep per-run lines on big sweeps.** Per-run
  detail already lives in the summary workbook; `--debug`/`--info` remain
  logging-level flags only.

## [2026-08-25] Open-run coverage horizon: trailing gaps measure against the cross-ticker data frontier

**Decision:** For an open run (`Model.open_run`, i.e. `end_date >= today`),
Market Data's trailing coverage-gap detection (`_check_coverage`) measures
each universe ticker against the **cross-ticker frontier** - the latest
last-valid date among the checked tickers present in the price frame -
instead of the (possibly far-future) `model.end_date`. An all-current open
run is therefore clean (no `DATA GAP (trailing)` warnings, no Excel yellow
End-Date highlighting), while a ticker genuinely lagging its peers still
warns and highlights. Closed runs keep `model.end_date` as their horizon,
with per-ticker record contents unchanged. Decided on #216; extends #215's
open-run decision from the shortfall asterisk to the coverage diagnostics,
and completes #136's "market frontier vs stale asset" question.

Supporting decisions:
- **Gap records carry the horizon actually used** in
  `CoverageGap.window_end` (frontier for open-run lag records; a
  no-valid-rows record keeps `model.end_date` since no frontier comparison
  occurs). The warning message is unified to horizon-neutral wording with a
  calendar-day count: `data ends X, expected through Y (N day(s) behind)` -
  the old month arithmetic logged `0 month(s) short` for sub-month lags.
- **Emission order is deterministic** (sorted ticker traversal, replacing
  the never-deterministic set order), so mixed no-valid/lag record order is
  stable and testable.
- **Rejected: whole-feed staleness detection.** With every ticker at the
  same stale edge (e.g. an unrefreshed cache), an open run is clean by
  design - the reported End Date already shows the stale edge honestly, and
  per the no-strict-coverage stance, flagged-but-kept noise is worse. A
  valid single-ticker open universe is likewise necessarily clean.

## [2026-08-25] Weekly LBP unit W, anchor-coupled to the trading frequency

**Decision:** `lbp_units` accepts `W` - a rebalance-anchored week unit for
weekly-trading models. The design points, all decided on #222 and its spec:

- **Anchor inheritance.** `W` resamples canonical trading-calendar rows on
  the model's own weekly `trading_frequency` alias verbatim, takes
  `pct_change(N)`, and relabels each bucket to its last in-bucket canonical
  row - so an N-week lookback's far end lands exactly on a prior
  rebalance-date close, the property `M` gives monthly traders. `D` is
  anchor-free; `W` and `M` are anchor-coupled.
- **`W` requires a weekly trading frequency** (`W-MON`..`W-FRI`), enforced
  at the INI parse gate and on every `--set` override composition path.
  Under `ME` (or `D`/`B`) there is no week grid to inherit and the unit
  degenerates into a weekday-matched D*5 alias, so it fails fast.
- **Bare `trading_frequency: W` normalizes to `W-FRI`** at both input seams
  (hydration and flat override), for all models - pandas' `W` = `W-SUN`
  default is kept out of the contract, and a simple `W` stays available as
  an ergonomic alias.
- **W units require an explicit canonical calendar**: `compute_lbp` rejects
  a W-containing config with `trading_calendar=None` before its legacy
  raw-index fallback, and the Market Data clean-calendar fail-fast gate
  (and the PriceData cache-key determinant) generalized from daily-only to
  D-or-W (`_has_calendar_dependent_lbp`). `D`'s legacy fallback behavior
  is unchanged.
- **Warmup:** `(length + 1) * 8` calendar days per W term. **KW weights:**
  a W term converts as `length * 5 / 21` approximate months, parallel to D.

**Why:** grounded empirically before implementation (recorded on #222): on
the SPY trading calendar 2000-2026, a 50-trading-day window's far end
misses the week-aligned day at 97.6% of W-FRI rebalances (79% at 30D),
drifting 1-5 days inconsistently - D-multiples measure a slightly different
span at different dates. **Acceptance honesty check (2026-08-25):** TDM at
W-FRI, `2 6 10 W` vs `10 30 50 D`, diverged on 141 of 2,583 common live
rebalances (5.46%), spread evenly across all five decades; the D variant
also goes live earlier (*1974-12-06 vs *1977-02-18) because row-counting
and week-bucketing treat sparse 1970s backfill data differently. The unit
is a genuinely distinct semantic, not a config alias. PV cannot express
weekly lookbacks, so `W` has no external validation path (internal ceiling;
see `docs/reference/pv-weekly-parity.md` conclusion 4).

**Rejected:** `W` under monthly trading (redundant alias - fails fast);
day-of-week variation as a sweep target (free via anchor inheritance, but
high overfitting risk); a same-week bucket guard analogous to BME's
same-month guard (anchors are in-bucket by construction once the canonical
calendar is required). Issue: #222.

## [2026-08-25] PV parity program complete; CASHX near-tie residual is the weekly validation ceiling

**Decision:** The #230 PV parity program (uploaded clean-spine `TAS*` data,
paired `PV-<core>`/`TAS-<core>` models) is the standing method for externally
validating trading cadences, and its results are the accepted bar: monthly
trading validates to the cent; weekly gate-bearing models validate to
~1482/1491 with every residual week attributed to a bottom-quartile
possession-gate margin where PV's hardwired CASHX differs from Tassall's
BIL/DTB3 chain. PV cannot swap its risk-free side (its
`absoluteMomentumAsset` selects the signal asset, not the cash proxy), so
exact weekly parity is structurally unreachable and MUST NOT be chased; a
divergence at a wide gate margin or in the offensive selection remains a bug.
Permanent record: `docs/reference/pv-weekly-parity.md`. Issue: #230.

## [2026-08-25] Sub-monthly monthly-unit LBP window counts trading-calendar rows

**Decision:** The D/M/W branch (monthly-unit lookback under sub-monthly
trading) reindexes prices to `PriceData.trading_calendar` before
`pct_change(length * 21)` and forward-fills back to the input index - the same
canonical-row basis the daily-unit branch has used since #223 and the D/M/ME
branch since #203. The `length * 21` trading-day convention itself is
unchanged (confirmed with the PV author in 2019 and re-confirmed empirically
against PV in 2026-08: a clean 126-trading-day 6M window matches PV's weekly
model on 890/892 offensive picks, vs 96.2% for true calendar months).

**Why:** counting window rows on the raw outer-joined frame lets foreign rows
shrink the effective window below `length * 21` trading days (#223-class
contamination). Found by the #230 weekly PV parity reconciliation: 61/1491
divergent weeks pre-fix, with 34/36 offensive-pick divergences reproduced
exactly by raw-row counting; post-fix agreement is 1482/1491 with all 9
residual weeks attributed to razor-thin possession-gate margins where PV's
hardwired CASHX differs from Tassall's BIL/DTB3 chain (PV's risk-free side
cannot be overridden, so this is the validation ceiling for gate-bearing
sub-monthly models).

This closes the calendar-contamination family across all three LBP window
paths: D-unit (#223/#224), M-unit under monthly trading (#203), M-unit under
sub-monthly trading (#232). Issue: #232 (fast-track, no spec).

## [2026-08-25] Monthly-unit LBP values and anchors use canonical calendar rows

**Decision:** In the daily-source, monthly-unit, non-sub-monthly LBP path,
Indicator first sub-selects `PriceData.trading_calendar`, forms BME buckets from
those canonical rows, computes the configured monthly `pct_change`, and
relabels every bucket to its last in-bucket canonical date before restoring the
full input index by forward fill. A target relabels only when its year and month
match the pandas BME label; this drops cross-month buckets created by trailing
foreign rows in the full-index fallback.

**Why:** BME understands weekdays but not exchange holidays. An absent BME
anchor caused an interior month's correct return to die during reindexing, so
the caller selected the previous month's stale score. Deriving values and
anchors from the same canonical frame fixes those holiday buckets and prevents
information from a later off-calendar row from being exposed at an earlier
anchor. The final reindex may carry the true-month score onto a foreign row, but
the spurious next-bucket value never lands there.

This narratively supersedes #202's terminal-only endpoint relabel with the same
rule generalized to every monthly bucket. It also delivers canonical value
selection specifically inside M-unit LBP; #226's deferral of a repo-wide
`PriceData.prices` reindex remains unchanged.

Spec: `issues/203-fix-interior-month-lbp-anchor/spec.md`. Issue: #203.

## [2026-08-24] Trading calendar is built for every model; debug dump presents the calendar view

**Decision:** Market Data attempts the clean `trading_calendar` construction for
every model, not only those with a daily-unit LBP. When no safe definer or
benchmark exists, a daily-unit-LBP model still fails with `TradingCalendarError`
and a non-daily model receives the full price index as a fallback (its prior
effective behavior). The `_has_daily_lbp` boolean stays a cache-key determinant
because it still selects daily-raise versus non-daily-fallback on the no-safe-
calendar path, and `MarketData.fetch()` returns cache hits before calendar
construction. The `--excel-dump` Market Data tabs (`prices`, `availability`,
`source_tickers`) present the calendar-filtered view; the `returns` tab is
recomputed as `pct_change` of the filtered prices so it is the exact derivative
of the `prices` tab; a `prices_off_calendar` tab preserves the dropped raw price
rows and is omitted when empty. `PriceData.prices` itself is unchanged.

**Why:** The #223 gate protected the shipped daily-LBP path but failed silently
everywhere else: an ad-hoc daily computation on a monthly-gated model got the
contaminated full index as its calendar, and the dump's raw `prices` tab leaked
forward-filled non-trading rows into externally uploaded data. Three confirmed
victims during the #225 PV-parity work (record:
`docs/reference/pv-daily-lookback.md`). Ungating the calendar and filtering the
dump removes both traps with zero runtime change for any model.

**Explicitly rejected (deferred):** reindexing the whole `PriceData.prices`
frame to the trading calendar with the inflation series moved to a separate
native-spine surface. Every shipped computation path is already correct; that
reindex is an M-sized contract change through Market Data, Analytics, and cache
keys whose main beneficiary is hypothetical non-pipeline code. Revisit only on a
real runtime need, starting from the reasoning in #226 and the #225 record.

This narratively supersedes the previous entry's gating statement ("Models
without an effective daily-unit LBP receive the full price index"): that is now
only the no-safe-calendar fallback. The daily-unit Indicator path and the
monthly-unit path are unchanged.

Spec: `issues/226-mod-ungated-trading-calendar/spec.md`. Issue: #226.

## [2026-08-23] Daily-unit LBP uses a canonical trading-day calendar

**Decision:** Market Data emits `PriceData.trading_calendar` for daily-unit LBP
as the sorted union of native dates from ranked risk-asset definers. Risk-free
and inflation references do not define it. A ticker whose declared recursive
chain contains an exact source-qualified `off_calendar_sources` segment is
excluded as a whole. If no definer remains, a calendar-safe benchmark supplies
the fallback; otherwise `TradingCalendarError` fails that model. Models without
an effective daily-unit LBP receive the full price index and retain existing
behavior. Indicator computes only `D`-unit performance on the canonical index,
then forward-fills back to the input index before mixed-unit accumulation. A
configuration containing a daily unit sub-selects canonical rows again before
terminal resampling, so an injected weekend cannot create a new weekly bucket.
The monthly-unit path is unchanged.

**Why:** `PriceData.prices` is an outer join across sources. Monthly deflators,
FRED risk-free data, and futures backfills can inject non-NYSE rows on which
equity values are forward-filled. Direct `pct_change(N)` counted those rows as
trading days and could anchor a period-end score on a synthetic row, changing
ranked selections. Market Data owns native indices and resolved ticker chains;
Indicator consumes the resulting calendar without inventing data-layer rules.
The resolved daily-unit gate and exclusion list are both cache-key determinants
so assembled `PriceData` cannot be reused across incompatible calendars.

This complements the BME decision for monthly-unit calendar boundaries; it
does not supersede or alter that path.

Spec: `issues/223-fix-daily-lbp-trading-calendar/spec.md`. Issue: #223.

## [2026-08-22] LBP warmup is a unit-aware calendar-day span

**Decision:** `Model.warmup_days` is derived during hydration from every term
in the default, possession, offensive, and defensive LBP configs. Monthly
terms contribute `(length + 1) × 31` days and daily terms contribute
`(length + 1) × 2` days; the maximum is stored. Unknown unit tokens fail fast
with `ModelError`. ASSET and PORTFOLIO models use zero. Market Data subtracts
this span directly from `start_date`, independently of trading cadence, while
retaining its separate one-month CPI floor. Effective LBP overrides rederive
the value, and direct CLI or sweep overrides are rejected.

**Why:** Lookback length and trading cadence are separate concepts. Converting
a model-level maximum length using `trading_frequency` lost each term's unit,
under-fetched long daily lookbacks, and compared mixed-unit terms incorrectly.
The conservative multipliers include the extra observation required by
`pct_change` plus calendar slack for month length, weekends, and holidays.

This supersedes the earlier `warmup_periods` model-level-max design note. The
old derivation already traversed all four universe configs; this decision fixes
the lost units and mixed-unit comparison rather than a traversal gap.

Spec: `issues/220-fix-warmup-days-unit-aware/spec.md`. Issue: #220.

## [2026-08-21] Activity metrics are scoped to single-held-asset models

**Decision:** Trade-count and turnover activity metrics are computed in the
Analytics layer from one-way diffs of `AllocationSeries.weights`, but only for
**single-held-asset** models - single-asset TAA (`taa_config is not None and
num_assets == 1`) and single-ticker `ASSET`, admitted by the semantic gate
`model.strategy == "ASSET" or (model.taa_config is not None and
model.num_assets == 1)`. Turnover is one-way (a full swap reads 100%), annualized
via `_get_periods_per_year`; trade count is the number of live period-pairs whose
one-way turnover exceeds `1e-9`; the average denominator includes zero-change
pairs; the first live row and both pairs adjacent to an internal all-NaN row are
excluded. The three `MetricsResult` fields and the two `RunSummaryRecord` fields
stay `None` on excluded models, benchmark, and nested (universe/asset) results,
so an excluded run renders `N/A` / blank rather than a misleading measured zero.

**Why the restriction:** the weight frame is only a true transaction basis when
one asset is held at a time. For a single held asset a swap moves the whole book
and a lone 100% position cannot drift relative to itself, so `target[t] -
target[t-1]` captures every real trade. A multi-asset book drifts between
rebalances, so comparing successive targets misses maintenance rebalances and
understates turnover; `PORTFOLIO` is worse still - its `weights` rows are
beginning-of-period *drifted* weights, so a naive diff reports phantom drift
turnover on even a no-rebalance book. Naively diffing multi-asset weights was
therefore rejected as dishonest. Extending the metric to multi-asset books needs
a true pre-trade-to-post-trade basis (an upstream Simulation pre-trade-weights
surface); that is deferred, not abandoned.

These are diagnostic surfaces (Excel Performance Summary + batch `--excel-summary`
Trades/Turnover columns), never inputs to the batch RANK Score. Console surfacing
is deferred.

Spec: `issues/200-feat-activity-metrics/spec.md`. Issue: #200. Follow-ups: the
multi-asset pre-trade-weights basis (deferred); presentation neutral-font polish
for direction-neutral percent columns (#218).

## [2026-08-20] Open next-close periods are marked at the signal edge

**Decision:** A resolved `Model.open_run` flag records request provenance as
`end_date >= today`, using the one reference date captured by the Orchestrator
and injected into Model Store and workers. The flag is derived after the blank
end-date default and after every CLI end-date override; direct overrides of the
flag are rejected.

For `next_close`, strict execution sampling remains the rule for every completed
boundary. At an open run's final boundary only, a sample that fails because no
genuine session follows the anchor is marked to that period's close from the
bounded signal frame. A missing execution price, a missing prior endpoint, and
historical exhaustion still clip. The signal frame remains bounded by
`end_date`; the separate execution tail never feeds signals or the mark.

Only an unreached future-window comparison is suppressed from `end_shortfall`
for an open run. A genuine execution clip remains flagged and decorated. A
healthy open run reports the earlier of its requested end and effective data
edge without an asterisk. Model Trades preserves its historical period-relative
partial rule and additionally treats a marked open `next_close` terminal period
as partial until strict execution occurs.

Price data alone was rejected as the open-run discriminator because identical
terminal observations can describe either a live edge or simultaneous
historical exhaustion. Coverage warnings and yellow workbook highlighting for
future requested dates remain unchanged here and are deferred to issue #216.

Spec: `issues/215-fix-next-close-open-period/spec.md`. Issue: #215.

## [2026-08-19] Model Trades start dates use the first day of the holding period

**Decision:** `ModelTrade.start_date` is the inclusive first calendar day of the
first held monthly period, while `end_date` remains the last held period-end.
This narrowly supersedes the episode-date choice in the 2026-08-18 "Model Trades
uses held episodes and terminal decisions" entry for `start_date` only. Episode
segmentation, partial detection, `end_date`, duration, and compounded returns are
unchanged.

The start date is a period label rather than a literal execution date and remains
independent of `trade_execution`; under `next_close`, it can precede the actual
fill by a day or two. Using the first calendar day prevents a single-period trade
from displaying identical start and end dates and gives consecutive monthly
episodes non-overlapping displayed boundaries.

Spec: `issues/211-fix-trades-start-date-first-of-period/spec.md`. Issue: #211.

## [2026-08-18] Per-issue artifact folders with file-based agent hand-offs

**Decision:** Full-spec-path artifacts move from dated spec files in
`docs/specs/` to a per-issue folder `issues/<issue#>-<token>-<descriptor>/`
holding `spec.md` and `hand-off.md`, an append-only inter-agent log. Hand-offs
between Claude and Codex become file-based: the requesting skill appends the
request (same fixed-frame templates as before) to `hand-off.md`, Matt kicks the
other agent with a one-liner, and the result is appended to the same file. A
root `AGENTS.md` (auto-read by Codex CLI) carries the protocol. Folders are
committed on the feature branch and kept permanently after close; the GitHub
issue body remains the workflow state machine, with `hand-off.md` as stage-level
working notes only.

Rationale: the copy-paste hand-off transferred content through the human; the
shared file reduces it to a notification, while the committed log doubles as the
review audit trail. Existing `docs/specs/` files are frozen in place; the folder
scheme applies from #206 onward. Deferred: Claude driving Codex reviews
non-interactively via `codex exec` (revisit after the protocol has run a few
issues).

Issue: #206.

## [2026-08-18] Model Trades uses held episodes and terminal decisions

**Decision:** The per-run workbook gains a Trades sheet for TAA models only when
the signal pipeline ran, `num_assets == 1`, and `trading_frequency == "ME"`.
Multi-asset and non-monthly trade logs remain deferred because they require a
holding-set key and frequency-aware boundary semantics.

Analytics segments the live return window by the shifted held
`(possession, final_asset_1)` key. Either component changing starts a new episode,
so the same ticker under offensive and defensive sleeves remains two distinct
trades. NaN holding keys are excluded and break continuity. Episode dates use
TASSALL's period-end labels rather than PortfolioVisualizer's period-start
convention. A terminal episode is partial only when `Model.end_date` is earlier
than its calendar ME label; the last daily close is only its as-of date.

The forward-looking stance and selected asset come from the terminal
`DecisionData` row. LBP scores are display context and never re-ranked to infer
the real pick. A non-NaN stance may carry no eligible selected asset. BREADTH
context counts exactly Signal's configured possession-asset columns, including a
risk-free ticker when it is explicitly listed as a gate asset. Presentation
renders this contract without business computation.

Spec: `docs/specs/2026-08-17-feat-112-model-trades-view.md`. Closes #112.

## [2026-08-17] Terminal monthly LBP buckets use the latest available endpoint

**Decision:** In the daily-source, monthly-unit, non-sub-monthly LBP path, only
the terminal BME bucket may be relabeled to the last input date. The relabel
requires both a BME anchor later than the last input date and a matching year and
month. This preserves an incomplete month's fresh partial score and a complete
final month's true-close score when its BME weekday is an exchange holiday.

Both predicate conditions are load-bearing. The later-anchor check leaves an
ordinary complete BME row untouched. The calendar-month check rejects a
spurious next-month BME bucket created when the multi-source price index contains
a foreign weekend calendar-month-end row after the preceding BME weekday. Only
the terminal bucket changes; interior absent-anchor buckets remain unchanged and
are tracked by #203.

Allocation's single `shift(1)` maps the corrected terminal decision outside the
realized window, so model and sleeve returns, portfolio values, allocation
statistics, and Run Summary metrics remain unchanged under both `signal_close`
and `next_close`. Keeping the stale duplicate, omitting the terminal row, and
blanking the score were rejected because the carried current-signal surface must
show the latest available reading.

Spec: `docs/specs/2026-08-17-fix-202-in-flight-lbp-score.md`. Closes #202.

## [2026-08-17] Trade execution is an explicit binary timing choice

**Decision:** `Model.trade_execution` is the validated enum `signal_close` or
`next_close`. The default `signal_close` runs the verbatim legacy period-price
and return path. `next_close` shifts both endpoints of each period return by one
genuine per-ticker session while preserving signal and reporting calendars.
Allocation's existing one-period weight shift is unchanged.

Market Data keeps the signal surface bounded by `end_date` and builds a separate
execution frame through exactly `end_date + 10` days only for `next_close`.
Validity-bounded native provenance prevents union-calendar forward fills from
becoming fake sessions. The first-post-end terminal proof is derived from full
fetched history, not the bounded frame: a first observation at `end_date + 11`
is a sparse tail and fails the unchanged post-fetch compatibility call site;
only genuine exhaustion passes and defers to Simulation's trailing clip.

Simulation owns the required `BacktestResult.rf_period_returns` series so risk-
free metrics share the model's execution basis. Held assets plus risk-free set
the trailing effective window; benchmark remains reference-only and its ragged
tail is aligned away for benchmark-relative analytics. ASSET and TAA support
both modes. PORTFOLIO requires `signal_close` because its pre-Simulation drift
path remains based on period-end returns. The older arbitrary numeric offset,
its generic integer sweep unwrapping, and `ExecutionHorizonError` are rejected.

Spec: `docs/specs/2026-08-17-feat-196-trade-execution.md`. Supersedes #113.

## [2026-08-15] Batch parallelism uses spawned processes and coordinated atomic cache writes

**Decision:** `Orchestrator.run_batch()` has a serial path for `workers=1` and
a `ProcessPoolExecutor` path pinned to the `spawn` context for higher counts.
The pool initializer constructs one complete worker Orchestrator from a frozen
`OrchestratorConfig`, including one parent-resolved `today`. Module-level worker
entry points are import-safe and the parent consumes `executor.map` results in
submission order before computing unchanged batch scores. Each per-run
`run_id` ends with its one-based submission index.

Parallel workers use the normal Market Data fetch path. One Manager owns a
cross-process write lock and, only for force refresh, a dictionary used as a
refreshed-key set. Fresh reads remain lock-free. Cold, stale, and force-refresh
writes double-check under the lock, fetch, save to a unique temporary file, and
publish with atomic `os.replace()`. This preserves recursive backfills and real
source exceptions without maintaining a shadow cache-only path. The Manager
lives for the complete batch invocation.

**Failure boundary:** ordinary model, source, and cache-save exceptions become
failed `RunSummaryRecord` values and do not stop sibling runs. Task/result
serialization failures, worker startup/death, and Manager coordination failures
abort the parallel batch; no automatic serial retry occurs. Manager exception
translation is deliberately limited to lock and shared-dictionary operations,
so a source-raised `ConnectionError` remains an ordinary run failure. Worker
logging reuses a neutral shared setup module at the parent's effective root
level; attribution below Orchestrator-level warnings is best-effort.

**Rationale:** processes provide useful parallelism for independent model runs,
while pinned spawn makes Linux CI exercise Windows-style import and pickling
constraints. Atomic replacement makes lock-free readers safe, and single-flight
population prevents workers from fetching divergent live snapshots for the same
key. Submission-order collection keeps records and scores deterministic under
identical immutable input. The run-id suffix prevents same-second same-model
workbook collisions; it is a filename/log label, not a stable external ID.

**Operational defaults (benchmarked 2026-08-16, 2,432- and 8,316-run sweeps):**
the auto worker count is `cpu_count // 2`, not `cpu_count - 1`. Half the logical
cores captures most of the achievable speedup while leaving the machine usable;
CPU-bound pandas saturates the physical cores, so the upper half (hyperthread /
efficiency siblings) mostly adds contention, not throughput, and `cpu_count - 1`
pinned the machine at ~98% for a modest incremental gain. `--workers` and
`[batch].workers` still allow max throughput. `run_batch` floors the count to
`min(workers, len(runs))`, so a single-run batch (the common `tassall MODEL`
invocation) stays serial and never pays pool/spawn/Manager startup for one task.
The `executor.map` chunk size is capped small (8) because `map` surfaces results
only per completed chunk; the earlier `ceil(total/(workers*4))` scaled chunks up
with batch size and stalled progress output for minutes on large sweeps.

Spec: `docs/specs/2026-08-15-feat-162-parallel-batch-loop.md`. Closes #162.

## [2026-08-15] `--verify` ignores `status: excluded` filtering

**Decision:** Verify resolution always resolves with `with_excluded=True`, so a
baselined model is verified regardless of its `status`. A model may therefore be
marked `status: excluded` to stay out of normal `--all` batches while still being
checked by `--verify` (via `--all` or file expansion) with no `--with-excluded`
needed. Non-baselined excluded models are skipped as before.

**Rationale:** The `verify:` baseline is itself the opt-in gate — `--verify` only
acts on models that carry a baseline, so including excluded ones cannot trigger an
unwanted run. `status` exists to filter normal batch runs; a verify run is not one.
The alternative (requiring `--with-excluded` alongside `--verify`) was rejected as
redundant friction that blocked the intended pattern of curating PV cross-check
models out of `--all`. Refines the #177 verify feature; see #187.

## [2026-08-15] Model verification uses a pinned Run Summary slice

**Decision:** A model may carry one optional `verify:` baseline containing the
nine contiguous Run Summary fields from Start Date through Data Source. The
loader stores this value as trimmed, unparsed metadata. `--verify` parses every
targeted baseline before execution, pins start/end/balance through the existing
`RunSpec.overrides` path, runs unchanged `run_batch()`, and compares canonical
display strings from a formatter shared with the Run Summary emitter. Source is
assert-only. A mismatch or failed run exits 1; malformed pins and incompatible
`--set`, `--sweep`, or `--dry-run` combinations fail before execution.

**Rationale:** Unit and analytics-golden tests do not detect every live
whole-model regression. Keeping a copy-pasteable baseline beside the model makes
changes reviewable without introducing capture tooling, a second baseline file,
or Analytics knowledge of presentation precision. This supersedes the retired
hand-maintained result-block convention.

Spec: `docs/specs/2026-08-15-feat-177-verify-mode.md`. Closes #177.

## [2026-08-14] Reference sleeve picks follow every layer boundary

**Decision:** Offensive and Defensive always-invested reference sleeves carry
their unshifted per-universe picks from Signal through `DecisionData`, then
Allocation applies the pipeline's single `shift(1)` and publishes the held picks
on `AllocationSeries`. Simulation computes sleeve returns from that allocation
contract, and Presentation labels each sleeve from the same shifted frame.
Buy-and-hold contracts use explicit empty dictionaries because those strategies
have no universe sleeves.

**Rationale:** Reading unshifted Signal picks in Simulation both skipped the
Decision and Allocation contracts and credited a pick with the return from the
period that produced it. Shifting inside Simulation was rejected because a
second sanctioned lag site would weaken the single-owner invariant and leave
the cross-layer reach in place. One sanctioned exception erodes every contract.

Spec: `docs/specs/2026-08-14-fix-175-sleeve-lookahead-shift.md`. Closes #175.

## [2026-08-14] Excluded status is skipped only in implicit CLI batches

**Decision:** The CLI omits models whose effective status is `excluded` when
resolving `--all` or a whole-file `.ini` target. `--with-excluded` restores the
complete batch. Bare-name and `file.ini:SECTION` targets are explicit intent
signals and always resolve the named model. A `--sweep` follows its underlying
target kind and applies its single-target restriction after resolution.

Model Store resolution methods retain a non-filtering `with_excluded=True`
default for compatibility with library callers and `ModelStore.load()`. The CLI
passes argparse's flag value explicitly. Status is captured during the existing
defaults-baselined per-file parse, and the bare-name index remains complete and
unfiltered. Resolution skips only the normalized value `excluded`; validation
of other values remains a hydration concern.

**Rationale:** Excluded variants are retained for provenance and explicit
reruns, but repeatedly executing them in implicit batches wastes work and
pollutes the comparison set. Keeping library defaults non-filtering avoids a
behavior change outside the CLI and preserves `load()` semantics.

Spec: `docs/specs/2026-08-14-mod-134-skip-excluded-batch.md`. Closes #134.

## [2026-08-14] Leading coverage is score-based and owned by Simulation

Leading-edge coverage represents selectability, not merely price presence.
Simulation counts leading unavailable score periods per effective universe role;
buy-and-hold uses availability. Market Data retains trailing and internal price
coverage. Orchestrator warnings and Excel Start-Date highlighting consume
`BacktestResult.leading_asset_shortfalls`; all-dead runs retain their existing
Simulation error. When the possession universe is derived from the offensive
tickers (`possession_tickers` empty) and shares the offensive effective LBP, the
possession-role shortfall duplicates the offensive one and is dropped; it is kept
only when `possession_lbp` diverges.

## [2026-08-10] Assembled PriceData is memoized per batch and shared read-only

**Decision:** `MarketData.fetch()` memoizes fully assembled `PriceData` objects
within a single `Orchestrator.run_batch()` call. Its immutable structural key
keeps ticker roles separate and ordered, includes every recursive
`TickerConfig`, and includes all date-window and frequency determinants.
`run_batch()` clears the memo before processing any specs, and failed assemblies
are never stored. The Fetcher's raw session/disk caches and `--force-refresh`
semantics are unchanged.

The memo returns shared object identity without defensive copies. Consequently,
every downstream consumer, including Analytics and Excel Presentation through
`BacktestResult.price_data`, must treat all `PriceData` frames and metadata as
read-only and copy before mutation. This is a cross-layer invariant guarded by
a full TAA-through-presentation regression test.

**Rationale:** Batch sweeps frequently alter strategy parameters without
altering market-data assembly inputs. Reusing the completed object removes
repeated splice, matrix, coverage, fill, and returns work while role-separated
keys preserve differences in coverage and required-ticker error behavior.

Spec: `docs/specs/2026-08-10-mod-160-pricedata-batch-memo.md`. Closes #160.

## [2026-08-08] Explicit LBP-length tuple-sets may refine weight EV

**Decision:** Model-level `lbp_lengths` sweeps accept an explicit tuple-set such
as `{1 3 6, 1 2 4}`: commas separate complete tuple variants and whitespace
separates slots within a tuple. Dispatch requires a single no-nested-brace value
with internal whitespace, preserving the existing comma-pool meaning of
`{1,3,6}` and the multi-group product meaning of `{1,3} {4,6}`. This extends the
2026-07-31 decision that brace and EV grammar is intentionally field-dependent.

Uniform arity is a parse-time invariant of the form. One model carries one fixed
units/weights arity, so a mixed-arity set cannot yield an entirely valid batch and
is rejected before run expansion. Tuple variants retain order and duplicates.

Weight `lbp_weights=EV(step)` may cross with the tuple-set only when it is the sole
`lbp_lengths` override: there is no fixed `--set` length and exactly one length
sweep carrying the tuple-set marker. Its arity supplies the weight-EV slot count,
so the model is not preflight-loaded and expansion is the bounded product of the
explicit K tuples and EV(N) weight vectors. Glob-products, length EV, comma-pools,
fixed lengths, and repeated length sweeps remain behind the existing coupling
guard. There is no variant-count cap because K is explicitly enumerated by the
user.

Spec: `docs/specs/2026-08-08-feat-153-explicit-lbp-length-set.md`. Closes #153.

## [2026-08-07] Batch selection uses an upstream composite-rank Score

**Decision:** The batch summary replaces the band-then-UPI `Best` marker with a
numeric `Score`: the equal-weight sum of descending competition ranks for CAGR,
Sortino, and UPI. Lower is better. The initial worksheet order places
failed/unrankable rows first and finite Scores descending, so the minimum-Score
tie group ends the result block. The v1 metric set, weights, and directions are
fixed; configuration, a CAGR floor, and a winner marker remain deferred.

Score is a batch-scoped analytic, not an intrinsic per-run metric. The pure
Analytics helper `compute_batch_scores()` computes it over the complete record
population; the Orchestrator stores the aligned value on
`RunSummaryRecord.score` before Excel output or API return. Presentation only
sorts and renders the provided value. Its guarded live Excel formula uses the
upstream value as the cached result and permits recalculation, but formula or
metric edits require a manual re-sort.

**Rationale:** Band-then-UPI anchored selection to the maximum CAGR, so a lone
overfit spike could control eligibility even while ranking poorly on UPI and
drawdown. Requiring a candidate to rank well across return,
downside-volatility-adjusted return, and drawdown-adjusted return demotes such
spikes. CAGR and Sortino intentionally give the default a return tilt.

This supersedes the earlier 2026-08-07 "Excel owns the batch recommended-pick
calculation" decision and its claim that no Analytics batch-computation seam is
needed. It preserves the separate hard rule that Presentation performs zero
computation: Analytics owns the Score and Presentation only emits its live
workbook representation. The later longhand-structured-reference correction
still applies and now also covers `Sortino Ratio`.

Spec: `docs/specs/2026-08-07-feat-154-batch-score-column.md`. Closes #154.

## [2026-08-07] Best-column formula uses longhand structured references

**Decision:** The `Best` recommended-pick formula (see the earlier 2026-08-07
"Excel owns the batch recommended-pick calculation" entry) writes its this-row
references in longhand `[[#This Row],[CAGR]]` / `[[#This Row],[UPI]]` form, not
the `[@CAGR]` / `[@UPI]` shorthand originally shipped.

**Why:** The shorthand shipped as `#REF!` in Excel. xlsxwriter writes the
formula string verbatim into the file's `<f>` node; `[@COL]` is Excel's
formula-bar *display* shorthand, not the form it *persists*, so Excel's file
loader cannot bind it. Whole-column refs (`[CAGR]`, `[UPI]`) are identical in
display and stored form and were never affected. Plain cell references
(`J3`/`M3`) were the considered fallback but rejected to preserve the
structured, layout-independent formula. The string round-trip test gave false
confidence because openpyxl reads formula text without evaluating it; only
opening in Excel surfaced the defect.

**Decision:** The flat `lbp_weighting`, `possession_lbp_weighting`,
`offensive_lbp_weighting`, and `defensive_lbp_weighting` aliases project onto
the corresponding nested `LbpConfig.weighting` field for both `--set` and
`--sweep`. Target routing uses the existing LBP alias grammar, while values use
the scalar-enum brace-set grammar and canonical `PERF`/`RANK` labels.

INI hydration and CLI weighting application share the Model Store-owned
`_normalize_and_validate_weighting` helper. Invalid INI weighting values now
raise instead of falling through the Indicator consumer as RANK. Standalone
configs retain the `PERF` default, while a blank seeded per-universe field
continues to inherit its seed.

The BREADTH+RANK invariant now runs once in `_apply_overrides` after LBP and
scalar TAA overrides are fully composed. This supersedes the 2026-08-04 claim
that LBP-only overrides cannot change weighting: the new default and possession
weighting aliases can create that invalid combination, while a simultaneous
mode change can make the final config valid.

**Rationale:** Weighting is nested and per-universe by target but scalar-enum by
value. Reusing both established grammars exposes the existing model capability
without changing contracts or duplicating semantic validation. One final
cross-check validates only the effective composed configuration.

Spec: `docs/specs/2026-08-07-feat-145-lbp-weighting-cli-overrides.md`. Closes #145.

## [2026-08-07] Excel owns the batch recommended-pick calculation

**Decision:** The batch summary workbook adds an Excel-only `Best` column whose
live table formula applies a band-then-UPI rule: a row qualifies when its CAGR
is within 0.30 percentage points of the batch maximum, then the highest UPI
among qualifying rows is marked. Exact top-UPI ties are all marked. `MAXIFS`
explicitly excludes blank CAGR and UPI cells so failed rows cannot become an
effective zero-valued candidate in an otherwise negative batch.

The cross-run selection remains outside Python so Presentation performs no
cross-run arithmetic and no Analytics or batch-computation seam is added. The
band is the module constant `_BATCH_PICK_BAND`; config or CLI tuning and a
Max-DD screen alternative remain deferred. Evaluating the formula requires
Excel 2019 or Microsoft 365.

Closes #146.

## [2026-08-05] Bell-curve LBP weight symbols

**Decision:** The computed LBP weight-symbol family adds `BC`, `UC`, and `FL`,
the first humped and troughed shapes. `BC` normalizes binomial coefficients,
`UC` normalizes their reciprocals, and `FL` uses a skewed binomial pmf with a
fixed `p = 0.4`. All three depend only on the number of lookback lengths and
use the existing round-half-up and final-slot-remainder rule.

`UC` is distinct from `-BC`: the reverse prefix is a horizontal mirror, so it
leaves a symmetric bell shape intact apart from remainder wobble, while `UC`
is the vertically inverted, end-heavy shape. No separate `BL` symbol is added
because `-FL` already supplies the back-skewed mirror. The existing minimum-one
resolved-weight guard is unchanged; any relaxation is deferred to #142.

Spec: `docs/specs/2026-08-05-feat-141-bell-weight-symbols.md`. Closes #141.

## [2026-08-04] CPI trailing-lag tolerance widened from one to two CPI months

Refines the [2026-08-02] "bounded to one CPI month" decision. For a run whose window
ends in the current incomplete month, the latest published CPI is normally **two**
months behind the window end (BLS releases month X's CPI mid month X+1, and the current
month has no CPI yet), so the one-month grace nulled real metrics on routine
early-in-the-month runs. Widen the tolerated `TRAILING_LAG` band to **two CPI months**;
escalate to `TRAILING_STALE` (WARNING + `NaN`) at **three**. No new coverage state and
no new code path - both downstream consumers already key on `TRAILING_LAG`, so a
two-month lag computes real metrics through the last published month automatically; the
deflator now trails the nominal end by ≤2 CPI months by design. The threshold stays a
flat month-space comparison with no wall-clock dependency: a past-month window that is
two CPI months stale is likewise tolerated (accepted - two months is within normal CPI
publication reality regardless of window end). Bound preserved at the new edge: a
genuinely stale (≥3-month) figure still renders `NaN` + WARNING, never as current.
Contained to Analytics (+ a `contracts.py` docstring). Independent of #121.

## [2026-08-04] Blank end dates use a store-scoped today fallback

**Decision:** A missing or empty effective `end_date` resolves to the literal
`date.today()` captured once when `ModelStore` is constructed. Tests and callers
can inject that snapshot through the keyword-only `ModelStore(today=...)` seam.
The snapshot stays fixed for the store lifetime so every model in one batch uses
the same date; a caller retaining a store across calendar days must reconstruct
it to advance the date.

The optional fallback belongs to `_parse_date` and is supplied only by the
`end_date` hydration call. `start_date` remains required, and a non-empty
malformed date still raises the existing validation error. ConfigParser
precedence is preserved: an omitted section value inherits a non-empty default,
while an explicit empty section value or file-local `[DEFAULT]` value shadows
the configured `defaults.ini` pin and selects the fallback.

**Rationale:** Open-ended model files should run through today without monthly
date maintenance. Existing ME current-month behavior already produces a partial
month-end-labeled period and reports the requested date cleanly when current
data exists, so no Model flag or Indicator, Simulation, or Presentation plumbing
is needed. Existing DATA GAP, effective-window, and CPI coverage behavior remains
unchanged; the adjacent current-period edges remain owned by #136 and #137.

Spec: `docs/specs/2026-08-04-feat-124-blank-end-date-default.md`. Closes #124.

## [2026-08-04] TAA possession CLI override bridge

**Decision:** The flat `possession_mode` and `possession_breadth_threshold`
aliases project onto the scalar fields of `Model.taa_config` for both `--set`
and `--sweep`. `TAA_OVERRIDE_TYPES` is the shared key/type grammar. Numeric
threshold sweeps normalize their one-item transport shape at the presentation
edge, so `RunSpec.overrides` stores an integer rather than a list; multiple
positional threshold globs are rejected. Mode sweep tokens and labels are
canonical uppercase strings.

INI hydration and CLI application share the Model Store-owned
`_normalize_and_validate_possession_fields` helper. The BREADTH+RANK check stays
separate and reruns against the final effective TAA config when a scalar TAA
override is present. LBP rebuilds happen first, so a combined override is
validated as one final config. LBP-only overrides do not rerun the rank check
because none of the twelve aliases can change `LbpConfig.weighting`.

Warmup is recomputed and passed to `Model` replacement only when an LBP override
is present. Scalar possession changes do not affect warmup and can compose with
an explicit flat `warmup_periods` override without duplicate keywords. A direct
flat `taa_config` override cannot combine with either LBP or scalar TAA
projection aliases; the conflict now raises a clear `ValueError`.

**Rationale:** The INI parser already supported both possession fields, but CLI
validation recognized only top-level `Model` fields and the existing LBP
projection aliases. The bridge exposes the existing model behavior without
duplicating semantic validation or leaking sweep-specific list shapes into the
orchestration contract.

Spec: `docs/specs/2026-08-04-fix-128-taa-possession-cli-overrides.md`. Closes #128.

## [2026-08-03] Run Summary order serves the INI copy-paste workflow

**Decision:** The console Run Summary and batch Excel workbook use the same
workflow-oriented column order, with the Excel-only Notes column omitted from
the console. Variant, Start Date, End Date, Initial Balance, Final Balance,
CAGR, Max. Drawdown, Sortino Ratio, and UPI form one contiguous copy-paste
block. Data Source follows that block. A benchmark row's yellow Excel Neutral
conditional format applies only to its Status cell, matching the scope of the
red excluded-row rule.

**Rationale:** The former PortfolioVisualizer-oriented order helped with early
cross-tool verification but forced repeated column hiding when copying results
into model INI files. The workflow order optimizes the established day-to-day
task while preserving every column, value, and format. Restricting the
benchmark highlight to Status keeps the role visible without shading unrelated
identity cells or interacting with the red Start/End Date shortfall marker.

There is no prior decision entry to supersede; the former PV-parity ordering
was an implementation choice rather than a recorded architectural decision.

Spec: `docs/specs/2026-08-03-mod-125-reorder-run-summary-fields.md`. Refs #125.

## [2026-08-02] CPI as a live FRED chain (SA over NSA), retiring the CUSTOM artifact

**Decision:** CPI is now sourced live from FRED as a normal backfill chain,
`FRED|CPIAUCSL` (seasonally adjusted, 1947+) primary over `FRED|CPIAUCNS` (NSA,
1913-1946) backfill, replacing the bespoke `utilities/generate_cpi.py` and
`custom_data/CPI.csv` (`CUSTOM|CPI`), both deleted. `FredApiSource` passes the
published CPI index levels directly to `adj_close`, with no rate conversion, and
reports monthly frequency for both series. A live FRED empty response fails fast
with `ValueError`, distinct from file-backed `FileNotFoundError` degradation.

**Rationale:** The committed artifact required a manual monthly refresh after each
BLS release and used NSA data while PortfolioVisualizer uses SA. FRED removes the
refresh burden and moves modern real metrics onto SA. SA reaches only 1947, so the
NSA tail supplies 1913-1946 history. This reverses issue #121's original
single-methodology, no-NSA/SA-splice lock with owner approval. Because CPI is
consumed as period returns, every window beginning after the splice boundary is
pure SA. The single Dec-1946 to Jan-1947 boundary carries the NSA month-over-month
return, an acceptable cost for the additional deep history.

The chain lives inline in `defaults.ini`, not in `backfills.ini` or
`AssetBackfills.xlsx`. CPI is a reference series with a fixed FRED head rather than
a tradeable universe asset, and the backfill registry stores only a chain tail
while taking the primary source from the consuming token. Inline configuration
keeps the full chain together without a workbook dependency.

**Rejected:** a backfill-registry entry; retaining `generate_cpi.py` as an SA floor
generator; preserving the synthetic `CPI` column label through a FRED alias; and a
`:VALID_FROM` freeze against seasonal-factor revisions. The change is contained to
the market-data source layer, `defaults.ini`, and a `contracts.py` default value.
There is no schema, analytics-logic, presentation, or registry change. It is
independent of #122.

**Supersedes:** the `[2026-07-30]` "Inflation awareness is reference context, not a
mode" decision only as it concerns the former default `CUSTOM|CPI` artifact. The
default is no longer `CUSTOM|CPI`; CPI is no longer baked into committed
`custom_data/CPI.csv`; and the default now requires a FRED key and network access.
The new default is `FRED|CPIAUCSL>FRED|CPIAUCNS`, and an empty live response is
fail-fast.

The "inflation-only missing file is nonfatal" contract is not removed. It still
applies to an explicit file-backed `CUSTOM` inflation ticker. The
`market_data.py` `FileNotFoundError` degradation path is unchanged. Every model
still carries a concrete `inflation_ticker` fetched through the ordinary
single-ticker path into `PriceData`; CPI still does not use the `RISKFREE` token,
enter Simulation, or transform nominal results; Analytics still Fisher-deflates to
Real End Balance and Real CAGR and precomputes calendar-year inflation; inflation
remains exempt from execution-frequency compatibility; and coverage still derives
from genuine native `observation_bounds`.

## [2026-08-02] Inflation coverage uses a monthly grid and bounded endpoint ratio

**Decision:** Real metrics and the annual `Inflation` column are computed on a
monthly CPI grid independent of `trading_frequency`. Real scalars use the
telescoping endpoint ratio `real_growth = nominal_growth / cpi_growth`. Coverage is
classified in calendar-month space from native CPI observation bounds against the
normalized simulated window. When the run extends one CPI month past the last
published observation, real figures use CPI through that last published month and
the publication lag logs at INFO. At two or more months stale, or with absent,
leading, or interior-gap coverage, real scalars are `NaN` and the condition logs at
WARNING. Missing months are excluded, never imputed.

**Rationale:** CPI is natively monthly, while model periods may be daily, weekly,
monthly, or quarterly and may use start or end labels. Decoupling CPI from the
trading grid prevents quarter dropping, weekly-anchor errors, and frequency-driven
coverage severity. The one-month bound matches the normal publication lag without
allowing an indefinitely stale real figure. Monthly models retain the existing
Fisher-deflated values exactly.

**Scope:** Analytics behavior plus existing `MetricsResult` field documentation;
no schema, Presentation, or Market Data change. Independent of #121.

Spec: `docs/specs/2026-08-02-fix-122-inflation-coverage-window.md`. Refs #122.

## [2026-08-01] Length EV enumerates canonical LBP combinations

**Decision:** Model-level `lbp_lengths=EV([glob] [glob] ...)` treats each
whitespace-separated integer glob as one positional slot. Each pool is
deduplicated and sorted ascending before its Cartesian product is filtered to
strictly-increasing tuples. A single group and differing ranges are supported;
there is no variant-count cap. Length EV is rejected on every other numeric
field, cannot be reversed, and fails loudly for malformed syntax or an empty
filtered result.

**Rationale:** Strictly-increasing tuples provide one canonical short-to-long
representation of each usable length combination, dropping duplicate and
reversed configurations while preserving positional glob semantics. Strict
field-aware parsing prevents malformed EV syntax from silently falling through
to the ordinary numeric glob product.

**Extends:** The `[2026-07-31] Strict ticker sweep grammar and explicit ticker
EV powersets` rationale that `EV` is intentionally overloaded by field. There
are now three forms: ticker-list pools enumerate non-empty unordered subsets,
model-level length globs enumerate strictly-increasing positional products, and
model-level weight steps enumerate ordered simplex distributions. That earlier
entry remains unchanged.

Spec: `docs/specs/2026-08-01-feat-118-lbp-lengths-ev.md`. Refs #118.

## [2026-08-01] Weight EV preserves LBP arity

**Decision:** Model-level `lbp_weights=EV(x)` enumerates only ordered
strictly-positive distributions of 100. Every slot receives at least one step,
so no lookback period drops out during a fixed-arity sweep. When the model has
more slots than the step can fill (`arity * step > 100`), enumeration fails
with an actionable error instead of expanding to zero runs.

**Rationale:** A zero-weight slot turns an arity-N model into a lower-arity
model and duplicates configurations available from a smaller set of lookback
periods. Positive-only enumeration preserves the arity being tested. The
result set remains reversal-closed: reversing any positive on-grid
distribution produces another distribution already in the set, so `-EV(x)`
remains redundant and rejected.

**Supersedes:** The "ordered non-negative distribution of 100" rule and the
"EV includes zero-weight corners" clause in `[2026-07-28] LBP weight symbols
and EV enumeration in CLI overrides`. That historical entry remains unchanged.

Spec: `docs/specs/2026-08-01-fix-117-ev-weights-no-zero.md`. Refs #117.

## [2026-07-31] Workbook "written -> path" confirmations demoted to INFO

**Decision:** The per-workbook "Presentation/Summary/Debug Excel written -> path"
confirmations move from `print()` (shown at every tier) to `logger.info`, so they
are hidden at the quiet WARNING default and appear only at `--info` / `--debug`.
The redundant paired "render()/write_batch_summary() complete -> path" INFO logs
are removed, leaving a single INFO confirmation per workbook. The batch
"N workbook(s) written ... not auto-opened" note stays `print()` (product output).

**Rationale:** Auto-open (same-day entry below) makes the workbook appear in the
OS viewer, so the printed path is a redundant confirmation of something the user
now sees directly. For suppressed batch runs the always-on "N workbook(s) written"
note already reports the outcome. Quiet default runs are cleaner as a result.

**Supersedes:** The `docs/specs/2026-07-20-refactor-log-levels.md` classification
(that spec's section 2.2 / 3.4 and the "product print" table) which listed the
"...Excel written -> path" confirmations as always-on product output. That
decision predates auto-open; with the file now opening on its own, the
confirmations are diagnostics, not product. The heartbeat, Run Summary, dry-run
report, and per-run error one-liner remain product `print()` as before.

## [2026-07-31] CLI Excel output auto-opens with an expansion gate

**Decision:** Excel files requested through the CLI open in the operating
system's default application after the run loop completes. Per-model results
and debug workbooks open only when every positional target maps one-to-one to a
model. `--all`, `--sweep`, whole-file `.ini` targets, and ambiguous bare names
suppress per-model opening and print the number of unique workbooks written.
The single batch summary always opens on the CLI and opens after per-model
workbooks so it is the final launch.

Opening is best-effort: launcher failures log a warning and never fail the run.
Duplicate written paths are removed while preserving write order. At the
Orchestrator API boundary, `open_per_model` and `open_summary` both default to
false so programmatic Excel output retains its existing no-GUI behavior.

**Rationale:** An explicit CLI Excel flag means the user wants to inspect the
result immediately, while expansion-shaped commands must not unexpectedly
open many windows. The summary is always one workbook, so it is safe and useful
to open for every CLI invocation shape. API opt-in keeps automation and tests
free of desktop side effects.

**Rejected:** A separate opt-in flag and a `--no-open` opt-out were rejected;
the target-expansion gate is the only CLI guard.

Spec: `docs/specs/2026-07-31-feat-111-auto-open-excel.md`.
Refs #111.

## [2026-07-31] Ticker sweeps use brace variants and explicit-pool EV

**Decision:** Ticker fields no longer accept bare space-separated `--sweep`
values. Ticker-list fields use brace sets whose comma-separated elements are
variants and whose whitespace-separated tokens form one multi-ticker universe.
Single-ticker fields use the same braces but require exactly one token per
element. A blank element is allowed only for `possession_tickers`, where `[]`
preserves the established downstream inheritance from `offensive_tickers`; all
other blanks and sets with no non-blank element fail at parse time.

Ticker-list `EV(SPY VEU VTI)` enumerates every non-empty unordered subset of
its explicit, deduplicated pool in stable combination order. It cannot be
reversed and has no subset bounds or variant-count cap. Ticker parsing and
normalization dispatch by field name, so a leading blank variant remains a
variant rather than being mistaken for an empty numeric product.

**Rationale:** Brace variants make multi-ticker universes and the intentional
derived-possession case expressible without overloading whitespace as both a
variant and universe separator. Field-name dispatch keeps these already
enumerated ticker values separate from numeric Cartesian products and weight
symbols.

The `EV` token is intentionally overloaded by field: ticker-list EV carries an
explicit unordered pool and expands immediately, while model-level
`lbp_weights=EV(x)` carries an integer simplex step, depends on model LBP arity,
and enumerates ordered positional weights. The existing weight step whitelist
and `lbp_lengths` coupling guard therefore remain weights-only.

**Supersedes:** The bare space-separated ticker sweep grammar recorded in
`docs/specs/2026-04-29-feat-ticker-sweep.md`. That historical spec remains
unchanged.

Spec: `docs/specs/2026-07-31-feat-114-ticker-sweep-braces-ev.md`.
Closes #114.

## [2026-07-30] sync_assets source defaults come only from configured INI

**Decision:** `utilities/sync_assets.py` resolves the source for a bare ticker
only from its section, its file-local `[DEFAULT]`, or the global
`configs/defaults.ini` baseline. It has no code-level source fallback. A bare
ticker whose source is missing or blank at every effective tier raises
`SyncAssetsError` when the token is parsed. Explicitly sourced tokens remain
valid without a default source, so the check is lazy rather than per-section.

**Rationale:** The utility's hard-coded `"YF"` fallback duplicated and
contradicted the configured `Tiingo` baseline. Failing when a bare ticker
actually needs an unresolved default keeps `defaults.ini` authoritative
without rejecting fully sourced mappings or tickerless `[DEFAULT]` blocks.

**Supersedes:** The ModelStore defaults decision below recorded that the
separate utility was unchanged and tracked by #107. This addendum completes
that follow-up without altering the historical entry.

Spec: `docs/specs/2026-07-30-fix-107-sync-assets-source-single-source.md`.
Refs #107.

## [2026-07-30] Foreign-row fills stop at native observed edges

**Decision:** `_ffill_foreign_rows` fills only foreign rows between a ticker's
first and last non-NaN native observations. Pre-join native indices determine
whether a row is foreign; a separate, non-validity-filtered `dropna()` span
determines whether that foreign row is interior. Native present-but-NaN rows
remain untouched, and tickers with no non-NaN native observation fill nothing.
The same rule applies to price and backfill-provenance frames; null provenance
does not itself count as evidence of a backfill.

`valid_from` and `valid_to` remain exclusively availability rules rather than
fill-span bounds. This keeps foreign rows between native observations
continuous for coverage checking while still making them ineligible outside
the configured validity window.

**Rationale:** The selective-fill assumption recorded inline by commit
`409b59e` was incomplete: filling every foreign row also fabricated stale
leading/trailing price tails before availability and coverage were captured.
Bounding by the raw native index still failed when a trailing native row was
present but NaN; bounding by validity-filtered observation bounds instead
could turn an intentional out-of-validity span into a fatal internal coverage
gap. The non-NaN, non-validity-filtered native span avoids both failures.

A stale ticker always produces an unavailable tail and a per-ticker coverage
flag. Simulation shortens `effective_end` and decorates the summary only when
the entire traded universe is dark; a stale member of an otherwise-live
universe remains flag-only, preserving the existing effective-window contract.

Spec: `docs/specs/2026-07-30-fix-106-ffill-foreign-trailing.md`.
Refs #106.

## [2026-07-30] ModelStore shared defaults come only from configured INI

**Decision:** During INI hydration, `source`, `trading_frequency`,
`num_assets`, `start_balance`, `risk_free_ticker`, `benchmark_ticker`,
`inflation_ticker`, and `timestamp_format` must resolve through the model
section, its file-local `[DEFAULT]`, or the configured global `defaults.ini`.
ModelStore has no code-level fallback literals for these shared defaults. A
missing or empty effective value raises `ModelError` naming the key and the
configured defaults path. A non-empty load-time source override still takes
precedence, while an empty override retains the source-specific error.

**Rationale:** The fallback literals duplicated values already owned by
`defaults.ini`, and three copies had drifted: source `YF` versus `Tiingo`,
start balance `10000` versus `1000`, and benchmark `YF|SPY` versus bare `SPY`.
Failing at hydration keeps the three-tier INI cascade authoritative and makes
an incomplete custom configuration diagnosable instead of silently changing
model behavior.

**Supersedes:** Earlier descriptions of code-level ModelStore defaults are
historical. Current shared defaults come from the configured INI cascade.
Programmatic `Model` defaults and the separate `sync_assets.py` utility are
unchanged; the utility's mirrored source fallback is tracked in #107.

Spec: `docs/specs/2026-07-30-fix-105-model-store-defaults-single-source.md`.
Refs #105.

## [2026-07-30] Inflation awareness is reference context, not a mode

**Decision:** Every model carries a concrete `inflation_ticker`, defaulting to
`CUSTOM|CPI`. CPI is always fetched through the ordinary single-ticker path and
flows through `PriceData` to Analytics. It does not use the source-conditional
`RISKFREE` token, enter Simulation, or transform nominal model results.

Analytics Fisher-deflates model and benchmark period returns to produce only
Real End Balance and Real CAGR, and precomputes calendar-year inflation for the
Annual Returns tables. This concentrates useful purchasing-power context
without proliferating real variants of every metric or introducing a global
real/nominal mode.

CPIAUCNS is baked into committed `custom_data/CPI.csv` rather than fetched live:
every model needs it, but historical backtests do not need network freshness or
a mandatory FRED key. The artifact is baseline-seeded and tested as a complete
monthly range. Its generator carries a missing source observation month forward
before calculating returns, preserving the next observed CPI endpoint.

Inflation is exempt from execution-frequency compatibility and ordinary
`_check_coverage` only when it has no independent execution/reference role.
Leading/trailing CPI coverage comes from genuine native
`PriceData.observation_bounds`, never the forward-filled matrix. A shortfall or
inflation-only missing file is nonfatal: nominal metrics remain intact, annual
uncovered years are `NaN`, and the full-window real pair is gated to `NaN`.
The fetch window reaches at least one month before `start_date` so daily/weekly
mid-month starts include the prior CPI observation.

Spec: `docs/specs/2026-07-29-feat-101-inflation-awareness.md`. Closes #101.

## [2026-07-30] Per-universe INI LBP definitions seed from the default

**Decision:** Any non-empty per-universe LBP field in an effective INI section
materializes that universe's config. When a model-level default exists, the
universe seeds from it and replaces only the supplied lengths, units, weights,
or weighting. Weight symbols resolve against the effective post-seed lengths
and units. The completed config must retain matching list counts and weights
that sum to 100; a mismatch raises rather than substituting generic values.

INI hydration and CLI override application share one neutral Model Store-owned
seed, symbol-resolution, replacement, and validation core. ConfigParser parsing
and caller-specific error messages remain in their respective callers. Models
without a default still require per-universe lengths and retain the existing
monthly-unit, equal-weight, and `PERF` defaults.

**Rationale:** This extends rule 2 of the 2026-07-28 "LBP CLI override bridge"
to INI hydration and prevents the two configuration paths from drifting.
Triggering on any effective field also replaces the prior silent drop of
per-universe units, weights, or weighting when lengths were absent.

Spec: `docs/specs/2026-07-29-feat-102-lbp-ini-seed-from-default.md`. Closes #102.

## [2026-07-29] Model source overrides resolve at load time

**Decision:** The model-level `source` field is a first-class `--set` and
`--sweep` override. It is the one `RunSpec` override consumed during
`ModelStore.load()` rather than after hydration because it supplies the default
source used to resolve ticker contracts. Every bare traded, universe,
benchmark, risk-free, and recursive backfill token follows the effective
source. Explicit `SOURCE|` nodes remain pinned.

Source sweeps use a strict brace-only scalar grammar such as
`source={TIINGO,PV}`. CLI ticker overrides remain bare and inherit the effective
model source. `Model.tickers` participates in the same override resolution as
the three TAA universe fields.

**Rationale:** Fetching and cache selection route through
`TickerConfig.source`, which is fixed during Model Store hydration. Applying
`source` afterward changed only the summary label and silently fetched from
the original source. Load-time injection keeps all resolution in Model Store
and leaves downstream contracts unchanged.

**Partially supersedes:** The decision recorded in
`docs/specs/2026-04-29-fix-set-ticker-coercion.md` said that source was not
CLI-overridable and the INI was its only declaration point. That restriction
is reversed for the model-level field. The same decision's prohibition on
`SOURCE|` prefixes in CLI ticker tokens remains in force.

Spec: `docs/specs/2026-07-29-fix-97-source-override.md`. Closes #97.

## [2026-07-28] Reversed LBP weight symbols

**Decision:** A single leading `-` reverses the final integer list produced by
any LBP weight symbol. The resolver completes normalization, round-half-up,
and final-slot remainder assignment before reversing. For three slots, `-EQ`
therefore resolves to `[34, 33, 33]`, the reverse of `[33, 33, 34]`.

`-KW` reverses the existing inverse-lookback magnitudes rather than introducing
a proportional-to-length formula. With lengths `[1, 3, 6]`, it resolves to
`[11, 22, 67]`. EV already enumerates the full ordered simplex, so `-EV(x)` is
rejected rather than enumerated.

**Rationale:** One resolver rule exposes the long-tilted mirror of every named
shape through INI hydration, `--set`, symbol-set sweeps, and apply-time
resolution without changing `Model`, `RunSpec`, or `LbpConfig`.

Spec: `docs/specs/2026-07-28-feat-93-reversed-weight-symbols.md`. Closes #93.

## [2026-07-28] LBP weight symbols and EV enumeration in CLI overrides

**Decision:** All four flat LBP weight aliases accept one case-insensitive
`EQ`, `EX`, `LL`, `LS`, or `KW` symbol through `--set` and all-symbol brace
sets through `--sweep`. The Orchestrator resolves each symbol with the Model
Store resolver after the run's effective lengths and units are known. The
nested `LbpConfig`, `Model`, and `RunSpec` contracts remain unchanged.

Model-level `lbp_weights=EV(x)` enumerates every ordered non-negative
distribution of 100 over the loaded model's default LBP length count. The
allowed steps are `{5, 10, 20, 25}`, exactly the divisors of 100 from 5
through 25; 15 is excluded because it cannot sum exactly to 100. EV includes
zero-weight corners, cannot combine with a model-level `lbp_lengths` override,
and is not available for per-universe aliases. There is intentionally no
variant-count cap.

**Rationale:** Apply-time resolution lets a symbol share a run with length or
unit overrides without duplicating resolver logic or changing typed
contracts. EV needs the model's unmodified default length count before
RunSpecs can be expanded, so the CLI loads only EV-targeted models during run
spec construction and guards against changing that coupled count.

**Supersedes:** This completes the CLI work deferred by "Computed LBP weight
symbols during INI hydration" and replaces rule 4 of "LBP CLI override bridge."
Explicit integer weights and the existing numeric and ticker sweep grammars
remain unchanged.

Spec: `docs/specs/2026-07-28-feat-5-lbp-weight-sweep-tokens.md`.

## [2026-07-28] Computed LBP weight symbols during INI hydration

**Decision:** INI `lbp_weights` values may use the case-insensitive symbols
`EQ`, `EX`, `LL`, `LS`, and `KW`. ModelStore computes each distribution from
its formula and resolves it to a concrete integer list before normal LBP
validation. These formulas replace the legacy hand-tuned lookup tables.

The first weights use explicit round-half-up and the last period absorbs the
remainder so every distribution sums to exactly 100. `KW` is proportional to
inverse lookback length in months; daily lengths use 21 trading days per
month. The 21-day constant is duplicated inside ModelStore to preserve the
layer boundary rather than importing from the Indicator layer.

**Rationale:** Named symbols make common weighting schemes concise while
leaving `LbpConfig` and all downstream layers unchanged. Computing from
formulas supports any sensible lookback count without maintaining tables.

**Deferred:** Symbols are INI-only. The flat LBP CLI override bridge shipped
in PR #88 remains integer-only and does not invoke the resolver. Wiring
symbols into `--set` and `--sweep`, adding sweep tokens, and implementing
`EV(x)` remain deferred to issue #5 part (b).

Spec: `docs/specs/2026-07-28-feat-lbp-weight-symbols.md`.

## [2026-07-28] Excel output flags use an `excel-*` prefix

**Decision:** The three Excel output flags are now `--excel-dump`,
`--excel-results`, and `--excel-summary`. Their matching CLI and Orchestrator
identifiers use `excel_dump`, `excel_results`, and `excel_summary`.

**Rationale:** A shared `excel-*` prefix groups the related outputs in help and
tab completion. `--excel-results` also mirrors the per-model workbook's
`{model}_Results_{timestamp}.xlsx` filename. The application makes a clean
break with no deprecated aliases because this is an internal, single-user CLI.

**Supersedes:** Earlier entries retain their historical flag names and remain
unchanged; this entry records the current naming convention.

## [2026-07-28] LBP CLI override bridge

**Decision:** The twelve flat LBP `--set` aliases for lengths, units, and
weights project onto the four optional `TaaConfig` LBP slots. The existing
integer sweep grammar supports the lengths and weights aliases; string-valued
unit sweeps remain out of scope.

Five rules govern the bridge:

1. Rebuilt configs are strict: counts must match and weights must sum to 100.
   Missing values are not auto-filled.
2. An unset per-universe target seeds from the effective default. A default
   changed in the same batch is rebuilt first and becomes that seed.
3. LBP overrides fail for non-TAA models and for a missing targeted default.
4. Weight overrides accept integer lists only. Symbol resolution remains
   deferred to #5.
5. `warmup_periods` is rederived from the rebuilt TAA config. Mixing an LBP
   override with an explicit warmup override is rejected.

**Rationale:** Model-config unification moved LBP state off the flat `Model`,
but CLI override plumbing still validated and replaced only flat fields. The
bridge restores the advertised runtime surface while preserving Model Store
validation and the derived warmup invariant.

**Deferred:** INI hydration does not seed a partial per-universe LBP definition
from the default. That shorthand is useful but is separate from the CLI bridge.

Spec: `docs/specs/2026-07-28-fix-lbp-cli-overrides.md`.

## [2026-07-27] Top-level `.tassall_cache/` root

**Decision:** The default disk-cache root moves out from beneath `data/` to the
top-level `.tassall_cache/`. The cache remains configurable through
`tassall.toml`, and its `{SOURCE_KEY}/{ticker}.csv` subdirectory structure is
unchanged. Existing caches are not migrated; they are regenerable and will be
refetched into the new root on demand.

**Rationale:** Ephemeral fetched data is a separate concern from private input
data. Giving the cache its own dot-prefixed root makes that distinction clear
while `data/` continues to hold private inputs pending their relocation under
#70 and `custom_data/` holds tracked custom inputs.

**Supersedes:** This replaces only the former root-path portion of the earlier
"Short registry keys — YF, FRED, PV" decision; the stable short keys and
per-source layout remain in force. It also supersedes the cache portion of the
earlier "data/ entirely gitignored — both cache and custom" decision. `data/`
itself remains fully gitignored until #70.

## [2026-07-26] RISKFREE inherits the risk-free ticker's full backfill chain

The 2026-07-22 RISKFREE-indirection entry mapped TIINGO/YF to
BIL>FRED|DTB3 (not BIL's registry chain BIL>FRED|DTB3>LZP|BIL) on purpose,
to keep the default risk-free usable without the gitignored LZP data. We are
reversing that: riskfree.ini now maps TIINGO/YF to the bare ticker BIL (and PV
stays CASHX), letting the RISKFREE token fall through to the BackfillRegistry
and pick up the full chain, identical to an explicit risk_free_ticker: BIL.
Rationale: (1) after the ETF-primary backfill migration nearly every default
chain already ends in an LZP|<ticker> tail, so the risk-free carve-out no longer
buys meaningful protection for LZP-less users and was inconsistent; (2) it
removes a second source of truth for BIL's chain: the riskfree.ini value had
drifted from backfills.ini, causing a real defect where RISKFREE models
starting at the FRED|DTB3 boundary (1954-01) failed with a spurious
rf-alignment NaN; (3) it matches the intended semantics of the magic word:
the bare risk-free ticker named in riskfree.ini, resolved like any other
ticker. The private-data split is handled separately by #70.

## [2026-07-22] Source-conditional risk-free indirection (`RISKFREE`)

**Decision:** INI-loaded models now default `risk_free_ticker` to the logical
`RISKFREE` token. ModelStore resolves it by model source before normal ticker
parsing: PV maps to `CASHX`, while TIINGO and YF map to
`BIL>FRED|DTB3`. A built-in map works without a support file, and optional
`configs/riskfree.ini` entries can override or extend it. The programmatic
`Model` dataclass default remains concrete `FRED|DTB3` because dataclass
construction has no model-source context.

**Rationale:** The risk-free intent is source-dependent, so a normal backfill
registry cannot express it. Resolving in ModelStore keeps every downstream
contract concrete and unchanged. TIINGO/YF use an inline DTB3 tail instead of
BIL's registered LZP tail to avoid adding a gitignored LZP-data dependency to
every default model. This supersedes the 2026-05-01 choice of FRED DTB3 as the
INI default without editing that historical entry.

**CASH naming:** The private PV money-market series is renamed from `CASH` to
`CASHX`; committed PV risk-free pins and defensive holdings migrate with it.
The freed `CASH` name now denotes a tracked `CUSTOM|CASH` literal 0% asset,
kept alongside CHECKING. The HB-Permanent portfolio's former bare `CASH`
holding was also corrected to `BIL`: under the default Tiingo source it had
resolved to Pathward Financial equity rather than a cash asset. This concrete
collision is why ambiguous bare cash names must be explicit.

## [2026-07-22] CHECKING and CD cash-like assets; empty-allocation Excel fix

### CHECKING (0%) and CD (12-month) as `CUSTOM` assets
**Decision:** Added `[CHECKING]` (constant 0% via all-zero
`custom_data/CHECKING.csv`) and `[CD]` (`custom_data/CD.csv` = FDIC `CD12NRNJ` →
`NDR12MCD` plus an editorial pre-2009 tail), both `ASSET` models on the `CUSTOM`
loader landed with SAVINGS. Completes the opportunity-cost trio — CD 6.7× >
savings 2.8× > checking 1.0× flat (1980→2026).
**Rationale:** Direct reuse of the SAVINGS pattern; no new mechanism. Same
editorial-pre-2009 disclosure applies to CD.

### Empty-allocation Excel table padded (fix)
**Decision:** `_write_allocation_table` pads its xlsxwriter table to
`max(len(alloc_df), 1)` rows.
**Rationale:** Single-asset `ASSET` models have no allocation breakdown, so the
table had zero data rows and xlsxwriter warned "Must have at least one data row"
on every `--generate-excel` — pre-existing, affecting all `ASSET` models (VFINX
included), not just the new cash-like ones. Mirrors the existing pad on the
batch-summary table. Added the first full-`render()` regression test; prior Excel
tests only exercised the `build_*` helper functions, which is why this slipped through.

## [2026-07-22] SAVINGS cash-like asset via a tracked `CUSTOM` return-series source

### `CUSTOM` source + `custom_data/` tracked root
**Decision:** Added a `CUSTOM` market-data source (`CustomSource`) that loads
committed `custom_data/{ticker}.csv` files of per-period returns (`date,return`)
and synthesizes `adj_close` via `cumprod(1 + return)` — the PV/LZP technique in
CSV form. `custom_data/` is a new tracked top-level root (configurable via
`custom_data_dir`, mirroring `pv_dir`/`lzp_dir`), so CUSTOM-backed models run on
a clean checkout. First consumer: `[SAVINGS]` (`ticker: CUSTOM|SAVINGS`), an
`ASSET` buy-and-hold of the FDIC national savings rate.
**Rationale:** SAVINGS demonstrates the opportunity cost of parking cash. Its
data is public/editorial (not proprietary like PV/LZP), so it belongs in the
repo, not under gitignored `data/`. A tiny CSV loader is the simplest home.
**Rejected — a live FRED backfill chain** (`FRED|SNDR > FRED|SAVNRNJ > …`): the
FDIC series `SNDR` (2021-04+) and `SAVNRNJ` (2009-2021) do **not** overlap, and
`splice()` needs an overlapping date to anchor levels, so index-level splicing
produced a large discontinuity. The full history (editorial pre-2009 + SAVNRNJ +
SNDR) is instead baked once into the static CSV as a single continuous return
series — no splice, no overlap problem. Freshness is irrelevant for a ~0% cash
line, so the loss of live updates (refresh = re-run the one-time generator) is
an acceptable trade for the large drop in complexity.

### `frequency_for(ticker)` per-ticker frequency hook
**Decision:** Added `BaseSource.frequency_for(ticker)` (defaulting to
`source_frequency`); `MarketData._build_source_frequencies` now calls it instead
of reading the class attribute. `CustomSource` overrides it to infer monthly vs
daily from each file's median date spacing.
**Rationale:** `CUSTOM` serves files of mixed frequency, so a single class-level
`source_frequency` cannot describe it; the compat guard needs the true per-ticker
value. Backward-compatible — every other adapter inherits the default.

## [2026-07-22] Quieter default logging for expected data gaps

### NaN-fill message moved to DEBUG; `⚠` dropped from DATA GAP
**Decision:** Updates "[...] NaN period returns in live window treated as
0.0". The per-model `_compute_period_returns` NaN-fill message is now logged
at **DEBUG** (not WARNING); the fill behavior itself is unchanged (still 0.0,
hold-at-prior). The user-facing signal remains the orchestrator `DATA GAP`
WARNING plus the Run Summary `*` / yellow date-cells. The `⚠` emoji is
removed from the DATA GAP messages.
**Rationale:** The NaN-fill line was a technical, redundant restatement — from
the Simulation layer — of the same gap the `DATA GAP` WARNING already reports,
and in `tassall --all` it was pure noise. Moving it to DEBUG keeps "surface,
don't mask" intact (the gap is still surfaced) while cleaning the default
output. The `⚠` was redundant with the WARNING level label and a
`UnicodeEncodeError` risk in non-UTF-8 log sinks.
**Kept:** the `[Model]` prefix on orchestrator logs — log records must be
self-describing (single-model runs and log files have no `[x/y]` header).

### Simulation window echoes → DEBUG; LZP sheet list off the error message
**Decision (follow-up, #65):** Two more Simulation-layer restatements move to
**DEBUG** — `_clip_dead_periods: dropped N leading / N trailing …` and
`Effective window starts/ends … — later/earlier than requested …`. The
`LazyPortfolioETF: no sheet found …` error message drops its trailing
`Available sheets: [...]` list; the sheet list is now logged separately at
**DEBUG** in the source, before the exception is raised.
**Rationale:** Same principle as above — for a single-asset (`ASSET`) model
the two window echoes are a Simulation-layer duplicate of the orchestrator
`DATA GAP` WARNING (identical wording), and the aggregate truncation they
describe is still surfaced by the per-asset DATA GAP lines plus the Run
Summary `*` / yellow date-cells. The LZP sheet list rode the exception string
onto three output sinks (per-model line, Run Summary, Excel error cell);
moving it to DEBUG keeps the error actionable (ticker + file) without dumping
~30 sheet names three times.
**Kept:** the orchestrator `DATA GAP` WARNING as the single user-facing gap
signal; the `start_shortfall` / `end_shortfall` result flags (data, unchanged);
the file path in the LZP error message.

## [2026-07-22] Strict Type Checking Across src/ (except excel.py)

### mypy `strict = true`, one deferred exception
**Decision:** Supersedes the lenient baseline of "[2026-07-21] Gradual Static
Type Checking with mypy". mypy now runs with `strict = true` over all of
`src/`, with a single `ignore_errors` exception for the presentation Excel
writer (`presentation.excel` — 119 strict errors, deferred as the ratchet
tail; tracked in #62). New code is strict-by-default.
**How the ~40 strict errors were resolved:** missing annotations and generic
parameters added; pandas `Any`-returns wrapped (`float(...)`,
`cast(date, ...)`); and `X | None` accesses guarded with `assert ... is not
None` where a strategy/flow invariant guarantees non-None (TAA models always
carry `taa_config`; PORTFOLIO models always carry `portfolio_config`; the
unified benchmark frames are populated before Analytics runs). All 1153
tests still pass — the guards codify invariants, they do not change behavior.
**Rejected:** Grinding `excel.py` to strict now (119 errors in the
lowest-value, highest-effort layer — not worth it yet); `utilities/` remains
out of scope (`src/` first).

**Implementation addendum (2026-07-22, #62):** The deferred Excel tail is now
complete. `presentation.excel` has full strict annotations, its
`ignore_errors` override has been removed, and `mypy src/` is strict-clean
with no module exceptions. `utilities/` remains outside the CI type-check
scope.

## [2026-07-21] Locked Dependencies via a Compiled requirements.txt

### Pin the runtime tree; keep abstract `>=` floors in pyproject
**Decision:** The runtime dependency tree is pinned in a committed root
`requirements.txt`, compiled from `pyproject.toml` with
`uv pip compile pyproject.toml -o requirements.txt`. The abstract `>=` floors
stay in `[project.dependencies]` as the compatible-range spec; the lockfile
records concrete resolved versions. Version pins only — no `--generate-hashes`
for now. CI installs against the lock: the runtime gates (tests, typecheck)
use `pip install -c requirements.txt ...`, and the audit gate runs
`pip-audit -r requirements.txt` — now **blocking**.
**Rationale:** TASSALL is an application, so reproducible installs matter.
Pinning (a) makes the pip-audit gate deterministic and lets it become
blocking — a fresh resolve already pulls the fixed transitives
(curl-cffi/requests/urllib3/idna/soupsieve), so the audit is clean; (b)
insulates the hardcoded golden-value PV tests from silent numpy/pandas
drift; and (c) gives Dependabot's pip ecosystem concrete versions to bump.
`uv` compiles the lock (fast, ruff-family) while CI and local dev stay on
plain pip — no full uv-workflow adoption.
**Rejected:** Full `uv` adoption (`uv.lock` + `uv sync`) — larger CI/local/doc
change than #63 needs; hashes — Windows/editable-install friction for now, an
easy future tightening. Dev tools (ruff/mypy/xenon/pytest) stay pinned
per-workflow, not in this lock.

## [2026-07-21] Gradual Static Type Checking with mypy

### mypy gate over src/, adopted one layer at a time
**Decision:** mypy is the project's type checker, configured in `[tool.mypy]`
in `pyproject.toml` (`python_version = 3.12`, `ignore_missing_imports = true`
for the unstubbed market-data libraries). A CI gate
(`.github/workflows/typecheck.yml`) runs `mypy src/` on every PR into `main`
and push to `main`. Adoption is **gradual**: mypy's default checks apply to
all of `src/` except a short list of not-yet-clean modules excluded via an
`ignore_errors` override. The ratchet is to remove a module from that list,
fix its errors, and later tighten it to strict — one layer at a time,
mirroring how the complexity gate landed and was then ratcheted.
**Rationale:** Static typing has high payoff for a numeric pipeline (contract
and `None`-handling bugs the tests can miss), but making the whole codebase
strict-clean in one pass is a large effort. A green lenient baseline lands
the gate immediately and lets the codebase tighten incrementally without a
big-bang PR.
**Rejected:** Big-bang strict-everywhere adoption (too large; blocks the gate
on a huge diff); astral's `ty` (fast and ruff-family but pre-1.0, config
still shifting). Tests/utilities are out of scope for now — `src/` first.
**Excluded at baseline (the ratchet TODO):** `allocation.allocation`,
`signals.signals`, `analytics.analytics`, `strategies.buy_and_hold`,
`presentation.excel`.

## [2026-07-21] Ruff as Linter and Formatter

### ruff format owns line width; the linter enforces E,F,I and ignores E501
**Decision:** ruff is the project's single lint-and-format tool, configured in
`[tool.ruff]` in `pyproject.toml` at `line-length = 88`. The linter selects
`E, F, I` (pycodestyle errors, Pyflakes, import sorting) and **ignores `E501`
(line-too-long)** because `ruff format` already governs line width. There are
no per-file rule exemptions — the same rules apply to `src/`, `tests/`, and
`utilities/`. Both `ruff format --check` and `ruff check` run as a CI gate
(`.github/workflows/lint.yml`) on every PR into `main` and push to `main`.
**Rationale:** Pairing the formatter with the linter and disabling `E501` is
ruff's own recommended setup: the formatter wraps code deterministically, and
leaving `E501` on would only nag about strings/comments/URLs it deliberately
cannot break. `E, F, I` is a conservative, high-signal starter set. Adopting
`ruff format` closed the separate black/PEP-8 chore (#23) as not-planned —
ruff owns formatting.
**Rejected:** Enforcing `E501` (would require hand-wrapping ~640 lines or
fighting the formatter); per-file test exemptions (the test-tree violations
resolved cleanly — a redundant fixture import, unused locals, pandas-safe
comparison rewrites — so uniform rules cost nothing).

## [2026-07-21] Application-Level Operational Config

### Root tassall.toml is distinct from model INIs
**Decision:** Non-secret application-operation values live in committed root
`tassall.toml` using TOML. Model definitions remain in `configs/*.ini`; API
keys remain environment-only. `AppConfig` is an immutable contract in
`contracts.py`, while the loader lives in `config.py`.
**Rationale:** Paths, cache policy, and default logging describe how the
application operates, not what a model backtests. TOML provides typed values
and a visible dialect boundary from model INIs without a new dependency.

### Load once at the CLI edge and inject inward
**Decision:** The CLI discovers `tassall.toml` in the process CWD only, loads it
once, and passes values through constructor/call arguments. No layer reads a
global config singleton. Relative paths remain CWD-relative; upward discovery,
config-relative resolution, and `--app-config` are deferred. Missing config
uses built-in defaults; a corrupt present file fails fast.
**Rationale:** Explicit injection preserves layer boundaries and testability.
CWD-only discovery retains existing path semantics with minimal machinery.
**Spec:** `docs/specs/2026-07-21-refactor-app-config.md`.

## [2026-07-21] Three-Tier CLI Logging and Product Output

### WARNING default, INFO narrative, DEBUG diagnostics
**Decision:** CLI logging has three explicit tiers: the default resolves to
WARNING, `--info` selects INFO, and `--debug` selects DEBUG. A truthy
`TASSALL_DEBUG` also selects DEBUG and takes precedence over `--info`.
`--verbose` is not used because it does not name a Python logging level.
Level selection is a pure calculation in `presentation/cli.py`; logging is
configured once after argument parsing.
**Rationale:** Backtests are deterministic and re-runnable. Quiet product output
is more useful by default, while INFO supplies a readable pipeline narrative and
DEBUG remains available for DataFrame detail and failure tracebacks.

### Product output prints; diagnostic output logs
**Decision:** Always-on `print()` is reserved for product output: per-model
heartbeats, the Run Summary, clean error one-liners, dry-run reports, and
workbook-written confirmations. Pipeline summaries and implementation detail use
`logging` at their assigned tier. Market data deliberately retains ticker count,
cache outcome, and windowing at INFO while redundant per-ticker processing and
source-registry plumbing are DEBUG.
**Rationale:** Product output answers what the user ran the command to see;
logging explains how it was produced and must be selectively suppressible.
This narrows the 2026-03-13 Indicator Layer rejection of `print()`: intermediate
DataFrames and diagnostics remain logging-only, while the small, enumerated
product-output set is intentionally always visible.
**Spec:** `docs/specs/2026-07-20-refactor-log-levels.md`.

## [2026-07-19] Model Status Annotation

### One status field intentionally carries disposition and role tags
**Decision:** `Model.status` is an optional, mutually exclusive annotation whose
current values are `excluded` (a disposition) and `benchmark` (a comparison role).
The detailed reason belongs in freeform `Model.notes`.
**Rationale:** Both tags serve the same user workflow—sorting, filtering, and
highlighting model rows—and a benchmark is not also treated as excluded in practice.
Splitting the two axes would add structure without improving the current workflow.

### Model status is independent of benchmark_ticker and execution
**Decision:** `status = benchmark` tags an entire model row; it is unrelated to
`Model.benchmark_ticker`, the comparison series used within an individual backtest.
Neither `status` nor `notes` affects resolution, selection, fetching, or computation:
every model runs, including under `--all`.
**Rationale:** Status records a human disposition or role and drives summary
presentation only. Treating it as a run filter would make deliberately set-aside
models disappear from the review surface this feature exists to preserve.

## [2026-07-19] Flat configs/ Layout

### configs/reference/ dissolved into configs/
**Decision:** Committed model INI files (`assets.ini`, `portfolios.ini`,
`tdm.ini`, `adm.ini`, `baa.ini`, ...) live directly in `configs/`; the
`configs/reference/` subfolder is gone. The only subfolders are
`private/` (gitignored, proprietary) and `test/` (fixtures). The default
resolution scan is now top-level `configs/*.ini` — deliberately
non-recursive so `configs/test/` (and any future subfolder) stays out of
default scope — plus a recursive `configs/private/` scan. `defaults.ini`
and `backfills.ini` remain excluded from both bare-name and filename
resolution.
**Rationale:** The `reference/` tier was created to distinguish
"reference models" from other committed configs, but no other committed
tier ever materialized — the extra directory level was pure noise in
paths, docs, and error messages.
**Rejected:** Scanning `configs/` recursively with an exclusion list —
an allowlist of two scopes (top-level + `private/`) is simpler than
enumerating exclusions as subfolders accumulate.

## [2026-07-19] Excel Colour Vocabulary

### Palette constants use Excel built-in style names and colours
**Decision:** Every hex colour in `presentation/excel.py` lives in the
`_CLR_*` palette block; nothing is hardcoded at use sites. Where a colour
matches one of Excel's built-in cell styles, the constant is named and
coloured for that style: Good (`#C6EFCE` fill / `#006100` font), Bad
(`#FFC7CE` / `#9C0006`), Neutral (`#FFEB9C` / `#9C6500`). Renames:
`_CLR_GREEN_TEXT`/`_CLR_RED_TEXT` → `_CLR_GOOD_TEXT`/`_CLR_BAD_TEXT`
(same values — they already were Excel's Good/Bad fonts). Visual changes:
the winner highlight moved from gold fill + orange border to Excel Good
(keeping bold); the coverage-gap `warn_bg` gained the Neutral font
`#9C6500`. Same-value constants with different meanings stay separate
(`_CLR_SECTION_TEXT` vs `_CLR_SCALE_MID`, both white).
**Rationale:** Excel's Good/Bad/Neutral vocabulary is self-documenting
and gives new styling an obvious default; a single palette block is the
one place to see and edit the workbooks' look.
**Also:** `_apply_3color_scale` (`#FF6666`/`#66CC66`) was deleted as dead
code — its last caller was removed in the 2026-04 hub-layout redesign.
This retires the "deliberately distinct scale palettes" framing from the
2026-07-16 batch-summary colour tweaks (the batch scale, now
`_CLR_SCALE_BAD`/`_CLR_SCALE_GOOD`, is the only scale).
Spec: `docs/specs/2026-07-19-mod-excel-color-constants.md`.

## [2026-07-19] Effective Simulation Window

### Leading/trailing dead zones clipped in Simulation (addendum)
**Decision:** Amends the scope of "NaN period returns in live window treated
as 0.0" (2026-03, Simulation Layer). That rule now applies to INTERNAL data
gaps only. A leading or trailing run of live periods where the **entire
traded universe** is dark — no weights-column ticker has genuine data per
`PriceData.availability`, or the weights row is all-NaN — is clipped by the
Simulation layer (step 3b, same single-truncation-point ownership as warmup)
before returns are computed. If every live period is dead the run raises
`ValueError` instead of producing a flat series. `BacktestResult` records
`effective_start` / `effective_end` and frequency-granular
`start_shortfall` / `end_shortfall` flags.
**Rationale:** "Asset joins late" (deliberate feature — PV truncates a run
to the shortest asset lifespan; TASSALL instead admits assets when they
become available) is distinct from "the model doesn't exist yet". Zero-
filling a whole-universe dead zone fabricated flat periods that silently
diluted every metric: the GSG single-asset model (fund inception 2006-07,
window from 1998) reported CAGR −1.99% vs −2.83% over the fund's actual
life, with Stdev/Sharpe/correlation similarly polluted — and looked like a
clean successful run. Availability (the pre-ffill mask), not asset returns,
is the dead signal: a leading NaN return can also mean "no warmup anchor
for pct_change" (normal — must not clip), and a trailing stale-ffilled
price yields 0.0 returns, not NaN.
**Rejected:** Keeping the rows but excluding dead periods from Analytics —
presentation/metrics divergence, and the misleading full-window shape
survives in every output.
**Rejected:** Availability-based clipping of a single late ticker — that IS
the late-join feature; per-ticker zero-shaped rows are load-bearing for the
hub-spoke Excel layout.

### Summary dates report the effective window; `*` semantics changed
**Decision:** `RunSummaryRecord.start_date/end_date` (stdout CSV + batch
summary workbook) and the per-run workbook Performance Summary show the
EFFECTIVE date, asterisk-decorated on the gap side (`*2006-07-31`,
`2026-04-30*`), whenever a shortfall flag is set; otherwise the plain
requested config date. This supersedes the previous decoration semantics
where `*` on the (config) date meant "some universe ticker has a
leading/trailing coverage gap". A single late-joining or early-ending
ticker in an otherwise-covered model no longer decorates the summary dates;
per-ticker gaps remain as Orchestrator WARNINGs and the yellow date-cell
highlight in the per-run workbook. Shortfall date cells get a red
`#FFC7CE`/`#9C0006` style in both workbooks. Single formatter:
`presentation.excel.format_effective_window()`.
**Rationale:** The requested window on a shortfall run is actively
misleading — a GSG row reading `1998-01-01` looks like a clean 28-year
backtest and gets kept. The date a run is sorted/kept by must reflect what
the data actually covered; the asterisk marks that it fell short of what
was asked.
**Related bugfix (same session):** `market_data._check_coverage()` now
includes `Model.tickers` (the ASSET/PORTFOLIO traded list) in its checked
universe — ASSET models previously escaped coverage checking entirely,
which is why GSG carried no flag at all. A ticker with no valid rows in
the window now emits both a leading and a trailing gap.
Spec: `docs/specs/2026-07-19-fix-effective-window.md`.

## [2026-07-17] Per-Universe LBP Parameters — Activated (addendum)

### Per-universe LBP parameters — deferred → active
**Decision:** Amends the "Per-universe LBP parameters — deferred" entry
below (2026-03). Per-universe LBP overrides are **active**: `compute_lbp()`
resolves universe-specific lengths/units/weights/weighting via
`TaaConfig.lbp(universe)`, with per-universe values winning over
model-level defaults. All six per-universe fields are parsed by ModelStore.
Recorded 2026-07-17 — activation happened in an earlier session without a
supersession addendum; this entry closes that gap. Behavior detail:
`docs/layers/indicators.md`.
**Known limitation (deferred):** `warmup_periods` derives from model-level
`max(lbp_lengths)` only — a per-universe override with a longer lookback
than model-level may under-compute warmup.

## [2026-07-16] Multi-Section Model Store Resolution

### One INI file per model — superseded for reference collections (addendum)
**Decision:** Amends the "One INI file per model" entry below (2026-03,
Configuration and Data Management). `ModelStore` now resolves models by
scanning every `*.ini` file under `configs/reference/` and `configs/private/`
and indexing every `[SECTION]` it finds, instead of requiring filename ==
section name == model name. This allows purpose-scoped, multi-section
reference files (`assets.ini`, `portfolios.ini`, `tdm-variants.ini`,
`adm-variants.ini`, `baa-variants.ini`) to hold many related models in one
file, each parsed with its own `configparser.ConfigParser` instance (so a
file's `[DEFAULT]` section never leaks into another file's sections).
Targets are addressed via `NAME` (bare section name — may be ambiguous
across files, in which case every match runs), `file.ini` (every section in
that file), or `file.ini:SECTION` (always unambiguous). `configs/private/`
keeps the original one-file-per-model convention — the resolution rewrite
just includes it in the same scan, unchanged in shape.
**Rationale:** Large families of near-identical configs (individual assets,
static buy-and-hold portfolios, strategy variants) had produced significant
file sprawl under the strict 1:1:1 mapping. Purpose-scoped multi-section
files reduce that sprawl for reference collections while `configs/private/`
retains one-file-per-model, since that mapping still matters there for a
future DB-row migration and gitignore hygiene.
**Rejected:** One giant INI file with all models — still rejected, unchanged
from the original entry; it does not map to a DB schema and is hard to
diff/gitignore selectively.
**Known limitation:** `RunSpec` and `Orchestrator` were deliberately left
unmodified by this feature. Since `Orchestrator.run_batch()` loads each
`RunSpec` via the pre-existing `model_store.load(spec.model_name,
config_dir)`, the CLI encodes each resolved match into `RunSpec.model_name`
as the explicit `file.ini:SECTION` token so that call always resolves to
exactly one match. This means the per-run log line printed by the
Orchestrator during a live run shows that raw `file.ini:SECTION` token
rather than the friendlier `NAME [file.ini]` form used in `--dry-run`
output — cosmetic only; `RunSummaryRecord.model_name` (and thus the CSV
summary block) still shows the hydrated model's real name via `config.name`.

**Update (2026-07-16, qualified-label bugfix):** the "cosmetic only" claim
above turned out to be wrong — `run_id` (and therefore Excel/debug output
filenames) was also built from the raw token, producing invalid Windows
paths (`outputs\configs\reference\assets.ini:VFINX_Results_....xlsx`).
Fixed: `RunSpec.model_name` is now strictly a ModelStore lookup key;
`run_id`, output filenames, and per-run `[label]` log lines are all built
from the hydrated `config.name` immediately after load. The summary Model
column folds `"NAME (file.ini)"` (short filename, `Path.name`) only for
section names that resolved in 2+ files, via `RunSpec.display_name`.

## [2026-04-20] BacktestResult Unification + RunContext

### BacktestResult derived fields unified into keyed DataFrames

**Decision:** The individually-named derived Series/DataFrame fields on
`BacktestResult` (`benchmark_value`, `drawdown_series`, `benchmark_drawdown_series`,
`annual_asset_returns`) are replaced with four unified DataFrames:

```python
period_returns_df:    pd.DataFrame | None   # date × key
portfolio_values_df:  pd.DataFrame | None   # date × key
drawdown_df:          pd.DataFrame | None   # date × key
annual_returns_df:    pd.DataFrame | None   # year × key
```

Column keys are string constants (`COL_KEY_MODEL = "model"`,
`COL_KEY_OFFENSIVE = "offensive"`, `COL_KEY_DEFENSIVE = "defensive"`) plus
dynamic ticker strings for assets and the benchmark. This matches the existing
`price_data.prices` pattern of date × ticker DataFrames with column lookup.

**Rationale:** The old pattern — a separate named Series field for each
portfolio/asset — does not scale. Adding per-universe and per-asset series
for the Presentation layer hub layout would have required 10+ new named fields.
The keyed DataFrame pattern handles arbitrarily many portfolios with no contract
changes.

**Rejected:** Adding `universe_period_returns: dict[str, pd.Series]` and
`asset_period_returns: dict[str, pd.Series]` as separate dict fields — still
inconsistent with the existing `price_data.prices` pattern and doesn't unify
the existing named Series fields.

**Rejected:** Keeping named fields and adding new dict fields alongside them —
leaves the contract inconsistent and forces Presentation to handle two patterns.

### Simulation layer owns all series computation

**Decision:** `SimulationLayer.run()` computes all derived DataFrames
(`period_returns_df`, `portfolio_values_df`, `drawdown_df`, `annual_returns_df`)
including the benchmark value series. `AnalyticsLayer._compute_benchmark_value()`
is deleted — Analytics reads `result.portfolio_values_df[bm_ticker]` directly.

**Rationale:** Clear layer responsibility boundary. Simulation owns time-series
computation; Analytics owns metrics computation. Previously `_compute_benchmark_value()`
lived in Analytics purely because it was convenient — the benchmark ticker and
price data were available there. Moving it to Simulation is architecturally correct.

**Rejected:** Keeping `_compute_benchmark_value()` in Analytics — blurs the
Simulation/Analytics boundary with no compensating benefit.

### Universe returns = always-invested hypothetical (Option A)

**Decision:** The `COL_KEY_OFFENSIVE` and `COL_KEY_DEFENSIVE` columns in the
derived DataFrames represent a hypothetical "always invested in the chosen
universe picks" portfolio — the return of `final_asset_1` each period regardless
of whether the model was in that possession stance. `final_asset_1` NaN periods
stay NaN (not filled). Multi-asset models use slot 1 only; equal-weighting deferred.

**Rationale:** Provides a complete, gap-free hypothetical series for comparison.
The "what if I always stayed offensive" vs "what if I always stayed defensive"
vs actual model performance is a compelling analytical picture. NaN preserved
to surface data gaps rather than silently masking them.

**Rejected:** Option B (actual portfolio returns filtered by possession stance) —
creates sparse series with gaps that are difficult to compare and chart.

### Per-universe and per-asset MetricsResult computed in AnalyticsLayer

**Decision:** `AnalyticsLayer.compute()` produces a full `MetricsResult` for
each universe hypothetical and each asset buy-and-hold by re-applying the
existing `_compute_metrics()` to the corresponding return series from
`result.period_returns_df`. Results stored on `MetricsResult`:

```python
universe_metrics: dict[str, MetricsResult] | None = None
asset_metrics:    dict[str, MetricsResult] | None = None
```

**Rationale:** Zero-computation rule in Presentation layer must be maintained.
Analytics is the correct home for all metrics derivation. A future flag on
Model or user config may gate this computation for performance, but that is
deferred.

**Rejected:** Computing per-universe/asset metrics in Presentation — violates
zero-computation invariant and duplicates metric logic.

### Asset tickers = full union of all model ticker categories

**Decision:** Asset columns in the derived DataFrames cover:
`risk_free_ticker + possession_tickers + offensive_tickers + defensive_tickers + benchmark_ticker`,
de-duped and sorted. All five categories included.

**Rationale:** Possession tickers are real assets (used as absolute momentum
filter / regime assets) that users want to see as buy-and-hold charts. The
risk-free ticker is included for completeness. The benchmark appears
once even if it also appears in other lists.

### RunContext replaces MetricsResult.parameters dict

**Decision:** `MetricsResult.parameters: dict` is removed. A new typed
dataclass `RunContext(run_id: str, timestamp: datetime)` is added to
`contracts.py`. `MetricsResult` carries `run_context: RunContext`. The
Presentation layer receives `Model` directly as a third argument to
`ExcelPresenter.render()`.

**Rationale:** The `parameters` dict was an untyped shadow of `Model` built
to avoid passing `Model` to Presentation. That original rule ("Presentation
never receives Model") was reversed — Presentation receives `Model` directly,
consistent with every other layer. The `parameters` dict added untyped
indirection with no compensating benefit. `RunContext` carries only genuine
run-time metadata (`run_id`, `timestamp`) that is not on `Model`.

**Rejected (original rule):** Presentation receives `MetricsResult.parameters`
dict only, never `Model`. Adds untyped indirection; no benefit for Tassall's
actual usage pattern (always-fresh runs, no saved result re-rendering).

## [2026-03-19] Analytics Layer

### CAGR = annualised geometric mean of period returns
**Decision:** CAGR is computed as `(1 + geometric_mean_period)^periods_per_year - 1`
where `gm_period = prod(1 + r_i)^(1/N) - 1`. This is identical to
`MetricsResult.geometric_mean_annual`.
**Rationale:** PV computes CAGR as the annualised geometric mean of period returns,
not via elapsed calendar days. Any date-ratio formula (`(end_val/start_val)^(1/years) - 1`
where years = calendar days / 365.25) produces a result that does not match PV because
there is no unambiguous start anchor — the first row of `portfolio_value` is a
month-end date, not the model start date. The geometric mean formula is exact, anchored
only to the return series itself, and matches PV to 10+ decimal places. Verified against
TDM (Jan 1998 – Feb 2026).
**Rejected:** Date-ratio formula with `model.start_date` anchor — produces ~0.03%
error for TDM due to the 30-day gap between `model.start_date` (Jan 1) and
`portfolio_value.index[0]` (Jan 31).
**Rejected:** Date-ratio formula with `portfolio_value.index[0]` anchor — still
does not match PV; confirmed by exhaustive testing.
**Rejected:** `relativedelta` formula — same root cause, same mismatch.

### Alpha = OLS intercept × periods_per_year (arithmetic annualisation)
**Decision:** Alpha is computed via OLS regression of portfolio returns on benchmark
returns. The monthly intercept is annualised arithmetically: `intercept × ppy`.
**Rationale:** Geometric annualisation (`(1 + intercept)^ppy - 1`) produces a value
that does not match PV. Arithmetic annualisation matches PV exactly for TDM.
Verified: `intercept × 12 = 0.04732189127279748` matches PV to 10 decimal places.
**Rejected:** Geometric annualisation — diverges from PV.

### R² = OLS regression R², not corr²
**Decision:** `r_squared` is `1 - SS_res/SS_tot` from OLS regression of portfolio
returns on benchmark returns. It is NOT `pearson_correlation²`.
**Rationale:** PV reports `r_squared = 0.5279824939049269` for TDM. The squared
Pearson correlation gives `0.5430248552`, which does not match. OLS R² matches PV
exactly to 10 decimal places.
**Rejected:** `corr(portfolio, benchmark)²` — does not match PV.

### market_correlation vs benchmark returns (known PV discrepancy)
**Decision:** `market_correlation` is Pearson correlation of portfolio period returns
against the model's benchmark (`YF:VFINX` for TDM). This will differ from PV's
"Stock Market Correlation" when the model benchmark is not a broad market index.
For TDM, Tassall produces 0.7266 vs PV's 0.7369.
**Rationale:** PV's "Stock Market Correlation" is computed against an internal market
proxy (likely a broad S&P 500 series) that is not one of the model's assets.
Exhaustive testing confirmed: using VFINX, VGTSX, VBMFX, or CASH gives 0.7266,
0.6940, 0.1362, and 0.0198 respectively — none match 0.7369. Even using PV's own
published monthly returns table gives 0.7266. The discrepancy is structural — PV
uses a different benchmark series for this specific metric than it uses for Beta and R².
**Action:** Accepted as a known structural difference. `market_correlation` is
correctly computed and fully auditable. If PV alignment on this field is required
in the future, a `market_ticker` field should be added to `Model` that specifies
an independent market index series separate from `benchmark_ticker`.

### Sortino denominator uses all N periods (not count of negative periods)
**Decision:** `downside_deviation = sqrt(mean(L_i²))` where `L_i = min(0, r_i - rf_i)`
and `mean` divides by N (total period count). Matches PV exactly.
**Rationale:** Two formulations exist: divide by N (all periods) or divide by the
count of negative periods. PV uses the all-N formulation. Verified: our result
`0.023006427719951913` matches PV's "Downside Deviation (monthly)" to 15 decimal places.
**Rejected:** Divide by count of negative periods — does not match PV.

### Treynor = mean_period_excess / beta × ppy
**Decision:** Treynor ratio = `mean(period_returns - rf_returns) / beta × ppy`.
This matches PV's "Treynor Ratio (%)" when multiplied by 100. Verified for TDM.
**Rationale:** Three formulations were tested: CAGR-based, arithmetic-annual-based,
and monthly-excess-based. Only the monthly excess approach matches PV.
**Rejected:** `(cagr - rf_annual) / beta` — does not match PV.
**Rejected:** `(arith_mean_annual - rf_annual) / beta` — does not match PV.

### n < 2 guards on all dispersion and regression functions
**Decision:** All functions calling `np.cov`, `std(ddof=1)`, or `np.corrcoef` return
`0.0` when `n < 2`. All functions calling `np.corrcoef` also guard against zero-std
inputs with `abs(std) < 1e-14`, returning `0.0` when either series is constant.
**Rationale:** NumPy emits `RuntimeWarning: Degrees of freedom <= 0` when called with
a single observation and `ddof=1`. The `n < 2` guard suppresses this warning cleanly
rather than filtering warnings globally. The zero-std guard on `corrcoef` prevents a
separate `RuntimeWarning: invalid value encountered in divide` that NumPy emits when
normalising a constant series.
**Rejected:** Global warning filter — hides legitimate warnings elsewhere.
**Rejected:** `std == 0.0` exact check — floating-point arithmetic produces near-zero
but non-zero std for constant series (e.g. `9e-19`), so the exact check does not fire.

### NaN in rf data raises ValueError — not silently filled
**Decision:** If the risk-free return series has any NaN values after alignment to
the portfolio index, `_compute_rf_period_returns()` raises `ValueError` rather than
filling with 0.0.
**Rationale:** NaN in rf data is a data quality problem, not an expected condition.
Silently filling would corrupt Sharpe and Sortino without any warning. Unlike NaN
in strategy asset returns (which the Simulation layer fills with 0.0 as a graceful
degradation), rf data gaps represent a configuration error that should fail loudly.
**Rejected:** Filling NaN rf returns with 0.0 — silently corrupts Sharpe/Sortino.

### Benchmark computed inside AnalyticsLayer.compute() — not by Orchestrator
**Decision:** `MetricsResult.benchmark_metrics` is computed by a second call to the
shared `_compute_metrics()` helper inside `AnalyticsLayer.compute()`, with
`is_benchmark=True`. The Orchestrator does not call `compute()` twice.
**Rationale:** The benchmark is an Analytics concern. The Orchestrator should not
need to know that a benchmark exists — it wires layers together, it does not
orchestrate sub-computations within a single layer. A single `compute()` call
produces the complete result.
**Rejected:** Orchestrator calls `compute()` twice — exposes benchmark logic to
the Orchestrator, adds coordination complexity, and violates the layer boundary.

### TDM golden values hardcoded in TestPVVerification
**Decision:** 27 PV-verified metric values for TDM (Jan 1998 – Feb 2026, n=338)
are hardcoded as Python float literals in `tests/analytics/test_analytics.py`
alongside the three input series (period_returns, rf_returns, bm_returns).
These are immutable — they are the verification baseline.
**Rationale:** If the golden values were re-derived from the debug Excel at test
time, a bug in the analytics layer could corrupt both the implementation and the
expected values simultaneously, defeating the purpose of the test. Hardcoded
constants ensure that the test always asserts against the independently verified
PV values, regardless of what the current analytics layer produces.
**Rejected:** Reading golden values from Excel at test time — circular; a bug in
analytics corrupts both sides of the assertion.

## [2026-03-17] Simulation Layer

### Resample prices, not returns, for period return computation
**Decision:** The Simulation layer computes period returns by resampling
`PriceData.prices` to `trading_frequency` (last price of period) then applying
`pct_change(1)`. It never resamples `PriceData.returns`.
**Rationale:** `PriceData.returns` is a daily return series. Resampling it
(e.g. summing or averaging daily returns over a month) loses the compounding
accuracy of the daily price path. Resampling the price series and computing
period-over-period change is the correct approach and matches how
PortfolioVisualizer computes period returns. Verified against PV baseline.
**Rejected:** Resampling `PriceData.returns` — incorrect, loses daily compounding.

### Weights index is authoritative for period return alignment
**Decision:** After resampling prices to `trading_frequency`, the resulting
returns are reindexed to `AllocationSeries.weights.index` using forward-fill.
The weights index (which originates from DecisionData → SignalData → IndicatorData)
is the authoritative rebalance date sequence. A DEBUG message is logged for any
date that required forward-filling, to surface PV/YF calendar divergence.
**Rationale:** Calendar effects cause YF and PV to produce slightly different
month-end dates (e.g. last business day vs. last calendar day). The weights index
is already established upstream as the canonical sequence — period returns must
conform to it, not the other way around.
**Rejected:** Asserting exact alignment and raising on mismatch — too brittle given
mixed PV/YF source data in real models.

### NaN period returns in live window treated as 0.0
**Decision:** If a NaN asset return appears in the live period (post-truncation),
it is filled with 0.0 before the dot product, and a WARNING is logged per
affected period.
**Rationale:** NaN in the live window represents a data gap — a ticker present in
the weights has no price data for that period. Propagating NaN would corrupt the
entire portfolio_value series from that point forward. Treating as 0.0 (hold at
prior value) is the least-surprising recovery behavior and surfaces the issue via
the WARNING log. The first period's pct_change NaN is not a live-period NaN under
normal conditions — the prior warmup price anchors it.
**Rejected:** Propagating NaN — corrupts the entire downstream value series.
**Rejected:** Raising an exception — too strict for a backtesting engine where
sparse data is expected and the run should complete with a warning.

### indicator_data omitted from BacktestResult (deferred)
**Decision:** `BacktestResult` does not carry `IndicatorData`. A TODO comment
marks the deferred addition.
**Rationale:** The Presentation layer is not yet scoped and it is not clear how
it will consume per-universe indicator scores. Adding the field now would expand
the contract and the orchestrator call signature before the consumer is designed.
Cost of adding it later: one field on the dataclass and one thread-through in the
orchestrator. Cost of adding it prematurely: potential rework when the Presentation
design reveals a different access pattern.
**Rejected:** Adding `indicator_data: IndicatorData` now — premature before
Presentation layer is scoped.

### SimulationLayer assembles BacktestResult (not Orchestrator)
**Decision:** `SimulationLayer.run()` accepts `signals` and `decisions` as
pass-through parameters and assembles the complete `BacktestResult` itself.
The Orchestrator does not split `BacktestResult` construction across two files.
**Rationale:** `BacktestResult` is a single contract. Splitting its construction
between `SimulationLayer` and `Orchestrator` creates a maintenance surface with
no benefit at this stage. The Orchestrator remains a clean wiring layer.
**Rejected:** Assembling `BacktestResult` in the Orchestrator — more principled in
theory but adds coordination complexity and splits a single contract's construction
across two files.

## [2026-03-15] Decision Layer — Pass-Through (first build)

### Decision layer is currently a confirmed pass-through
**Decision:** The Decision layer confirms every Signal recommendation as `BEST_ASSET`
with no overrides applied. All override logic is deferred.
**Rationale:** The Decision layer as originally specced is a research experimentation
harness — a place to try different "decision flags" (Gate 2 checks, drawdown thresholds,
etc.) to see how they affect backtest outcomes. These experiments are exploratory by
nature and are not needed to get TDM/ADM working end-to-end. Building them before the
primary verification target (matching PV output) is complete would add risk with no
near-term payoff. The layer exists now to establish the `DecisionData` contract and wire
the orchestrator through — nothing downstream needs to change when real logic is added.
**Deferred:** Gate 2 individual asset vs. rf check, asset-level DD threshold
(SUBSTITUTION), model-level DD threshold (TIMEOUT), PUNT fallback, AUDIBLE and TURNOVER
transition overrides, and the "decision flags" parameter design in Model.
**Rejected:** Implementing Gate 2 or DD thresholds in the first pass — none of the
reference models require them and the design of configurable decision flags is not yet
settled.

### Decision layer signature — SignalData + Model only (for now)
**Decision:** `DecisionLayer.compute(signals: SignalData, model: Model) -> DecisionData`
The Decision kickoff doc (`docs/specs/2026-03-14-feat-decision.md`) proposed also passing `IndicatorData` and `PriceData` for Gate 2
score lookups and model-level DD computation. Since those features are deferred, those
parameters are not added yet.
**When deferred items are implemented:** Add `indicators: IndicatorData` and
`prices: PriceData` parameters at that time, and update the orchestrator call
correspondingly. Both are already in scope in the orchestrator run loop.
**Rejected:** Adding unused parameters now — dead parameters in the signature invite
confusion and make tests more complex for no benefit.

### DecisionData contract — final_possession added
**Decision:** `DecisionData` gains a `final_possession: pd.Series` field
(date → "offensive"|"defensive"|NaN) alongside the existing `decisions` DataFrame
and `final_assets` DataFrame.
**Rationale:** The confirmed possession stance is a first-class output of this layer —
the Allocation layer consumes it directly when building `AllocationSeries.possession`.
Making it a derived field (reconstructed from `decisions` + `final_assets` at
presentation time) adds fragility for no benefit. The pattern mirrors `AllocationSeries`
which already carries `possession` as a separate Series.
**Rejected:** Deriving possession at the Allocation or Presentation layer — the
Decision layer is the authority on confirmed possession; that answer should be explicit
in its output contract.

### decisions DataFrame schema — string enum values, object dtype
**Decision:** `decisions["signal_reason"]` and `decisions["final_reason"]` store the
string `.value` of `DecisionReason` (e.g. `"best_asset"`), not the enum instance.
The entire DataFrame uses `dtype=object` to hold mixed types cleanly (str, bool, None,
NaN) without NumPy dtype promotion issues.
**Rationale:** Storing enum instances in a DataFrame creates serialization friction and
requires callers to unwrap the enum before comparison. String values are self-documenting
in Excel debug output and in log output, and round-trip cleanly through any serialization.
Consistent with how the Signal layer stores possession values as plain strings.
**Rejected:** Storing enum instances — adds unwrap boilerplate at every consumer.

### Decision flags design — deferred to its own session
**Decision:** The design of configurable "decision flags" (parameters in `Model` that
control which Decision layer checks are active and what their outcomes are) is deferred
until the basic pipeline is verified end-to-end against PV output.
**Rationale:** The Decision layer is exactly the right place for users to experiment with
non-standard backtest behavior — but the right API for those flags (which flags exist,
how they interact, what the precedence order is, how they appear in INI configs) cannot
be designed well until at least one experiment has been run and the results evaluated.
Designing the flag system before knowing what experiments are valuable risks over-
engineering or locking in the wrong structure.
**Future:** When a specific decision experiment is ready to run (e.g. "does Gate 2
make a material difference on TDM?"), the full flags design session should be done at
that time, covering: flag names, INI syntax, Model fields, override precedence order,
and the `DecisionData` schema extensions needed to record flag-driven overrides.

## [2026-03-14] Signal Layer

### Gate 1 / Gate 2 separation — Signal owns Gate 1 only
**Decision:** The Signal layer performs Gate 1 (possession check: are we offensive or
defensive?) but does NOT perform Gate 2 (individual offensive asset vs. rf check before
selection). Gate 2 is the Decision layer's responsibility.
**Rationale:** Gate 1 is pure mechanical playbook logic — apply the absolute momentum
rule and emit a stance. Gate 2 is a nuanced override: "even though we're on offense, is
this specific asset worth picking?" That belongs with the other override logic in the
Decision layer, not scattered into Signal. The separation was also motivated by the fact
that Gate 2 behavior was new and untested in the prior implementation (PV obscured its
effect), so deferring it keeps Signal clean and testable while Gate 2 is evaluated.
**Rejected:** Implementing Gate 2 in Signal — mixes mechanical ranking with override
logic, making Signal harder to test and reason about.

### Possession derived from offensive tickers when possession_tickers is empty
**Decision:** When `model.possession_tickers` is empty, the Signal layer falls back to
`model.offensive_tickers` as the Gate 1 comparison set. The possession universe
`IndicatorData` already contains these tickers (the Indicator layer's LBP ticker scope
rule ensures this). The semantics are: "stay offensive as long as any offensive asset
beats the risk-free rate."
**Rationale:** This mirrors the PV "single absolute momentum" behavior generalized to
multiple assets. The two cases (explicit possession tickers vs. derived) are mechanically
identical — both do `any(asset_scores > rf_score)` — the only difference is which tickers
are in the comparison set.
**Rejected:** Treating the empty-list case as an error — valid models exist where no
separate possession asset is configured.

### Possession comparison: strict inequality, equal score goes defensive
**Decision:** Gate 1 uses strict greater-than (PERF) or strict less-than (RANK).
An asset score exactly equal to the risk-free score does NOT trigger offensive.
**Rationale:** Ties at the risk-free threshold represent no edge — the asset is not
outperforming the risk-free rate. Conservative behavior (stay defensive) is correct.
Validated against `xdm_strategy.py`: `assets > threshold` (not `>=`).

### NaN handling — full index preserved, per-row exclusion, warning on all-NaN
**Decision:** NaN scores (from the availability mask) exclude that ticker from ranking
for that period but do not drop the row. Fewer than N non-NaN tickers → fill available
slots and leave the rest NaN. All-NaN row (no tickers have data) → all slots NaN,
WARNING logged. Full index always preserved — no rows dropped.
**Rationale:** Unlike PV which constrains the simulation to the shortest available
asset history, TASSALL allows assets to join mid-simulation. Signal must handle partial
availability gracefully. Dropping rows would corrupt the date index alignment relied on
by downstream layers. Warnings on all-NaN rows surface data issues without failing hard.
**Rejected:** `dropna(axis=0, how="all")` row-dropping (old `xdm_strategy.py` approach)
— silently produces a shorter index, misaligning downstream DataFrames.
**Rejected:** Failing hard on all-NaN rows — too strict for a backtesting engine that
may legitimately have sparse early data.

### SignalData carries selections only — no scores, no decision_log
**Decision:** `SignalData.by_universe` carries only the selected asset names
(`next_possession`, `next_asset_1`..`next_asset_N`) and `trading_frequency`. No scores,
no `decision_log`, no `DecisionReason`.
**Rationale:** Scores are already in `IndicatorData`, which is carried forward on
`BacktestResult` to the Presentation layer. Duplicating them in `SignalData` would create
a second source of truth. The Presentation layer joins both when rendering per-universe
tabs. Removing `decision_log` and `DecisionReason` from Signal keeps the layer boundary
clean — Signal is a pure mechanical playbook, not a decision-making layer.
**Rejected:** Carrying scores in `SignalData` — duplication of `IndicatorData`, complicates
the contract, and the old blended Excel output (scores + signals + returns on one tab) was
acknowledged as making the data harder to read, not easier.
**Rejected:** `decision_log` in `SignalData` (original kickoff spec) — the Signal layer
always produces `BEST_ASSET` for every row; emitting `DecisionReason` from Signal just to
satisfy an earlier spec decision adds no information. Decision layer pre-populates
`BEST_ASSET` and overrides where warranted.

### DecisionReason is entirely the Decision layer's concern
**Decision:** The Signal layer produces no `DecisionReason` values. The Decision layer
pre-populates all periods as `BEST_ASSET` at the start of its run and overrides where
conditions warrant (Gate 2 failure, DD threshold, etc.).
**Rationale:** The Signal layer always makes the clean, unambiguous mechanical pick. There
is no situation where Signal produces anything other than `BEST_ASSET` — the concept of
"this needed a fallback" doesn't exist at the Signal layer's level of abstraction. Putting
`DecisionReason` in Signal was a residue of an earlier design that blurred the Signal/Decision
boundary. Pre-populating in Decision is simpler, easier to audit, and keeps Signal stateless.
**Rejected:** Signal emitting `BEST_ASSET` for all rows and passing it forward — correct
in behavior but adds a field to `SignalData` that carries no information Signal actually
computes.

### num_assets top-N: rank-ordered, empty slots for insufficient assets
**Decision:** For both offensive and defensive universes, `num_assets` slots are filled
in rank order (best to worst). If fewer than `num_assets` non-NaN tickers exist, fill
what's available and leave remaining slots as NaN. Possession signal is unaffected by
`num_assets` — it always emits a single `"offensive"/"defensive"` string.
**Rationale:** Rank-ordered top-N is the natural extension of the single-asset case.
Empty slots communicate "not enough qualifying assets" without obscuring the fact —
better than repeating the best asset or silently reducing N. Possession is a binary
stance determination and has no concept of N.
**Rejected:** Filling empty slots with the best available asset — misleads downstream
layers into thinking N assets were found when fewer were available.
**Rejected:** Reducing `num_assets` dynamically — hides configuration mismatches.

### NumPy 2.x dtype promotion — use object-dtype Series construction
**Decision:** `_possession_comparison()` builds the result as a `pd.Series(dtype=object)`
using `np.where(any_beats, "offensive", "defensive")` first, then overwrites all-NaN rows
with `np.nan` as a second assignment.
**Rationale:** NumPy 2.x tightened dtype promotion rules and raises `DTypePromotionError`
when `np.where` is asked to reconcile `float` (NaN) and `str` in a single call. The
two-step construction avoids the mixed-type `np.where` entirely. Object dtype holds both
strings and NaN cleanly.
**Rejected:** Nested `np.where(all_nan_mask, np.nan, np.where(...))` — works in NumPy 1.x
but raises `DTypePromotionError` in NumPy 2.x.

## [2026-03-13] Indicator Layer

### Indicator layer output always aligned to trading_frequency
**Decision:** `IndicatorData.by_universe` DataFrames are always indexed at
`trading_frequency` dates. The Indicator layer is solely responsible for this
alignment — downstream layers (Signal, Decision, Allocation) never resample.
**Rationale:** Downstream layers should receive data that is ready to use at
rebalance dates. Pushing resampling down forces every downstream layer to reason
about frequency alignment, multiplying the surface area for bugs.
**Rejected:** Resampling in the Signal layer — wrong layer's concern, increases
coupling between Signal and frequency logic.

### _compute_period_perf always returns original-indexed DataFrame
**Decision:** `_compute_period_perf()` in `lbp.py` always returns a DataFrame
with the same index as the input prices — never a resampled index. For `D/M/ME`,
prices are internally resampled to ME for the `pct_change` computation, then the
result is reindexed back to the daily index via forward-fill. The final resample
to `trading_frequency` is done once in `compute_lbp()` after all periods accumulate.
**Rationale:** Mixed-unit LBPs (e.g. `30D + 12M`) require accumulating results
from periods of different natural frequencies into a single weighted sum. If any
period's result has a different index length, pandas aligns on index and the
accumulation produces mostly-NaN results. Preserving the original index in all
cases makes the accumulation safe regardless of unit mix.
**Rejected:** Resampling inside `_compute_period_perf()` for `M` units — causes
index misalignment when adding D-unit and M-unit results in the same LBP.

### D/M/W uses ×21 trading-day approximation — correct and intended
**Decision:** For `D/M/W` (daily prices, monthly-unit lookback, weekly trading),
`pct_change(length × 21)` on daily prices is used. This is not an approximation of
last resort — it is the correct and intended behavior for sub-monthly rebalance on
monthly-unit lookbacks.
**Rationale:** Confirmed with Tuomo Lampinen (PortfolioVisualizer author, 2019):
"Monthly periods are treated as calendar months, we are just forced to convert them
to days in the intra-month signal display." The ×21 approach is the standard method
used by PV and produces fresh signals at every weekly rebalance date.
**Rejected:** Resample to ME first, then carry forward to weekly dates — this gives
stale signals that don't update within a month, defeating the purpose of weekly rebalance.

### LBP ticker scope — wide compute, narrow output
**Decision:** For POSSESSION and OFFENSIVE universes, `compute_lbp()` computes
scores for `risk_free + possession + offensive` tickers but returns only the
output subset: POSSESSION returns `risk_free + (possession or offensive)`,
OFFENSIVE returns offensive only. DEFENSIVE computes and returns defensive only.
**Rationale:** Risk_free must be included in POSSESSION output so the Signal layer
can compare asset scores against it for the absolute momentum check. It must be
included in the OFFENSIVE compute set for proper relative ranking context. It is
excluded from OFFENSIVE and DEFENSIVE output because it is not ranked in those
universes. This mirrors the validated logic from `xdm_strategy.py`.
**Rejected:** Including risk_free in all universe outputs — unnecessary columns
in OFFENSIVE and DEFENSIVE; Signal layer should not have to filter them.

### PERF vs RANK — single lbp_score column, direction in Model
**Decision:** The Indicator layer produces one `lbp_score` column per ticker.
The column's meaning (higher=better for PERF, lower=better for RANK) depends on
`model.lbp_weighting`, which is carried forward in `Model`. The Signal layer reads
`lbp_score` and applies `idxmax` (PERF) or `idxmin` (RANK) based on `lbp_weighting`.
**Rationale:** The Indicator layer should not expose two columns (`weighted_perf` and
`weighted_rank`) and force the Signal layer to choose. The intermediate computations
are implementation details; the contract is a single score per ticker.
**Rejected:** Two named columns in IndicatorData — exposes implementation detail
and complicates the Signal layer interface.

### Tie-breaking in Indicator layer (RANK mode)
**Decision:** `_break_ranking_ties()` lives in `lbp.py` (Indicator layer). It is
called inside `compute_lbp()` after all periods are accumulated, before returning
the final scores. Tie-breaking replaces tied weighted rank values with the raw rank
from the first lookback period (× its weight).
**Rationale:** Tie-breaking is part of producing the correct `lbp_score` value —
it modifies the score before it is finalised, not after. It is not a selection
decision. Putting it in the Signal layer would mean Signal receives an ambiguous
score that it must then fix before using.
**Rejected:** Tie-breaking in Signal layer — the Signal layer should receive
unambiguous scores and simply select from them.

### MultiIndex columns: (ticker, indicator_name)
**Decision:** Each `IndicatorData.by_universe` DataFrame has a `pd.MultiIndex` on
the columns axis with levels `["ticker", "indicator"]`. Example column:
`("SPY", "lbp_score")`. Access patterns: `df.xs("lbp_score", axis=1, level="indicator")`
for all tickers; `df["SPY"]` for all indicators for one ticker.
**Rationale:** A single-level column index breaks when multiple indicators are added
(e.g. `lbp_score` and `dd_score` for the same ticker). MultiIndex cleanly separates
ticker identity from indicator type and scales to any number of indicators without
structural changes.
**Rejected:** Flat columns with compound names (e.g. `"SPY_lbp_score"`) — string
parsing is fragile and makes column selection verbose.

### DD as indicator — deferred
**Decision:** Asset-level drawdown as a ranking/threshold indicator is deferred.
Basic Dual Momentum functionality is the priority. The `drawdown.py` file is reserved.
**Rationale:** DD-as-indicator adds meaningful complexity to both the Indicator and
Decision layers. Deferring keeps the current scope manageable.
**Future:** When implemented, DD scores will appear as `("SPY", "dd_score")` columns
alongside `("SPY", "lbp_score")` in `IndicatorData` — no structural changes needed.

### Per-universe LBP parameters — deferred
**Decision:** Per-universe LBP overrides are deferred. All universes currently use the
same model-level LBP config. `Model.lbp(universe)` already resolves per-universe
overrides — when activated, no changes to contracts or Indicator layer are needed.
**Rationale:** No current reference model requires per-universe LBP params. Deferring
avoids complexity that would go untested.

### Debug logging via Python logging module
**Decision:** All intermediate DataFrames in `indicators.py` are logged at `DEBUG`
level using `logging.getLogger("tassall.indicators")`. Nothing prints in normal
or test runs. Enabled via `--debug` flag or explicit `basicConfig(level=DEBUG)`.
**Rationale:** `print()` statements are permanent noise in tests and production runs.
Python's logging module allows selective enabling per logger name and integrates
cleanly with the `--debug` CLI flag.
**Rejected:** `print()` statements — cannot be selectively silenced without code changes.

## [2026-03-13] Indicator Layer — Frequency Matrix

The complete agreed frequency matrix for LBP indicator computation:

| native | indicator | trading | approach | notes |
|--------|-----------|---------|----------|-------|
| ME | M | ME | resample ME → pct_change(N months) | trivial all-monthly case |
| ME | M | W  | ❌ BLOCKED | monthly source cannot support weekly rebalance |
| ME | D | ME | ❌ BLOCKED | monthly source cannot support daily indicator |
| ME | D | W  | ❌ BLOCKED | monthly source cannot support daily indicator |
| D  | M | ME | resample ME → pct_change(N months) → reindex daily → resample ME | daily source, monthly everything else |
| D  | M | W  | pct_change(N × 21 days) → resample W-FRI | ×21 is correct and intended |
| D  | D | ME | pct_change(N days) → resample ME | day-count lookback, monthly rebalance |
| D  | D | W  | pct_change(N days) → resample W-FRI | day-count lookback, weekly rebalance |

BLOCKED combinations are rejected by `Orchestrator.validate_frequency_compatibility()`
before the Indicator layer is called.

## [2026-03-12] Frequency-Aware Market Data Sources

### source_frequency on BaseSource — "D" default, "ME" for monthly adapters
**Decision:** `BaseSource` declares a `source_frequency: str = "D"` class variable.
Monthly-native adapters (e.g. `PortfolioVisualizerSource`) override it to `"ME"`.
**Rationale:** The system has multiple custom data sources that are natively monthly
(PortfolioVisualizer exports, and anticipated future custom sources). These must be
distinguished from daily sources so downstream layers can detect mismatches. Putting
the declaration on the adapter is the right home — the adapter is the authority on
what its data looks like.
**Rejected:** A flag in the INI config per ticker — redundant with what the adapter
already knows, and creates a second source of truth that can diverge.
**Rejected:** Inferring frequency from the data at runtime — fragile, and moves
responsibility out of the adapter that owns it.

### Month-end normalization in BaseSource._normalize()
**Decision:** When `source_frequency == "ME"`, `_normalize()` snaps all dates to
true calendar month-end via `pd.offsets.MonthEnd(0)` before returning. This applies
to all monthly-native adapters automatically.
**Rationale:** Monthly sources use inconsistent anchor dates — some use last business
day, some use mid-month export dates, some use month-start. Normalizing to true
calendar month-end in one place (the base class) removes the inconsistency entirely.
The rule is: last calendar day of the month, not last business day. `MonthEnd(0)` maps
any date in a month to its last calendar day, including dates that are already month-end
(no-op).
**Rejected:** Normalizing in each adapter's `_fetch_raw()` — already present in
`PortfolioVisualizerSource`, but relying on each adapter to remember is fragile.
Centralizing in `_normalize()` makes it automatic for all future monthly adapters.

### source_frequencies field on PriceData
**Decision:** `PriceData` gains a `source_frequencies: dict[str, str]` field mapping
each ticker to its source's `source_frequency`. Populated by `MarketData.fetch()` by
reading `registry[config.source].source_frequency` for each ticker.
**Rationale:** The Orchestrator needs this information to validate compatibility. It
belongs on `PriceData` because that is the contract object that crosses the boundary
between the Market Data layer and the Orchestrator. Passing the registry to the
Orchestrator or re-deriving frequency information after the fact would violate layer
boundaries.
**Rejected:** Passing the registry directly to the Orchestrator's validation logic —
the registry is a Market Data layer concern. The Orchestrator should receive a
self-contained answer, not have to re-query another layer's internals.

### MarketData accepts registry parameter
**Decision:** `MarketData.__init__` gains an optional `registry: dict | None = None`
parameter (defaults to `{}`). The Orchestrator passes its registry so `MarketData`
can look up `source_frequency` per source when building `source_frequencies`.
**Rationale:** The registry is already available at the Orchestrator level. Passing it
into `MarketData` is the minimal, backward-compatible change that gives `MarketData`
the information it needs without restructuring the layer.
**Rejected:** Storing `source_frequency` in `TickerConfig` — would duplicate information
that the adapter already owns, and would require every INI file to declare the frequency
of its sources.

### validate_frequency_compatibility — Orchestrator, post-fetch
**Decision:** `Orchestrator.validate_frequency_compatibility(prices, model)` is a
`@staticmethod` called immediately after `market_data.fetch()` in the run loop, before
any indicator computation. It raises `FrequencyCompatibilityError` (a `ValueError`
subclass) if monthly-native source data is combined with sub-monthly trading frequency
or sub-monthly LBP units.
**Rationale:** The full picture — source frequencies (from `PriceData`) and model
configuration (trading frequency, LBP units) — is only available after fetch. The
Orchestrator is the only place that holds both simultaneously. Placing the check here
means it runs once, early, with a clear error, rather than producing silently wrong
indicator results. The `@staticmethod` design makes the check testable without
constructing a full `Orchestrator` instance.
**Rejected:** Validation in the Model layer — the Model layer does not have access to
source frequency information at load time.
**Rejected:** Validation in the Indicator layer — too late (computation has already
started) and the wrong layer's concern.
**Rejected:** Scattering checks across multiple layers — a single validation point
is auditable and produces a single, clear error message.

### FrequencyCompatibilityError caught per-model in batch loop
**Decision:** `FrequencyCompatibilityError` is caught by the existing per-model
`except Exception` in `Orchestrator.run()`. One model's frequency incompatibility
does not abort the batch run.
**Rationale:** Consistent with the existing failure-isolation pattern for all model
errors. A mis-configured model should be reported and skipped, not halt a multi-model
run that includes other valid models.

## [2026-03-10] Naming and Terminology Corrections

### strategy_store → model_store → model_config → model_store (final)
**Decision:** This layer went through three renames. Final state: folder
`src/tassall/model_store/`, entry point `model_store.py`, class `ModelStore`,
dataclass `Model` (renamed from `ModelConfig` — see below).
**Rationale (strategy_store → model_store):** `strategy_store` contradicted the
Strategy vs. Model terminology distinction — the layer loads model configs, not
strategy code.
**Rationale (model_store → model_config):** `_store` suffix expressed mechanism
rather than concern. Every other layer is named after its concern, not its mechanism.
**Rationale (model_config → model_store, final):** Once the dataclass was renamed
from `ModelConfig` to `Model`, the tension that drove the `model_config` name
disappeared. `ModelStore` now unambiguously means "the store for Model objects,"
which is correct and clear. The `_store` suffix is appropriate here because this
layer is explicitly an abstraction over a persistence mechanism (INI files today,
database tomorrow).
**Rejected:** `ModelConfigLayer`, `ModelLoader` — suffix expresses mechanism or
scaffolding, not concern.
**Rejected:** `model_config` as final name — only made sense when the dataclass
was called `ModelConfig`; redundant once the dataclass was renamed to `Model`.

### ModelConfig dataclass → Model
**Decision:** The `ModelConfig` dataclass is renamed to `Model`.
**Rationale:** A model is a model. `ModelConfig` was inherited from the pattern of
storing parameters in a "config" object, influenced by the PortfolioVisualizer UI
calling the parameter page "Model Configuration." In the TASSALL architecture,
`Model` means exactly one thing: a parameterized instance of a strategy. The
`Config` suffix added no information and created naming tension with the layer
responsible for loading it. Removing it makes the terminology match the documented
definition precisely.
**Rejected:** Keeping `ModelConfig` — the `Config` suffix implies the object is
merely configuration plumbing rather than a first-class domain concept.

### python -m pip over bare pip on Windows
**Decision:** Always invoke pip as `python -m pip` — never bare `pip`.
**Rationale:** On Windows, the system Python's `pip.exe` can appear on PATH before the
venv's pip even when the venv is activated, causing packages to install into the wrong
location. Using `python -m pip` guarantees the pip associated with whichever `python`
is active is used. Since `python` correctly resolves to the venv on this machine,
`python -m pip` always installs into the venv.
**Rejected:** Bare `pip` — unreliable on Windows due to PATH ordering; discovered through
direct experience during initial project setup.

### Shared test fixtures in conftest.py
**Decision:** Shared pytest fixtures live in `tests/conftest.py`. The first fixture added
is `basic_model` — a minimal valid `Model` reusable across all test files.
**Rationale:** pytest automatically discovers `conftest.py` and makes its fixtures available
to all tests without any import statement. Centralizing fixtures prevents duplicated setup
code across test files and ensures tests use a consistent baseline config.
**Rejected:** Defining fixtures inside individual test files — causes duplication and drift
as the number of test files grows.

## [2026-03-10] Market Data

### SOURCE|TICKER syntax for INI ticker tokens
**Decision:** `|` is used as the source/ticker separator in INI ticker tokens.
Format: `[SOURCE|]TICKER[:VALID_FROM[:VALID_TO]]`
**Rationale:** `:` is already used for date bound segments. `|` is unambiguous.
**Rejected:** `:` as source separator — ambiguous with date bounds.
**Rejected:** Separate INI key per ticker — too verbose.

### TickerConfig.source always resolved at parse time
**Decision:** `TickerConfig.source` is always a populated string — never `None`.
Resolution from model-level default happens in `ModelStore._parse_ticker()`.
No fallback logic exists downstream.
**Rationale:** Eliminates a class of bugs where a ticker reaches the Fetcher without
a resolved source. The Fetcher just does `registry[config.source]`.

### Short registry keys — YF, FRED, PV
**Decision:** Registry keys are `YF`, `FRED`, `PV`. These are stable external contracts.
Cache directory structure uses the short key: `data/cache/YF/`, `data/cache/FRED/`, etc.
**Rationale:** Short keys reduce noise in INI files and cache paths. They are the external
contract — do not rename without a migration plan for all INI files and existing cache dirs.

### `touch` → `ni` on Windows
The general rule: any Unix file-creation command in docs or agent instructions should
be read as `ni` on Windows.

### `pytest.approx` scope limitation
Works for scalar and tuple comparisons; does not compose correctly with pandas Series
element-wise equality. Use `np.allclose()` for Series/array floating-point comparison
in tests.

### Test NaN injection must target label, not position
`iloc[:N]` in a test that involves date windowing is fragile because the rows may not
survive the window. Always inject by label (`df.loc["2016-06-01", "adj_close"] = nan`)
and assert the date is present in the result before checking the value.

### Test assertion on ffill round-trips must use anchor dates, not resample
When testing a forward-filled daily series against expected monthly values, use
`monthly_prices.index.intersection(result.index)` to find the anchor dates actually
present in the daily index. Do NOT use `result.resample("ME").last()` — this picks up
the ffilled value from the prior month on months where the last business day precedes
the last calendar day, producing stale values that fail the assertion.

## [2026-03-09] Project Structure and Tooling Setup

### src/ layout adopted (not flat layout)
**Decision:** The Python package lives at `src/tassall/`, not `tassall/` at the repo root.
**Rationale:** The `src/` layout prevents accidental imports of source files during testing
and is the modern Python standard used by all well-maintained Python projects.
**Rejected:** Flat layout (`tassall/` at root) — simpler to look at but causes subtle import
bugs during testing and is considered legacy practice.

### pyproject.toml only — no setup.py, no requirements.txt
**Decision:** `pyproject.toml` is the single source of truth for dependencies, metadata,
and tool configuration.
**Rationale:** Modern Python standard (PEP 517/518). `requirements.txt` is a legacy pattern.
`setup.py` is superseded.
**Rejected:** `requirements.txt` — still common but not the correct modern approach for
a project with `pyproject.toml`.

### Layer entry points named after their folder
**Decision:** Each layer package has an entry point file named after the folder:
`indicators/indicators.py`, `signals/signals.py`, etc.
**Rationale:** Avoids the tab-confusion of every entry point being called `layer.py`.
The folder/file name duplication is an established Python convention (see stdlib: `os/os.py`).
**Rejected:** `layer.py` as the entry point name — descriptive but creates identical
filenames across all packages, causing confusion in editor tabs and agent context.

## [2026-03-09] Core Architecture Decisions

### contracts.py — single flat file at package root
**Decision:** All typed dataclasses (`PriceData`, `Model`, `IndicatorData`, etc.)
live in `src/tassall/contracts.py`. Every layer imports from `tassall.contracts`.
**Rationale:** These are shared layer contracts, not layer-private implementation details.
Centralizing them makes the contract boundaries explicit and prevents layers from
quietly defining their own types that drift from the agreed contracts.
**Rejected:** Scattering dataclasses into individual layer packages — makes contract
boundaries implicit and creates circular import risks.

### Strategy vs. Model — enforced terminology distinction
**Decision:** "Strategy" means the algorithm (code). "Model" means a parameterized
instance of a strategy (configuration). These terms are not interchangeable.
**Rationale:** The distinction maps directly to the code structure: strategy = class,
model = constructor arguments. Blurring the terminology leads to blurring in code.
**Rejected:** Using "strategy" for both concepts (common informal usage) — causes
confusion when discussing model configs vs. strategy implementations.

### Strategy registry dict — not an enum, not a string switch
**Decision:** Strategy resolution uses a registry dict in `src/tassall/strategies/__init__.py`
mapping string keys to strategy classes.
```python
STRATEGY_REGISTRY: dict[str, type[BaseStrategy]] = {
    "XDM": ExtendedDualMomentum,
}
```
**Rationale:** Registry keys are stable external contracts; class names are internal.
Decouples INI config files from implementation class names. Fails fast with a clear
error for unknown keys. First step toward a plugin system.
**Rejected:** Enum — closed set, requires changes in two places per new strategy,
wrong tool for an open-ended extensible list.
**Rejected:** String switch / if-elif chain — not extensible, not pluggable.

### shift(1) owned exclusively by Allocation layer
**Decision:** The 1-period lag that prevents look-ahead bias is applied once, in the
Allocation layer, and nowhere else.
**Rationale:** Having the shift in one place makes it auditable. `weights[t]` is always
and provably driven by `decisions[t-1]`. No layer above Allocation applies any shift.
**Rejected:** Applying the shift in Signal or Decision layer — distributes the
look-ahead bias prevention across multiple layers, making it harder to audit.

### Warmup truncation owned exclusively by Simulation layer
**Decision:** Warmup rows are dropped once, in the Simulation layer, when producing
`BacktestResult`. All upstream layers operate on the full window including warmup.
**Rationale:** Warmup data is needed for valid indicator computation and for debugging.
A single truncation point is auditable and prevents accidental early truncation from
corrupting indicator calculations.
**Rejected:** Truncating in Market Data or Indicator layer — would corrupt downstream
indicator calculations that depend on warmup window data.

## [2026-03-09] Configuration and Data Management

### One INI file per model
**Decision:** Each model gets its own INI file (`tdm.ini`, `adm.ini`, etc.).
A shared `defaults.ini` provides the `[DEFAULT]` section baseline.
**Rationale:** One file per model maps cleanly to a future database migration (each
file is essentially a row). Easier to version, diff, and manage individually.
**Rejected:** One giant INI file with all models — hard to diff, hard to selectively
gitignore, does not map to a DB schema.

### configs/private/ — gitignored proprietary models
**Decision:** Proprietary model configs live in `configs/private/`, which is gitignored.
`configs/reference/` holds canonical published model definitions and is committed.
**Rationale:** Separates publicly shareable reference implementations from proprietary
models that represent significant investment and should not be published.
**Rejected:** Storing all configs in one folder with selective gitignore patterns —
fragile and easy to accidentally commit a private file.

### data/ entirely gitignored — both cache and custom
**Decision:** `data/cache/` (fetched market data) and `data/custom/` (user-supplied data)
are both gitignored. Neither is committed.
**Rationale:** Fetched data is reproducible on demand. Custom data is often not owned
by the developer and cannot be published. Neither belongs in version control.
**Rejected:** Committing sample/test market data — creates licensing ambiguity and
bloats the repository.

### Indicator data is not cached
**Decision:** Only raw price data (CSVs) is cached. Indicator calculations are always
recomputed from cached prices.
**Rationale:** Indicator recalculation is fast. Caching indicators adds significant
complexity (cache invalidation when parameters change, cache format versioning).
**Rejected:** Caching indicator results — the complexity cost outweighs the performance
benefit given current computation speeds.
