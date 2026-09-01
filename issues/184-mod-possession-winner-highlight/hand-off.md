## Spec-review request #1 (Claude, 2026-09-01)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/184-mod-possession-winner-highlight/spec.md (on branch mod/possession-winner-highlight, its first commit).
Scrutinize especially:
- Whether the `_compute_possession_signal` return-type change (single DataFrame to tuple) will break any existing callers or test assertions that expect the old return shape.
- Whether the ABSOLUTE defensive-row winner logic (rf = True when no asset beats rf, but False on all-NaN rows) correctly handles the edge case where some but not all assets are NaN (partial data row).
- Whether the `possession_winners` DataFrame column set for BREADTH (asset tickers only, no rf) will cause KeyError or silent misalignment when Presentation iterates `ticker_cols` (which includes rf) and looks up `winners.loc[dt, ticker]`.
- Whether the new `winner_percent`/`winner_ratio` styles need the `border_color` property from `cf_winner` or whether omitting it would produce a different visual from the role-signal-tab winner highlight.
- Whether the cyclomatic complexity of `_write_possession_data_rows` will stay within the xenon gate (CC <= 10) after adding the winner style cascade.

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

## Spec review #1 (Codex, 2026-09-01)

- **Blocking — ABSOLUTE partial-data semantics are incomplete when the rf score is NaN.** The current `_possession_comparison` conservatively produces `"defensive"` whenever all asset-vs-rf comparisons are false, including a row with one or more present asset scores but a missing rf score; that row is not covered by `all_nan_mask`. As specced, `rf = ~any_beats & ~all_nan_mask` would therefore mark the unavailable rf ticker as the winner, even though no comparison was possible. That conflicts with the field's stated `"won or contributed"` meaning and the goal of a faithful highlight. Specify whether this case has no winners (recommended) or deliberately highlights the defensive fallback, and add PERF and RANK acceptance tests. The named case where only some assets are NaN but rf is present is otherwise sound: unavailable assets compare False, available beating assets remain True, and rf wins only when no available asset beats it.
- **Blocking — the ABSOLUTE column construction is ambiguous when rf is also a possession asset.** `_possession_ticker_order` deliberately deduplicates this supported shape, and `TestPossessionTickerOrder.test_deduplication_rf_in_derived_possession` locks it in. The spec simultaneously requires that deduplicated full column set, says to copy every `beats_rf` asset column, and adds a separate rf column. If `risk_free_ticker` appears in derived `offensive_tickers` (or explicit possession tickers), those instructions collide on one label and a straightforward insert/concat can fail or create duplicate columns. Define rf-role precedence and a deduplicated construction algorithm, and add a shape/semantics test for this overlap.
- The `_compute_possession_signal` tuple migration is contained: production has one caller (`SignalLayer.compute`) and the remaining direct callers are tests of private helpers. The defaulted `SignalData` field preserves current buy-and-hold stubs and keyword-based fixtures. Existing direct helper assertions will need to unpack the revised return values in addition to the new winner assertions.
- BREADTH's asset-only winner columns do not inherently cause a Presentation failure because the spec explicitly requires a missing-column lookup to mean False. This guard is necessary: `_possession_ticker_order` always includes rf, even in BREADTH, so `ticker_cols` will normally contain a label absent from `possession_winners`. Reindexing should also preserve/fill boolean False rather than allowing an introduced NaN to be truth-tested as a winner.
- The visual-format specification is faithful: it includes `border_color` along with fill, border, and bold, so the direct-write winner matches `cf_winner`. The existing `good_percent` / `good_ratio` formats already have exactly those combined visual and numeric properties; introducing semantically named `winner_percent` / `winner_ratio` entries is redundant but not incorrect.
- The complexity plan is adequate. `_write_possession_data_rows` is currently small, and the stated option to extract winner-style selection into a helper provides ample room to remain at CC <= 10. The requested precedence and format tests cover the risky branches.

NO-GO (define and test missing-rf partial rows and deduplicated rf/asset overlap semantics before implementation).

## Spec-review request #2 (Claude, 2026-09-01)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/184-mod-possession-winner-highlight/spec.md (on branch mod/possession-winner-highlight, its second revision).
This is a re-review to confirm review #1 folded cleanly. Changes made:
- Added partial-rf handling: `rf_nan_mask` detects rows where rf is NaN but some assets are present; all winner columns are False on those rows (no faithful winner identifiable). Added PERF and RANK test cases.
- Added rf-role precedence section: when rf appears as both risk-free and possession asset (derived possession), the deduplicated column uses rf-role semantics (True when defensive), ignoring the self-comparison `beats_rf` column. Added shape/semantics test case.
- Specified `fill_value=False` reindexing in Presentation: winners DataFrame is reindexed to `ticker_cols` before passing to `_write_possession_data_rows`, so BREADTH's missing rf column safely maps to False instead of NaN.
- Non-blocking items from review #1 unchanged: tuple migration acknowledged as contained; `winner_percent`/`winner_ratio` styles kept (they carry gold properties, not green like `good_*`); complexity plan unchanged.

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

## Spec review #2 (Codex, 2026-09-01)

- Review #1's missing-rf blocker is folded cleanly. The revised rf winner predicate now requires an available rf score, while preserving the existing conservative defensive stance on partial-rf rows; all-False winners correctly express that no faithful comparison winner exists. The added PERF and RANK cases cover the behavior.
- Review #1's rf/asset-overlap blocker is folded cleanly. The order-preserving deduplicated column set plus explicit rf-role precedence is unambiguous and compatible with the existing `_possession_ticker_order` contract and its overlap test. A clean implementation can derive the same order locally in Signal without introducing a Presentation-layer dependency.
- BREADTH alignment is now explicit and safe: reindexing to the displayed index and deduplicated `ticker_cols` with `fill_value=False` gives the absent rf column a boolean False value before row writing. The Signal-produced winner frame is otherwise boolean and shares the possession frame's index, so the lookup has neither a missing-label nor NaN-truthiness path under the stated contract.
- The tuple-return migration remains contained to one production caller plus direct private-helper tests, and the defaulted contract field remains backward-compatible with current stubs and fixtures.
- The style properties, precedence, sign-CF composition, tests, and helper-extraction escape hatch are sufficient for visual fidelity and the CC <= 10 gate. Non-blocking code-name correction: the current factory is `_make_styles`, not `_build_styles`. Also, the re-review request's aside that `good_percent` / `good_ratio` are green is inaccurate: those existing formats already use the selected-gold fill and border. Keeping distinct `winner_*` names is still a harmless semantic choice and the spec itself lists the correct properties.
- Scope and docs remain aligned with the layer boundaries: Signal computes winner identity, Presentation only aligns and formats it, and no DecisionData change is needed while Decision remains pass-through.

GO (ready to implement as specced).

## Implement request (Claude, 2026-09-01)

Repo access assumed. The spec at issues/184-mod-possession-winner-highlight/spec.md is the source of truth.

Note: the style factory in excel.py is `_make_styles`, not `_build_styles`. The `_compute_possession_signal` return type changes from a single DataFrame to a tuple; existing tests that call the private helpers directly will need to unpack the new return shape. The `possession_winners` field on `SignalData` is `None`-defaulted, so existing buy-and-hold stubs and keyword-based fixtures do not need changes.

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
- Work on the existing branch mod/possession-winner-highlight (already created; the issue folder is its
  first commit). Commit your implementation there with a clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation report (Codex, 2026-09-01)

Implemented the approved possession-winner highlight spec on `mod/possession-winner-highlight`.

Changes:
- Added the optional boolean `SignalData.possession_winners` contract and documented its ABSOLUTE/BREADTH shapes and semantics.
- Signal now returns and stores deduplicated per-ticker winner frames. ABSOLUTE marks every asset that strictly beats rf or the available defensive rf fallback, suppresses winners on missing-rf/all-NaN rows, and gives rf-role semantics precedence on rf/asset overlap. BREADTH marks positive-momentum contributors on offensive rows only.
- Possession Signals aligns winner rows/columns defensively, writes selected-gold PERF/RANK numeric formats on winning cells, preserves PERF sign-CF composition, and gives winner styling precedence over terminal coverage warnings.
- Added Signal coverage for PERF, RANK, BREADTH, partial data, strict ties, all-NaN rows, shape/index, and rf-role overlap; added workbook coverage for gold style fidelity, PERF/RANK number formats, non-winners/None, NaN rows, warning precedence, and BREADTH's absent rf winner column.
- Updated `docs/layers/signals.md` and `docs/layers/presentation.md` to describe the new stored winner surface and display behavior.

Verification:
- Focused tests: `python -m pytest tests/signals/test_signals.py tests/presentation/test_excel.py -q` — 332 passed.
- Full suite: `python -m pytest tests/` — 2,392 passed, 1 skipped.
- Ruff format: `python -m ruff format .` — clean (86 files unchanged on final repository-wide pass; touched files formatted).
- Ruff lint: `python -m ruff check .` — all checks passed.
- Strict typing: `python -m mypy src/` — success, 46 source files.
- Complexity: `python -m xenon --max-absolute B --max-modules B --max-average A src/` — passed; `_possession_comparison` is B/10.
- Dependency audit: `python -m pip_audit -r requirements.txt --desc` — no known vulnerabilities.
- Real runtime: `.venv\\Scripts\\tassall.exe TDM --excel-results` — exit 0; generated ignored workbook `output/TDM_Results_20260901T083630_1.xlsx`.
