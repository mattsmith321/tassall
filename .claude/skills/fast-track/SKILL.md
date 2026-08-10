---
name: fast-track
description: >
  Implement a small, fast-tracked tassall issue directly (generally 1-2 files):
  confirm the issue is routed fast-track, cut the branch off pushed main, make the
  change, self-verify (full suite, a real CLI run for any runtime surface, the CI
  gate set), commit, record the branch on the issue, and hand off to /close-issue.
  Escalates to /write-spec if the change outgrows fast-track. Use when /review-issue
  routed an issue to the fast-track path and it is ready to implement.
---

# fast-track

The fast-track path's implementation stage, after `/review-issue` routes an issue
fast-track. For small, clear changes it replaces the full-spec path's
`/write-spec` -> `/revise-spec` -> Codex implementation -> `/review-implementation`
with one direct, self-verified change, then hands the ready branch to
`/close-issue`. See `docs/WORKFLOW.md`.

State-machine note: read the issue's `## Plan` (must route fast-track). Record the
`Branch:` pointer on the issue so `/close-issue` can find it.

## Guardrails

- **Fast-track only, and small.** Confirm the `## Plan` routes fast-track.
  Fast-track is for small, clear changes, generally 1-2 files. If the change grows
  past that, or turns out to need real design, STOP and escalate to `/write-spec`
  (re-route the issue to the full-spec path). Do not let a fast-track quietly
  become an unspec'd big change.
- **Claude implements directly.** This is the `direct` implementer path; there is
  no Codex round.
- **Self-verify here; no separate review stage.** `/review-implementation` does
  not run on this path, so the full verification bar is met in this skill.
- **Claude owns git.** Commit on the branch, do not push. `/close-issue` opens the
  PR and merges.

## Step 1: Confirm the route and the scope

```bash
cd /c/Users/matts/Projects/tassall
gh issue view <n> --json number,title,labels,body -q '"#\(.number) \(.title)\nLABELS: \([.labels[].name]|join(","))\n\n\(.body)"'
```

Confirm the `## Plan` says fast-track and read the `## Direction` / acceptance.
Sanity-check the scope is genuinely small; if it is not, escalate to `/write-spec`.

## Step 2: Resolve any loose ends

A fast-track issue should be nearly fully decided already. Resolve any small
remaining open question with the user, in plain prose with a recommendation. If a
real design question surfaces, that is the signal to escalate to `/write-spec`.

## Step 3: Cut the branch

Ensure local `main` is the pushed `main`, then branch; the prefix mirrors the
issue's label token.

```bash
git rev-parse --short HEAD; git rev-parse --short origin/main   # must match
git checkout -b <token>/<descriptor>
```

## Step 4: Implement

Make the change directly, obeying the guardrails (`CLAUDE.md`, `docs/AGENTS.md`,
the relevant `docs/layers/*.md`). Add or adjust tests. There is no spec listing
which docs to touch, so use judgment: update any `docs/layers/*.md` whose behavior
the change alters.

## Step 5: Self-verify (the verification bar)

No `/review-implementation` follows, so meet the bar here (`docs/WORKFLOW.md`):

```bash
python -m pytest tests/                        # full suite green
```

- For a change with a **runtime surface**, do a real CLI run, not just unit tests.
- Run the CI gate set: `ruff format .`, `ruff check .`, `mypy src/`, `pytest`,
  `python -m xenon --max-absolute B --max-modules B --max-average A src/`,
  `pip-audit -r requirements.txt`.

## Step 6: Commit and record the branch

Stage only the changed files and commit on the branch; do not push.

```bash
git add <files>
git commit -m "<token>: <summary> (#<n>)

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

Record the branch on the issue, under `## Plan`, so `/close-issue` finds it:

```
- Branch: <token>/<descriptor>
```

```bash
gh issue edit <n> --body-file "<scratchpad>/issue-body.md"
```

## Step 7: Hand off

Report the change and the verification results, then state the next step:
`/close-issue <n>` to land it. Do not start it automatically; push / PR / merge
are `/close-issue`'s job.
