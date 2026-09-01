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
