---
name: write-spec
description: >
  Turn a reviewed, full-spec-path tassall issue into a spec at
  issues/<num>-<label>-<slug>/spec.md, cut the feature branch with the issue
  folder as its first commit, and write the Codex spec-review request into the
  folder's hand-off.md. Resolves the issue's remaining open questions with the
  user first. Use when the user wants to write, draft, or kick off the spec for
  an issue number that /review-issue routed to the full spec path.
---

# write-spec

The third stage of the issue-lifecycle workflow (full-spec path only), after
`/review-issue`. It converts the agreed direction into a standalone spec doc,
starts the feature branch, and hands the spec to Codex for review via the
issue folder's `hand-off.md`. See `docs/WORKFLOW.md` for how this stage sits in
the pipeline, the per-issue artifact folder rules, and the request templates it
draws on.

State-machine note: read the issue body for the agreed direction, the open
questions, and the `## Plan`. After writing the spec, record the issue folder
and branch back on the issue so later stages can find them.

## Guardrails

- **Full-spec path only.** Check the issue's `## Plan`. If it says fast-track,
  STOP: there is no spec on that path. Say so and point to the fast-track route
  (straight to implementation, then `/review-implementation`, `/close-issue`).
- **Resolve open questions before writing.** The spec must be decided and
  standalone. Walk the issue's `## Open questions` with the user, one at a time,
  in plain prose with a recommendation (no dense option modals). Anything not
  resolved is either decided into the spec or explicitly listed as deferred, not
  left ambiguous.
- **The spec is the source of truth.** Write it so a fresh agent or Codex can
  execute or audit it without this session's context. No "verify against current
  code, may have moved" hedging; verify while writing.
- **Claude owns the branch.** Cut it off pushed `main`, commit ONLY the issue
  folder, do not push. Codex shares the working tree and reads the spec and
  hand-off log from the branch directly. Push / PR / merge happen later, at
  `/close-issue`.
- **Stage only the issue folder.** Never sweep unrelated dirty working-tree
  files into the first commit; add `issues/<folder>/` by path.

## Step 1: Read the issue and confirm the path

```bash
cd /c/Users/matts/Projects/tassall
gh issue view <n> --json number,title,labels,body -q '"#\(.number) \(.title)\nLABELS: \([.labels[].name]|join(","))\n\n\(.body)"'
```

Confirm the `## Plan` routes to the full spec path. If fast-track, stop per the
guardrail. Note the issue's primary type label (the token) for the branch and
folder name.

## Step 2: Resolve the open questions

Work through `## Open questions` with the user, one decision at a time, each as
plain prose with a recommendation. The goal is a fully decided spec: every open
question ends either folded into a decision or explicitly deferred.

## Step 3: Cut the feature branch

Ensure local `main` is the pushed `main`, then branch. The prefix mirrors the
issue's label token (`feat` issue -> `feat/...`); the descriptor is a short
kebab-case slug of the change.

```bash
git rev-parse --short HEAD; git rev-parse --short origin/main   # must match
git checkout -b <token>/<descriptor>
```

If local `main` is behind `origin/main`, sync it first (see `docs/CHEATSHEET.md`).
Do not branch off an unpushed or diverged `main`.

## Step 4: Write the spec

Write to `issues/<issue#>-<token>-<descriptor>/spec.md` (lowercase kebab-case;
folder convention in `docs/AGENTS.md` -> "Type Vocabulary & Naming"). Use the
house spec shape, which is richer than WORKFLOW.md's minimum list; omit sections
a given change does not need:

```markdown
# <Descriptive title> (#<n>)

**Type:** <feat|mod|fix|refactor|docs|chore> - <one-line what this is>
**Files:** <the files expected to change>
**Prerequisite:** <blocking PR/issue, or omit>
**Branch:** <token>/<descriptor>  (this PR closes #<n>)
**Status:** draft v1 (pre-Codex-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal
<what the change delivers and why; the decided direction>

## Scope
In scope / out of scope.

## Design
The agreed approach and the owner-approved decisions from Step 2. Note any
decision-log entry (in `docs/decisions/YYYY-MM.md`; find it via the
`docs/DECISIONS.md` index) this supersedes (never silently edit old entries).

## Implementation
Sequencing / tiers if the change lands in stages.

## Tests
Test cases and acceptance criteria (per `docs/AGENTS.md` -> Testing Conventions).

## Constraints
Hard constraints, including the xenon complexity gate (max-absolute B, cyclomatic
complexity <= 10) when code is touched.

## Docs
Which docs to update on close (touched `docs/layers/*.md`; for architectural
changes a decision-log entry in the current `docs/decisions/YYYY-MM.md` shard
plus its `docs/DECISIONS.md` index line; guardrails).

## Files
The concrete file list.

## Deferred
Explicitly out of scope / deferred items.
```

The `**Status:**` line is the header note `/revise-spec` bumps as review rounds
land.

## Step 5: Write the spec-review request into hand-off.md

Create `issues/<issue#>-<token>-<descriptor>/hand-off.md` and append the
spec-review request as its first entry, using the read-only template in
`docs/WORKFLOW.md` -> "The Codex hand-off". Reproduce the template's header and
footer verbatim; fill only the `<...>` middle with the spec path, branch, and
the pointed change-specific risks Codex should scrutinize. The template asks
Codex for an explicit **GO / NO-GO** verdict alongside the findings and tells it
to append both to this same file.

Entry heading per the WORKFLOW.md convention:
`## Spec-review request #1 (Claude, YYYY-MM-DD)`.

## Step 6: Commit the issue folder as the branch's first commit

Stage only the issue folder and commit. The prefix mirrors the issue token so
the branch speaks one word; the squash-merge at `/close-issue` collapses branch
commits, so this message is not load-bearing.

```bash
git add issues/<issue#>-<token>-<descriptor>/
git commit -m "<token>: add spec for #<n> <descriptor>

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

Do NOT push.

## Step 7: Record the folder and branch on the issue

So `/revise-spec` and later stages can find the artifacts, add a pointer to the
issue body (a line under `## Plan`), then update the issue:

```
- Folder: issues/<issue#>-<token>-<descriptor>/
- Branch: <token>/<descriptor>
```

```bash
gh issue edit <n> --body-file "<scratchpad>/issue-body.md"
```

## Step 8: Hand off

Tell the user the request is ready and give the exact one-line kick to type into
Codex (`gpt-5.6-sol`), e.g. `issue <n>` - the root `AGENTS.md` protocol routes
Codex to the folder's `hand-off.md`. Codex appends its findings and verdict to
the same file.

Then state the next step: `/revise-spec <n>` once the user says the review is
in. Do not start it automatically.
