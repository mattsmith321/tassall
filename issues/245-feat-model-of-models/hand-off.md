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
