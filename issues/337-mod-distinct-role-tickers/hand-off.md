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

## Spec review #2 (Codex, 2026-12-05)

Reviewed draft v2 at `1b1c891` on `mod/distinct-role-tickers`. Both blockers from review #1 are resolved.

1. **EV sweep isolation.** I ran `EV(SPY YF|SPY)` through the real sweep expander and serial `run_batch`, with the execution method mocked as in the existing BREADTH test. I enabled the existing period-loss screen to exercise its exact-name rejection before #337 is implemented. The singletons reached execution twice and the pair returned the only failed record. This verifies the proposed test setup. The new test should use an unscreened model and assert the D2 diagnostic so it exercises #337. The revised USAGE wording accurately describes both exact-token deduplication and collisions after resolution.
2. **Compatibility.** D1 now distinguishes exact-spelling price keys, first-config retention for a repeated ticker/source pair, and the deliberate rejection of case variants that can currently produce separate columns. The catalog evidence supports the narrower compatibility claim. One non-blocking naming correction in D1: the class in `src/tassall/market_data/market_data.py:144` is `MarketData`, so its methods are `MarketData._collect_configs` and `MarketData.fetch`.
3. **Catalog, message order, and CLI acceptance.** I ran the specified `resolve_all` and `load_section` calls. Default discovery returned 82 sections. An explicit `Path("configs")` returned 91, adding nine sections in the test INIs. All 91 hydrated, including referenced constituents, with zero within-role casefold collisions. The proposed nonempty assertion avoids pinning that count. The revised `spy VEU veu SPY spy` case distinguishes first-occurrence order from repeat-discovery order and checks that a triple appears once. The CLI criteria match the single-run error line and failed summary row.
4. **Validation paths.** D4 uses the correct method names. Serial and worker execution both enter `_run_one_spec`, verify uses `run_batch`, and reference loading with `_validate_references=False` still reaches `_finish_hydration`. Portfolio weight overrides also pass through final model validation. The two proposed call sites cover the stated inputs.
5. **Universe files and role reuse.** The revised scope and docs preserve the existing universe-member and MODEL reference restrictions. The universe-file note identifies the source of a case mismatch even when the diagnostic names the expanded role. No parser or downstream weighting change is needed.
6. **RISKFREE and guardrails.** I confirmed the shipped registry resolves YF to BIL and PV to CASHX and has no FRED entry. The proposed fixture can reach the intended duplicate check. Model Store owns the rule, the Orchestrator invokes it after overrides, and the existing contracts and layer boundaries are preserved.

Verification used read-only catalog hydration, an in-memory mocked batch, and source and documentation inspection. The full suite was not run for this spec review.

GO

## Implement request (Claude, 2026-12-05)

Repo access assumed. The spec at issues/337-mod-distinct-role-tickers/spec.md is the source of truth.
The spec is GO v3. Review #2's two non-blocking notes are folded: D1 names
the class `MarketData` (not `MarketDataLayer`), and both batch-isolation tests
must use a model with `period_loss_threshold` unset and assert the D2 text.
Emphasis for this implementation:
- The validator runs FIRST in `ModelStore._finish_hydration` and BEFORE
  `validate_model_references` in `orchestrator._validate_model_overrides`
  (D4). The ordering is what makes the two removals in D5 safe.
- D2's ordering is by first occurrence, not by where the second occurrence is
  met. `spy VEU veu SPY spy` must report `repeats spy, VEU`.
- Do not change the EV sweep expansion, `_build_weights`,
  `_canonicalize_holdings`, the universe-file parser or `contracts.py`.
  `allocation.py` gets a docstring sentence only.
- Do not write the decision-log entry or its `docs/DECISIONS.md` index line.
  Claude writes those at close-out (spec -> Docs).
- No test may be left asserting the removed messages "distinct offensive" or
  "duplicate MODEL".
- Complexity budget: keep `validate_distinct_role_tickers` and both call
  sites within the xenon gate; a small private helper per list is expected.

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
- Work on the existing branch mod/distinct-role-tickers (already created; the issue folder is its
  first commit). Commit your implementation there with a clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation (Codex, 2026-12-05)

Implemented GO v3 on `mod/distinct-role-tickers`. Model Store compares resolved names using `casefold()` within each of the four lists. A single ModelError reports every repeated name with its first spelling, in first-occurrence and role order. The check runs first in `_finish_hydration` and before reference validation on the final override result. It replaces the offensive-screen and duplicate MODEL constituent checks.

Added coverage for load, all three override paths, MODEL references, RISKFREE, membership windows, the entire shipped catalog, and isolated brace and EV sweep failures. Updated the author and layer docs and the Allocation docstring.

Verification on this branch:

- Full suite: 2,673 passed, one skipped, six pandas deprecation warnings. Utility suite: 28 passed. The catalog regression hydrated all 91 shipped sections.
- Ruff format and lint passed. Strict mypy passed for all 49 source files. Xenon passed at B/B/A. Radon measured complexity 5 for the per-list helper, 4 for the validator, 3 for hydration finalization and 2 for override validation. The locked dependency audit reported no known vulnerabilities.
- Real `tassall TDM` and `tassall TDM --excel-results` matched the entire pre-change summary row (the baseline source and configs matched main). Final balance 4,738 and CAGR 8.69%.
- Real CLI repeats in the offensive, defensive, possession and portfolio lists produced the expected model, role and name in both the error line and failed summary row. The two-slot offensive case also reported the same error with `--excel-dump`.
- The brace sweep completed its valid variant and rejected its repeated pair of SPY entries. In `EV(SPY YF|SPY)`, both singleton runs completed and only the combined variant failed. The batch regression tests confirmed that failed variants never enter execution.

## Implementation review (Claude, 2026-12-05)

Reviewed f042703 against spec GO v3. Outcome: all-clear on code and tests,
with three small doc fixes applied directly.

Independent verification on the branch:

- Full suite: 2,673 passed, 1 skipped. Utility suite: 28 passed.
- `ruff format --check`, `ruff check`, `mypy src/` (49 files), xenon
  (B/B/A) and `pip-audit` clean.
- Clean runs match `main`'s source on the same cache: the `TDM` and
  `PV-Growth` summary rows are identical field for field.
- The five single-run repeat cases from the spec's Goal table (offensive at
  one and two slots, defensive, possession, PORTFOLIO `tickers`) each print
  the D2 message on the `ERROR [<model>]` line and the failed summary row.
- `--sweep "offensive_tickers={SPY VEU,SPY SPY VEU}"` runs the clean variant
  and fails the repeated one. `--sweep "offensive_tickers=EV(SPY YF|SPY)"`
  runs both singletons and fails only the pair.

Diff review: the validator and its helper match D1-D3 (first-occurrence
order, first spelling, four roles in order, one error). Both call sites are
placed as D4 requires. Both superseded checks and the now-unused `Counter`
import are removed (D5). `allocation.py` changes its docstring only (D6). No
contract, layer-boundary or sweep-expansion change. The new tests cover every
item in the spec's Tests section, and the five listed existing tests were
changed as specified.

Doc fixes applied in this review:

- `docs/layers/model-store.md`: the hydration list lost its final "Return the
  frozen-shape `Model`" step when step 5 was reused for the new check;
  restored as step 6. The Validation bullet now says ignoring case is a
  deliberate input restriction, as the spec's Docs section required.
- `docs/MODEL-CONFIG.md`: restored "Not restated here" and the "distinct
  roles, not interchangeable universes" sentence, both of which had been
  overwritten, and set the per-list rule off as its own short paragraph.

The decision-log entry and its index line are written at close-out.
