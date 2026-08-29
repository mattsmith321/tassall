# Restructure the decision log into monthly shards with an index (#272)

**Type:** docs - split `docs/DECISIONS.md` into monthly shard files behind a
slim index; no entry content changes
**Files:** `docs/DECISIONS.md`, `docs/decisions/2026-03.md`,
`docs/decisions/2026-04.md`, `docs/decisions/2026-07.md`,
`docs/decisions/2026-08.md`, `docs/AGENTS.md`, `docs/WORKFLOW.md`,
`docs/ARCHITECTURE.md`, `docs/USAGE.md`, `docs/layers/decisions.md`,
`docs/layers/model-store.md`, `docs/layers/simulation.md`, `CLAUDE.md`,
`src/tassall/decisions/decisions.py` (docstring-only),
`issues/272-docs-decisions-log-shards/migrate_decisions.py`,
`issues/272-docs-decisions-log-shards/baseline-digests.json`
**Branch:** docs/decisions-log-shards  (this PR closes #272)
**Status:** GO v5 (approved for implementation; review #5 clean GO)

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
  pointing at `docs/DECISIONS.md`, which remains a real file. This includes
  `README.md`'s general link, `pyproject.toml`, and source/test comment
  references (the citation rule is scoped to Markdown documentation; see
  Design item 6).
- Any engine code beyond the single docstring-only retarget in
  `src/tassall/decisions/decisions.py` (Design item 6). The migration
  script lives in `issues/` and is never imported by anything.
- Historical `issues/` artifacts: frozen history, explicitly excluded from
  the reference sweep.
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

6. **Cross-reference sweep** - the rule going forward is: in Markdown
   documentation (`docs/`, `CLAUDE.md`, `README.md`), entry-specific
   citations point at the shard file (keeping the existing
   `-> "Entry Title"` prose style) and general references point at the
   index. The rule does not govern source/test comments, docstrings, or
   `pyproject.toml`, whose existing general references stay untouched; and
   `issues/` artifacts are frozen history, excluded from the sweep
   entirely. Excluding `docs/DECISIONS.md`'s own title line, `docs/` plus
   `CLAUDE.md` holds 27 occurrences, classified as:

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

   Keep pointing at the index (general; unchanged; 15): the nine
   "Condensed from `docs/DECISIONS.md` (full rationale there)" lines in
   `docs/layers/*.md`, `docs/layers/analytics.md` ~192 (rule line),
   `docs/ARCHITECTURE.md` ~15 and ~413 (doc-map lines), `docs/AGENTS.md`
   ~13 and ~232, `docs/WORKFLOW.md` ~110.

   One retarget outside the 27-occurrence Markdown sweep:
   `src/tassall/decisions/decisions.py` ~line 25 cites the "Decision
   Layer - Pass-Through" entry specifically; its docstring retargets to
   `docs/decisions/2026-03.md`. This is a docstring-only edit, zero
   behavior, and is the single documented exception to the no-engine-code
   scope; it exists so no entry-specific citation anywhere contradicts the
   new rule.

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
   anything. The CI lint gates run repo-wide (`ruff format --check .` /
   `ruff check .` cover `issues/`), so the script must itself be
   ruff-format and lint-clean. It has three modes, all failing loudly on
   any violation:
   - `migrate`: performs the split, runs the historical baseline
     fidelity checks (Tests items 1-3) against a retained byte snapshot
     of the original file, and persists the baseline as
     `issues/272-docs-decisions-log-shards/baseline-digests.json`: one
     SHA-256 per historical entry, keyed by shard file and slug. The
     digest domain is git-canonical: each emitted slice (post-pad for
     the one padded entry) is normalized `b"\r\n"` -> `b"\n"` before
     hashing, so the manifest is portable across checkouts (this repo
     has `core.autocrlf=true`: working trees may be CRLF or LF while
     blobs are LF; hashing raw working-tree bytes would make `verify`
     fail on any non-CRLF checkout with unchanged content). The
     fidelity guarantee is thereby defined over committed content;
     whole-file EOL flavor is checkout policy, not content. The
     manifest is committed for audit; it is the authoritative fidelity
     baseline once the migrate process exits.
   - `append`: performs the #272 finalization (Design item 8) without
     any hand edit touching a shard: reads the new entry's text from a
     file, appends it to `docs/decisions/2026-08.md` in binary mode
     using the shard's existing EOL flavor and the standard blank-line
     separator, computes its slug, and inserts the matching index line
     in `docs/DECISIONS.md`. Reuses the same slug and separator code
     paths as `migrate`.
   - `verify`: re-runnable final-state check (Tests item 4) over the
     finished tree on any checkout. It re-parses every shard, applies
     the same EOL normalization, and enforces digest equality against
     the manifest for all 91 historical entries - so any later edit
     that alters historical content fails loudly - asserts each shard
     and the index have internally uniform line endings (catches
     mangled or partial edits that canonical hashing alone would
     forgive), then validates the appended #272 entry and index
     completeness.

8. **This restructure gets its own decision-log entry**, written the new
   way as the first post-migration append: entry appended to
   `docs/decisions/2026-08.md`, one line added to the index. It narratively
   supersedes the reverse-chronological convention stated in the old
   preamble and `docs/AGENTS.md`.

## Implementation

1. Write `migrate_decisions.py`; run `migrate` mode from the repo root. It:
   - Reads `docs/DECISIONS.md` in binary and retains the full byte
     snapshot before anything is written.
   - Splits on `^## \[` heading lines and asserts every `^## ` line in
     the file is such a split point AND that both counts equal 91. This
     guards against heading-shape drift; it deliberately does not claim
     to detect a `## [` line inside a fenced code block (review #1
     verified the three current fences contain none, so the narrow
     assertion is sufficient for this one-shot input).
   - Treats each entry as the byte slice from its `## [` through the byte
     before the next entry's `## [` (the last entry runs to EOF), so the
     CRLF separators between entries belong to the preceding entry.
   - Groups entries by the heading's `YYYY-MM` prefix, reverses each
     group's order (stable reversal, never a date sort), and emits the
     four shards with the pinned header text, writing bytes verbatim. The
     one slice that does not end in a blank-line separator (the original
     EOF entry, which becomes the first entry of 2026-03, ending in the
     two bytes `b"\r\n"` where the other 90 slices end in the four bytes
     `b"\r\n\r\n"`) gets exactly one two-byte `b"\r\n"` sequence appended
     at emission; the script asserts this is the only padded slice.
   - Emits the new index with the pinned preamble, month sections, and
     anchor-linked entry lines.
   - Runs the baseline fidelity checks (Tests items 1-3), writes the
     digest manifest (Design item 7), and exits non-zero on any failure.
2. Hand-edit the guidance and cross-reference updates (Design item 6).
3. Author the #272 decision entry as a standalone text file (in the
   issue folder or scratch space) and land it via the script's `append`
   mode (Design item 7) - no hand edit touches the shard or index;
   `verify` catches any historical-content change regardless.
4. Run `verify` mode (mandatory, not optional): canonical digest
   equality for all 91 historical entries, the EOL-uniformity invariant,
   plus the final-state completeness check (Tests item 4) over the
   finished tree. Then run the reference-sweep checks (Tests item 5).

## Tests

No pytest surface changes. Acceptance criteria come in two layers - a
historical migration baseline (items 1-3, enforced by `migrate` mode
against the state BEFORE the #272 entry is appended) and a final-state
check (item 4, enforced by `verify` mode AFTER the append) - plus a manual
sweep (item 5):

Baseline (91 historical entries; runs at migration time):

1. **Nothing lost, nothing changed:** the concatenation of the extracted
   entry byte slices, re-reversed into the original order, equals the
   retained original snapshot's entry region (first `## [` byte through
   EOF) as a byte-array comparison - binary I/O throughout, no decoded-
   text comparison (the working copy is entirely CRLF and a text-mode
   read could silently normalize it). Entry counts: 91 total;
   12 / 1 / 32 / 46 per month.
2. **Emission fidelity:** re-parsing the emitted shards recovers slices
   identical to the extracted ones except the single documented CRLF-pair
   padding on the original EOF entry (Implementation step 1); any other
   difference is a hard failure.
3. **No duplicate slugs** within any shard (hard failure, no auto-suffix).

Final state (92 entries; runs after the #272 entry and index line land):

4. **Historical fidelity + index completeness:** every one of the 91
   historical entries, re-parsed from the shards and normalized to the
   canonical digest domain (Design item 7), digest-matches the committed
   baseline manifest (any deviation is a hard failure - this is what
   makes the content-fidelity guarantee hold at final state, not just at
   migration time, and on any checkout regardless of EOL flavor); each
   shard and the index have internally uniform line endings; exactly 92
   index entry lines (47 in the 2026-08 section); each line's target
   file exists; each anchor slug exactly matches the slug of a heading
   in that shard; every shard heading (including the new #272 entry's)
   is referenced by exactly one index line; no duplicate slugs within
   any shard.

Manual:

5. **Reference sweep** - three literal checks, PowerShell-safe (`rg` is
   the repository-agent search tool; `grep` is not assumed on PATH):

   a. Negative/classification sweep:
      `rg -n "DECISIONS" docs CLAUDE.md -g "!DECISIONS.md" -g "!decisions/**"`
      Every output line must fall into one of exactly three groups, with
      no unexplained line: the fifteen untouched general references; the
      rewritten guidance statements (`docs/AGENTS.md` append/format
      rules, `docs/WORKFLOW.md` close-out rule, `docs/ARCHITECTURE.md`
      tree diagram, the two `CLAUDE.md` spots - these still name
      `docs/DECISIONS.md` as the index); and the unrelated
      `docs/AGENTS.md` ~line 96 root-filename-vocabulary token
      (`DECISIONS` in the uppercase-roots list, untouched). The six old
      entry-specific references must be absent (their targets are now
      lowercase `docs/decisions/...`), and no line anywhere may still
      claim entries are "newest first".

   b. Positive retarget checks - each command's output must be exactly
      the stated count:
      - `rg -c "decisions/2026-07\.md" docs/AGENTS.md` -> 2
      - `rg -c "decisions/2026-07\.md" docs/layers/simulation.md` -> 1
      - `rg -c "decisions/2026-08\.md" docs/USAGE.md` -> 1
      - `rg -c "decisions/2026-03\.md" docs/layers/decisions.md` -> 1
      - `rg -c "decisions/2026-03\.md" docs/layers/model-store.md` -> 1
      - `rg -c "decisions/2026-03\.md" src/tassall/decisions/decisions.py` -> 1

   c. Generated-content check:
      `rg -c "\(\.\./DECISIONS\.md\)" docs/decisions/`
      must report exactly 1 per shard file (four files, count 1 each):
      the generated header backlink. To keep this count stable, the #272
      entry's own prose cites log locations repo-root-relative
      (`docs/DECISIONS.md`, `docs/decisions/...`) and never uses the
      `../` relative link form; within that constraint it may reference
      the index/shards freely (it becomes frozen history on commit).

   The full test suite still passes and the CI gate set is clean, which
   now includes ruff over the committed migration script.

After migration the index should land around 120-140 lines and the largest
shard (2026-08) around 1,000 lines.

## Constraints

- Entry bodies and headings are byte-untouched; the only permitted changes
  to historical text are its file location, entry order, and the single
  documented CRLF-pair separator pad on the original EOF entry.
- Newly written prose (preamble, shard headers, guidance, the new decision
  entry) uses plain hyphens, never em-dashes.
- `docs/DECISIONS.md` must remain a real file at its current path.
- The script must not modify anything outside `docs/DECISIONS.md`,
  `docs/decisions/`, its own
  `issues/272-docs-decisions-log-shards/baseline-digests.json` manifest,
  and its own output messages.
- No engine code beyond the `decisions.py` docstring retarget. The script
  IS inside the CI lint surface (`ruff format --check .` / `ruff check .`
  run repo-wide): it must be ruff-clean, and keep its functions simple
  enough that any complexity gate is a non-issue.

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
- `issues/272-docs-decisions-log-shards/baseline-digests.json` (new,
  generated by `migrate` mode; the committed fidelity baseline)
- `docs/AGENTS.md`, `docs/WORKFLOW.md`, `docs/ARCHITECTURE.md`,
  `docs/USAGE.md`, `docs/layers/decisions.md`, `docs/layers/model-store.md`,
  `docs/layers/simulation.md`, `CLAUDE.md` (guidance / cross-ref edits)
- `src/tassall/decisions/decisions.py` (docstring-only entry-specific
  retarget)

## Deferred

- Retargeting general references to shards (deliberately kept at the
  index).
- Any tooling to auto-generate index lines on future appends (manual
  two-line append is the process).
- Per-entry anchor links in prose cross-references (prose cites link the
  shard file; the arrow-quote title style locates the entry).
