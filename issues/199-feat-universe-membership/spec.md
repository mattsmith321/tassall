# Point-in-time universe membership (#199)

**Type:** feat - as-of dated membership-list universe files drive a
date-varying candidate set (membership windows on the availability mask) plus
an equal-weight rotating PORTFOLIO mode for the universe-relative benchmark
**Files:** `src/tassall/contracts.py`, `src/tassall/model_store/model_store.py`,
`src/tassall/model_store/universe_file.py` (new),
`src/tassall/market_data/market_data.py`, `src/tassall/simulation/simulation.py`,
`src/tassall/decisions/decisions.py`, `src/tassall/strategies/buy_and_hold.py`,
`configs/universes/example-top5.csv` (new), `configs/universe-demo.ini` (new),
tests, docs (see Docs)
**Branch:** feat/universe-membership  (this PR closes #199)
**Status:** GO v9 (approved for implementation; review #8 GO with one
non-blocking docs wording fix folded)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

Make survivorship-clean stock backtests expressible: a model's candidate set is
defined by a point-in-time membership list (who was in the universe as of each
ranking date), not by a hand-picked basket of today's winners. The existing
per-ticker `TICKER:start:end` grammar cannot express a name that leaves and
re-enters (24 of 52 distinct names in the top-20 history re-enter), so
membership becomes a first-class concept: a **set of validity windows per
ticker**, loaded from an **as-of dated membership CSV** and enforced through
the existing availability mask.

Verified foundation this design builds on (all confirmed against current code):

- `TickerConfig.valid_from/valid_to` do not trim prices; they feed
  `MarketData._build_availability_mask` (`market_data.py`). The prices frame
  keeps full history.
- Indicators compute LBP on the full price history, then NaN out
  (date, ticker) cells where availability is False
  (`indicators.py::_apply_availability`). So a ticker's pre-membership history
  feeds its lookback at the moment it becomes available, while an unavailable
  ticker cannot be ranked. This is exactly "membership gates tradeability,
  data availability gates rankability" - already implemented for single
  windows.
- `signals.py::_select_top_n` already excludes NaN scores before ranking,
  fills fewer than N slots when fewer valid tickers exist, and warns on
  all-NaN live rows. `allocation.py` already equal-weights over filled slots
  only. The confirmed drop-out semantics (forced exit at next rebalance) are
  therefore *emergent* from the mask - no signal/allocation changes needed.

The one genuinely new engine behavior is the equal-weight rotating-universe
benchmark: PORTFOLIO buy-and-hold currently requires an all-live constituent
period (`buy_and_hold.py::_all_live_periods`) and never re-normalizes over a
changing live set, so it gains a membership mode.

## Scope

In scope:

- As-of dated membership CSV format + loader (`universe_file` model key).
- `TickerConfig.membership` windows and their enforcement in the availability
  mask.
- Membership-aware suppression of the three warning paths that would otherwise
  spam on a rotating universe (leading shortfalls, trailing coverage gaps,
  partial-last-row candidates).
- Decision-layer defensive fallback when possession is offensive but no
  offensive asset is eligible.
- PORTFOLIO membership mode (equal-weight over eligible, renormalizing at
  rebalance) so `benchmark_ticker: MODEL|<EW model>` expresses the
  universe-relative benchmark via the existing #258 machinery.
- Shipped example universe + demo models; docs + decision-log entry.

Out of scope: everything in Deferred.

## Design

All decisions below are owner-approved (issue #199 discussion, 2026-09-03/05).

### D1. Universe file: as-of dated membership CSV

A plain-text CSV, UTF-8. Each row is one ranking snapshot: the date the
ranking is knowable (its as-of date), then the members it names
(owner-directed format change, 2026-09-05, chosen so the future Norgate
quarterly constituent lists are the SAME format with more rows - no second
loader):

```
# source: finhacker.cz top-20, retrieved 2026-09-03   <- comments allowed
1999-12-31,MSFT,GE,XOM,WMT,INTC
2000-12-31,MSFT,GE,XOM,WMT,PFE
2001-12-31,MSFT,GE,XOM,WMT,INTC
```

Rules:

- Blank lines and lines starting with `#` are skipped.
- Each data row: `AS_OF_DATE,TICKER[,TICKER...]` - an ISO `YYYY-MM-DD` date,
  then one or more ticker tokens; fields are comma-split and
  whitespace-stripped; ragged row lengths are fine.
- **As-of convention:** the row date is the date the ranking is knowable
  (for finhacker, the year-end ranking date; writing the calendar year end
  when the exact last trading day differs is fine - it only delays
  activation, never creates look-ahead). The file stays a verbatim
  transcription of the source; the loader owns the interval semantics (D2).
- Row cadence is free: annual today, quarterly (Norgate) later, mixed if a
  source changes cadence. There is no gap detection - with free cadence a
  long interval is legitimate, so the old contiguity guard is impossible;
  what remains is the strictly-increasing-dates rule.
- Tokens are **bare tickers only**. A token containing `|`, `:`, or `>` is a
  hard error (`ModelError`) - source routing, validity bounds, and inline
  chains belong to the INI grammar, not universe files. Tokens are used
  verbatim (no case folding), consistent with INI ticker parsing.
- Hard errors (all `ModelError`, fail fast at load): file missing; no data
  rows; rows not in strictly increasing date order (equal or out-of-order
  dates); duplicate ticker within a row; empty ticker token; unparseable
  date (including bare years - the pre-change format is rejected, not
  silently reinterpreted).

### D2. Expansion to membership windows (interval semantics)

The rows form a step function; each row's membership is in force from just
after its as-of date until the next row's as-of date:

- Row i with as-of date `D_i` contributes, for each of its tickers, the
  window `[D_i + 1 day, D_(i+1)]` (inclusive), where `D_(i+1)` is the next
  row's as-of date.
- A ticker present in consecutive rows gets one continuous merged window;
  absent-then-back gets a second window (re-entry).
- The **last row's windows are open-ended** (`valid_to = None`): the newest
  ranking stays in force until the user appends the next row, so open-ended
  runs keep working between updates.
- The annual finhacker case reduces exactly to the previously specced
  behavior: `1999-12-31` rows yield calendar-year-2000 windows.
- **The boundary lag is accepted by design** (generalizing the January lag):
  with signal_close signals and Allocation's shift(1), the holding period
  immediately after an as-of date is decided at that as-of date's close,
  which falls inside the *prior* window, so a newly entered name first
  becomes pickable one period later. This is conservative (never uses a
  ranking before its as-of date), affects only the names that changed
  between rows, and applies uniformly at every rotation date - annual or
  quarterly. Do NOT shift valid_from back onto the as-of date itself; that
  risks a genuine look-ahead for models signaling before the ranking is
  published.

### D3. Contract: `TickerConfig.membership`

`contracts.py::TickerConfig` gains one field:

```python
membership: tuple[tuple[date, date | None], ...] | None = None
```

- `None` (the default) = no membership constraint; every existing model is
  untouched.
- Non-None = sorted, non-overlapping windows `(valid_from, valid_to)` with
  `valid_to = None` meaning open-ended (only ever the last window).
- Produced ONLY by ModelStore universe-file expansion - never by the ticker
  token grammar. Docstring must say so.
- This is a field addition to an existing dataclass in `contracts.py` (the
  hard rule: all dataclasses live there; no new home needed).

### D4. Model key: `universe_file`

New model-level INI key, parsed in `ModelStore._hydrate`:

- Value: a path. Absolute is used as-is; relative resolves against the
  ModelStore config root (`self._config_dir`), the same convention as
  `backfills.ini` / `riskfree.ini`. Lab INIs therefore reference lab-side
  universe files naturally when run from the lab root.
- **TAA strategies (XDM, BAA):** `universe_file` supplies the offensive
  universe. Each file ticker becomes a `TickerConfig` via the normal
  `_parse_ticker` path on the bare token (model default source; registry
  backfill chains apply as usual) with `membership` populated.
  `offensive_tickers` and `universe_file` together is a `ModelError`.
  `defensive_tickers` and `possession_tickers` stay explicit static lists.
  An empty `possession_tickers` still derives possession from the offensive
  universe (existing behavior); with membership, the derived possession gate
  reads "any current member beats risk-free", which is coherent and allowed.
- **PORTFOLIO strategy:** `universe_file` supplies the constituents
  (`Model.tickers`). `tickers` and `universe_file` together is a
  `ModelError`; `portfolio_weights` present with `universe_file` is a
  `ModelError` (weights are implicitly equal over the currently-eligible
  set - see D8). `rebalance_frequency` keeps its normal meaning (default
  `YE`). `PortfolioConfig.weights` is hydrated to an empty list in this mode
  and the `len(weights) == len(tickers)` validation is skipped for it.
- **ASSET strategy:** `universe_file` is a `ModelError`.
- **Role disjointness (hard validation):** a universe-file ticker symbol may
  not also appear in any other ticker role of the same model
  (offensive/defensive/possession/tickers, risk-free, benchmark, inflation).
  Rationale: several consumers key configs by bare ticker
  (`{c.ticker: c for c in configs}` in `_build_availability_mask` and
  `_partial_candidates`); a symbol collision would make membership
  enforcement order-dependent. Fail fast with the role named in the message.
- Parsing/expansion lives in a new module
  `src/tassall/model_store/universe_file.py` (house pattern:
  `backfill_registry.py`), exposing a function that returns
  `{ticker: windows}` given a path. `model_store.py` maps that onto
  TickerConfigs.
- **`universe_file` is NOT a Model field and is NOT overridable** (reviews
  #1/#2). The path is consumed entirely at load time inside `_hydrate`; the
  hydrated Model carries only the expanded TickerConfigs with membership.
  Because it is not a Model field, `--set universe_file=...` is rejected at
  CLI parse time by the EXISTING unknown-field path
  (`presentation/cli.py::_coerce_value`, "Unknown Model field:
  'universe_file'. Valid fields: [...]") - that existing rejection IS the
  contract; no orchestrator-side guard is added (review #2: it would be
  unreachable, `_coerce_value` runs first). A test pins the rejection.
  Sweep support is NOT added (see Deferred).
- **`--set portfolio_weights=...` is forbidden on a membership PORTFOLIO**
  (review #2): D8 uses implicit equal weights, so the override would
  otherwise be silently ignored. `orchestrator.py::_apply_portfolio_overrides`
  (which receives the model) raises `ValueError` when any `model.tickers`
  config carries membership: "portfolio_weights cannot be overridden on a
  universe_file model - weights are implicitly equal over the eligible
  members". Post-hydration override test required.
- **Overriding the universe-owned ticker role is forbidden** (review #1):
  when the model's owned role (`offensive_tickers` for TAA, `tickers` for
  PORTFOLIO) carries membership (any config has `membership is not None`),
  an override of that role raises `ValueError` with a message naming
  `universe_file` as the owner. Other ticker-role overrides
  (defensive/possession/risk-free/benchmark) remain legal.
- **Disjointness is a shared validator re-run after overrides** (review #1):
  the role-disjointness check is a module-level function in `model_store.py`
  (e.g. `validate_universe_role_disjointness(model)`) taking the final Model,
  called both from `_hydrate` and from the Orchestrator's existing
  final-model validation seam (`_validate_model_overrides`), mirroring how
  MODEL-reference validation is re-run after overrides. A
  `--set defensive_tickers=MSFT` colliding with a universe member therefore
  fails post-override too.

### D5. Availability mask: membership windows

`market_data.py::_build_availability_mask` additionally sets availability
False for any date outside the union of a config's membership windows (when
`membership` is not None). Existing NaN and valid_from/valid_to logic is
unchanged and composes (universe-file configs have both bounds None). Use a
small helper (e.g. `_membership_mask`) to keep the method under the
complexity gate.

**Indicator availability projection reads the canonical as-of row**
(reviews #4/#6). `indicators.py::_apply_availability` currently reindexes
availability onto score labels with `method="ffill"`, which can consume
non-canonical rows: an exact nominal-label row, or any intervening
off-calendar/synthetic row between the last canonical row and the label.
The shipped universe-relative configuration makes this reachable:
`fetch_composite` unions the MODEL benchmark's nominal labels into the real
frame and reindexes real tickers' availability onto those synthetic-only
rows with `fill_value=False`. On a Friday January 1 holiday the benchmark
injects an exact January 1 row where every real ticker is False, so TAA
would mask the whole offensive universe at the boundary decision row while
the D8 benchmark deliberately reads December 31 - breaking the "same
information date / both sides rotate at the same moment" guarantee.

Fix in the Indicator layer, without changing the raw `PriceData.availability`
contract, with a **model-scoped projection switch** (reviews #6/#7): when
ANY ticker in the TAA model carries membership, the canonical projection
applies to **every Indicator column participating in that model's decision**
- membership columns, the possession universe including the static
risk-free ticker, and the defensive universe. For each score label L, the
availability value is taken from the last `PriceData.trading_calendar` row
at or before L (False when none exists). Review #7's rationale: a
column-scoped split would put one decision on two information dates - at a
synthetic January 1 row the offensive membership columns would read
December 31 while the static risk-free column went NaN on the exact row,
flipping ABSOLUTE possession to defensive against an equally-masked (empty)
defensive universe, so the holding matches neither universe and D7 cannot
fall back. One decision, one information date.

**Membership-free models keep the existing ffill projection verbatim on
every column** - the old behavior is load-bearing for membership-free
composite, validity-bounded, and partial-terminal shapes, and must not
shift (review #6 withdrew the too-strong claim that a full-index calendar
fallback makes a broad change behavior-identical: `_build_trading_calendar`
runs before `fetch_composite` expands availability, so synthetic rows can
postdate the calendar; review #7 confirmed the model-scoped split is the
one that keeps them byte-identical and is implementable, since the caller
holds both the Model and the PriceData). `_apply_availability` gains the
trading calendar and the model-scoped switch from its caller. Controls: the
static exact/intervening synthetic-label test runs on a MEMBERSHIP-FREE
model; the no-universe acceptance run (TDM byte-identical to main)
additionally guards shelf models.

**Structural memo key (review #1):** `membership` is behavior-determining, so
`market_data.py::_config_key` (line 65) must include it in the per-config
tuple that `_pricedata_key` builds. Without this, two batch variants with
identical ticker/source/bounds but different membership windows would reuse
the first variant's availability mask and coverage results from the
worker-local memo. Update the documented cache contract accordingly and add
a cache-isolation regression test (same tickers, different windows, one
batch: distinct keys, distinct masks).

Everything downstream is untouched and produces the confirmed semantics:

- **Drop-out = forced exit at the next rebalance.** A dropped name's score
  goes NaN at the next signal date; `_select_top_n` cannot pick it; the
  ranking winner among eligible names takes the slot.
- **Ranking always runs over the currently-eligible subset** (NaN-excluded
  ranking, partial slot filling, allocation renormalization over filled
  slots - all existing behavior).
- Pre-membership price history still feeds the lookback (prices are not
  trimmed), and a just-listed name with no history correctly cannot be
  ranked.

### D6. Membership-aware warning suppression

Three existing diagnostics treat "unavailable" as "problem". With a rotating
universe they would fire on every ex-member or late-entering member and drown
real signals. The rule in all three: **unavailability explained by membership
is expected and silent; a data hole *inside* a membership window keeps its
flag** (that flag is exactly the survivorship-honesty signal we want, e.g. a
member whose Yahoo history is missing).

- **Partial last row** (`market_data.py::_partial_candidates`): skip a ticker
  whose membership is present and whose windows do not contain the anchor
  date. This generalizes the existing valid_from/valid_to skip at the same
  spot and preserves the #292 machinery for genuine members.
- **Coverage runs against membership intervals, not the raw window**
  (review #1 rewrite). For a ticker with membership, ALL coverage evaluation
  (`_check_coverage`: significant-internal-NaN `DataCoverageError`, trailing
  gaps, no-data handling) is restricted to its *effective segments*: each
  membership window intersected with `[window_start, window_end]`, with
  boundaries canonicalized to the trading calendar (segment start = first
  canonical row >= `valid_from`; segment end = last canonical row <=
  `valid_to`, or the window end / horizon for the open-ended window). The
  membership-aware path receives the already-built `trading_calendar` from
  the `fetch` call site; boundary comparisons never use literal calendar
  dates (a membership ending Dec 31 with a last market row of Dec 29 is
  fully covered - the #203/#222 canonicalization discipline).
  - A NaN run wholly outside every segment is ignored: no
    `DataCoverageError`, no gap.
  - A significant NaN run *inside* a segment still raises
    `DataCoverageError`; a segment whose data ends before the segment's
    canonical end still emits a trailing gap. These are the genuine
    member-without-data flags - the survivorship-honesty signal - and must
    survive.
  - **Coverage is evaluated and reported per segment** (review #2): a
    membership ticker may emit MULTIPLE `CoverageGap` records, one per
    deficient segment; a later covered re-entry segment never masks an
    earlier segment's deficiency, and full-series data bounds are never used
    across segments. Per record: `window_start`/`window_end` are the
    segment's canonicalized bounds, `data_start`/`data_end` are the first/
    last observed rows within that segment; an all-NaN segment falls back to
    `(segment_start, segment_start)` (the #292 zero-True convention). The
    `CoverageGap` docstring's "one per ticker" framing is revised
    accordingly; the dataclass shape is unchanged.
  - **Trailing precedence over partial detection becomes segment-aware**
    (review #3): `_append_partial_last_row_gaps` currently collapses every
    trailing record into a ticker-only `trailing_tickers` suppression set,
    and `_detect_partial_last_row` skips any ticker in it. With per-segment
    records, only trailing records whose `window_end` reaches the current
    partial anchor may suppress a partial flag; a deficient *historical*
    segment must not mute a genuine #292 partial warning for a re-entered
    ticker that is active at the anchor. Orchestrator per-record logging and
    Excel's `any(trailing)` summary marker tolerate multiple records
    unchanged, but the docs must note that a historical segment gap can now
    yellow-highlight the model End Date marker.
  - A ticker whose windows do not intersect the run window at all (a wholly
    future member on a short run) is excluded from coverage entirely: no
    trailing/no-data warning, and its leading-shortfall clip (below) counts
    zero periods.
- **Leading asset shortfalls** (`simulation.py::_taa_leading_asset_shortfalls`
  and `_buy_and_hold_leading_asset_shortfalls`): for a ticker with
  membership, count the leading unavailable run starting at the later of the
  window start and the ticker's first membership `valid_from` (clip the
  window index before counting; a first `valid_from` beyond the window end
  clips to nothing and counts zero). Within that leading run, **only
  membership-active periods count** toward `AssetLeadingShortfall.periods`
  (review #2): periods falling in a gap between membership windows are
  membership-explained and silent, consistent with the D6 rule. A
  member-from-1995 in a 1990 window is not a shortfall; a member-since-1990
  whose data starts 1995 still is.
  `_effective_universe_members` must carry TickerConfigs (not bare names) so
  the role loop can see membership; adjust its return type and the two
  consumers in the same file.

### D7. Decision layer: defensive fallback on an empty offensive set

`decisions.py::_build_final_assets`: on rows where confirmed possession is
`"offensive"` but every offensive slot is None/NaN AND at least one defensive
slot is filled, mirror the defensive slots instead and set that row's
`final_possession` to `"defensive"`. Log one compact WARNING per run (count +
first/last date, house style per #269). Warmup rows (possession NaN) are
untouched. This cannot trigger for the top-20 milestone (20 members always)
but defines the degenerate-universe semantics instead of leaving a dead NaN
period.

**Audit contract (review #1):** the Decision layer is no longer pure
pass-through on these rows, and `DecisionData.decisions` must say so. On a
fallback row: `signal_reason` keeps the Signal layer's recommendation
(`best_asset`), `final_reason = DecisionReason.PUNT.value` (PUNT already
means "fell to defensive/offensive cross", `contracts.py::DecisionReason`),
`overridden = True`, `override_cause = "no_eligible_offensive"` (module
constant). All other rows keep the existing pass-through values
(`final_reason = best_asset`, `overridden = False`, `override_cause = None`).
The `decisions.py` module docstring and the `DecisionData` docstring in
`contracts.py` currently describe unconditional pass-through
(`overridden=False` on all rows) and must be revised in the same change, as
must the Decision-layer pass-through / deferred-override text in
`docs/ARCHITECTURE.md` and `docs/layers/decisions.md`: pass-through remains
the rule, the single universe-emptiness fallback is now implemented, and
discretionary Decision override logic stays deferred.

### D8. PORTFOLIO membership mode (the equal-weight benchmark)

Activated when the PORTFOLIO model's constituents came from a universe file
(detect: any `tc.membership is not None` in `model.tickers`; helper
`_is_membership_portfolio`). The existing static-list path, including the
composite `_all_live_periods` behavior (#245 regression-pinned), is untouched.

Mechanics (`buy_and_hold.py`, new row builder alongside
`_portfolio_weight_rows`):

- **Eligibility is an as-of snapshot, not a period aggregate** (review #1
  rewrite - `.resample().max()` over a bucket straddling January 1 would
  mark BOTH the old and new universes eligible and equal-weight their
  union). Eligibility for period t is a **single unified snapshot**
  (review #3 simplification): the as-of row for period t is the last
  `PriceData.trading_calendar` row at or before the *prior* period's label
  (the same information date as a signal_close decision), and a ticker is
  eligible iff `prices.availability` is True for it on that row. Because the
  availability mask already encodes membership AND data (D5), one lookup
  covers both - there are no separate membership/data halves to drift apart:
  - Nominal labels are never consulted for eligibility (review #2: when
    January 1 falls on a Friday market holiday, the prior `W-FRI` label is
    January 1, but the as-of row is December 31 - the OLD universe holds,
    no manufactured dead week).
  - A member missing on the terminal canonical row of the prior period (the
    #292 partial-last-row shape) is ineligible for period t even if it had
    data earlier in that period - exactly as the TAA signal masks it, so
    the benchmark can never hold a name the strategy could not select
    (review #3).
  For the very first row of the allocation index (no prior period), the
  as-of row is that period's own last canonical row at or before its label
  (documented bootstrap; still a single canonical row). This gives the EW
  benchmark the identical one-period rotation lag as the TAA side (D2): a
  January-straddling bucket is still earned by the OLD universe, and the
  new universe first applies the following period - both sides of the
  universe-relative comparison rotate at the same moment.
- **A membership transition forces a rebalance** (review #6): targets reset
  to equal weight over the eligible set at every scheduled rebalance date
  (same `rebal_dates` computation as today) AND at every period whose
  eligibility set differs from the prior period's. Without this, a
  quarterly-cadence universe under the default annual
  `rebalance_frequency` would hold departed members for months while TAA
  rotates - breaking the same-moment guarantee at any cadence other than
  the accidentally aligned annual one. `rebalance_frequency` keeps its
  meaning as the scheduled drift-reset cadence *between* transitions; no
  hydration-time cadence/alignment constraint is imposed.
- Ineligible tickers get 0 weight. If no ticker is eligible, the row is
  all-NaN (dead period), matching the composite gap convention. **Recovery
  resets immediately** (review #1): the first eligible period after an
  all-NaN stretch re-enters at target weights without waiting for the next
  scheduled rebalance, mirroring `_portfolio_weight_rows`' `was_eligible`
  convention for composite gaps (recovery is itself an eligibility-set
  change, so the transition rule subsumes it).
- Between rebalances, weights drift per ticker. The drift must be
  **per-ticker NaN-tolerant**: a ticker with a NaN return that period keeps
  its weight (frozen), others grow by their return, then the row
  renormalizes. Do NOT reuse `_drift_portfolio_weights` - it freezes the
  entire row when ANY column is NaN, and a rotating-universe frame always
  has NaN columns (non-members without data), which would silently disable
  drift everywhere.
- A departed member therefore exits at the first period after its departure
  becomes visible in the as-of snapshot - the transition-forced rebalance -
  which is the identical timing to TAA's forced exit at any cadence
  (review #6 reconciliation: there is no longer a "held until the next
  scheduled rebalance" window; the transition IS the rebalance).
- `chosen_assets` keeps the existing stub shape (one `final_asset_i` column
  per constituent). With 20+ constituents this is wide but harmless;
  accepted cosmetic.

The universe-relative benchmark is then pure configuration:
`[Top20-EW]` = PORTFOLIO + the same `universe_file`, and the strategy model
sets `benchmark_ticker: MODEL|Top20-EW`, riding the #258 composite seam with
no new plumbing. `validate_frequency_compatibility` stays exactly where it is
(guardrail); the composite assembly seam is untouched.

### D9. Shipped example (frozen, engine-side)

- `configs/universes/example-top5.csv`: the top-5 subset of the maintainer's
  real finhacker top-20 transcription, rows 1999-2002 (verified 2026-09-05,
  all tickers still YF-fetchable):

  ```
  # illustrative subset: top-5 of the finhacker.cz year-end top-20 by market
  # cap; row date = ranking as-of date, in force until the next row's date
  1999-12-31,MSFT,CSCO,WMT,GE,XOM
  2000-12-31,XOM,GE,CSCO,PFE,WMT
  2001-12-31,MSFT,XOM,C,WMT,GE
  2002-12-31,MSFT,XOM,WMT,C,PFE
  ```

  This is real point-in-time data exercising every mechanism: MSFT drops out
  in 2000 and re-enters 2001, PFE drops out in 2001 and re-enters 2002
  (re-entry windows), C enters 2001 (late entrant), GE exits after 2001
  (drop-out), and the 2002 row demonstrates the open-ended tail.
- `configs/universe-demo.ini`:
  - `[Universe-Demo]`: XDM, `universe_file: universes/example-top5.csv`,
    explicit `defensive_tickers: RISKFREE`, monthly, pinned
    `start_date`/`end_date` (2000-01-01 / 2003-12-31) for reproducibility,
    `benchmark_ticker: MODEL|Universe-Demo-EW`.
  - `[Universe-Demo-EW]`: PORTFOLIO, same `universe_file`,
    `rebalance_frequency: YE`, `status: benchmark`.
  Real research universes (the finhacker top-20) live lab-side per the #70
  split; this repo ships only the frozen demonstration.

## Implementation

Suggested sequencing (each tier leaves the suite green):

1. `contracts.py` field + `universe_file.py` (parse + expand, fully
   unit-tested in isolation).
2. `model_store.py` hydration: key parsing, path resolution, strategy
   dispatch, exclusivity + disjointness validation.
3. `market_data.py`: mask generalization, partial-candidates skip,
   trailing-gap suppression.
4. `simulation.py`: leading-shortfall suppression (incl.
   `_effective_universe_members` returning configs).
5. `decisions.py`: defensive fallback.
6. `buy_and_hold.py`: membership mode.
7. Example configs, docs, decision-log entry.

## Tests

New file `tests/test_universe_file.py`:

- Parse: comments/blank lines skipped; ragged rows; verbatim tokens.
- Errors: missing file, empty file, equal/out-of-order dates, duplicate
  ticker in a row, empty token, token with `|`/`:`/`>`, unparseable date
  incl. a bare-year row (pre-change format rejected, not reinterpreted).
- Expansion (interval semantics): row `D_i` yields `[D_i + 1, D_(i+1)]`
  windows; a ticker in consecutive rows merges to one window; re-entry
  yields two windows; last row is open-ended; single-row file works; annual
  `-12-31` rows reproduce exact calendar-year windows; a quarterly-cadence
  fixture (Norgate shape) expands correctly; mixed cadence works.

`tests/test_model_store.py` additions:

- TAA hydration populates `offensive_tickers` with membership; default
  source + registry chain applied to bare tokens.
- PORTFOLIO hydration populates `tickers`; empty weights accepted in this
  mode only.
- Errors: `universe_file` + `offensive_tickers`; + `tickers`; +
  `portfolio_weights`; on ASSET.
- Role-collision: a **parametrized** test covering EVERY non-owned role
  (defensive, possession, risk-free, benchmark, inflation for TAA; the
  analogous set for PORTFOLIO) via the shared
  `validate_universe_role_disjointness` (review #1).
- Relative path resolves against config root; missing file fails fast.

Override-seam tests (review #1, `tests/test_orchestrator.py` or the existing
override test home):

- `--set universe_file=...` is rejected at CLI parse by the existing
  unknown-field path (pin `_coerce_value`'s "Unknown Model field" error for
  this key) (review #2).
- `--set portfolio_weights=...` on a membership PORTFOLIO fails with the
  `_apply_portfolio_overrides` guard, post-hydration (review #2); it still
  works on a static-list PORTFOLIO.
- Overriding the universe-owned role (`offensive_tickers` on a
  universe-file TAA model; `tickers` on a universe-file PORTFOLIO) fails.
- A legal role override that collides with a universe member
  (`--set defensive_tickers=MSFT`) fails via the post-override re-run of the
  shared disjointness validator.

`tests/test_market_data.py` additions:

- Multi-window availability: False before first window, True inside, False
  in the gap, True in the re-entry window, True open-ended after the last
  window's start; composes with NaN data (no data + in-membership = False).
- Cache/memo isolation (review #1): two models with identical
  ticker/source/bounds but different membership windows produce distinct
  `_pricedata_key` values and distinct availability masks within one batch.
- `_partial_candidates` skips an anchor-outside-membership ticker and keeps
  a member (pin against #292 regressions).
- Membership-interval coverage (review #1):
  - a significant NaN run wholly between two membership windows raises no
    `DataCoverageError` and emits no gap;
  - a significant NaN run inside a window still raises `DataCoverageError`;
  - trailing gap suppressed for an ex-member whose data outlives membership;
    kept for an open-ended member whose data ends early;
  - a wholly future member (first window beyond the run window) emits
    nothing;
  - a membership window ending Dec 31 whose last canonical market row is
    earlier that week (weekend/holiday year end) is fully covered - no gap;
  - per-segment records (review #2): an all-NaN first segment followed by a
    covered re-entry segment emits one gap with the
    `(segment_start, segment_start)` fallback bounds; an earlier segment's
    trailing shortfall followed by a covered re-entry segment emits that
    segment's gap - neither is masked by the later data;
  - segment-aware trailing precedence (review #3): an earlier deficient
    segment plus a covered re-entry whose final canonical row is partial
    still emits the #292 partial gap - the historical trailing record does
    not suppress it; a trailing record reaching the anchor still does.

`tests/test_simulation.py` additions:

- Leading shortfall suppressed for a late-entering member; still flagged for
  a member whose data starts after its membership opens; periods inside a
  gap between membership windows do not count toward
  `AssetLeadingShortfall.periods` (review #2).

`tests/test_decisions.py` additions:

- Offensive-possession row with all-None offensive slots and filled
  defensive slots mirrors defensive and flips `final_possession`; warmup
  rows untouched; normal rows untouched.
- Audit contract (review #1): fallback rows carry `signal_reason =
  best_asset`, `final_reason = punt`, `overridden = True`,
  `override_cause = "no_eligible_offensive"`; pass-through rows keep the
  existing values; the aggregated WARNING reports count + first/last dates.

`tests/test_buy_and_hold.py` (or the strategy's existing test home)
additions:

- Membership mode: equal weight over the eligible subset at each scheduled
  rebalance; ineligible = 0; drift between rebalances; per-ticker NaN freeze
  (a dead column does not freeze the row); empty-eligible period is all-NaN.
- Transition-forced rebalance (review #6): an eligibility-set change between
  periods resets targets immediately - a departed member exits at the first
  period after its departure is visible, even mid-`rebalance_frequency`
  cycle; an unchanged eligibility set between scheduled rebalances only
  drifts.
- Cadence alignment, engine-level (review #6): quarterly-cadence and
  deliberately unaligned (e.g. quarterly snapshots + annual
  `rebalance_frequency`) TAA-vs-EW boundary tests assert both sides rotate
  at the same period at every snapshot date - the loader-only quarterly
  fixture does not cover this.
- Year-boundary as-of tests, monthly AND weekly (reviews #1/#2): the period
  containing January 1 is earned by the OLD universe's equal weights; the
  NEW universe first applies the following period. The weekly case uses a
  **January-1-on-a-Friday-holiday** calendar shape (prior `W-FRI` label =
  Jan 1, last canonical row = Dec 31), proving eligibility reads the
  canonical row: no dead week, OLD universe holds - a midweek January 1
  would not expose the defect. Must pass under the unified snapshot.
- Unified-snapshot regression (review #3): a member with availability True
  earlier in the prior period but False on its terminal canonical row (the
  #292 partial shape) is INELIGIBLE for the next period - the benchmark
  never holds a name the TAA signal masked.
- End-to-end boundary alignment (reviews #4/#7, `tests/test_indicators.py`
  + an Allocation-level assertion): with an exact synthetic/off-calendar
  January 1 label present (real tickers False on it, as `fetch_composite`
  produces), a membership model's projection reads the December 31
  canonical row on EVERY decision column - the assertion covers the
  membership columns AND the risk-free possession comparison AND the
  defensive scores (review #7: possession must stay offensive, not flip
  defensive-against-an-empty-universe) - so the strategy's boundary-period
  holding comes from the OLD universe and matches the EW benchmark's
  rotation; the terminal-canonical-False (#292 partial) case is also
  pinned through the projection.
- Membership-free control (reviews #6/#7): on a model with NO membership
  tickers, every column keeps the existing ffill projection verbatim
  against BOTH an exact synthetic-label row and an intervening
  non-canonical row - the membership-free composite / validity-bounded /
  partial-terminal shapes must not shift.
- Recovery (review #1): the first eligible period after an all-NaN stretch
  re-enters at target weights immediately.
- Static-list and composite (`_all_live_periods`) paths byte-identical to
  main (regression pin).

Acceptance criteria:

- Full suite green; CI gate set clean (ruff, xenon max-absolute B, the rest
  per `docs/AGENTS.md`).
- Real CLI run: `tassall Universe-Demo --excel-results` completes with the
  MODEL benchmark, with zero membership-explained warnings (no leading
  shortfall for PFE-style late entries, no trailing/partial noise for
  INTC-style exits), and the year-boundary rotation visible in the Excel
  Trades/Model tabs.
- `tassall Universe-Demo-EW` runs standalone.
- A no-universe control model (any shelf model, e.g. TDM) is byte-identical
  to main.

## Constraints

- xenon complexity gate: max-absolute B, cyclomatic complexity <= 10 - the
  mask, hydration dispatch, and weight-row builders must use helpers rather
  than inlined branching.
- ALL dataclasses stay in `contracts.py`; `universe_file.py` holds functions
  only (windows are plain tuples).
- Layer boundaries: membership enforcement lives in Market Data's
  availability mask; no downstream layer reads the universe file; shift(1)
  stays Allocation-only; warmup truncation stays Simulation-only; resampling
  ownership unchanged; `validate_frequency_compatibility` stays immediately
  after fetch/fetch_composite in the Orchestrator.
- Registry keys and the ticker-token grammar are unchanged.
- No new dependencies. Plain hyphens in all prose/comments/log strings (no
  em-dashes).

## Docs

- `docs/layers/model-store.md`: `universe_file` key, file format, as-of
  interval convention, expansion + validation rules.
- `docs/layers/market-data.md`: membership in the availability mask;
  membership-interval coverage (per-segment records, segment-aware trailing
  precedence); suppression semantics ("membership-explained is silent,
  member-without-data still flags"); the `_pricedata_key` cache contract now
  including membership; note that a historical segment gap can
  yellow-highlight the Excel End Date marker (review #3).
- `docs/layers/strategies.md`: PORTFOLIO membership mode (as-of eligibility,
  recovery); XDM drop-out / defensive-fallback semantics.
- `docs/layers/decisions.md` (review #1): the universe-emptiness fallback
  and its audit-row contract; pass-through no longer unconditional.
- `docs/layers/indicators.md` (reviews #4/#8): the availability projection
  split stated explicitly - membership-enabled TAA models read the canonical
  as-of row per score label on every decision column; membership-free models
  keep the ffill projection. Never describe the canonical projection as
  unconditional.
- `docs/layers/simulation.md`: leading-shortfall membership baseline.
- `docs/MODEL-CONFIG.md`: `universe_file` field row + example.
- `docs/ARCHITECTURE.md`: update the "Deferred / Future" dynamic-universes
  entry - membership-driven rotation is now implemented (#199); anything
  beyond membership (rule-driven or screened universes) stays deferred.
  ALSO update the Decision-layer pass-through / deferred-override text
  (review #1): the universe-emptiness fallback is implemented; discretionary
  Decision override logic stays deferred.
- Decision-log entry in `docs/decisions/2026-09.md` + `docs/DECISIONS.md`
  index line: the dynamic-universe membership decision (windows on the
  availability mask, forced exit at next rebalance, membership-aware
  diagnostics, EW benchmark via PORTFOLIO membership mode, universe-relative
  evaluation rationale).

## Files

- `src/tassall/contracts.py` - `TickerConfig.membership` field + docstrings
  (incl. the `CoverageGap` per-segment framing and `DecisionData`
  pass-through revision).
- `src/tassall/model_store/universe_file.py` - new: parse + expand.
- `src/tassall/model_store/model_store.py` - `universe_file` hydration,
  validation, shared disjointness validator.
- `src/tassall/orchestrator.py` - owned-role override guard;
  `_apply_portfolio_overrides` membership guard; post-override disjointness
  re-run in `_validate_model_overrides`.
- `src/tassall/market_data/market_data.py` - mask, `_config_key` membership,
  partial candidates, membership-interval coverage.
- `src/tassall/indicators/indicators.py` - canonical as-of availability
  projection in `_apply_availability` (review #4).
- `src/tassall/simulation/simulation.py` - shortfall suppression.
- `src/tassall/decisions/decisions.py` - defensive fallback.
- `src/tassall/strategies/buy_and_hold.py` - membership mode.
- `configs/universes/example-top5.csv`, `configs/universe-demo.ini` - new.
- `tests/test_universe_file.py` (new) + additions listed in Tests.
- Docs listed above.

## Deferred

- ~~Dated on-disk membership format~~ - DISSOLVED by the owner-directed
  as-of-date format (2026-09-05): quarterly Norgate constituent lists are
  the same CSV shape with more rows; no second loader is ever needed.
- Norgate importer / source adapter (lab-side, at subscribe time).
- Membership-driven defensive or possession universes.
- Sweeping `universe_file` or membership-derived parameters.
- All universe data sourcing/mining (top-50/100, S&P 500 reconstruction,
  sector tags, Yahoo Gold fundamentals top-N).
- #244 (num_assets sweep parse) - independent, unchanged by this work.
- Trade-count / turnover metric; cost-vs-turnover stress knob (separate
  threads).
