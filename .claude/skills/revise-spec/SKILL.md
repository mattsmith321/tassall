---
name: revise-spec
description: >
  Fold Codex's spec-review findings back into a tassall spec on its feature
  branch, adjudicating each finding with the user, bump the spec Status line,
  commit the revision, and produce the next hand-off: a re-review prompt when the
  round made material changes, or the implement hand-off once the spec is GO. Use
  when the user pastes Codex's spec review back and wants it incorporated.
---

# revise-spec

The fourth stage of the issue-lifecycle workflow (full-spec path), after
`/write-spec` and a Codex spec review. It incorporates the review, decides
whether another review round is needed, and produces the matching hand-off. It
may run several times, once per review round. See `docs/WORKFLOW.md` for how this
stage sits in the pipeline and the hand-off templates it draws on.

State-machine note: during the spec-review loop the working artifact is the spec
on the branch, and its `**Status:**` line tracks the review state. Read the issue
for the `Spec:` and `Branch:` pointers `/write-spec` recorded.

## Guardrails

- **Full-spec path only.** There is no spec to revise on the fast-track path.
- **Findings come from the user.** The user pastes Codex's review back into the
  session; work from those findings, do not invent them.
- **Adjudicate, do not rubber-stamp.** For each finding, decide accept / reject /
  needs-clarification. Fold accepted ones; reject with a reason; for anything
  ambiguous or substantive, ask the user, one at a time, in plain prose with a
  recommendation. Codex is a reviewer, not the decider.
- **A wrong direction is not a spec-detail fix.** If the review shows the agreed
  approach itself is wrong (not just spec wording or gaps), stop and recommend
  returning to `/review-issue` to re-settle the direction, rather than papering
  over a bad approach in the spec.
- **Claude owns git.** Commit the revision on the existing branch, spec file
  only, no push. Push / PR / merge happen later at `/close-issue`.

## Step 1: Locate the spec and branch

Read the issue for the `Spec:` and `Branch:` pointers, then make sure the working
tree is on that branch:

```bash
cd /c/Users/matts/Projects/tassall
gh issue view <n> --json body -q '.body'          # find Spec: and Branch:
git branch --show-current                          # should be the recorded branch
git checkout <branch>                              # if not already on it
```

Open the spec and read it alongside Codex's pasted findings.

## Step 2: Adjudicate the findings

Go through Codex's findings one at a time:

- **Accept** - the finding is right; fold it in (Step 3).
- **Reject** - the finding is wrong or out of scope; note why, briefly.
- **Clarify** - the call is substantive or ambiguous; ask the user in plain prose
  with a recommendation, then act on the answer.

## Step 3: Fold into the spec and bump Status

Apply the accepted changes to the spec. Note any `docs/DECISIONS.md` entry the
revision supersedes (never silently edit old entries). Then update the
`**Status:**` line.

Status convention (version counts spec-text versions; state is `draft` until
approved, then `GO`):

- After a round that changed the spec text: `draft v<N+1> (review #k folded)`,
  and if a re-review is warranted append `; awaiting re-review`.
- When the spec is approved with no further changes needed: `GO v<N> (approved
  for implementation)`.

## Step 4: Commit the revision

Stage only the spec file and commit on the branch; do not push.

```bash
git add docs/specs/<spec-file>.md
git commit -m "<token>: revise spec for #<n> (review #k)

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

If the round folded no changes (a clean review), there may be nothing to commit
beyond the Status bump; commit that so the GO state is recorded.

## Step 5: Decide the fork

- **Re-review** when this round made **material changes** to the spec, to verify
  the fold landed. This is the only reason to re-review; a clean round does not
  get one.
- **Implement** when the spec is GO: either the review came back clean, or the
  re-review confirmed the fold.

## Step 6: Produce the hand-off

Proactively output the paste-ready prompt for the chosen fork:

- **Re-review:** the read-only spec-review template (`docs/WORKFLOW.md` -> "The
  Codex hand-off template"), with the spec path and branch filled in, noted as a
  re-review to confirm review #k folded cleanly.
- **Implement:** the implement template from `docs/WORKFLOW.md`, with the spec
  path and `<branch>` filled in. It carries the verification bar and the git/GH
  boundary (Codex commits on the branch; no push / PR / merge).

## Step 7: Hand off

State the next step:

- Re-review path: `/revise-spec <n>` again once the re-review is back.
- Implement path: `/review-implementation <n>` once Codex reports the
  implementation done.

Do not start the next stage automatically.
