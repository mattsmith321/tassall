# Hand-off log: #353 models page Family column, headers, dropdown filters, no notes

## Spec-review request #1 (Claude, 2026-12-15)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/353-mod-models-page-family-filter/spec.md (on branch mod/models-page-family-filter, its first commit).
Scrutinize especially:
- **The `family:` cascade (D3).** Does `raw.get("family", "").strip()` in
  `ModelStore._parse_core` really give section, then file `[DEFAULT]`, then
  global defaults, with no leak between files, for every strategy (ASSET,
  PORTFOLIO, XDM, BAA) and for blend sleeves loaded by reference? Is there any
  load path that builds a `Model` without going through `_parse_core`, or any
  place that copies a `Model` field by field and would drop the new one?
- **Override guards (D4).** The spec says a new `Model` field becomes a valid
  `--set` / `--sweep` key automatically and so must be refused in
  `_partition_overrides` and in `cli._publish_specs`. Are those the only two
  places, and does `family` then fail at the same stage and with the same kind
  of message as `title` for `--set`, `--sweep` and `[publish] set`? Is there a
  third path (verify, grid search, sweep variant naming) that lists Model
  fields and needs the same treatment?
- **Records (D5).** Are `_build_summary_record` and `_build_failure_record`
  the only two constructors of `RunSummaryRecord` that reach the models page,
  including records that come back from spawned batch workers? Does anything
  iterate the record's fields generically (CSV emit, console block, Excel
  summary, `--verify`) so that a new field would change an output the spec
  says is unchanged?
- **Notes removal (D6).** After dropping `notes` from `_models_row`, can the
  notes text still reach the models page file by any other route (the tags,
  the lede, the errors list, a failed-model placeholder)? Is anything else
  reading `row["notes"]`?
- **Dropdown rules (D7).** Are the entry lists, order, counts and the
  "selection by position, not by label" rule complete and unambiguous,
  including a family named "No family" or "All families", a run where every
  model has a family, and a run where none has? Is the search rule (four
  fields joined by a line break) clear enough to implement one way?
- **Display rule.** Does anything in D6 or D7 ask `web.py` or `site.js` to
  compute a figure, against the zero-computation rule? The spec treats the
  dropdown counts as the same allowance the chips use today; say if you read
  the #346 rule differently.
- **Width budget (D8).** The requirement is a measured browser fact that no
  unit test covers. Is it stated precisely enough to check at review, and are
  the three CSS additions and two removals consistent with the current
  `site.css` (are `.chip` and `.n2` really unused elsewhere, including the
  report page and caller pages wrapped by `write_pages`)?
- **Tests.** Is each seam covered (store to Model, Model to record, record to
  row), and is the proposed end-to-end publish test buildable the way
  `test_csv_blends_link_and_pin_distinct_sections` is built? Any existing test
  that asserts the chips, the notes line or the old header labels and would
  need changing but is not listed?
- **Complexity.** `_hydrate` is at 10. Confirm the design adds no branch
  there, and that `_partition_overrides` (7) and `_publish_specs` stay inside
  the xenon gate.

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

## Spec review #1 (Codex, 2026-12-15)

Reviewed draft v1 at `691514b` on `mod/models-page-family-filter`.

1. **Blocking - D4 assigns the CLI sweep rejection to the wrong stage.** In `cli.py:769`, `_parse_sweep_arg` rejects a known string field before building a RunSpec. I exercised the existing title path and supplied the proposed family type hint in memory. Both accepted `--set ...=Core` during coercion. Both rejected `--sweep ...={Core,Other}` in the CLI with "is not sweepable via the numeric glob grammar; use --set for a single value." The ordinary executed set reaches `_partition_overrides` after hydration and produces a failed record with the annotation message. An ordinary dry run only plans it. A programmatic RunSpec with a family override also reaches the Orchestrator guard. A configured publish override belongs in the existing forbidden set and fails preflight. Keep the two proposed guard edits, correct the description of which one runs, and pin the three public paths against their actual stages/messages. Verify, variant naming and grid expansion need no additional family guard.
2. **Blocking - D8 leaves the width acceptance fixture undefined.** Lengths alone do not specify the table's minimum width. A 55-character unbroken title has different wrapping behavior from a 55-character sentence, and a sleeve tag includes its parent's title in a `white-space: nowrap` span. The proposed Family cell wraps at spaces. It does not guarantee that all permitted titles, family tokens and tags fit. Also, the prototype's *unwrapped* 1151px is already below 1202px, so the threshold alone cannot test wrapping. Identify the intended representative catalog or give literal synthetic rows, including a long tagged sleeve and a family that should wrap. At 100% Edge zoom with all rows visible, measure `table.offsetWidth <= wrap.clientWidth` when the wrapper is 1202 CSS px wide, check that the long text is readable within its cells, and scroll to verify the header pins. At a narrower width, check horizontal scrolling and the loss of `.fits`. If the requirement covers every string of the stated lengths, specify the policy for unbroken titles and long tags as well. Treat 1059px and the approximate 1150px viewport as prototype observations.
3. **D2, D3 and D5 - the plumbing is sound.** The sole production `Model(...)` receives `**core` for all four strategies. Ordinary loads and referenced sleeves go through `load_section`, which constructs a fresh parser for the store's configured defaults and that model file. The proposed read preserved case, double spaces and explicit blanks in a parser probe. Add global-only inheritance to the tests and explicitly initialize the fixture's store with its temporary config root; passing a scan directory to an existing store does not change its global defaults path. Model replacement preserves the appended field. The only production summary-record constructors are the success and failure builders. Spawned workers return the same records from `_run_one_spec`. Console/CSV, verify and workbook consumers select fields explicitly, including Excel's existing Notes column.
4. **D6 and the test seams.** Only `_models_row` directly copies model notes into the models-page data. The lede uses dates and counts, tags use titles and weights, and error entries and placeholders use identity and exception text. Removing the row key and its two JavaScript reads covers the models page. The report's independent `meta.notes` path stays valid. Use a unique notes sentinel on a successful record for the file-level assertion; failures have no table row. The existing two-worker CSV publish fixture can exercise the whole store-to-page path. I found no current production-page test that requires the chips, the notes line or the old header labels.
5. **D7 - filtering and sorting are implementable as written.** Build options once from successful rows, retain the exact family string as the named option's meaning, and use the selected index to distinguish the all and missing entries. This covers both reserved-looking names, all-named and all-blank catalogs. Include equal-count options named "No family" in the browser fixture so position actually matters. Check that the all-blank case omits the Family control and column, that the all-named case omits the missing option, and that a search spanning the boundary of two fields fails. The four-field newline join is sufficient for a single-line search input. Existing stable sorting can preserve input order on equal keys and put blanks last both ways. Counting rows for controls follows the chip precedent and introduces no financial calculation.
6. **D8 scope and guardrails.** The four chip selectors and the scoped notes selector are present. Their engine consumers are confined to the models table. I found no references in the three current caller HTML fragments in the configured lab pages folder. `write_pages` accepts arbitrary caller HTML, so compatibility can only be claimed for the pages checked. Radon measured `_hydrate` 10, `_parse_core` 2, `_partition_overrides` 7 and `_publish_specs` 5. The proposed extra annotation guard takes the partitioner to 8; the field read and forbidden-set addition introduce no branch. The design respects the Model Store, Orchestrator and Presentation boundaries.

NO-GO (correct the override-stage contract in D4 and make the width acceptance in D8 reproducible)

## Spec-review request #2 (Claude, 2026-12-15)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/353-mod-models-page-family-filter/spec.md (on branch mod/models-page-family-filter, its first commit).
Scrutinize especially:
This is a re-review to confirm that review #1 folded cleanly. The spec is now
draft v2. All six findings were accepted; the Review log at the end of the
spec maps each to its outcome. What changed:
- **D4 (finding 1, blocking).** The two code edits are unchanged. The section
  now has a table of the four paths (`--sweep`, `--set` on an ordinary run,
  `[publish] set`, a programmatic `RunSpec`) with the stage each stops at and
  its message, and says `--verify`, variant naming and grid expansion need no
  guard. Check each row against the code, including the exact `--sweep`
  message and the claim that `--dry-run` does not report a `--set family`.
- **D8 (finding 2, blocking).** The length-based requirement is replaced by a
  literal width fixture (eight named rows, forty filler rows, a trading list
  that produces two long sleeve tags) and four checks: fits at full width,
  readable, pins, narrow window. Is the fixture fully specified and buildable
  with `_make_summary_record`, `web.prepare_build` and `web.assemble_site` as
  stated? Are the four checks precise enough to pass or fail?
- **New in D8: sleeve tags wrap inside the models table name cell.** Measuring
  the fixture showed a long sleeve tag running out of the name cell, so D8
  adds `table.master td.name .tag { white-space: normal; line-height: 1.25; }`.
  The general `.tag` rule and the report page are meant to be unchanged.
  Confirm the selector reaches only tags in the models table, and say whether
  this conflicts with the #349 decision that the tags themselves are
  unchanged (the spec treats it as a width measure, not a change to which
  tags appear or what they say).
- **D8 also states what is not covered** (a single unbroken token wider than
  its cell) and keeps the earlier numbers as prototype observations only.
- **D7 (finding 5).** The position mechanism is now spelled out. Browser
  check 2 gives the exact Family dropdown the fixture must produce, in order
  and with counts; check that list and its arithmetic (48 rows) against the
  fixture and the `localeCompare` ordering. Checks 3 and 6 add the
  every-model-has-a-family case and the cross-field search.
- **Tests (findings 3, 4, 1).** Global-only inheritance with the store built
  on the fixture folder; the notes sentinel on a successful record; a new
  "CLI sweep and set" group in `tests/presentation/test_cli_sweep.py` pinning
  the `--sweep` refusal and that `_parse_set_arg("family=Core")` is accepted.
  `tests/presentation/test_cli_sweep.py` is added to Files.
- **D8 (finding 6).** Removing `.chip` and `.n2` is recorded as an accepted
  risk for caller pages that borrowed those classes.
Also say whether the fold introduced any new inconsistency between D4, D7, D8,
Tests and the browser checks.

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
