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
