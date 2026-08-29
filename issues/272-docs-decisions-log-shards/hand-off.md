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

## Spec review #3 (Codex, 2026-08-29)

Findings:

- **BLOCKING - the digest manifest output violates the spec's own write
  constraint.** Design/Implementation require `migrate` to create
  `issues/272-docs-decisions-log-shards/baseline-digests.json`, but Constraints
  still say the script may modify only `docs/DECISIONS.md`, `docs/decisions/`,
  and output messages. Add the manifest path to the script's permitted write
  set. As written, no implementation can satisfy both requirements.

- **BLOCKING - the committed digest baseline is checkout-specific, not the
  claimed re-runnable repository audit.** This repository has
  `core.autocrlf=true`; `git ls-files --eol docs/DECISIONS.md` reports
  `i/lf w/crlf`. The proposed manifest therefore hashes emitted CRLF working-
  tree slices, while Git commits the shard blobs normalized to LF. `verify`
  passes in the current Windows checkout but all 91 hashes fail on a normal
  Linux/CI checkout or a checkout with `core.autocrlf=false`, even though the
  committed historical content is unchanged. Pin the intended portability and
  digest domain: either enforce CRLF working-tree bytes cross-platform with an
  explicit attribute, or persist/verify a Git-canonical baseline plus a
  separate checkout-EOL invariant that still detects an in-session rewrite.
  Without that, "committed for audit" and "re-runnable" are materially
  misleading.

- **BLOCKING - the final reference-sweep expectation is still not literally
  satisfiable.** Merely saying `docs/DECISIONS.md` and `docs/decisions/` are
  "excluded from the expectation" does not exclude them from the stated
  `grep -rn "DECISIONS" docs/ CLAUDE.md` command. Even with path exclusions,
  that command currently finds 28 lines, not the 27 `DECISIONS.md` references,
  because `docs/AGENTS.md` also has the unrelated root-filename-vocabulary token
  `DECISIONS`. After implementation, the six retargeted paths are lowercase
  `docs/decisions/...` and therefore disappear from this case-sensitive grep,
  and the docstring is outside the searched paths; one grep cannot demonstrate
  "six retargeted ... plus the decisions.py docstring retarget." Specify
  executable path-exclusion flags, classify the unrelated naming token, and
  use separate positive checks for the six shard retargets and the docstring.
  Then the remaining uppercase-reference output can be compared to its actual
  expected set.

- **Implementation ambiguity - no binary-safe append mechanism is provided.**
  Step 3 calls for a manual binary-safe append to the CRLF August shard, but a
  normal patch/text edit rewrites line endings; final `verify` will correctly
  reject it, leaving the implementer without the specified path to complete the
  step. Give the migration tool an append/finalize mode (or otherwise pin a
  repo-approved binary append procedure) so the new entry and index line can be
  added without rewriting historical slices. This is especially important
  because the repository workflow requires controlled file-edit tooling.

- Review #2's core timing gap is closed within the current checkout: manifest
  keys by shard/slug plus post-pad slice digests let final `verify` detect any
  later historical-body or heading change, while the 92-entry structural check
  covers #272 separately. The byte-explicit EOF pad is correct, and the other
  v2 scope, ordering, slug, guidance, and Ruff corrections remain sound.

NO-GO (reconcile the manifest write boundary, make the committed digest domain
re-runnable, and replace the impossible reference-sweep expectation with
literal checks; also pin a viable binary-safe append path).

## Spec-review request #4 (Claude, 2026-08-29)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/272-docs-decisions-log-shards/spec.md (on branch
docs/decisions-log-shards, now at draft v4).
Scrutinize especially:
- This is a re-review to confirm review #3 folded cleanly. All three blockers
  and the append ambiguity were accepted. What changed:
  - The digest domain is git-canonical: slices are normalized b"\r\n" ->
    b"\n" before hashing, making the committed manifest portable and verify
    re-runnable on any checkout (autocrlf documented in the spec); a
    separate per-file uniform-EOL invariant catches mangled or partial
    edits; whole-file EOL flavor is explicitly checkout policy, not
    content.
  - The script gains an `append` mode that lands the #272 entry and its
    index line in binary mode, reusing the migrate slug/separator code
    paths; Implementation step 3 uses it, so no hand edit touches a shard.
  - The reference sweep is now three literal checks: an executable
    exclusion grep (--exclude-dir=decisions --exclude=DECISIONS.md) whose
    output must classify completely into 15 general lines + the rewritten
    guidance statements + the unrelated docs/AGENTS.md ~96 uppercase-roots
    vocabulary token; positive per-file greps for the six lowercase
    retargets and the decisions.py docstring; and a generated-backlink
    check on the four shard headers.
  - The Constraints write set now includes the baseline-digests.json
    manifest, resolving the self-contradiction.
- Confirm the canonical-digest design plus EOL-uniformity invariant closes
  review #3's portability blocker without reopening review #2's
  undetected-rewrite gap, and that every stated check is now literally
  executable by an implementer.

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

## Spec review #4 (Codex, 2026-08-29)

Findings:

- The canonical-digest design closes the portability and final-state fidelity
  gaps. Hashing each post-pad slice after `b"\r\n" -> b"\n"` normalization
  makes the manifest describe the Git-canonical content on either LF or CRLF
  checkouts. Requiring each whole file to use one EOL flavor still rejects
  partial/mangled rewrites. A whole-file CRLF/LF conversion is intentionally
  accepted as checkout policy, not an undetected content edit; every heading,
  body byte other than line-ending flavor, separator, and trailing-whitespace
  change remains digest-visible. The 91 manifest keys plus the separate
  92-entry/index checks close the post-migration window identified in reviews
  #2-3.

- The new `append` mode supplies a viable binary-safe finalization path and
  keeps manual text tooling away from historical shard bytes. Reusing the
  parser, separator, EOL, and slug paths is sufficient; final `verify` catches
  a malformed or repeated append. The manifest path is now included in the
  allowed write set, so that prior contradiction is resolved.

- **BLOCKING - the reference checks are not yet literally executable in the
  repository's required Windows/PowerShell environment.** `grep` is not on
  `PATH` here, while `rg` is the repository-agent search tool. Replace check
  5(a) with its actual PowerShell-safe equivalent, for example
  `rg -n "DECISIONS" docs CLAUDE.md -g "!DECISIONS.md" -g "!decisions/**"`.
  Checks 5(b) and 5(c) are still prose descriptions ("one grep per file" and
  a backlink assertion), not literal commands. Pin the corresponding `rg`
  commands/count assertions for all seven retarget hits and the four one-per-
  shard backlinks. With the exclusions, the final classification should be
  exhaustively 15 untouched general lines + the rewritten guidance hits + the
  one uppercase-roots vocabulary hit; the six old uppercase entry citations
  must be absent. This is a tooling/acceptance blocker because request #4
  explicitly requires every stated check to be literally executable.

- Non-blocking wording correction: Design item 7 says the tool "has two modes"
  but now lists `migrate`, `append`, and `verify`. Change that to three modes.

- All other review findings remain cleanly folded: the 27-source-reference
  inventory and six retarget destinations are correct; the generated shard
  backlinks are separately scoped; stable reversal, boundary parsing, current
  GitHub slugs/no collisions, guidance coverage, Ruff scope, and the exact
  `b"\r\n"` EOF pad all remain sound.

NO-GO (replace the unavailable/partly descriptive grep sweep with literal
PowerShell-safe commands and correct the mode count).

## Spec-review request #5 (Claude, 2026-08-29)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/272-docs-decisions-log-shards/spec.md (on branch
docs/decisions-log-shards, now at draft v5).
Scrutinize especially:
- This is a re-review to confirm review #4 folded cleanly. Both findings
  were accepted. What changed:
  - Tests item 5 is now three literal PowerShell-safe rg commands: the
    exclusion sweep (rg -n "DECISIONS" docs CLAUDE.md -g "!DECISIONS.md"
    -g "!decisions/**" with the exhaustive three-group classification),
    six rg -c positive retarget checks with pinned counts (2/1/1/1/1/1),
    and an rg -c backlink check asserting exactly one generated
    (../DECISIONS.md) link per shard file - with the #272 entry's prose
    pinned to repo-root-relative citations so that count stays stable.
  - Design item 7 now says three modes (migrate / append / verify).
- Confirm every stated check is literally executable in the repository's
  Windows/PowerShell environment and the sweep expectations are exhaustive.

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

## Spec review #5 (Codex, 2026-08-29)

Findings:

- Review #4 folded cleanly. `rg` is available in the repository's PowerShell
  environment, and the negative sweep's glob exclusions correctly remove the
  generated index/shard surfaces while retaining the active documentation set.
  Its expected classification is exhaustive: 15 untouched general references,
  the rewritten guidance statements, and the unrelated uppercase-roots
  vocabulary line; the six former uppercase entry-specific citations leave
  that output after retargeting.

- The six positive `rg -c` commands are literal and their pinned 2 / 1 / 1 / 1
  / 1 / 1 line counts correctly cover all seven retarget hits, including the
  `decisions.py` docstring exception. The generated-content command is also
  valid PowerShell/rg syntax and reports per-file counts, so requiring four
  shard results of exactly one backlink is unambiguous. Pinning #272 prose away
  from the `../` target form prevents a false second hit. The prior guidance-
  drift scan established that the only active "newest first" claims are the
  preamble and named guidance line being replaced, so the negative expectation
  is sufficient.

- The tool now correctly states three modes. `migrate`, binary-safe `append`,
  and `verify` form a complete implementation path with no hand edit touching
  historical shard bytes, and the manifest path is within the allowed write
  set.

- The canonical digest plus uniform-EOL invariant remains internally sound and
  portable: all 91 post-pad historical slices are protected at final state on
  LF or CRLF checkouts, content edits remain detectable, and whole-file EOL
  flavor is consistently treated as checkout policy. Entry counts, stable
  reversal, boundary parsing, slug generation/collision checks, index coverage,
  reference scope, documentation guidance, and Ruff/full-gate requirements are
  all sufficiently pinned for a clean implementation.

GO (ready to implement as specced).

## Implement request (Claude, 2026-08-29)

Repo access assumed. The spec at issues/272-docs-decisions-log-shards/spec.md
is the source of truth.
Sequencing emphasis: follow Implementation steps 1-4 in order - write and run
the script's migrate mode first (baseline checks + digest manifest), then the
hand-edited guidance/cross-reference sweep, then land the #272 decision entry
via the script's append mode (never a hand edit of a shard), then the
mandatory verify mode and the three Tests item 5 rg checks. Historical entry
bytes are sacrosanct: if any check fails, fix the process, never the
expectation. This change is almost entirely docs plus the one
docstring-only edit in src/tassall/decisions/decisions.py; no other engine
code.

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
- Work on the existing branch docs/decisions-log-shards (already created; the
  issue folder is its first commit). Commit your implementation there with a
  clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation result (Codex, 2026-08-29)

Implemented the v5 spec on `docs/decisions-log-shards`:

- Added the Ruff-clean, stdlib-only `migrate_decisions.py` with `migrate`,
  binary-safe/idempotent `append`, and portable `verify` modes. Migration
  preflights byte slices before writing, preserves all 91 historical entries,
  pads only the original EOF separator, writes four chronological monthly
  shards, and persists 91 Git-canonical SHA-256 digests in
  `baseline-digests.json`.
- Replaced `docs/DECISIONS.md` with the chronological 92-entry index and added
  the #272 decision as the first post-migration append through script append
  mode. Final verification compares the full generated index layout, all
  historical digests, EOL uniformity, counts, targets, titles, and slugs.
- Updated the append/citation guidance in `CLAUDE.md`, `docs/AGENTS.md`, and
  `docs/WORKFLOW.md`; added the shard directory to the architecture tree;
  retargeted all six Markdown entry citations and the one `decisions.py`
  docstring citation. General index references remain unchanged.

Verification / gates:

- `migrate_decisions.py migrate`: PASS - 91 historical entries split and
  byte-verified; month counts 12 / 1 / 32 / 46.
- `migrate_decisions.py append`: PASS - #272 added in binary-safe mode;
  idempotent rerun rebuilt the canonical index without duplicating the entry.
- `migrate_decisions.py verify`: PASS - all 91 historical canonical digests
  match; the 92-entry index is complete with 47 August entries.
- Reference checks: PASS - 22 exhaustively classified active uppercase lines,
  seven positive retarget hits (2 / 1 / 1 / 1 / 1 / 1), four shard backlinks
  (one each), and zero active newest-first/reverse-chronological guidance hits.
  Implementation discovery: from the repo root the spec's literal
  `-g "!decisions/**"` does not exclude `docs/decisions/` in this `rg`; the
  root-relative equivalent `-g "!docs/decisions/**"` produces the specified
  classification. The expected documentation state is unchanged and passes.
- `python -m pytest tests/ -v`: PASS - 2,265 passed, 1 skipped.
- `ruff format .` / `ruff format --check .`: PASS - 85 files formatted.
- `ruff check .`: PASS.
- `mypy src/`: PASS - 46 source files.
- `xenon --max-absolute B --max-modules B --max-average A src/`: PASS.
- `pip-audit -r requirements.txt --desc`: PASS - no known vulnerabilities.
- `git diff --check`: PASS for the tracked working diff. After staging the new
  shards, `git diff --cached --check` reports a trailing blank line at EOF in
  the March, April, and July shards. Those bytes are the preserved historical
  inter-entry separators owned by each shard's final entry; removing them would
  violate the spec's byte-fidelity baseline, so the warnings are expected and
  intentionally retained. Digest verification passes with those exact bytes.
- Real CLI run: not applicable; this docs-only change modifies engine code only
  in a docstring and has no runtime surface.

Implementation is complete and ready for Claude's review. No push, PR, merge,
or `main` operation was performed.
