# Restructure the decision log into monthly shards with an index (#272)

**Type:** docs - split `docs/DECISIONS.md` into monthly shard files behind a
slim index; no entry content changes
**Files:** `docs/DECISIONS.md`, `docs/decisions/2026-03.md`,
`docs/decisions/2026-04.md`, `docs/decisions/2026-07.md`,
`docs/decisions/2026-08.md`, `docs/AGENTS.md`, `docs/WORKFLOW.md`,
`docs/ARCHITECTURE.md`, `docs/USAGE.md`, `docs/layers/decisions.md`,
`docs/layers/model-store.md`, `docs/layers/simulation.md`, `CLAUDE.md`,
`issues/272-docs-decisions-log-shards/migrate_decisions.py`
**Branch:** docs/decisions-log-shards  (this PR closes #272)
**Status:** draft v1 (pre-Codex-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

`docs/DECISIONS.md` is 2,907 lines / ~178KB across 91 entries and grows
every session by design (~480 lines/month at the current pace). One
ever-growing file is unwieldy to load, navigate, and edit, and the problem
compounds. This change moves the entries into monthly shard files under
`docs/decisions/` and slims `docs/DECISIONS.md` down to a one-line-per-entry
index, preserving every entry byte-for-byte and keeping the file path that 13
other docs reference alive as the index.

The entry format itself (Decision / Rationale / Supersedes, `YYYY-MM-DD`
dating, narrative supersession, no Status field, no ADR numbers) is settled
and does not change. Only the container changes.

## Scope

In scope:
- Four shard files `docs/decisions/YYYY-MM.md` (2026-03: 12 entries,
  2026-04: 1, 2026-07: 32, 2026-08: 46; there are no May/June entries and no
  empty-month files are created).
- `docs/DECISIONS.md` rewritten as the index (preamble + month sections +
  anchor-linked entry lines).
- Ordering flip to chronological (oldest first, append at bottom) in shards
  and index.
- A committed one-shot migration/verification script in this issue folder.
- Guidance updates in `CLAUDE.md`, `docs/AGENTS.md`, `docs/WORKFLOW.md`.
- Retargeting the six entry-specific cross-references to their shard files;
  updating the repo-tree diagram in `docs/ARCHITECTURE.md`.
- A new decision-log entry for this restructure (appended the new way, as
  the first post-migration append).

Out of scope:
- Any change to entry content, format, titles, or dates. Existing em-dashes
  inside historical entry text and titles are preserved verbatim (content
  fidelity outranks the no-em-dash style rule, which applies to newly
  written prose only).
- Renumbering, rewriting, or merging historical entries.
- Retargeting the general (non-entry-specific) cross-references; they keep
  pointing at `docs/DECISIONS.md`, which remains a real file.
- Any engine code. The migration script lives in `issues/` and is never
  imported by anything.
- The lab repo (`../tassall-lab` has no decision log).

## Design

Owner-approved decisions (resolved 2026-08-29 during /review-issue and
/write-spec):

1. **Monthly shards at `docs/decisions/YYYY-MM.md`.** Time-based sharding
   preserves the chronology and the supersession narrative. One-file-per-
   decision and per-layer sharding were considered and rejected
   (fragmentation, cross-ref churn, and `docs/layers/*.md` already own
   current-state authority).

2. **`docs/DECISIONS.md` survives as the index.** Existing generic
   references keep resolving. Index shape:

   - Title heading: `# TASSALL Architectural Decision Log`.
   - Preamble (exact text, subject only to reflow at the house line width):

     > This is the index of the TASSALL architectural decision log. Entries
     > record what was decided, why, and what was explicitly rejected; they
     > live in monthly shard files under `docs/decisions/`, in chronological
     > order (oldest first, append at the bottom), dated `YYYY-MM-DD`.
     >
     > To add an entry: append it to the current month's shard (create the
     > file for a new month) and add one line here under that month's
     > section. Never edit or reorder existing entries; supersession is
     > narrative, recorded in the new entry. When citing a specific decision
     > from another doc, link its shard file; general references point at
     > this index.

   - Month sections, oldest month first, heading linking the shard:
     `## 2026-03 - [decisions/2026-03.md](decisions/2026-03.md)`
   - One line per entry, oldest first, anchor-linked to the entry heading
     in the shard:
     `- 2026-08-29 [Output timestamp format is application configuration (#260)](decisions/2026-08.md#2026-08-29-output-timestamp-format-is-application-configuration-260)`
     The link text is the entry heading's title verbatim (everything after
     the `[YYYY-MM-DD] ` prefix), including any `(#n)` suffix and any
     historical em-dashes.

3. **Shard files.** Header (exact text; substitute the month):

   > \# Decision Log - 2026-03
   >
   > Part of the TASSALL architectural decision log. Conventions and full
   > index: [../DECISIONS.md](../DECISIONS.md). Entries are chronological
   > (oldest first); append new entries at the bottom.

   Entries follow, byte-identical to the original file, oldest first.

4. **Ordering is a stable reversal, not a date sort.** The current file is
   globally newest-first (entries were prepended). Reversing the full entry
   sequence restores true append chronology, including the correct relative
   order of same-day entries. The script must reverse, never sort by date.

5. **Anchor slugs use the GitHub algorithm.** Lowercase the heading text;
   strip characters that are not alphanumeric, space, hyphen, or underscore
   (brackets, parens, `#`, commas, em-dashes, backticks all drop); convert
   spaces to hyphens. Note em-dashes produce double hyphens (`A — B` ->
   `a--b`). The script must fail loudly on duplicate slugs within a shard
   (none are expected; if one appears, stop and resolve manually rather
   than silently suffixing).

6. **Cross-reference sweep** - the rule going forward is: entry-specific
   citations point at the shard file (keeping the existing
   `-> "Entry Title"` prose style), general references point at the index.
   The 26 current occurrences classify as:

   Retarget to shards (6):
   - `docs/AGENTS.md` ~line 191: `docs/DECISIONS.md` -> "Ruff as Linter and
     Formatter" becomes `docs/decisions/2026-07.md` -> same title.
   - `docs/AGENTS.md` ~line 219: "Locked Dependencies via a Compiled
     requirements.txt" -> `docs/decisions/2026-07.md`.
   - `docs/USAGE.md` ~line 110: tassall-lab pointer -> retarget to
     `docs/decisions/2026-08.md` (the [2026-08-28] #70 inversion entry).
   - `docs/layers/decisions.md` ~line 101: the `[2026-03] Decision Layer -
     Pass-Through` cite -> `docs/decisions/2026-03.md`.
   - `docs/layers/model-store.md` ~line 512: "DECISIONS.md naming log" ->
     `docs/decisions/2026-03.md` (the [2026-03-10] Naming and Terminology
     Corrections entry).
   - `docs/layers/simulation.md` ~line 179: effective-window cite ->
     `docs/decisions/2026-07.md` (the [2026-07-19] Effective Simulation
     Window entry).

   Keep pointing at the index (general; unchanged): the nine
   "Condensed from `docs/DECISIONS.md` (full rationale there)" lines in
   `docs/layers/*.md`, `docs/layers/analytics.md` ~192 (rule line),
   `docs/ARCHITECTURE.md` ~15 and ~413 (doc-map lines), `docs/AGENTS.md`
   ~13 and ~232, `docs/WORKFLOW.md` ~110.

   Rewrite as guidance (rule statements the restructure changes):
   - `docs/AGENTS.md` ~line 50 (append rule) and ~line 101 (format rule:
     currently "newest first"): state the shard-append + index-line rule
     and oldest-first ordering, plus the shard-vs-index citation rule
     above.
   - `docs/WORKFLOW.md` ~line 278 (close-out rule): append to the current
     month's shard + add the index line.
   - `docs/ARCHITECTURE.md` ~line 121: the repo-tree diagram gains
     `decisions/` under `docs/` and the DECISIONS.md line becomes the
     index.
   - `CLAUDE.md`: the "Where Documentation Lives" table row and the "Keep
     docs in sync" rule reflect shard-append + index line.

   Line numbers above are current as of branch cut; re-locate by content,
   not number.

7. **The migration is scripted and the script is committed** at
   `issues/272-docs-decisions-log-shards/migrate_decisions.py` for audit.
   It is a one-shot tool: stdlib only, no engine imports, not imported by
   anything, outside the ruff/CI surface (`src/`, `tests/`, `utilities/`).
   It performs the split AND the verification (below) in one run, failing
   loudly on any violation.

8. **This restructure gets its own decision-log entry**, written the new
   way as the first post-migration append: entry appended to
   `docs/decisions/2026-08.md`, one line added to the index. It narratively
   supersedes the reverse-chronological convention stated in the old
   preamble and `docs/AGENTS.md`.

## Implementation

1. Write `migrate_decisions.py`; run it from the repo root. It:
   - Reads `docs/DECISIONS.md`, splits on `^## \[` heading lines, and
     asserts every `^## ` line in the file is such a split point (both
     counts are 91 today - this guards against a fenced code block that
     happens to contain a heading-like line).
   - Groups entries by the heading's `YYYY-MM` prefix, reverses each
     group's order (stable reversal), and emits the four shards with the
     pinned header text.
   - Emits the new index with the pinned preamble, month sections, and
     anchor-linked entry lines.
   - Runs the verification suite (see Tests) and exits non-zero on any
     failure.
2. Hand-edit the guidance and cross-reference updates (Design item 6).
3. Append the #272 decision entry to `docs/decisions/2026-08.md` and its
   index line (Design item 8).
4. Re-run the script's verification mode if implemented as re-runnable, or
   eyeball the final grep sweep (Tests item 4).

## Tests

Docs-only change; no pytest surface. Acceptance criteria, enforced by the
migration script (items 1-3) and a manual sweep (item 4):

1. **Nothing lost, nothing changed:** re-concatenating all shard entries,
   re-reversed into the original order, reproduces the original file's
   entry region (everything from the first `## [` heading to EOF)
   byte-identically. Entry counts: 91 total; 12 / 1 / 32 / 46 per month.
2. **Index completeness:** exactly 91 entry lines; each line's target file
   exists; each anchor slug exactly matches the slug of a heading in that
   shard; every shard heading is referenced by exactly one index line.
3. **No duplicate slugs** within any shard (hard failure, no auto-suffix).
4. **Reference sweep:** `grep -rn "DECISIONS" docs/ CLAUDE.md` output
   matches the Design item 6 classification - six retargeted, guidance
   lines rewritten, general references untouched, and no remaining claim
   that entries are "newest first". The full test suite still passes and
   the CI gate set is clean (docs and `issues/` are outside the lint
   surface, so this is a regression guard, not a new gate).

After migration the index should land around 120-140 lines and the largest
shard (2026-08) around 1,000 lines.

## Constraints

- Entry bodies and headings are byte-untouched; the only permitted changes
  to historical text are its file location and entry order.
- Newly written prose (preamble, shard headers, guidance, the new decision
  entry) uses plain hyphens, never em-dashes.
- `docs/DECISIONS.md` must remain a real file at its current path.
- The script must not modify anything outside `docs/DECISIONS.md`,
  `docs/decisions/`, and its own output messages.
- No engine code; xenon/complexity gates do not apply (script is outside
  the linted surface, but keep it clean and small anyway).

## Docs

This change IS the docs change. On close: the #272 decision-log entry
(Design item 8) doubles as the DECISIONS addendum; `CLAUDE.md`,
`docs/AGENTS.md`, and `docs/WORKFLOW.md` guidance updates land in this same
branch, not as follow-ups.

## Files

- `docs/decisions/2026-03.md` (new, 12 entries)
- `docs/decisions/2026-04.md` (new, 1 entry)
- `docs/decisions/2026-07.md` (new, 32 entries)
- `docs/decisions/2026-08.md` (new, 46 entries + the #272 entry)
- `docs/DECISIONS.md` (rewritten as index)
- `issues/272-docs-decisions-log-shards/migrate_decisions.py` (new)
- `docs/AGENTS.md`, `docs/WORKFLOW.md`, `docs/ARCHITECTURE.md`,
  `docs/USAGE.md`, `docs/layers/decisions.md`, `docs/layers/model-store.md`,
  `docs/layers/simulation.md`, `CLAUDE.md` (guidance / cross-ref edits)

## Deferred

- Retargeting general references to shards (deliberately kept at the
  index).
- Any tooling to auto-generate index lines on future appends (manual
  two-line append is the process).
- Per-entry anchor links in prose cross-references (prose cites link the
  shard file; the arrow-quote title style locates the entry).
