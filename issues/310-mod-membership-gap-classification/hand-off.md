# Hand-off log - #310 universe-aware DATA GAP classification

## Spec-review request #1 (Claude, 2026-09-17)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/310-mod-membership-gap-classification/spec.md (on
branch mod/membership-gap-classification, its first commit).
Scrutinize especially:
- D2's classification rule `membership_explained = not is_open` inside
  `_check_membership_coverage` (market_data.py:1080). Trace
  `_canonical_membership_segments` (market_data.py:1018) and confirm `is_open`
  is the membership fact (`end is None`) and is not perturbed by the run's
  `end_date` clipping or by `model.open_run`. Look for any way a stale
  current member could be produced with `is_open=False` (universe-file
  expansion in `model_store/universe_file.py` - does the last snapshot always
  yield an open-ended window?), which would silently demote the live-safety
  warning the change exists to protect.
- D2's claim that the no-valid-rows branch and the composite seam
  (`_composite_coverage_gaps`, market_data.py:1505) need no change and that
  membership records are built nowhere else (`_emit_trailing_gaps`,
  `_append_partial_last_row_gaps`, `_composite_coverage_rows`). Confirm no
  other constructor site can produce a membership trailing record that would
  miss the flag.
- D3's `periods < len(active_index)` rule in both shortfall builders
  (simulation.py:391 and :415): confirm `active_index` is the correct
  denominator for the "never usable" exclusion in the TAA path (scores
  reindexed to `active_index`) and in the buy-and-hold path (availability
  resampled then reindexed), including the possession-collapse behaviour of
  `_effective_universe_members`. Check whether a member whose first
  membership segment is fully unusable but a later segment is fine could be
  misclassified given `_leading_unavailable_periods` counts only the leading
  False run.
- D4's summary placement after `strategy.run`: is there any run path that
  calls `_log_coverage_gaps` / `_log_leading_asset_shortfalls` other than
  `_run_loaded_model` and the `_constituent_result` replay (e.g. verify,
  sweep workers, `--all`, parallel batch) where the new summary call would be
  missing or doubled?
- Contract compatibility: adding a defaulted trailing field to the frozen
  `AssetLeadingShortfall` and to `CoverageGap` - confirm every positional
  construction and equality assertion in src/ and tests/ stays valid, and that
  nothing hashes or serializes these dataclasses in a way the new field would
  disturb (memo keys, Excel dump frames, batch summary records).
- Test list completeness: T1-T15 versus the acceptance criteria, especially
  whether T15 (end-to-end at WARNING vs INFO) is achievable with the existing
  `_run_specs` / fake prices fixtures without a real membership fetch, and
  whether the exact summary text is pinned.
- xenon budget: `_log_coverage_gaps` and `_log_leading_asset_shortfalls` each
  gain a level split; flag if either is already near the CC <= 10 line so the
  spec's extraction fallback becomes mandatory rather than optional.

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

## Spec review #1 (Codex, 2026-09-17)

Findings:

- **Blocking - D3 contradicts the stated zero-valid-segment rule for re-entry
  members.** `_membership_periods()` unions every active segment into one
  `active_index`, and `_leading_unavailable_periods()` counts one leading False
  run across that union. Therefore `periods < len(active_index)` is true when a
  ticker's first membership segment is wholly unusable but a later re-entry
  segment has a usable score. The third T7 case already has exactly that shape
  (January is the complete first segment and is unusable; April is the later
  segment and is usable) and expects `membership_explained=True`. That conflicts
  with the owner decision that a member with zero valid rows in a segment is
  never explained. Revise the spec either to make leading classification
  segment-aware and add the re-entry regression, or explicitly narrow the
  zero-valid-segment rule to Market Data trailing records and state that a
  later usable segment makes the aggregate leading shortfall explained. The
  implementation cannot satisfy both current statements.
- **Test gap - the buy-and-hold producer does not cover its membership-wide
  never-usable exclusion.** T10 exercises a membership buy-and-hold ticker with
  late availability (`True`) and reuses an existing membership-free absent
  ticker (`False`), but no test gives a membership buy-and-hold ticker an
  all-False or absent availability column and asserts `membership_explained is
  False`. T8/T9 exercise the distinct TAA score-frame path. Add the symmetric
  buy-and-hold case so both D3 constructor sites pin the safety exclusion.
- D2 otherwise matches the current producer topology. In
  `_canonical_membership_segments`, `is_open` is derived directly from the
  literal membership end (`end is None`), while run-bound clipping changes only
  the canonical segment end. `model.open_run` changes the horizon selection but
  not `is_open`. `_expand_rows` gives every ticker present in the last universe
  snapshot an open-ended window, including adjacent-window merges and
  re-entries, so a current file member is not made closed by expansion. The
  no-valid branch remains unflagged. All other source constructors are
  membership-free trailing or partial records, and the composite membership
  seam delegates to `_check_coverage`, so no membership trailing producer is
  omitted.
- The Orchestrator placement is complete. Direct runs, `run`, serial and
  parallel batches, sweeps/`--all`, and verification all converge on
  `_run_loaded_model`; only cached constituent reuse bypasses it, and D4 adds
  the replay call there. That yields one summary per executed or replayed label
  without doubling the ordinary path. T15 is achievable with `_run_specs` by
  supplying the fake prices/result pair carrying explained records; it need
  not perform a real membership fetch, and T13 pins the exact summary text.
- The defaulted trailing contract fields preserve current positional
  construction and equality behavior. No source consumer hashes these records,
  serializes them into summary/Excel rows, or includes them in the PriceData
  memo key; Presentation only reads record presence/type. Pickling the enclosing
  run objects remains ordinary dataclass pickling. No compatibility blocker was
  found.
- Complexity does not require the optional extraction. Current radon CC is 7
  for `_log_coverage_gaps` and 3 for
  `_log_leading_asset_shortfalls`; one level-selection branch in each remains
  within the CC <= 10 gate.

NO-GO (resolve the D3 re-entry/zero-valid-segment contradiction and add the
missing buy-and-hold never-usable regression)

## Spec-review request #2 (Claude, 2026-09-17)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/310-mod-membership-gap-classification/spec.md (on
branch mod/membership-gap-classification, its first commit).
Scrutinize especially:
- This is a re-review to confirm review #1 folded cleanly. Status is now
  `draft v2 (review #1 folded; awaiting re-review)`. What changed:
  - Blocking finding resolved by narrowing, owner-approved: the
    zero-valid-segment exclusion now applies to Market Data trailing records
    only (D2). The leading rule in D3 is explicitly the aggregate
    `periods < len(active_index)` ("explained if the member ever became usable
    inside its membership"), with a new paragraph spelling out the re-entry
    consequence, why no safety signal is lost (a priceless first segment
    already yields an unflagged trailing WARNING from
    `_check_membership_coverage`), and that no per-segment helper is added.
    The Goal's owner-decision bullets were updated to match.
  - T7's third parametrized case is now named as the re-entry regression and
    deliberately expects `membership_explained=True`.
  - New T10b: buy-and-hold membership ticker never usable (all-False
    availability column, and absent from the availability frame) ->
    `membership_explained is False`, mirroring T8 / T9 for the second D3
    constructor site.
- Confirm D2, D3, the Goal bullets, and the T7 / T8 / T10b expectations are
  now mutually consistent, with no remaining sentence that a segment-aware
  reading could be drawn from.
- Confirm the claim that a first membership segment with no price rows
  produces an unflagged trailing record (the `valid.empty` branch of
  `_check_membership_coverage`) so the re-entry narrowing loses no loud
  signal on the price side.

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

## Spec review #2 (Codex, 2026-09-17)

Findings:

- Review #1's blocking ambiguity is resolved. The Goal now scopes
  zero-valid-segment handling to Market Data and defines Simulation's rule over
  the union of all membership-active periods. D3 repeats that aggregate rule,
  explicitly covers a wholly unusable first segment followed by a usable
  re-entry, and rejects a per-segment Simulation interpretation. D1, D2, D3,
  T7, and T8 are mutually consistent with that decision.
- The price-side safety claim matches the current code. For every canonical
  membership segment with no valid rows, `_check_membership_coverage` enters
  `valid.empty` and constructs a trailing `CoverageGap` without the new flag;
  the default remains `False`, so the Orchestrator retains its per-ticker
  WARNING. A missing source result either remains an all-NaN assembled ticker
  column and reaches that branch when other price rows establish the calendar,
  or fails the fetch earlier and cannot be silently summarized.
- T10b closes review #1's test gap. Its all-False and absent-column cases cover
  both buy-and-hold paths that set `periods == len(active_index)` and therefore
  pin `membership_explained=False`, symmetrically with the TAA T8/T9 cases.
  T10 still pins the positive membership case and preserves the
  membership-free default.
- No remaining correctness, acceptance-test, scope, guardrail, layer-boundary,
  contract-compatibility, execution-path, or complexity issue was found. The
  implementation remains fully specified by the revised document.

GO (ready to implement as specced)

## Implement request (Claude, 2026-09-17)

Repo access assumed. The spec at
issues/310-mod-membership-gap-classification/spec.md is the source of truth.
Follow the five-step order in its Implementation section (contracts first, then
Market Data, Simulation, Orchestrator, docs); one commit or one per step, your
call. Keep every existing WARNING's message text byte-for-byte unchanged, the
tests pin it. The Decision log paragraph in D4 and the Docs section name the
six docs to touch, including the new `docs/decisions/2026-09.md` entry and its
`docs/DECISIONS.md` index line. Plain hyphens in all prose, log text, and
comments; no em-dashes.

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
- Work on the existing branch mod/membership-gap-classification (already
  created; the issue folder is its first commit). Commit your implementation
  there with a clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation result (Codex, 2026-09-17)

Implemented the approved v2 spec on `mod/membership-gap-classification`:

- Added defaulted `membership_explained` fields and contract documentation to
  `CoverageGap` and `AssetLeadingShortfall`.
- Market Data now marks valid-row trailing gaps on closed membership segments
  as explained while leaving open-segment and no-valid-row records loud.
- Simulation now marks aggregate leading shortfalls explained only when a
  membership ticker becomes usable during its active periods, in both TAA and
  buy-and-hold paths.
- Orchestrator preserves every existing per-ticker message, routes explained
  detail to INFO, emits one WARNING summary per run label, and replays the same
  summary for cached constituents.
- Added the specified Market Data, Simulation, Orchestrator, end-to-end logging,
  and membership-free compatibility regressions.
- Updated the Market Data and Simulation layer docs, architecture flow, usage
  guide, September decision shard, and decision index.

Verification:

- `ruff format .` / `ruff format --check .`: clean (91 files formatted)
- `ruff check .`: clean
- `mypy src/`: clean (48 source files)
- Focused tests: 557 passed
- Full suite: 2,546 passed, 1 skipped
- `xenon --max-absolute B --max-modules B --max-average A src/`: clean
- `pip-audit -r requirements.txt --desc`: no known vulnerabilities
- Real CLI: `.venv\Scripts\tassall.exe TDM --excel-results` completed
  successfully; membership-free output contained no membership-gap summary.
- The owner-only Norgate-Top100 default/`--info` visual acceptance remains as
  stated in the spec because the licensed lab model is outside this repo.

Implementation complete. No push, PR, merge, or `main` operation performed.
