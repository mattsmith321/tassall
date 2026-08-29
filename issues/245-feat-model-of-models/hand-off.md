# Hand-off log - #245 feat/model-of-models

## Spec-review request #1 (Claude, 2026-08-28)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/245-feat-model-of-models/spec.md (on branch
feat/model-of-models, its first commit).
Scrutinize especially:
- The PORTFOLIO leading-gap claim (spec D3): verify what
  `_build_portfolio_allocation` and Simulation's dead-zone clipping
  actually do today when one asset in a fixed-weight basket has leading
  NaNs. The spec asserts "all-assets-required" clipping with a flagged
  shortfall falls out of existing machinery - check whether that is true
  or needs new code the spec must name.
- The Market Data merge API (spec step 5): audit the full set of PriceData
  invariants against the current `MarketData.fetch()` construction
  (availability-before-ffill ordering, returns from ffilled prices,
  trading_calendar subset-of-prices.index, observation_bounds,
  coverage_gaps) and flag any invariant the spec's merge description
  misses or gets wrong. Also check the calendar-definer exclusion
  mechanism the spec assumes ("the same way off-calendar sources are
  excluded today") actually has a reusable hook.
- Frequency validation (spec D4): confirm `validate_frequency_compatibility`
  keys off `PriceData.source_frequencies` such that reporting a synthetic
  series' frequency as the constituent's trading_frequency really does
  reject finer composites; check weekly-alias handling (W vs W-FRI) for
  weekly constituents.
- The imposed-window path (spec D3): check how start/end/open_run/today
  resolution flows for a programmatically re-windowed Model - is there a
  clean existing path (e.g. what sweeps use to override dates) or does the
  spec understate this?
- The memo (spec D7): its keying vs the existing PriceData batch memo and
  the spawned-parallel worker model - is per-process memoization actually
  reachable in the paths sweeps take, and is the key (section, window,
  catalog) sufficient given `--set` overrides can alter a run?
- Sweep expansion for `portfolio_weights` (spec D7/tier 3): check whether
  `_expand_sweeps` / `_coerce_value` can already carry a space-separated
  int list; if not, whether the spec's "extend it minimally" is honest
  about the blast radius.
- The xenon complexity budget (max-absolute B, CC <= 10) for the merge
  routine and the orchestrator composition path.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs/AGENTS.md) and the relevant docs/layers/*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.

## Spec review #1 (Codex, 2026-08-28)

Findings:

1. **BLOCKER — D3's all-assets-required clipping claim is false, and current
   behavior is explicitly regression-pinned.** `BuyAndHoldPortfolio` emits
   non-NaN target weights for every constituent from the first trading period.
   Simulation's `_clip_dead_periods()` marks a period live when **any** traded
   ticker is available (`.any(axis=1)`), and `_compute_period_returns()` turns a
   late constituent's NaN return into 0.0. Tests
   `test_late_ticker_nans_preserved_when_portfolio_still_runs` and
   `test_late_joiner_does_not_clip_when_other_asset_alive` require exactly that
   behavior. Consequently a 60/40 blend with only the 60% sleeve live starts
   immediately and earns 60% of that sleeve's return; it does not wait for both
   sleeves, and `effective_start` is not clipped. The spec must name new code
   and choose its scope: a blend-only availability policy, or an intentional
   behavior change for every fixed-weight PORTFOLIO (with the existing tests and
   docs revised). It must cover both leading and trailing edges and define how
   the first all-live period initializes target/drift state.

2. **BLOCKER — extracting only live `BacktestResult.portfolio_value` loses the
   constituent's first real return.** Simulation deliberately uses a warmup
   price anchor, so `period_returns[0]` is normally a real first-period return,
   and `portfolio_value[0] = start_balance * (1 + period_returns[0])`. A
   synthetic series beginning at that first live point has no preceding price;
   the composite's `pct_change()` therefore produces NaN/0.0 and silently drops
   that return. The spec must define an anchor-preserving construction (using
   the result's returns/value) and its availability semantics. A prepended
   calculation anchor cannot simply count as genuine availability, or it will
   move a late constituent's effective start earlier. Add an acceptance test
   that asserts the first composite period as well as later periods.

3. **BLOCKER — D4 overstates the existing frequency validator.**
   `validate_frequency_compatibility()` only looks for
   `source_frequencies[ticker] == "ME"` and rejects those for the fixed
   sub-monthly set. It has no general cadence comparison and does nothing with
   `"W-FRI"`, `"W-THU"`, or other weekly values. `PriceData` and the Market
   Data docs currently document only `"D"` and `"ME"` source frequencies.
   Reporting a constituent's weekly `trading_frequency` therefore will not
   reject a daily/business-day composite, contrary to D4. The spec must require
   the contract/doc vocabulary expansion and new validator code (including
   normalized bare `W` -> `W-FRI`, weekly anchor aliases, and D/B-over-weekly
   tests), or narrow the supported constituent/composite combinations. The
   proposed W-composite-over-ME test exercises only the existing monthly branch
   and is insufficient.

4. **BLOCKER — the merge API description omits material `PriceData`
   invariants and the real-only fetch seam.** Calling `MarketData.fetch()` on
   the hydrated composite cannot be "as normal": `_collect_configs()` includes
   `model.tickers`, so every `MODEL` token reaches Fetcher and fails. The
   Orchestrator must explicitly construct/pass a real-only fetch model before
   merging (while retaining the direct-Fetcher failure as the backstop test).
   The merge must also specify and test:

   - `date_range` remains equal to the merged price index bounds;
   - `source_tickers`, when present for any real backfill, is reindexed and
     extended so its index and columns still match `prices`;
   - synthetic trailing absence produces the required `coverage_gaps` behavior
     (and all-required trailing clipping), not a stale ffilled sleeve;
   - all three frames have aligned indexes/columns and availability is captured
     before the general fill while returns equal `prices.pct_change()`;
   - `observation_bounds`, `tickers`, and `source_frequencies` cover every
     synthetic column, and `trading_calendar` remains sorted/unique and a
     subset of the potentially enlarged price index.

   There is no reusable post-fetch "calendar definer" hook of the kind D4
   assumes. `_build_trading_calendar()` consults source-qualified exclusions
   while fetching, uses TAA universe tickers and then the benchmark fallback,
   and does not consider PORTFOLIO tickers as definers. Keeping the already
   built calendar unchanged during merge is the correct mechanism; test that
   directly, including a synthetic period label absent from the real index.
   `execution_prices`/native execution provenance may remain untouched because
   PORTFOLIO is currently restricted to `signal_close`, but the API should
   state/assert that precondition.

5. **BLOCKER — `portfolio_weights` sweeping is more than a minimal expansion
   parser change.** `portfolio_weights` is not a `Model` field; it is
   `PortfolioConfig.weights`. `_coerce_value()` derives valid names from
   `Model`, `_parse_sweep_arg()` treats only LBP weight aliases specially, and
   Orchestrator's `_partition_overrides()` / `_apply_overrides()` know only
   Model, LBP, and scalar-TAA targets. The example
   `{50 50,60 40,70 30}` cannot pass the generic integer-glob parser, and even
   a parsed value would be rejected as an unknown override. The spec must name
   the nested PortfolioConfig projection through both CLI and Orchestrator,
   reuse Model Store validation for integer type/count/sum, reject it for
   non-PORTFOLIO models, and test `--set` plus `--sweep` parsing/application.
   If "composite's own fields" includes `rebalance_frequency`, that nested
   projection must be specified too; otherwise explicitly limit v1 to
   `portfolio_weights`.

6. **BLOCKER — Model Store validation needs catalog-scope and post-override
   seams that the spec does not name.** `load(model_name, config_dir=...)`
   resolves the outer section, but `load_section()` / `_hydrate()` do not carry
   that resolution scope. D2 cannot hydrate a referenced section in the same
   per-call catalog without extending that path (or resolving references at a
   different seam). Also, CLI ticker overrides are parsed and installed after
   hydration by Orchestrator; `_validate_model_overrides()` currently checks
   only trade execution and weekly LBP rules. A shared MODEL-reference
   validator must run after overrides too, or `--set/--sweep tickers=...` can
   bypass placement, existence, flat-only, and self-reference validation.
   Self-reference must be rejected before recursively loading the constituent.
   Parser handling must also bypass/reject implicit `backfills.ini` lookup for
   pseudo-source MODEL, not only explicit `>` syntax.

7. **BLOCKER — synthetic column identity/collisions are undefined.** Section
   names become pandas column keys and raw Excel worksheet names. A referenced
   section can collide with a plain ticker, risk-free ticker, benchmark ticker,
   another reference, or the reserved unified keys `model`, `offensive`, and
   `defensive`. Collisions can overwrite a real series or suppress asset
   metrics; Excel also rejects names longer than 31 characters or containing
   `[]:*?/\\`. Define a validation/labeling policy and add rejection or mapping
   tests. At minimum synthetic output keys must be unique and must not collide
   with real or reserved keys; workbook-safe handling is required for the
   reporting acceptance criterion.

8. **Window imposition itself has a clean existing path.** Loading the
   constituent through the same `ModelStore` and applying `start_date` /
   `end_date` through `_apply_overrides()` preserves its derived `warmup_days`
   and re-runs `_finalize_open_run()` against the store-scoped `_today`. This
   satisfies the common-today/open-run requirement once the catalog scope in
   finding 6 is carried through. Direct `dataclasses.replace()` alone would not
   be sufficient because it would leave `open_run` stale.

9. **The per-process memo is reachable, but acceptance wording should be
   precise.** Serial sweeps reuse the same Orchestrator. Spawned workers each
   construct one `_WORKER_ORCHESTRATOR` and reuse it for multiple tasks, so a
   worker-local memo persists across its assigned sweep points. It cannot make
   each constituent execute once globally with `workers > 1`; it executes at
   most once per worker/key, as D7 allows. Run the exact-once counter test with
   `workers=1`, and add a parallel test asserting per-worker-safe/equivalent
   results rather than global exact-once. Prefer the resolved canonical
   `(file, section)` plus normalized imposed window and catalog scope as the key
   identity; reset the serial memo at `run_batch()` start just as PriceData is
   reset. Composite-only overrides do not otherwise need to enter the key under
   the stated no-namespaced-overrides rule.

10. **Complexity is manageable only if these responsibilities are factored.**
    The current core execution seam is embedded in `_execute_loaded_run()` and
    returns only a summary record, so composition requires extracting a small
    result-producing single-run helper. Separate helpers for reference
    resolution, real-only fetch-model construction, synthetic anchoring/merge,
    and nested PortfolioConfig overrides should keep the orchestrator and merge
    paths under CC 10. Keep the specified xenon gate, and include the new
    helpers in targeted unit coverage rather than placing all branching in
    `_execute_loaded_run()` or one merge routine.

NO-GO — findings 1–7 require spec decisions or explicitly named implementation
work before the change can be implemented cleanly and without silent return,
window, contract, override, or reporting errors.

## Spec-review request #2 (Claude, 2026-08-28)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/245-feat-model-of-models/spec.md (on branch
feat/model-of-models; now at draft v2).
Scrutinize especially:
This is a re-review to confirm review #1 folded cleanly. All ten findings
were accepted (owner adjudicated the three semantic choices); what changed:
- Finding 1 -> D3 rewritten: composite-only all-constituents-live clipping,
  both edges, implemented by re-windowing the composite Model at the
  composition seam before its simulation; plain-PORTFOLIO behavior and its
  two regression-pinned tests explicitly untouched (also in Scope and
  Constraints). Check the clipping mechanism is implementable as stated
  (re-window via the same override/finalize path) and the first-period
  target-weight initialization claim.
- Finding 2 -> new D3a: anchor-preserving synthetic construction
  (prepended 1.0 one constituent period before effective_start; anchor is
  price but not availability, excluded from observation_bounds; index may
  enlarge); first-period acceptance test added.
- Finding 3 -> D4 rewritten: NEW direct cadence check at the composition
  seam (rank D/B < W-* < ME, weekly anchor aliases must match, bare W ->
  W-FRI); the general validator unchanged; synthetic source_frequencies
  mapped into the existing "D"/"ME" vocabulary. Check the mapping claim
  ("D" for weekly synthetics is safe everywhere source_frequencies is
  consumed).
- Finding 4 -> D6 rewritten: explicit real-only fetch-model construction;
  the full merge-invariant set (date_range, source_tickers reindex,
  trailing coverage_gaps + D3 end clipping, aligned frames,
  availability-before-fill, returns=pct_change, observation_bounds/
  tickers/source_frequencies coverage, calendar unchanged/sorted/unique/
  subset); signal_close precondition asserted; execution surfaces
  untouched.
- Finding 5 -> D7 rewritten: nested PortfolioConfig.weights projection
  named through _parse_sweep_arg/_coerce_value and _partition_overrides/
  _apply_overrides, Model Store validation reuse, non-PORTFOLIO rejection,
  --set + --sweep tests; v1 limited to portfolio_weights.
- Finding 6 -> D1/D2: shared validator run at hydration AND post-override;
  catalog scope threaded through resolution; self-reference checked before
  recursion; implicit backfills.ini bypass for MODEL.
- Finding 7 -> new D8: reject-don't-rename collision policy with the full
  rejection matrix (duplicates, real tickers, reserved keys, Excel limits).
- Findings 8/9/10 folded into D3 (imposition path), D7 (memo keying/reset/
  test wording), and Constraints (factoring the single-run helper).
Verify each fold is faithful to your finding and implementable as written,
and flag anything the rewrite newly broke or left ambiguous.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs/AGENTS.md) and the relevant docs/layers/*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.

## Spec review #2 (Codex, 2026-08-28)

Findings:

1. **BLOCKER — D3's re-windowing destroys the requested bounds that the
   promised shortfall reporting needs.** `_apply_overrides()` returns a Model
   whose `start_date` / `end_date` are the clipped intersection. Simulation's
   `_window_shortfalls()` compares `effective_start` / `effective_end` against
   those Model fields, so an otherwise exact clipped run reports both flags
   False. `format_effective_window()` then prints the clipped Model dates
   undecorated; the original requested dates no longer exist in either Model or
   BacktestResult. The same conflict affects D6's promised synthetic trailing
   `CoverageGap`: its contract says `window_start` / `window_end` are the model
   simulation window, but after re-windowing the earliest constituent ends at
   the new model end and has no trailing gap. The spec must define how the
   original requested window survives separately from the execution window and
   which layer produces the composite shortfall flags/coverage record without
   violating the current rule that Simulation owns `BacktestResult` window
   flags. Add assertions on the displayed/summary dates and asterisks, not only
   the effective bounds and log text.

2. **BLOCKER — the stated all-constituents-live policy still excludes plain
   constituents in a mixed basket.** Scope says a composite clips to the
   all-constituents-live intersection, and review #1 explicitly covered model
   constituents "and any plain tickers." D3 computes the intersection only
   from completed MODEL simulations, then says plain-ticker availability keeps
   today's any-asset-live behavior. Thus `MODEL|Satellite + CORE` can still
   start while `CORE` is absent and book its target weight as dead 0.0 return.
   This is the same invalid-blend condition D3 is intended to remove. Either
   include each plain constituent's resampled first/last genuine availability
   in the intersection (which changes sequencing because real data is fetched
   after the current D3 calculation), or explicitly obtain an owner decision
   that mixed composites are model-only-live and change the Scope wording and
   tests accordingly. Add mixed-basket late-start and early-end tests.

3. **BLOCKER — D3a's constituent-grid anchor is insufficient for every
   coarser cadence D4 allows.** It works for equal grids: an ME constituent
   starting 2020-01-31 receives a 2019-12-31 anchor. It does not work for, for
   example, a weekly constituent with effective start 2020-01-10 inside an ME
   composite: the W-FRI anchor is 2020-01-03, in the same January bucket.
   Simulation resamples prices to ME before `pct_change()`, so there is still no
   prior ME bucket value and the first composite return is lost. The same issue
   occurs for D/B -> W or ME. Synthetic construction must retain/place a
   calculation-only price at the prior **composite** period boundary (while
   preserving False availability and genuine observation bounds), or D4 must
   stop allowing coarser grids. Extend the first-period acceptance matrix to W
   -> ME and D/B -> W, not only the equal-frequency CSV blend.

4. **BLOCKER — the merge can reintroduce post-end data and the "real-only
   fetch model" is not contract-sound as described.** Constituents run over the
   original requested window, then the composite end is retracted. Unless every
   synthetic curve is sliced to the final composite signal window before
   merge, later-ending constituents enlarge `PriceData.prices` past the clipped
   `Model.end_date`, violating the hard execution-tail guardrail that the
   signal frame always stops at end_date. D6 lists index enlargement but never
   pins the upper bound. Specify the exact slice/anchor window and test
   `prices.index.max() <= Model.end_date` after an early-ending intersection.

   Also, a `dataclasses.replace(composite, tickers=real_tickers)`-style fetch
   Model leaves `PortfolioConfig.weights` count/sum inconsistent (and cannot
   form a valid empty traded list for a model-only blend), violating the Model
   contract even if MarketData happens not to read those fields. Define a
   contract-valid filtered-fetch API/input rather than relying on an invalid
   transient Model, or spell out a valid construction.

5. **BLOCKER — D8 still does not cover the actual Excel collision rules.**
   XlsxWriter compares sheet names case-insensitively and rejects names that
   start or end with an apostrophe in addition to the listed length/character
   rules. The per-run workbook also always creates `Parameters`, `Metrics`,
   `Trades`, and `Possession` sheets, not just `Model`, `Offensive`, and
   `Defensive`. A constituent named `Metrics`, `MODEL`, `spy` beside real
   `SPY`, or `'Core` can therefore pass the stated matrix and still fail the
   reporting smoke. Require case-insensitive/casefolded comparison for MODEL
   duplicates, real tickers, reserved unified keys, benchmark, and all fixed
   workbook tab names; reject leading/trailing apostrophes; add mixed-case
   tests for each collision class.

6. **BLOCKER — the frequency rule is not exhaustive over the accepted Model
   surface.** `trading_frequency` is documented and parsed as a general pandas
   period alias; standalone models are not restricted to only D, B, W-MON
   through W-FRI, and ME. D4's rank has no behavior for other valid aliases
   such as quarterly/yearly frequencies, leaving the direct cadence helper
   unable to implement the stated "constituent runs standalone today" rule
   deterministically. Define ranks/alignment for the complete accepted surface,
   or explicitly reject composite/constituent frequencies outside the v1 set
   with a clear error and a test.

7. **BLOCKER — D6's validation call cannot both receive merged PriceData and
   remain "immediately after `MarketData.fetch()` unchanged."** The proposed
   order is `fetch(real-only) -> merge -> validate`, while the hard repo
   guardrail and current call site are literally `fetch -> validate`. Resolve
   this explicitly: for example, preserve the immediate validation of the
   real-only result and validate again after merge, or expose one Market
   Data-owned assembly call that returns the final merged PriceData and place
   the validator immediately after that. Update the architecture wording to
   identify the final PriceData assembly seam; do not claim the call position
   is unchanged while inserting merge work between fetch and validation.

8. **D4's weekly-to-`"D"` compatibility mapping is operationally safe on the
   current composite path, with a documentation caveat.** Runtime consumers are
   Orchestrator's exact-`"ME"` check and Indicator's all-ME-vs-D simplification;
   PORTFOLIO bypasses Indicator, the new direct cadence check carries the real
   weekly identity, and PORTFOLIO is signal-close only. Therefore no current
   consumer mistakes the mapped weekly synthetic for executable daily data.
   The contract currently calls this value the source's *native frequency*, so
   the updated docstring/layer doc must describe the synthetic value as the
   legacy compatibility bucket rather than claiming it is literally native.

9. **D1/D2 and D7 otherwise fold review #1 cleanly.** Explicit/implicit
   backfill handling, pre-recursion self-check, same-catalog resolution, shared
   hydration/post-override validation, canonical memo identity/reset, and the
   serial-vs-worker memo guarantees are implementable as stated. The
   `portfolio_weights` projection now correctly names all required CLI and
   Orchestrator seams and limits v1 to one nested PortfolioConfig field.
   Thread the catalog scope explicitly through post-override validation rather
   than storing mutable per-call scope on ModelStore.

10. **The first-weight claim needs a direct regression even after the anchor
    fix.** `rebal_dates.add(index[0])` targets the first fetched/merged period,
    which is normally a pre-start warmup or anchor row, not necessarily the
    clipped live start. Existing drift happens before Simulation truncates.
    Missing synthetic returns currently tend to freeze drift, but that is not
    the mechanism D3 claims and changes when calculation anchors are repaired.
    Require the clipped first live row to be initialized explicitly at target,
    and test a mid-year intersection under `rebalance_frequency=YE` and
    `rebalance_frequency=none`; do not rely on the unrelated earliest-index
    rebalance.

11. **Minor D6 ambiguity:** when `source_tickers` exists because a real asset
    uses backfill, define the synthetic column's values (normally the canonical
    section label on genuine/live rows, with anchor/absence policy stated), not
    only its presence and shape. Otherwise the constituent asset tab's Ticker
    column becomes blank or misleading solely because another asset has a
    backfill chain.

NO-GO — findings 1–7 and 10 still require spec-level decisions or explicitly
named implementation behavior. Draft v2 faithfully resolves the parser,
catalog, memo, nested-sweep, and basic merge findings, but its revised window,
anchor, bounded-signal, reporting, Excel-identity, cadence-domain, and
post-fetch-validation semantics are not yet implementable without guessing.

## Spec-review request #3 (Claude, 2026-08-28)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/245-feat-model-of-models/spec.md (on branch
feat/model-of-models; now at draft v3).
Scrutinize especially:
This is a re-review to confirm review #2 folded cleanly. All eleven
findings were accepted; no owner-approved semantic changed - the folds
replace v2 mechanisms. What changed:
- Findings 1/2/10 -> D3 rewritten around one mechanism: the composite
  Model's window is NEVER altered; the all-live policy lives in
  BuyAndHoldPortfolio, which restricts its allocation index to periods
  where EVERY traded column (synthetic per D3a live spans AND plain per
  merged availability) is live; Simulation untouched, deriving effective
  bounds and shortfall flags against the untouched requested window;
  explicit first-live-row target initialization with YE/none tests;
  display/decoration assertions added. Check this restriction is
  implementable in the strategy given how Simulation consumes the
  allocation index, and that shortfall/CoverageGap truthfulness claims
  hold.
- Finding 3 -> D3a: anchor placed on the COMPOSITE period grid (prior
  composite bucket resolves to 1.0 under resample-last); first-period
  matrix extended to W->ME and D->ME unit tests.
- Findings 4/7 -> D6 rewritten: ONE Market Data-owned assembly call
  (fetch_composite-style) that filters MODEL configs from collection
  internally (no transient invalid Model), fetches real tickers, merges,
  returns final PriceData; the validator runs immediately after the
  assembly call; forward bound pinned (synthetics sliced;
  prices.index.max() <= end_date tested); source_tickers synthetic
  labeling defined (finding 11).
- Finding 5 -> D8: casefolded comparisons across every collision class,
  fixed workbook tab names enumerated from the presenter, apostrophe
  rules, mixed-case tests.
- Finding 6 -> D4: closed v1 cadence domain {D, B, W-MON..W-FRI, ME} with
  clear rejection outside it; standalone models unaffected.
- Finding 8 -> D4/docs: synthetic source_frequencies documented as the
  legacy compatibility bucket, not native frequency.
- Finding 9 -> D1/D2: catalog scope passed as explicit parameters at both
  validator call sites, never mutable ModelStore state.
Verify each fold is faithful and implementable as written, and flag
anything the rewrite newly broke or left ambiguous.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs/AGENTS.md) and the relevant docs/layers/*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.

## Spec review #3 (Codex, 2026-08-28)

Findings:

1. **BLOCKER — restricting the allocation index to every all-live row can
   silently delete time and returns.** Simulation treats the weights index as
   authoritative. If the all-live mask has an internal False period (possible
   for a short plain-ticker gap below `_check_coverage()`'s fatal threshold),
   removing that row makes Simulation omit the period entirely; it does not
   compound a cash/0.0 period or the return spanning the gap. The resulting
   period count, annual return, and CAGR are wrong. It also prevents
   `_leading_asset_shortfalls()` from seeing the excluded leading rows because
   Simulation receives the already-restricted `window_index`, so the existing
   user-facing per-asset leading warning is lost despite D3's "logged" claim.

   Define an edge/window policy rather than arbitrary row deletion, or keep the
   full allocation grid and make non-all-live weights all-NaN: Simulation's
   existing dead-edge clip will then own the effective bounds, internal dead
   periods retain the established 0.0-time-preserving behavior, and the
   pre-clip window remains available for leading-shortfall reporting. Whichever
   mechanism is chosen, add an internal one-period plain-data gap test and
   assert the calendar period is not deleted.

2. **BLOCKER — an empty all-live intersection is undefined and contradicts
   "never fatal."** Two valid standalone constituents can have disjoint live
   spans. The restricted index is then empty; current portfolio allocation
   accesses `index[0]`, and downstream logging/analytics access the last
   portfolio value, so this degenerates into incidental `IndexError`s rather
   than a meaningful result. There is no backtest to report nonfatally when no
   period contains the requested blend. Specify a clear per-model failure
   (`ValueError`/`ModelError` with the constituent spans) and an acceptance
   test, or define a typed empty-result contract and update every downstream
   consumer. The former matches existing all-dead Simulation behavior.

3. **BLOCKER — D6's assertion that constituent runs produce no post-end labels
   is false for partial periods.** Market Data prices stop at `end_date`, but
   Simulation resamples them and labels the bucket at its period end. An ME
   constituent ending mid-month can therefore have an Aug-31
   `portfolio_value` label for an Aug-28 `Model.end_date`; weekly runs have the
   analogous W-* case. Slicing synthetic labels to `<= end_date` drops the
   current partial period, fabricates an early end/coverage gap, and can remove
   the composite's latest return. Define how a post-end period label is mapped
   back into the bounded signal frame (for example, clamp the terminal
   synthetic observation to the last real in-window date while retaining the
   value and genuine availability), then let composite resampling recreate its
   own period label. Add closed and open mid-period W/ME tests asserting both
   `prices.index.max() <= end_date` and preservation of the terminal return.

4. **BLOCKER — synthetic trailing coverage must be recomputed with the normal
   combined open-run frontier, not merely appended against the requested
   date.** Existing `_check_coverage()` runs before general ffill and, for open
   runs, compares universe tickers to the latest valid peer rather than blindly
   to `model.end_date`. Inside `fetch_composite`, the real-only coverage pass
   cannot see MODEL columns. To keep D6's "normal" / "truthful" claim, the
   assembly must form trailing coverage rows for real and synthetic traded
   columns together and apply `_emit_trailing_gaps()`'s open/closed horizon
   semantics once; otherwise synthetic lag is missed, uniformly stale
   synthetics are falsely warned, or real gaps are evaluated against a frontier
   that excludes the models. Specify this combined trailing pass (while keeping
   internal-gap validation appropriate to sparse synthetic period series) and
   test one lagging and one uniformly aligned open composite.

5. **BLOCKER — D8's fixed-tab enumeration introduces an upward layer
   dependency and is under-scoped in Files.** The shared validator lives in
   Model Store, but "enumerates them from the presenter" implies Model Store
   importing Presentation, contrary to the layer direction. Today only Model,
   Offensive, and Defensive are constants; Parameters, Metrics, Trades, and
   Possession are literal worksheet names, and `presentation/excel.py` is not
   listed as an expected change. Put workbook-reserved output keys/names in a
   neutral contract/constants seam consumed by both Model Store validation and
   the presenter (or pass them downward from Orchestrator), and name the
   presenter refactor/file/tests explicitly. Do not make the topmost config
   layer depend on the bottom Presentation layer.

6. **The main v3 mechanism is otherwise implementable.** Keeping the requested
   Model window intact restores Simulation-owned effective flags and existing
   date decoration; including synthetic and plain traded availability fixes the
   mixed-basket semantic; explicit first-live target initialization addresses
   YE/none drift; the composite-boundary anchor fixes equal/coarser first
   returns; the closed cadence domain is deterministic; the single Market Data
   assembly seam preserves immediate validation without an invalid transient
   Model; explicit catalog-scope parameters, the nested weight projection, memo
   guarantees, compatibility-bucket documentation, casefolded identity checks,
   and source-ticker labels all fold review #2 faithfully.

7. **Documentation needs one additional ownership clarification.** The current
   Simulation layer doc says dead-zone clipping is owned there and no other
   layer drops rows. Once D3's exact allocation-domain mechanism is settled,
   update `docs/layers/simulation.md` as well as `strategies.md` to distinguish
   strategy-owned composite eligibility/weights from Simulation-owned warmup
   truncation and dead-edge clipping. The present Docs section makes the
   Simulation update optional/absent even though the ownership wording changes.

NO-GO — findings 1–5 still block a clean implementation. Draft v3 resolves the
requested-window, mixed-basket, coarser-anchor, bounded-fetch seam, cadence,
memo, sweep, and basic reporting issues, but it must preserve internal periods,
define no-overlap behavior, retain partial terminal periods under the signal
bound, compute combined open-run coverage truthfully, and avoid a Model
Store-to-Presentation dependency.

## Spec-review request #4 (Claude, 2026-08-28)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/245-feat-model-of-models/spec.md (on branch
feat/model-of-models; now at draft v4).
Scrutinize especially:
This is a re-review to confirm review #3 folded cleanly. All findings were
accepted; finding 1's fold adopts the mechanism your review proposed. What
changed:
- Finding 1 -> D3: rows are never deleted; the strategy keeps the full
  allocation grid and sets weights all-NaN on non-all-live periods;
  Simulation's dead-EDGE clipping owns effective bounds; internal
  non-all-live periods keep the established time-preserving behavior;
  leading rows remain visible to _leading_asset_shortfalls(); internal
  one-period-gap test added asserting the calendar period survives.
- Finding 2 -> D3: an empty all-live intersection raises a clear
  per-model ModelError naming each constituent's live span (consistent
  with existing all-dead Simulation behavior), with an acceptance test;
  D3's not-fatal wording now carries this single exception explicitly.
- Finding 3 -> D6: partial terminal periods - a terminal synthetic
  observation whose bucket label falls after end_date is clamped to the
  last real in-window date, retaining value and genuine availability;
  composite resampling recreates its own label; closed AND open
  mid-period ME and W tests assert both the bound and terminal-return
  preservation.
- Finding 4 -> D6: one combined trailing-coverage pass over real and
  synthetic traded columns with _emit_trailing_gaps()'s open/closed
  horizon semantics; sparse synthetic period spacing must not
  false-positive as internal gaps; lagging and uniformly-aligned open
  composite tests.
- Finding 5 -> D8: reserved workbook tab names move to a neutral
  contracts.py constant consumed by both the Model Store validator and
  the presenter (no Model Store -> Presentation import);
  presentation/excel.py added to Files with a
  tab-names-equal-the-constant drift test.
- Finding 7 -> Docs: docs/layers/simulation.md is now a REQUIRED update
  (strategy-owned composite eligibility/weights vs Simulation-owned
  truncation/clipping ownership wording).
Verify each fold is faithful and implementable as written - in particular
that all-NaN weight rows interact with Simulation's dead-edge clipping and
period-return computation exactly as finding 1 anticipated - and flag
anything the rewrite newly broke or left ambiguous.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs/AGENTS.md) and the relevant docs/layers/*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.

## Spec review #4 (Codex, 2026-08-28)

1. **The all-NaN mechanism does preserve internal periods, but the strategy's
   state transition across them is undefined.** In current Simulation,
   `_clip_dead_periods()` treats an all-NaN weight row as dead but removes only
   leading and trailing dead edges. An internal all-NaN row therefore survives,
   and `_compute_period_returns()` produces `0.0` for it because pandas `sum()`
   over the all-NaN weighted-return row uses the default `min_count=0`. The
   leading rows are also still present in the pre-clip `window_index` passed to
   `_leading_asset_shortfalls()`. Those parts of finding 1 are folded
   faithfully. However, merely masking the allocation frame after the existing
   `_build_portfolio_allocation()` loop would let `current_weights` drift on
   unavailable periods using forward-filled prices, creating phantom state that
   appears when the basket becomes all-live again. D3 must say that eligibility
   is applied inside the allocation loop, that drift is not advanced while the
   basket is ineligible, and whether the first eligible row after every internal
   gap resets to target weights (the coherent cash/re-entry behavior) or resumes
   the pre-gap weights. Add a test that gives another asset a non-zero return in
   the gap and asserts both the zero composite return during the gap and the
   exact post-gap weights.

2. **The specified empty-intersection exception conflicts with the current
   layer boundary and with the behavior it cites.** `ModelError` is defined in
   `model_store/model_store.py`; making `BuyAndHoldPortfolio` raise it would add
   a Strategy-to-Model-Store dependency. Existing all-dead handling in
   Simulation raises `ValueError`, not `ModelError`, so the stated consistency
   is also incorrect. Specify `ValueError` (or move a domain-neutral exception
   to a lower shared contract seam and include that refactor explicitly). The
   check must be over the requested-window allocation grid, not an enlarged
   warm-up grid: otherwise an overlap that exists only before `model.start_date`
   bypasses the clear error and later fails inside Simulation. The acceptance
   test should cover that case as well as fully disjoint spans.

3. **The terminal clamp needs a safe rule when real data does not reach the
   terminal composite bucket.** “Last real in-window date” can be in a prior
   bucket because trailing real data is allowed to lag. Clamping a post-end
   synthetic ME/W observation to that date can collide with the preceding
   synthetic observation, overwrite it, or move the terminal value backward,
   corrupting the return D6 promises to preserve. Define a clamp date inside
   the terminal bucket (for example `end_date`, even if this adds a
   synthetic-only index row), or define an explicit fallback/error when no real
   date exists in that bucket. Add closed and open tests where all real columns
   end before the terminal bucket; the current mid-period tests with a current
   real date do not exercise this failure.

4. **The remaining review #3 folds are implementable.** A combined real and
   synthetic trailing-coverage pass can reuse `_emit_trailing_gaps()` once after
   final assembly while evaluating sparse synthetic observations at the
   composite cadence. The neutral reserved-sheet-name constant avoids the
   prohibited Model Store-to-Presentation import and the drift test closes the
   duplication risk. Making `docs/layers/simulation.md` required accurately
   documents Strategy-owned eligibility versus Simulation-owned truncation and
   dead-edge clipping.

NO-GO — findings 1–3 still block a deterministic, layer-safe implementation.

## Spec-review request #5 (Claude, 2026-08-28)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/245-feat-model-of-models/spec.md (on branch
feat/model-of-models; now at draft v5).
Scrutinize especially:
This is a re-review to confirm review #4 folded cleanly. All three
residual blockers were accepted. What changed:
- Finding 1 -> D3: eligibility is applied INSIDE the allocation loop;
  drift does not advance while the basket is ineligible; the first
  eligible row after every internal gap RESETS to target weights (the
  cash/re-entry semantic); the prescribed gap test added (non-zero
  other-asset return in the gap, 0.0 composite return during it, exact
  post-gap target weights).
- Finding 2 -> D3: the empty-intersection error is a `ValueError` raised
  by the strategy (no Strategy-to-Model-Store import; matches existing
  all-dead Simulation behavior), computed over the requested-window
  allocation grid; tests cover fully disjoint spans and
  overlap-only-before-start.
- Finding 3 -> D6: the terminal clamp target is `end_date` itself,
  adding a synthetic-only index row when no real row exists there
  (last-real-in-window was unsafe under lagging real data); tests extended
  to cases where all real columns end before the terminal bucket, closed
  and open.
Verify the three folds are faithful and implementable as written, and flag
anything the rewrite newly broke or left ambiguous.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs/AGENTS.md) and the relevant docs/layers/*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.

## Spec review #5 (Codex, 2026-08-28)

1. **The allocation-loop fold is faithful and implementable.** Applying the
   all-live decision before recording/updating each row permits the strategy to
   emit all-NaN weights and skip drift for every ineligible period, then reset
   `current_weights` to target on the next eligible row. It does not require a
   Simulation change or alter the plain-PORTFOLIO path because the branch is
   explicitly gated by the presence of a `MODEL` constituent. The prescribed
   non-zero gap-return assertion closes the phantom-drift regression: current
   Simulation retains an internal all-NaN row and its weighted-return `sum()`
   evaluates to `0.0`, while dead-edge clipping still removes only leading and
   trailing runs.

2. **The empty-intersection fold resolves the exception and layer issues.** A
   strategy-owned `ValueError` matches `_clip_dead_periods()` and introduces no
   dependency on Model Store. Checking the post-start requested-window period
   grid before calling Simulation produces the named-span diagnostic even when
   the only overlap is in the warmup enlargement. The fully-disjoint and
   overlap-only-before-start tests pin both relevant cases.

3. **Clamping the partial terminal observation to `end_date` is safe on the
   specified ME/W domain.** A post-end label can only represent the one bucket
   containing `end_date`; its preceding synthetic observation is a completed
   earlier bucket, so the clamp neither reorders nor collides with it. The
   synthetic-only row is valid in the enlarged outer-join index, remains outside
   the unchanged canonical `trading_calendar`, and is relabeled to the composite
   bucket by the existing PORTFOLIO/Simulation resampling. Retaining the value
   and availability preserves the terminal return while maintaining
   `prices.index.max() <= model.end_date`. The new closed/open lagging-real tests
   cover the failure mode from review #4.

4. **No new scope, acceptance, or guardrail blocker remains.** The combined
   coverage pass, neutral workbook-name constant, required layer documentation,
   immediate post-assembly frequency validation, and plain-PORTFOLIO regression
   boundary remain specified consistently with the current repository.

GO

## Implement request (Claude, 2026-08-28)

Repo access assumed. The spec at issues/245-feat-model-of-models/spec.md is
the source of truth.
Follow the spec's three-tier Implementation order, leaving the suite green
after each tier. Engine repo ONLY; the real MJS blend validation is a lab
step after merge and is not yours. Non-negotiables the five review rounds
converged on: the two regression-pinned plain-PORTFOLIO tests stay
untouched and passing; eligibility is applied inside the allocation loop
(no post-hoc masking); the composite Model's requested window is never
altered; prices.index.max() <= end_date always; Model Store never imports
Presentation (use the contracts.py reserved-names constant); factor the
helpers named in Constraints early so xenon stays clean. For the
real-CLI-run bar, use the spec's acceptance blend INI backed by committed
CSV-source constituents and verify the workbook's asset columns are the
constituent section names with the first-period return correct.

Obey the guardrails in CLAUDE.md, docs/AGENTS.md, and the relevant
docs/layers/*.md. Follow the commit / tier sequencing in the spec.

Testing: follow docs/AGENTS.md -> Testing Conventions; add or adjust tests to
cover the change.

Verification bar before you report done:
- full test suite green (python -m pytest tests/)
- for a change with a runtime surface, a real CLI run, not just unit tests
- the local CI gate set clean: ruff format, ruff check, mypy src/, pytest,
  xenon (max-absolute B, cyclomatic complexity <= 10), pip-audit

When done, append what changed and the test / gate results to this hand-off.md
as a new ## entry at the end, and include that entry in your final commit.

Git / GH boundary - Claude owns all of this, not you:
- Work on the existing branch feat/model-of-models (already created; the issue
  folder is its first commit). Commit your implementation there with a clear
  message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation complete (Codex, 2026-08-28)

Implemented spec v5 across all three tiers on `feat/model-of-models`:

- Added strict `MODEL|Section` parsing and reference validation, including
  catalog, flat-model, cadence, self-reference, ambiguity, and Excel-name
  collision checks. The shared reserved worksheet names live in Contracts so
  Model Store remains independent of Presentation.
- Added result-only constituent orchestration with per-batch memoization,
  composite-window override projection, synthetic normalized curves, and
  composite market-data assembly. Sparse synthetic observations retain their
  availability semantics, terminal observations are clamped to `end_date`,
  combined coverage is reported once, and the real trading calendar remains
  unchanged.
- Added composite all-live allocation behavior inside the Buy and Hold loop,
  including no drift during gaps, target-weight re-entry, and named-span errors
  for empty requested-window overlap. The plain-PORTFOLIO regression boundary
  remains green.
- Added complete-vector `portfolio_weights` CLI overrides and sweeps, shared
  fixed worksheet names, the committed CSV-backed acceptance blend, integration
  and focused regression tests, and the required architecture/config/usage and
  layer documentation.

Verification:

- `python -m ruff format .` -- clean (84 files unchanged on final pass)
- `python -m ruff check .` -- passed
- `python -m mypy src` -- passed (46 source files)
- `python -m pytest tests/` -- 2247 passed, 1 skipped
- `python -m xenon --max-absolute B --max-modules B --max-average A src/` --
  passed; all changed blocks remain at B / cyclomatic complexity <= 10
- `python -m pip_audit -r requirements.txt --desc` -- no known vulnerabilities
- `.venv\\Scripts\\tassall.exe CSV-Blend-Test --config-dir configs/test
  --excel-results` -- passed. The generated workbook used constituent section
  names `Cash-Sleeve-Test` and `Savings-Sleeve-Test` as asset sheets and its
  first Model return was `0.000037485`, matching the 50/50 CSV inputs.
- `git diff --check` -- passed

No push, PR, merge, or `main` change was performed.
