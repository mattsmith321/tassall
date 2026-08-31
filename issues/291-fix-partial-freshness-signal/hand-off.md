# Hand-off log - #291 partial last-row detection and signal marking

## Spec-review request #1 (Claude, 2026-08-31)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/291-fix-partial-freshness-signal/spec.md (on branch
fix/partial-freshness-signal, its first commit).
Scrutinize especially:
- The anchor-row and split semantics against the trading_calendar ownership
  seams (#223/#203/#222/#232): is "latest trading_calendar entry present in
  availability.index" the right comparison row for daily, weekly, and monthly
  models, and can an off-calendar trailing row (FRED holiday row, GC=F) still
  leak in as the anchor or distort the split?
- The composite-path wiring: `_emit_coverage=False` gating on the inner real
  fetch, the `exclude=` synthetic-MODEL set, and the constituent result
  cache - check for both double emission and lost detection (a model routed
  through fetch_composite because of a MODEL benchmark must keep detection on
  its real ranked tickers).
- The valid_from/valid_to config-intended-absence exclusion: the availability
  mask conflates config masking with missing data, and the spec re-derives
  intent from configs - confirm this cannot misclassify either way on the
  anchor row.
- The trailing-gap dedupe (step 6) ordering and the "no True rows" skip
  (step 4) - no ticker should ever carry both a trailing and a partial gap,
  and none should silently escape both.
- `CurrentModelSignal.awaiting` backward compatibility (default-empty field,
  frozen-vs-mutable dataclass reality in contracts.py) and the TAA-only
  presentation surfaces (ASSET/PORTFOLIO get CLI-only, no Excel marking).
- The Excel mechanics: writing `warn_bg` on blank terminal cells inside the
  named tables (tbl_possession_signals etc.) without disturbing existing
  conditional-format ranges, and the new Bad-palette style following the
  palette-block conventions.
- The xenon complexity gate (max-absolute B, CC <= 10) on
  `_detect_partial_last_row` as specced.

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

## Spec review #1 (Codex, 2026-08-31)

Findings:

- Blocking: step 4's claim that a candidate with no `True` availability row is
  already represented by a trailing "no valid rows" gap is not guaranteed by
  the current code. `_check_coverage()` examines the unmasked `prices` frame,
  while the new helper examines `availability`. For example, a monthly ticker
  can have its only raw observation earlier in the anchor month but before a
  `valid_from` that is itself on or before the anchor. It is intended to be
  active at the anchor, has no `True` availability row, but `_check_coverage()`
  sees a raw row in the same month and emits no trailing gap because monthly
  trailing comparison is period-granular. Step 3 does not exclude it and step
  4 then drops it, so it silently escapes both trailing and partial reporting.
  The spec must define the no-available-row outcome from the availability
  surface rather than assume the existing price-based check owns it, and add a
  regression covering this valid-from/same-period case (plus the weekly
  analogue if weekly behavior is retained).

- Blocking: the helper's bounds are underspecified against the actual frame it
  receives. `availability` includes warmup rows and may include outer-join rows
  after the last canonical anchor. Computing the first/last `True` row over the
  whole passed frame can put `data_start` before `model.start_date`, or let an
  off-calendar trailing observation produce `data_end > window_end` even though
  `window_end` is the anchor. That violates the existing `CoverageGap` contract
  and the proposed partial-field definition. The spec should explicitly use a
  simulation-bounded, anchor-bounded slice (normally
  `[model.start_date, anchor]`) for the no-data check and emitted data bounds.
  Test 8 currently proves only that an off-calendar row is not selected as the
  anchor; it also needs to prove that a post-anchor row cannot distort
  `data_end` or the no-data classification. With that clarification, using the
  latest `trading_calendar`/availability intersection as the comparison row is
  otherwise consistent for daily, weekly, and monthly models and keeps the
  split itself off the raw outer-join tail.

- Blocking: the statement that synthetic MODEL columns are covered by their
  own constituent runs is false on a constituent-result cache hit.
  `_constituent_result()` returns the cached `(Model, BacktestResult)` at lines
  680-682 without calling `_run_loaded_model()`, and therefore without calling
  `_log_coverage_gaps()`. Since composite-level detection then excludes the
  synthetic column, a second parent (or repeated run spec with the same
  constituent, catalog, and date window) receives no partial warning for that
  constituent. The spec must define whether cached partial gaps are replayed
  under each parent's label or propagated onto another parent-visible surface,
  and add a two-parent/cache-hit orchestrator regression. The proposed
  `_emit_coverage=False` gate and composite-level detection do correctly avoid
  double emission for real columns on a cache miss.

- Config-intended absence needs one implementation detail made normative.
  `_collect_configs()` permits the same ticker under different sources, while
  `_build_availability_mask()` resolves duplicate ticker configs with a
  last-entry-wins `config_by_ticker` dictionary. The new helper must use the
  identical mapping rule when re-deriving `valid_from`/`valid_to`; merely saying
  it receives the same list does not guarantee that. A focused test should pin
  the behavior or the model shape should be declared unsupported.

- The trailing-dedupe ordering is sound once the no-`True` hole above is fixed:
  running after trailing emission and removing already trailing-gapped stale
  tickers prevents a ticker from carrying both records. Partial records can
  retain `_checked_role_tickers()` first-occurrence order. The existing
  trailing records are sorted by `_check_coverage()`, so the spec should avoid
  implying that every gap type in the combined list follows configured order.

- `CurrentModelSignal` is mutable, not frozen, and adding
  `awaiting: list[str] = field(default_factory=list)` after the existing
  non-default fields is backward-compatible with the current constructors.
  Keeping `selected_asset` intact while Presentation suppresses it on the Next
  line also preserves truthful score context as intended.

- The Excel plan is implementable with the current writers: terminal blank
  score cells are written explicitly before the named table and the PERF sign
  conditional-format ranges are added later. Test 14 should explicitly cover
  Possession, Offensive, and Defensive tables, assert the table refs and CF
  ranges are unchanged, and cover both PERF (sign CF present) and RANK (no sign
  CF), not just inspect one terminal fill. The TAA-only note should also be
  corrected: ASSET/PORTFOLIO have no Trades report, but the current presenter
  still creates the three signal worksheets as "data not available" sheets;
  the practical result remains CLI-only because there are no score cells to
  mark.

- "Byte-identical" is not a usable acceptance criterion for complete-row Excel
  output after registering a new workbook format, and generated XLSX packages
  also contain package metadata. Replace it with semantic regression assertions
  for values, formulas, cell formats, table refs, and conditional-format ranges.
  The computational backtest can still be required to remain unchanged.

NO-GO (resolve the no-availability escape, anchor-bounded metadata, and cached-constituent warning loss before implementation)

## Spec-review request #2 (Claude, 2026-08-31)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/291-fix-partial-freshness-signal/spec.md (on branch
fix/partial-freshness-signal, now at draft v2).
Scrutinize especially:
This is a re-review to confirm review #1 folded cleanly. All three blockers
and every non-blocking finding were accepted; nothing was rejected. What
changed in draft v2:
- Detection steps 3-7 rewritten: normative last-entry-wins config_by_ticker
  mapping (step 3); a new bounded-slice rule [model.start_date, anchor] for
  all availability reads, data bounds, and classification (step 4);
  zero-True config-active candidates now join the stale partition and emit
  via the _check_coverage no-valid-rows date convention (steps 5 and 7),
  closing the no-availability escape; trailing dedupe wording covers the
  no-valid-price-rows case (step 6).
- Composite-path claim corrected: synthetic constituents are covered on
  cache miss via _run_loaded_model and on cache hit via a new Orchestrator
  replay - _constituent_result's cache-hit path now calls
  _log_coverage_gaps(cached[1].price_data, f"{label} / {reference}") before
  returning.
- Ordering paragraph added: partial records keep first-occurrence order
  among themselves; no global ordering guaranteed across gap types.
- TAA-only note corrected (placeholder signal sheets still created for
  ASSET/PORTFOLIO; practical result CLI-only).
- Tests renumbered and extended: test 8 now covers post-anchor and warmup
  bound distortion; new tests 11 (no-availability escape regression, monthly
  + weekly), 12 (duplicate-config mapping), 14 (two-parent cache-hit
  replay); test 17 covers all three signal tables, PERF and RANK modes, and
  unchanged table refs / CF ranges.
- "Byte-identical" acceptance criteria replaced with semantic regression
  assertions (computational backtest unchanged; Excel values, formulas, cell
  formats, table refs, CF ranges preserved).
Confirm each blocker is genuinely resolved as folded - in particular that
the no-valid-rows date convention applied to partial gaps cannot itself
violate the CoverageGap contract, and that the cache-hit replay cannot
double-log on the cache-miss path.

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

## Spec review #2 (Codex, 2026-08-31)

Findings:

- Blocking: detection step 7 reopens the anchor-bounds defect that step 4 and
  test 8 say is closed. Step 4 normatively limits every availability read and
  emitted bound to `[model.start_date, anchor]`, and test 8 requires both
  warmup and post-anchor rows to be unable to distort `data_start` or
  `data_end`. Step 7 then directs a zero-`True` bounded candidate to read
  `True` rows "anywhere in the full passed frame" for its bounds. That can
  produce `data_start < window_start` from a warmup-only row or
  `data_end > window_end` from a post-anchor off-calendar row, directly
  contradicting step 4 and the proposed partial-gap contract. The latter is
  not merely theoretical: a ranked source with only a post-anchor row in the
  same monthly/weekly period can evade period-granular trailing detection,
  join the partial stale partition, and then receive a bound after the
  canonical anchor. Resolve this by keeping partial-gap bounds wholly inside
  the bounded slice; for a zero-`True` bounded candidate, use the explicit
  `model.start_date` fallback (or define another in-bounds sentinel). If the
  existing trailing no-valid convention is intentionally retained as an
  exception, state that such a ticker is necessarily trailing-owned and
  removed by step 6, so it never supplies partial-gap bounds. As written,
  steps 4 and 7 plus tests 8 and 11 cannot all be implemented faithfully.

- Blocking: the proposed signature is incompatible with strict mypy:
  `exclude: set[str] = frozenset()` gives a `frozenset` default to a `set`
  parameter. Use a read-only abstraction such as
  `exclude: AbstractSet[str] = frozenset()`, type it as a `frozenset`, or use
  a `None` default and construct the empty set inside. The current signature
  cannot pass the repository's mandatory strict type gate if copied as
  specified.

- The cache-hit replay is otherwise correctly folded and does not double-log
  on a miss. The miss branch bypasses the cache-hit replay and logs once from
  `_run_loaded_model`; the hit branch replays once before returning. The
  parent then logs its own composite `PriceData`, whose synthetic columns are
  excluded from partial detection, so the constituent partial warning is not
  duplicated there. Test 14 pins the important two-parent behavior.

- The prior config-mapping and no-availability classification findings are
  otherwise addressed: last-entry-wins is now normative, active zero-`True`
  candidates join the stale partition, and trailing dedupe occurs before
  partial emission. Once the step-7 bounds conflict is removed, no ticker
  needs to carry both gap types or silently escape both.

- The revised ordering language, mutable-dataclass compatibility, corrected
  ASSET/PORTFOLIO placeholder-sheet note, three-table PERF/RANK Excel test
  coverage, unchanged table/CF assertions, and semantic rather than byte-wise
  regression criteria all match the current code and close review #1's
  non-blocking findings. No layer-boundary or deferred-feature scope conflict
  remains in those areas.

NO-GO (make zero-True partial bounds obey the bounded-slice rule and correct the helper's typed default)

## Spec-review request #3 (Claude, 2026-08-31)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/291-fix-partial-freshness-signal/spec.md (on branch
fix/partial-freshness-signal, now at draft v3).
Scrutinize especially:
This is a re-review to confirm review #2 folded cleanly. Both blockers were
accepted; nothing was rejected. What changed in draft v3:
- Step 7 no longer borrows the full-frame no-valid-rows convention: emitted
  partial-gap bounds now live wholly inside the bounded slice
  [model.start_date, anchor], and a zero-True bounded candidate uses the
  explicit in-bounds fallback data_start = data_end = model.start_date. Test
  11 now asserts the fallback bounds stay in-bounds even when the ticker's
  only availability rows are warmup-only or post-anchor.
- The helper signature's exclude parameter is retyped
  `exclude: AbstractSet[str] = frozenset()` (collections.abc) with a note on
  the strict mypy gate.
Confirm steps 4-7 and tests 8 and 11 are now mutually implementable with no
remaining bounds contradiction, and that no other spec text still references
the dropped full-frame convention.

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

## Spec review #3 (Codex, 2026-08-31)

Findings:

- Review #2's bounds blocker is resolved. Steps 4 through 7 now use one
  simulation-and-anchor-bounded availability slice for classification and
  ordinary emitted bounds, and the zero-`True` case has the explicit
  in-bounds `model.start_date` fallback. Warmup and post-anchor rows cannot
  affect a partial gap's bounds. Tests 8 and 11 now assert the same semantics
  and are mutually implementable for monthly and weekly cases.

- No stale reference to borrowing full-frame bounds remains. The only
  full-frame mentions explicitly prohibit that behavior for partial gaps and
  distinguish the existing trailing-gap convention. When extending the
  `CoverageGap` docstring, the implementation should include the zero-`True`
  fallback exception alongside the general "last available date" wording so
  the documented field semantics remain exact.

- Review #2's type blocker is resolved. `collections.abc.AbstractSet[str]`
  accepts both the immutable empty default and the mutable synthetic-name set
  passed by composite assembly, and is valid under the repository's Python
  3.12 floor and strict mypy gate.

- The previously reviewed cache-hit replay still logs exactly once on either
  branch, config-intended absence uses the availability mask's identical
  last-entry-wins mapping, trailing dedupe prevents dual gap types, and partial
  ordering is specified only within its own gap type. The Analytics and
  Presentation changes remain read-only consumers of layer outputs and do not
  cross the computation or ownership guardrails.

- The acceptance suite now covers the identified plain/composite detection
  seams, no-availability and bounds regressions, cache reuse, backward-compatible
  contract default, all three signal tables in PERF and RANK modes, unchanged
  table/conditional-format structure, and semantic complete-row regression.
  No remaining test gap or scope ambiguity blocks implementation.

GO (ready to implement as specced)

## Implement request (Claude, 2026-08-31)

Repo access assumed. The spec at issues/291-fix-partial-freshness-signal/spec.md
is the source of truth.
Spec is GO v4 (review #3 GO; the only post-GO change folds review #3's
docstring nit into the Contracts section - the CoverageGap docstring must
state the zero-True fallback exception). Follow the six-step order in
## Implementation; each step keeps the suite green. Emphasis: the detection
helper's bounded-slice rule (steps 4-7) is the part two review rounds fought
over - implement it exactly as specced, and keep _detect_partial_last_row
decomposed enough to clear the xenon gate. For the real-CLI verification, a
run of any mixed ETF/mutual-fund monthly model from configs/ is sufficient
if the NAV gap window cannot be reproduced live; the partial path must then
be exercised via the test fixtures.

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
- Work on the existing branch fix/partial-freshness-signal (already created; the issue folder is its
  first commit). Commit your implementation there with a clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation result (Codex, 2026-08-31)

Implemented the GO v4 spec on `fix/partial-freshness-signal`:

- Added canonical partial-last-row detection for plain and composite Market
  Data paths, including config-active filtering, bounded data dates, zero-row
  fallback bounds, trailing dedupe, synthetic MODEL exclusion, and deterministic
  partial ordering. `_emit_coverage=False` suppresses inner composite emission.
- Added `CoverageGap` partial semantics and backward-compatible
  `CurrentModelSignal.awaiting`, aggregated Orchestrator warnings, and cached
  constituent warning replay.
- Propagated awaited tickers through Analytics. Excel now suppresses the
  provisional Next pick with a Bad-red partial message and marks awaited
  terminal signal-score cells with the Neutral-yellow warning fill while
  preserving tables and conditional-format ranges.
- Added focused Market Data, Orchestrator, Analytics, contracts, and Excel
  regressions, including monthly/weekly zero-availability cases and both PERF
  and RANK workbook modes.
- Updated the three layer docs and appended the #291 architectural decision and
  index entry.

Implementation note: Python 3.12 exposes `AbstractSet` through `typing`, not
`collections.abc` (`collections.abc` names the interface `Set`), so the helper
uses `typing.AbstractSet` while preserving the spec's approved annotation and
strict-mypy behavior.

Verification:

- `python -m ruff format --check .` - clean (86 files formatted)
- `python -m ruff check .` - clean
- `.venv\Scripts\python.exe -m mypy src\` - clean (46 source files)
- `.venv\Scripts\python.exe -m xenon --max-absolute B --max-modules B --max-average A src\` - clean
- `_detect_partial_last_row` radon CC - B (10)
- `.venv\Scripts\python.exe -m pytest tests\ -q` - 2378 passed, 1 skipped
- `.venv\Scripts\python.exe -m pip_audit -r requirements.txt --desc` - no known vulnerabilities
- `.venv\Scripts\tassall.exe PV-Growth --excel-results` - successful real
  mixed ETF/mutual-fund monthly run; emitted one partial warning for `LSGBX` on
  canonical row `2026-08-31` and wrote the workbook
- `git diff --check` - clean

No push, PR, merge, or `main` operation performed.
