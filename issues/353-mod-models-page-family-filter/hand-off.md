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

## Spec review #2 (Codex, 2026-12-15)

Reviewed draft v2 at `e173674` on `mod/models-page-family-filter`. Both blockers from review #1 are resolved.

1. **D4 - override behavior.** With the proposed string type hint supplied in memory, `_parse_set_arg("family=Core")` returned `("family", "Core")`, and the sweep parser produced the exact diagnostic in D4. An ordinary set reaches the guard after hydration. The batch catches its ValueError and returns a failed record, including for a programmatic RunSpec. Ordinary dry-run returns after printing the plan and before constructing the Orchestrator. The publish guard runs after coercion and before target resolution. Verify, variant naming and grid expansion need no separate guard. One wording correction: the sweep table's explanation says *every* string Model field is refused. The generic restriction applies to family and title, but special enum grammars run first (confirmed that `source={YF,CSV}` parses). This does not change the family contract.
2. **D8 - fixture construction.** I built the eight specified records and forty filler records in memory with the existing helper. Set the title and new family field on the returned records, use an empty string for the two "(none)" cells, and supply the published names in `Constituent("Alpha", 85, "Alpha")` and `Constituent("Beta", 15, "Beta")`. The existing tag function produced Trading on Core and the exact 85% and 15% sleeve labels. The cited test supplies the SiteRequest pattern for prepare_build and assemble_site. That assembly is sufficient for the models-page checks; use an engine-published report for the report-page smoke check.
3. **D7 - counts and identity.** All 48 rows are successful. The sorted named families have counts 1 (Accelerating Dual Momentum), 1 (All families), 1 (Blends), 41 (Mutual Funds) and 2 (No family). The final missing-family entry accounts for the other two. The type counts are Asset 44, Tactical 2, Blend 1 and Portfolio 1. Removing Epsilon and Zeta gives 46 rows and leaves the literal No family entry last. Position plus the stored exact value distinguishes both pairs of colliding labels. For browser check 6, searching for `Antonacci) Core` exercises the difference between a space join and the specified newline join on Core.
4. **D8 - browser measurements.** The CSS gives 1202 CSS px at full width (1280 minus 40 of main padding, 36 of card padding and 2 of card border). The fixture now separately tests fit, wrapping without overlap, visible pinning and narrow-window overflow. For the 600px scroll check, measure the visible `thead th` cells, allowing 1 CSS px from viewport top. The sticky positioning in #352 belongs to those cells; measuring the enclosing `tr` or `thead` would fail on a correctly pinned header. A 1000 CSS px layout viewport makes the narrow check repeatable. Read "no text under any model name" in browser check 1 as absence of the notes line: a retained sleeve tag may wrap. The measured prototype widths are clearly identified as observations.
5. **D8 - styling scope.** The added selector matches tags inside models-table name cells. Engine report tags use different markup. Wrapping preserves tag assignment, wording and sort behavior from #349. A caller that reproduces this markup can also match the selector because wrapped pages share the stylesheet. The stated caller-page risk for removing the chip and notes rules is appropriately scoped.
6. **Tests and guardrails.** The global-default fixture uses the store's configured root, the notes sentinel is on a successful record, and the proposed store, record, payload and two-worker publish tests cover the hand-offs. The CLI parser and direct override tests exercise the two sides of an ordinary set. To pin the full public behavior claimed in D4, assert the failure message on a returned batch record and the publish diagnostic on stderr; a helper exception or parser exit alone only establishes part of that contract. All implementation decisions are clear. The fold adds no branch to hydration, no financial calculation to Presentation and no change to report or workbook data.

GO (ready to implement as specced)

## Implement request (Claude, 2026-12-15)

Repo access assumed. The spec at issues/353-mod-models-page-family-filter/spec.md is the source of truth.
The spec is GO v3: review #2's six notes are folded as wording and test detail
(see its Review log), with no design change since the draft you reviewed.
Emphasis for this implementation:
- Start with `contracts.py` (D2), then the Model Store read (D3), the two
  override edits (D4), the two record builders (D5), `web._models_row` (D6),
  and last the page (D7, D8).
- Complexity: `ModelStore._hydrate` is at 10 and must not gain a branch;
  `_partition_overrides` goes from 7 to 8.
- D4's table is the contract for where each override path stops. Pin all of
  it, including the failed batch record's message and the publish stderr line.
- `web.py` and `site.js` compute no figure. The dropdown counts are counts of
  the page's own rows, built once.
- Family selection is by position plus the stored exact value (D7). Never
  compare an entry's text to "No family" or "All families".
- The notes text must not occur anywhere in the models page file. The report
  page keeps `meta.notes`.
- `site.js` keeps its existing style: camelCase helpers, `var`, no arrow
  functions, no build step. Keep `fit()` at the end of `paint()`.
- Remove the `.chip` and `.n2` rules; do not touch the general `.tag` rule.
- Do not edit the engine's example `configs/*.ini`.
- The browser checks in the spec's Tests section are run by Claude at review.
  If you can drive headless Edge, build the width fixture (D8) in a scratch
  folder outside the repo and report what you measured; do not commit it.
- Docs listed in the spec's Docs section are part of this change. The
  decision-log entry is not; Claude writes it at close.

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
- Work on the existing branch mod/models-page-family-filter (already created; the issue folder is its
  first commit). Commit your implementation there with a clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.


## Implementation result (Codex, 2026-12-15)

Implemented GO v3 on `mod/models-page-family-filter`. The optional display family flows from the INI through the hydrated model to successful and failed batch records. Ordinary set, sweep, dry-run and publish paths have regression coverage for their specified behavior. A two-worker CSV publish test covers file defaults, a section override, an explicit blank and an unrelated file.

The models page now has counted Type and Family dropdowns, abbreviated metric headers with accessible full names, and a sortable Family column when applicable. Notes are omitted from the models-page payload and retained on individual reports. Updated the four configuration and layer docs listed in the spec.

**CLI verification.** Engine-root `tassall --publish` exited 0 and built 11 reports. The empty-family catalog displayed All types (11) and omitted the Family controls. The ordinary `tassall TDM` summary matched the pre-edit baseline byte for byte at the CSV row level (source and configs matched main `2fb35aa`). The final balance was 4495, CAGR 0.0839 and maximum drawdown -0.1945. A second real publish in a temporary CSV run root produced One = Core, Two = Other and Solo = empty from three separate files.

**Headless Edge.** Tested the specified 48-row fixture in light and dark modes. In both modes the wrapper and table were 1202 CSS px wide at full width. The long family and both sleeve tags each occupied two lines within their own cells. All header cells were at viewport top (0 px) after scrolling 600 px. At a 1000 CSS px layout viewport, the 1044 px table scrolled inside a 907 px wrapper, with zero page-level horizontal overflow. The filters distinguished both identical No family (2) entries and the literal All families entry. Checked the all-named fixture, combined selections, the empty row's 14-column span, search boundaries, sorting, and the engine models page and TDM report for script exceptions.

**Local gates.** Full suite: 2,816 passed, one skipped, six pandas deprecation warnings. Utility suite: 28 passed. Ruff formatting and lint passed, strict mypy passed across 49 source files, Xenon passed, and pip-audit found no known vulnerabilities. Radon measured `_hydrate` at 10, `_parse_core` at 2, `_partition_overrides` at 8 and `_publish_specs` at 5.

## Implementation review (Claude, 2026-12-15)

Reviewed `da24340` against spec GO v3. Outcome: ready to merge, no fixes.

**Independent checks.**
- Full suite 2844 passed, 1 skipped (includes `utilities/tests`). Ruff format
  and lint, strict mypy (49 files), xenon and pip-audit clean.
- Engine-root `tassall --publish` exit 0, 11 reports. `tassall TDM` output is
  identical to the same run on main's source (`git archive main`).
- Scratch run root (copy of the engine configs with `family:` under
  `[DEFAULT]` in five files, `trading = ["TDM"]`): publish exit 0; each row
  carries its file's family, files without the key give an empty family, no
  row has a `notes` key.
- Real CLI, the three override paths of D4: `--set family=Core` returns a
  failed row with the annotation message; `--sweep family={a,b}` stops in the
  CLI with the "not sweepable" message; `--set family=Core --dry-run` plans
  one run.

**Browser checks (headless Edge, spec Tests 1 to 9).** Width fixture built per
D8 with the real `assemble_site`.
- Check 1, engine page: 13 columns, no Family column or dropdown, Type
  dropdown "All types (11) / Benchmark (4) / Tactical (7)", no chips, no notes
  line, "Max DD" and "Mkt corr" carry the full names as `title` and
  `aria-label`.
- Check 2: Family directly after Type; Family dropdown reads exactly
  "All families (48) / Accelerating Dual Momentum (1) / All families (1) /
  Blends (1) / Mutual Funds (41) / No family (2) / No family (2)". The first
  "No family" shows Gamma and Delta, the last shows Epsilon and Zeta, the
  literal "All families" shows Eta.
- Check 3, all-named fixture (46 rows): the list ends with the single literal
  "No family (2)".
- Check 4: Asset with literal "No family" gives Gamma and Delta; Asset with
  the missing entry gives Zeta; Tactical with Blends gives "No model matches"
  spanning 14 columns, and the header still sorts.
- Check 5: option texts unchanged after picks and a search.
- Check 6: "blends" finds Core, "mutual" finds 41, "tactical" finds Alpha and
  Eta, "OWNER-ONLY-NOTE" and "antonacci) core" find nothing, "antonacci)"
  finds Core.
- Check 7: ascending and descending both end with the blank families.
- Check 8, width: full width wrapper 1202, table 1202, class `fits`; nothing
  runs out of a cell; sleeve tags wrap to two lines; header cells at 0px after
  scrolling 600px. At a 1000px viewport: wrapper 907, table 1044, no `fits`,
  no page-level overflow.
- Check 9: no script error on the fixture, the engine models page or the TDM
  report, light and dark. Screenshots of the fixture read correctly in both.

**Diff review.** Python matches D2 to D6 line for line. `site.js` builds each
dropdown once from the rows, selects by position with the exact value stored,
and joins the four search fields with a line break. Docs listed in the spec
are updated. One note left as is: the shared `picker` would label a blank
Type "No family", which cannot occur because `model_type` never returns an
empty string.

**Not covered here.** A real (non-headless) browser, and the owner's own
catalog with its families set.
