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
