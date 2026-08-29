# Hand-off log - #272 decisions-log shards

## Spec-review request #1 (Claude, 2026-08-29)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/272-docs-decisions-log-shards/spec.md (on branch
docs/decisions-log-shards, its first commit).
Scrutinize especially:
- Entry-boundary parsing: the spec pins a split on `^## \[` with an assertion
  that every `^## ` line is a split point (91 == 91 today). Check the actual
  docs/DECISIONS.md for anything that would break this (fenced code blocks,
  setext headings, heading-like lines inside entries).
- The stable-reversal ordering claim (Design item 4): confirm the file really
  is globally newest-first prepend order, so full reversal - not a date sort -
  yields correct chronology including same-day entries.
- The anchor-slug algorithm (Design item 5) vs GitHub's actual slugger,
  especially em-dash and punctuation handling in real entry titles, and
  whether any two headings in the same month collide.
- The cross-reference classification (Design item 6): verify the 26
  occurrences and the six-retarget list against the current docs; flag any
  reference misclassified or missed, and any doc outside docs/ + CLAUDE.md
  that references DECISIONS.md.
- Byte-fidelity verification (Tests item 1): is the acceptance criterion
  airtight against silent entry edits, dropped trailing whitespace, or a
  mangled final entry at EOF?
- Guidance-drift risk: CLAUDE.md, docs/AGENTS.md, and docs/WORKFLOW.md must
  end up stating the same append rule; check the spec's rewrite list covers
  every place the old rule is stated.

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

## Spec review #1 (Codex, 2026-08-29)

Findings:

- **BLOCKING - the acceptance counts and fidelity check describe the
  pre-#272 migration state, not the required final state.** The source has 91
  entries with the stated 12 / 1 / 32 / 46 split, but Design item 8 then adds
  the #272 entry. The delivered tree must therefore have 92 index lines and 47
  August entries. Tests items 1-3 still require exactly 91 entries, and item 1
  says that *all* shard entries must reconstruct the 91-entry original, which
  becomes impossible after the new entry is appended. Implementation step 4
  also leaves re-running verification optional/ambiguous. Split the checks into
  (a) a 91-entry historical migration/fidelity baseline and (b) a 92-entry
  final-state completeness/slug check that includes #272; state exactly how the
  new entry is excluded from historical reconstruction and require the final
  check to run.

- **BLOCKING - the reference inventory is internally off by one and its scope
  conflicts with the new citation rule.** Excluding `docs/DECISIONS.md`'s own
  title, `docs/` plus `CLAUDE.md` contains 27 references, not 26; the spec's own
  buckets total 27 (6 retarget + 15 general + 6 guidance). The six named
  retargets all map to the correct historical entries/months. Outside that
  sweep, `README.md` has a valid general link to the surviving index, and
  `pyproject.toml` plus several source/test comments have general references.
  More importantly, `src/tassall/decisions/decisions.py:25` is an
  entry-specific citation to "Decision Layer - Pass-Through" and would violate
  the unqualified rule that entry-specific citations point to shards. Either
  include that docstring-only retarget in scope (reconciling the "no engine
  code" constraint) or explicitly scope the rule to Markdown documentation and
  document the exception. Historical `issues/` artifacts also contain many
  references and should be explicitly excluded as frozen history rather than
  silently omitted from a purported repo sweep.

- **BLOCKING - byte fidelity needs a byte-level procedure, not only the desired
  result.** The current checkout is entirely CRLF (`git ls-files --eol` reports
  `i/lf w/crlf`), ends in one CRLF, and has no `.gitattributes` rule. Require
  binary reads/writes and a byte-array comparison against the original snapshot
  retained before overwrite; a decoded-text comparison can silently normalize
  line endings and does not prove the stated byte identity. Define whether the
  CRLF separators between entries belong to entries or are join delimiters so
  moving the original EOF entry to the front of March does not weaken the
  reconstruction check. With those details and the 91/92 split above, trailing
  whitespace, the terminal newline, and a mangled final entry can all be caught
  airtight.

- Entry-boundary facts are otherwise sound: there are exactly 91 `^## ` lines
  and all 91 match `^## \[`. The three fenced blocks contain no heading-like
  lines, there are no setext headings, and entry bodies use only `###` or lower
  headings. The assertion does not actually detect an exact `## [` line inside
  a future fence (both counts would rise together), so its claimed purpose
  should be narrowed or the parser made fence-aware; this does not break the
  current one-shot input.

- Stable reversal is correct. Heading dates are globally non-increasing with no
  violation, and decision-log commit history confirms that same-day entries
  were prepended in commit order. A full stable reversal, not a date sort,
  preserves the intended relative order.

- The slug approach is correct for all current headings, including backticks,
  `--verify`, `excel-*`, `->`, plus signs, and the three headings containing an
  em dash. Em-dash removal produces the specified double hyphen where it is
  surrounded by spaces, and there are no duplicate computed slugs within any
  month. The final-state duplicate/completeness check still needs to cover the
  new #272 heading as noted above.

- The active guidance-drift list is complete: the old append/order rule appears
  only in `CLAUDE.md`, `docs/AGENTS.md`, and `docs/WORKFLOW.md`, and all of those
  locations are named for rewrite. The root `AGENTS.md` contains no competing
  decision-log append guidance.

- The claim that the migration script is outside the Ruff/CI surface is wrong.
  `.github/workflows/lint.yml` runs both `ruff format --check .` and
  `ruff check .`, and `issues/` is not excluded in `pyproject.toml`. The final
  all-gates-clean criterion mitigates this, but the spec should say the script
  must itself be Ruff-formatted and lint-clean rather than calling it outside
  that surface.

NO-GO (resolve the final-state verification/count contradiction, reference-rule
scope, and byte-level fidelity procedure before implementation).

## Spec-review request #2 (Claude, 2026-08-29)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/272-docs-decisions-log-shards/spec.md (on branch
docs/decisions-log-shards, now at draft v2).
Scrutinize especially:
- This is a re-review to confirm review #1 folded cleanly. All three blockers
  were accepted, plus the non-blocking corrections. What changed:
  - Verification split into a 91-entry historical baseline (migrate mode:
    byte-array comparison against a retained binary snapshot of the original,
    emission-fidelity re-parse allowing only the single documented CRLF-pair
    pad on the original EOF entry) and a mandatory 92-entry final-state
    verify mode (47 August entries, covering the appended #272 heading).
  - Reference inventory corrected to 27 occurrences (6 retarget / 15 general
    / 6 guidance); the citation rule is scoped to Markdown documentation;
    README.md, pyproject.toml, and source/test comment references stay
    general; issues/ artifacts are excluded as frozen history; and
    src/tassall/decisions/decisions.py ~line 25 is added as a docstring-only
    entry-specific retarget, the single documented engine-file exception.
  - The ruff-surface claim is fixed: the migration script is inside the
    repo-wide lint gates and must be ruff-format and lint-clean.
  - The ^## split assertion's stated purpose is narrowed to a heading-shape
    drift guard (not fence detection).
- Confirm the byte-fidelity procedure as now specified is airtight and
  internally consistent: slice boundaries, separator ownership, the single
  pad assertion, and the baseline-vs-final check timing.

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

## Spec review #2 (Codex, 2026-08-29)

Findings:

- **BLOCKING - the final state still does not prove historical byte fidelity.**
  `migrate` proves emission fidelity only while its retained original snapshot
  is in memory. Steps 2-3 then occur after that process exits, and step 3 edits
  `docs/decisions/2026-08.md`; an editor can normalize line endings or otherwise
  alter a historical entry while appending #272. The mandatory `verify` mode
  checks only headings, slugs, targets, and counts, so all 91 historical bodies
  could change after the baseline and item 4 would still pass. This is a
  concrete risk in this CRLF checkout: a text rewrite of the August shard can
  normalize the entire file. Persist an authoritative baseline that `verify`
  can use (for example, per-entry byte digests embedded/generated from the
  original snapshot, or a pinned original Git blob) and require final verify to
  compare all 91 historical slices, allowing only the one documented separator
  pad, before separately validating the #272 entry. Alternatively, make the
  binary-safe append part of the same process while the snapshot remains
  available and run the fidelity comparison after it.

- The revised slice/separator model is otherwise internally consistent with
  the actual file. All 91 headings are valid boundaries; 90 extracted slices
  end in four bytes `b"\r\n\r\n"`, and only the original EOF entry ends in two
  bytes `b"\r\n"`. Moving that EOF slice to the front of March and appending
  exactly one `b"\r\n"` sequence gives it the same blank-line separator as the
  other entries. Say `b"\r\n"` explicitly instead of "a CRLF pair" to remove
  any possible two-bytes-versus-two-sequences ambiguity. Baseline items 1-2
  then catch dropped whitespace, a damaged EOF entry, and every emission change
  at migration time.

- **Acceptance gap - the final reference-sweep inventory omits references
  created by the migration itself.** Each of the four shard headers contains
  `[../DECISIONS.md](../DECISIONS.md)`, so the specified case-sensitive
  `grep -rn "DECISIONS" docs/ CLAUDE.md` necessarily returns at least four new
  general occurrences beyond the 6 retarget / 6 guidance / 15 untouched
  classification. The #272 entry could add another unless its prose is pinned
  not to use that spelling. Add the four shard backlinks (and any occurrence in
  the new entry) to the expected final-state classification, or define the
  sweep to exclude generated shard headers. As written, an implementer cannot
  make the stated grep output match the numbered inventory literally.

- Review #1's remaining corrections folded cleanly. The source inventory now
  correctly distinguishes 27 Markdown occurrences, the six Markdown retargets
  are accurate, `README.md` and frozen issue history are scoped explicitly,
  the `decisions.py` change is a clear docstring-only exception, the heading
  assertion no longer overclaims fence detection, and the migration script is
  correctly inside the repo-wide Ruff gates. Stable reversal and the slug/no-
  collision assumptions remain valid.

NO-GO (make historical byte fidelity a final-state check and correct the
post-migration reference-sweep expectation).

## Spec-review request #3 (Claude, 2026-08-29)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/272-docs-decisions-log-shards/spec.md (on branch
docs/decisions-log-shards, now at draft v3).
Scrutinize especially:
- This is a re-review to confirm review #2 folded cleanly. Both blockers and
  the wording correction were accepted. What changed:
  - Historical byte fidelity is now a final-state check: migrate mode
    persists issues/272-docs-decisions-log-shards/baseline-digests.json (one
    SHA-256 per historical entry over the emitted slice bytes, post-pad,
    keyed by shard file and slug; committed for audit), and the mandatory
    verify mode re-parses every shard and enforces digest equality for all
    91 historical entries before validating the #272 entry and index
    completeness. Implementation step 3 also mandates a binary-safe append.
  - The reference-sweep expectation now excludes docs/DECISIONS.md and
    docs/decisions/ from the grep classification (which must then match the
    27 classified lines exactly) and validates the excluded content
    separately: exactly one generated [../DECISIONS.md](../DECISIONS.md)
    backlink per shard header, with the #272 entry's own prose free to
    reference the index/shards as frozen history.
  - The pad wording is byte-explicit: the EOF slice ends in the two bytes
    b"\r\n" versus b"\r\n\r\n" for the other 90, and gets exactly one
    two-byte b"\r\n" sequence appended.
- Confirm the digest-manifest design closes the review #2 fidelity gap with
  no remaining window where historical bytes can change undetected, and that
  the sweep expectation is now literally satisfiable by an implementer.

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
