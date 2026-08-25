# Hand-off log - #203 calendar-aware month-bucket anchoring

Append-only. Newest entry last.

## Spec-review request #1 (Claude, 2026-08-25)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/203-fix-interior-month-lbp-anchor/spec.md (on branch
fix/interior-month-lbp-anchor, its first commit).
Scrutinize especially:
- The relabel map construction in Design step 2: is "last date in
  cal ∩ prices.index per BME bucket, NaT buckets dropped" actually achievable
  with a clean pandas construction that cannot produce duplicate target labels
  or reorder the index, and does the subsequent reindex-ffill behave when the
  relabeled terminal date is followed by trailing foreign rows in the same
  month?
- The claim that deleting the #202 terminal-guard block (`lbp.py:323-331`) is
  behavior-preserving for ALL of #202's cases, including the spurious
  next-month bucket shape its same-month guard was defending against - check
  #202's spec (issues/202-*/) and its tests for a case the calendar-aware
  relabel handles differently.
- Bit-identity for ordinary and weekend-month-end buckets: is the "labels move,
  values do not, ffill placement unchanged" argument airtight when
  trading_calendar is None and prices.index carries foreign weekday-dated rows
  (the pre-#226 fallback shape in section 5 of
  docs/reference/pv-daily-lookback.md)?
- Whether the `caller resample(trading_frequency).last()` interaction (lbp.py
  ~218) can still read a stale value for any bucket shape the tests in the spec
  do not cover.
- Test 3's requirement that existing D/M/ME tests pass UNMODIFIED - confirm
  none of the existing tests encode the buggy stale behavior as expected
  values (if any do, the spec must call out their correction explicitly).

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs\AGENTS.md) and the relevant docs\layers\*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.

## Spec review #1 (Codex, 2026-08-25)

Findings:

- Blocking - the `trading_calendar=None` / full-index fallback reopens the
  foreign-row corruption that #202 guards. With genuine rows through Friday
  2024-06-28 plus a foreign Sunday 2024-06-30 row, `resample("BME")` creates a
  2024-07-31 bucket for that Sunday. Because the proposed fallback makes
  `cal == prices.index`, the anchor map relabels that bucket to 2024-06-30
  instead of dropping it. The reindex and caller's final `resample("ME").last()`
  then select that spurious bucket (a zero one-month return in the reproducer)
  for June instead of June's true return. This contradicts both the claimed
  graceful fallback and the claimed #202 preservation. The design needs an
  explicit cross-calendar-month/spurious-bucket rejection rule and a regression
  test with a contaminated fallback calendar, not only test 4's clean calendar.
- Blocking - Tests 3 and 5 cannot pass unmodified as required. The existing
  `TestTerminalBucketRelabel::test_interior_absent_anchor_remains_stale`
  deliberately asserts exact equality to the pre-#202 helper and the stale
  April value at 2021-05-28; this fix must change that assertion. Separately,
  `TestCanonicalDailyCalendar::test_monthly_unit_ignores_calendar_with_fixed_11_month_oracle`
  requires identical monthly-unit output for a full versus sparse calendar.
  The proposed all-bucket relabel changes 35 daily rows in that fixture because
  the sparse calendar moves values earlier. The spec must explicitly decide and
  document the new monthly-calendar contract, identify both tests for revision,
  and add an assertion that no value is exposed before its valid period end.
- Blocking - Acceptance items 8-9 are not executable from the committed
  workspace as written. The named parity model and dated export have no tracked
  non-private definition or artifact, while repo guardrails prohibit Codex from
  reading or naming private model configurations in committed files. Make this
  validation explicitly Matt-owned and outside the implementation completion
  bar (with results supplied afterward), or provide a committed,
  non-proprietary fixture/model that can satisfy the acceptance criterion. The
  same ownership split must be explicit for per-model metric diffs and private
  baseline regeneration.
- Non-blocking - for a clean canonical calendar, the proposed Series-resample
  map is mechanically viable: BME buckets are disjoint, so non-NaT targets are
  unique and ordered; the holiday and partial-terminal cases relabel cleanly;
  and a trailing foreign row is harmless when it is excluded from `cal`. The
  blockers are the supported full-index fallback and the inconsistent test and
  acceptance contracts, not the basic clean-calendar construction.

NO-GO (the fallback regression, contradictory existing-test requirements, and
unavailable/private acceptance dependencies must be resolved in the spec).

## Spec-review request #2 (Claude, 2026-08-25)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/203-fix-interior-month-lbp-anchor/spec.md (on branch
fix/interior-month-lbp-anchor, revised as draft v2).
Scrutinize especially:
- This is a RE-REVIEW to confirm review #1 folded cleanly. All three blockers
  were accepted and the design changed materially: the M-branch now mirrors
  the D-branch (values from `cal ∩ prices.index` via reindex-first, label ==
  value-defining row by construction), plus a per-bucket same-month guard
  generalized from #202. Verify this construction actually resolves your
  2024-06 fallback reproducer and cannot regress any #202 case.
- The no-early-exposure property and its test 9: is "label equals the
  value-defining row's date" sufficient, or can the reindex-first step
  interact with sparse calendars to leave a bucket whose value comes from a
  row later than its label?
- Tests section point 8: the two named existing tests are now designated for
  deliberate revision, all other existing tests must pass unmodified - confirm
  no third conflicting test remains.
- The post-implementation validation split (Codex bar = tests 1-10 + CI gates;
  parity/verify/enumeration explicitly Matt/Claude-owned, no private names in
  committed files) - confirm nothing in the spec still requires private or
  untracked artifacts.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs\AGENTS.md) and the relevant docs\layers\*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.
