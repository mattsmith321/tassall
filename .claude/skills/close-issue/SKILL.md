---
name: close-issue
description: >
  Land a verified, ready-to-merge tassall issue branch and close its issue
  (shared by both paths). Does the final close-out doc housekeeping (DECISIONS
  addendum, guardrail refresh), runs the CI precheck, pushes, and opens the PR
  (Closes #N); then, only on the user's explicit go, squash-merges, deletes the
  branch, syncs main, and confirms the issue closed. Use when a branch has been
  verified and is ready to land.
---

# close-issue

The final stage of the issue-lifecycle workflow, shared by both paths: the
full-spec path arrives here from `/review-implementation`, the fast-track path
from `/fast-track`. Both hand over a verified, ready-to-merge branch. This stage
lands the change and closes the issue, and owns all the outward git/GH steps. See
`docs/WORKFLOW.md`.

State-machine note: read the issue for the `Branch:` pointer. The merge closes
the issue via `Closes #N`.

## Guardrails

- **The merge waits for the user's go.** Preparing and pushing the branch and
  opening the PR are fine to do proactively, but the squash-merge is the
  irreversible outward step: run it only on the user's explicit go.
- **Claude owns the git/GH.** Codex never pushes, PRs, or merges.
- **Only land verified work.** This stage assumes `/review-implementation`
  (full-spec) or `/fast-track` (fast-track) already met the verification bar. If
  that is uncertain, run the verification bar before merging, do not merge on
  faith.
- **Prefix mirrors the label.** Branch / commit / PR use the issue's primary type
  token.
- **Stage only intended files.** Never sweep unrelated dirty working-tree files
  into a close-out commit.

## Step 1: Locate the branch and confirm it is ready

```bash
cd /c/Users/matts/Projects/tassall
gh issue view <n> --json body -q '.body'     # find Branch:
git checkout <branch>
git diff --stat main...HEAD                    # confirm this is the intended change
```

## Step 2: Final close-out doc housekeeping

Complete the meta-docs that record the decision, on the branch:

- **Decision log** - for an architectural change, append a dated entry
  (`## [YYYY-MM-DD] Title`) at the bottom of the current
  `docs/decisions/YYYY-MM.md` shard (create the file for a new month) and add
  its anchor-linked line to the `docs/DECISIONS.md` index; never silently edit
  old entries.
- **Guardrail refresh** - update any guardrail the change touched in `CLAUDE.md`,
  `docs/AGENTS.md`, or the relevant `docs/layers/*.md`.
- Spec-required `docs/layers/*.md` updates were verified upstream on the full-spec
  path; on the fast-track path, catch any doc update that still needs doing.

Commit these on the branch (staging only these files) if there are any.

## Step 3: CI precheck

Run the full local gate set on the final branch state (especially if Step 2 added
commits), all clean before pushing (commands in `docs/CHEATSHEET.md`):

```bash
ruff format . && ruff check . && mypy src/ && python -m pytest tests/
python -m xenon --max-absolute B --max-modules B --max-average A src/
pip-audit -r requirements.txt
```

## Step 4: Push and open the PR

The branch was cut off pushed `main`, so it lands cleanly. Push it and open the
PR against `main` with `Closes #<n>` so the merge closes the issue.

```bash
git push -u origin <branch>
gh pr create --base main --head <branch> \
  --title "<token>: <summary>" --label <label> \
  --body-file "<scratchpad>/pr-body.md"          # body ends with: Closes #<n>
```

Report the PR URL and stop here for the user's go.

## Step 5: Merge on the user's go

Once CI is green and the user says to merge:

```bash
gh pr checks <pr#> --watch           # confirm all green
gh pr merge <pr#> --squash --delete-branch
```

## Step 6: Sync and confirm

```bash
git checkout main
git pull --ff-only origin main
git branch --show-current            # main
git rev-parse --short HEAD origin/main   # must match
gh issue view <n> --json state -q '.state'   # CLOSED
```

Report the merge commit, that local `main` == `origin/main`, the branch is
deleted, and the issue is closed. That completes the pipeline.
