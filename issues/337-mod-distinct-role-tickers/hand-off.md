# Hand-off log - #337 reject a ticker repeated within one model role

Append-only. Newest entry at the end.

## Spec-review request #1 (Claude, 2026-12-05)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/337-mod-distinct-role-tickers/spec.md (on branch
mod/distinct-role-tickers, its first commit).
Scrutinize especially:
- D4's coverage claim: that calling the validator first in
  `ModelStore._finish_hydration` and before `validate_model_references` in
  `orchestrator._validate_model_overrides` reaches EVERY path that can produce
  a runnable `Model` from user input (INI load, `load_section`, `MODEL|`
  constituents hydrated with `_validate_references=False`, universe-file
  models, `source_override` re-hydration, `--set`, every `--sweep` variant,
  portfolio-weight overrides, batch workers, `--verify`). Look for a path that
  builds or replaces a ticker list and skips both seams.
- D1's "no working configuration is taken away" claim. Is there any legitimate
  use of the same ticker name twice in one list today: two date-bounded
  entries meant as a hand-over, the same name from two sources, a ticker and
  its own backfill, a `MODEL|` reference beside a same-named ticker, a
  PORTFOLIO listing one ticker twice with split weights, or anything in
  `configs/`, the tests' fixtures or the docs' examples? Check that price
  columns really are keyed by ticker name alone in `MarketDataLayer.fetch`,
  `fetch_composite` and `_build_price_matrix`.
- D5's removals. Confirm `_validate_distinct_offensive_tickers` and the
  duplicate block in `_validate_reference_names` (plus `_duplicate_folded_names`)
  are fully unreachable once D4 is in place, through both seams, and that
  nothing else calls `validate_model_references` or
  `validate_period_loss_threshold` without the new validator having run first.
  Confirm the reserved-name check that stays still covers the cross-role
  `MODEL|` collision the spec says it does.
- The interaction with `validate_universe_role_disjointness` and the
  universe-file path: the claim that a member that leaves and re-enters is one
  `TickerConfig`, and that two file symbols differing only by case become two
  entries and are rejected under the owned role. Is rejecting the
  case-variant file at model level (and not in the file parser) acceptable, or
  does it produce a confusing message for a universe-file user?
- D2's message format: is it fully determined for every input (three
  occurrences, mixed case, several roles), and consistent with the style of
  the neighbouring `ModelError` messages?
- The "Existing tests that change" list. The spec claims these five are the
  complete set, from a prototype run of the full suite (2,642 passed, 5
  failed, 1 skipped). Check for tests the prototype could not have caught:
  tests that pin the removed messages by text elsewhere, tests that would now
  pass for the wrong reason, and whether the proposed rewrite of
  `test_reference_name_collisions_and_excel_safety`'s `spy` case really still
  exercises the reserved-name check.
- The new test list: gaps, cases that cannot be built as described (for
  example the `RISKFREE` case under the test catalog's source, or the three
  `_apply_overrides` return paths), and whether the batch-isolation test fits
  the existing pattern in `tests/test_orchestrator.py`.
- D6: keeping Allocation's k/n rule and `_canonicalize_holdings` with only a
  docstring note. Is any other code or doc now misleading because it describes
  repeated slots as reachable from a config (contracts docstrings,
  `docs/layers/*.md`, `docs/ARCHITECTURE.md`)?
- The Docs list: anything missing or wrong, including the claim that
  `CLAUDE.md`, `docs/AGENTS.md` and `docs/ARCHITECTURE.md` need no change.
- Scope discipline: flag anything that drifts into the Deferred items or into
  hardening the two crashes the rule makes unreachable.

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

## Spec review #1 (Codex, 2026-12-05)

Reviewed draft v1 at 59ff62d on mod/distinct-role-tickers.

1. **Blocking. EV can generate a variant that fails D1.** In `src/tassall/presentation/cli.py:553`, the pool drops identical raw tokens before it builds subsets. Ticker parsing and case folding happen later. I expanded `offensive_tickers=EV(SPY YF|SPY)` on TDM and applied the overrides. The three resolved lists were `[SPY]`, `[SPY]`, and `[SPY, SPY]`. With `EV(spy SPY)` the pair retained both spellings. Under D1 the two singleton variants pass validation and only the pair fails. Correct D1, the Tests section, and the proposed USAGE wording. Keep the current expansion and its exact-token test. Add a resolved-collision EV case to the batch-isolation tests with two executions and one D2 failure. Changing the parser would alter the sweep population and is unnecessary.
2. **Blocking. D1 overstates compatibility.** Market Data keys columns by the exact ticker spelling. For identical spelling and source, `_collect_configs` keeps the first config for that pair, so separate validity windows or backfill overrides do not implement a hand-over. For identical spelling and different sources, `fetch` assigns both to the same raw-series key. Case variants can occupy separate columns through `_build_price_matrix` and `fetch_composite`. I loaded PV-Growth, overrode the portfolio to `YF|spy CSV|SPY` with 50/50 weights, and passed it through the real Market Data assembly with two in-memory series. Both columns survived with distinct prices. Describe case-insensitive uniqueness as an intentional input restriction. Limit the compatibility claim to the catalogs examined. The Goal table itself records an executable repeated-slot configuration whose weights change. No price-key or weighting changes are needed.
3. **Acceptance and test precision.** I hydrated all 91 sections currently returned by `ModelStore.resolve_all(Path("configs"), with_excluded=True)` via `load_section`, including excluded sections. All 91 are in tracked INIs, and none has a within-role casefold collision. The shipped membership test covers two sections, and the discovery tests enumerate temporary catalogs. Make this explicit whole-catalog check part of implementation verification. For D2, use `spy VEU veu SPY spy` and assert the exact suffix `repeats spy, VEU`. The draft example discovers repeats in the same order as their first occurrences and would pass with the wrong ordering algorithm. For CLI acceptance, check the failed summary record and message. Normal batch mode prints an ERROR row even for a single failed run.
4. **D4 and D5 coverage confirmed.** The current names are `Orchestrator._run_one_spec` and `ModelStore._load_unvalidated_reference`. Serial execution and workers both call the former. Verify calls `run_batch`. Source overrides enter hydration before ticker parsing. Universe expansion precedes model construction. Reference loads with `_validate_references=False` still finish hydration. All three override returns validate the resolved model, including combined portfolio ticker/weight overrides and imposed constituent dates. I found no other in-repo caller of the two superseded checks or a runnable user path that bypasses both seams. The inherited SPY benchmark in `_CONFIGURED_DEFAULTS` reaches the reserved-name check with `MODEL|spy AGG`, so the proposed test rewrite is sound.
5. **Universe files and cross-role wording.** Re-entry appends windows to the same exact symbol key. Case variants get two keys, and expansion puts both into the strategy-owned role. The D2 diagnostic is adequate if the universe-file paragraph in MODEL-CONFIG tells the reader that the named role comes from the CSV and the spelling must be consistent across snapshots. Qualify the general cross-role statement in Docs: ordinary role reuse remains legal, subject to the existing universe-member disjointness and MODEL reference collision/spelling rules. The general validator can stay entirely within Model Store.
6. **Remaining tests and layer scope.** I found the removed message assertions in the listed test cases and no additional assertion relying on the old diagnostic. The BREADTH isolation test already mocks the execution boundary and checks individual records. For the RISKFREE test use a catalog with a mapped source and registry (the shipped YF mapping gives BIL, PV gives CASHX). The FRED defaults used by the reference-name fixture have no shipped RISKFREE mapping. Flat, scalar TAA, and LBP paths are all constructible with valid accompanying overrides. D2 otherwise determines spelling, grouping, and order. Allocation, Trades, and CurrentModelSignal describe how supplied slots are aggregated, which remains a valid contract for direct inputs. No changes to contracts, architecture, guardrails, debug export, or the universe parser are needed.

Verification was read-only catalog hydration, in-memory sweep and price-assembly probes, and inspection of source, tests, and docs. The full suite was not run for this spec review.

NO-GO

## Spec-review request #2 (Claude, 2026-12-05)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/337-mod-distinct-role-tickers/spec.md (on branch
mod/distinct-role-tickers, its first commit).
Scrutinize especially:
This is a re-review to confirm review #1 folded cleanly. All six findings were
accepted; none was rejected. The spec is now draft v2. What changed:
- Finding 1 (EV): D1's "EV pools are unaffected" bullet is replaced. It now
  states that `_parse_ticker_ev_pool` removes identical raw tokens only, that
  `EV(SPY YF|SPY)` and `EV(spy SPY)` yield a pair variant that fails D1, and
  that the EV expansion and its exact-token test are NOT changed. Tests gain
  a resolved-collision EV batch-isolation case (three specs, two executions,
  one D2 failure); Acceptance gains the matching CLI run; the USAGE wording
  in Docs is corrected.
- Finding 2 (compatibility): D1's "Why name-only" paragraph is rewritten. It
  separates same-spelling same-source (`_collect_configs` keeps the first),
  same-spelling different-source (same `raw_by_ticker` key), and case
  variants (separate columns today, per your `YF|spy CSV|SPY` probe). It
  states case-insensitive matching is an intentional input restriction and
  limits the compatibility claim to the catalogs examined. The Evidence
  section says the same and records your 91-section count next to the 82
  default-scope count.
- Finding 3 (precision): a whole-catalog hydration test is added over
  `resolve_all(Path("configs"), with_excluded=True)`; the D2 example and the
  message-shape test now use `spy VEU veu SPY spy` -> `repeats spy, VEU`,
  with a D2 bullet explaining first-occurrence order; CLI acceptance says to
  check the `ERROR [<model>]` line and the failed summary row.
- Finding 4 (names): `_run_spec` -> `Orchestrator._run_one_spec`,
  `_hydrate_reference` -> `ModelStore._load_unvalidated_reference`; D4 notes
  serial, worker and `--verify` paths.
- Finding 5 (universe files, cross-role wording): the Scope bullet and the
  model-store.md / MODEL-CONFIG.md doc items now qualify cross-role reuse as
  subject to the existing universe-member disjointness and `MODEL|` reference
  collision and spelling rules; MODEL-CONFIG gains a universe-file note that
  the error names the owned role and spelling must be consistent across
  snapshots.
- Finding 6 (RISKFREE fixture): the RISKFREE test names the shipped YF -> BIL
  and PV -> CASHX mappings and rules out the FRED defaults fixture.
Please confirm each fold matches what you found, that the new EV test and the
whole-catalog test are buildable as described (the `EV(SPY YF|SPY)` case in
the mocked batch test, and `load_section(..., config_dir=Path("configs"))`
for the `*-test.ini` sections), and that nothing in the rewritten text
introduces a new wrong claim.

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
