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
