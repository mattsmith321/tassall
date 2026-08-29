---
name: revise-spec
description: >
  Fold Codex's spec-review findings (read from the issue folder's hand-off.md)
  back into a tassall spec on its feature branch, adjudicating each finding with
  the user, bump the spec Status line, commit the revision, and append the next
  request to hand-off.md: a re-review request when the round made material
  changes, or the implement request once the spec is GO. Use when the user says
  Codex's spec review is in and wants it incorporated.
---

# revise-spec

The fourth stage of the issue-lifecycle workflow (full-spec path), after
`/write-spec` and a Codex spec review. It incorporates the review, decides
whether another review round is needed, and produces the matching hand-off. It
may run several times, once per review round. See `docs/WORKFLOW.md` for how this
stage sits in the pipeline, the per-issue artifact folder rules, and the request
templates it draws on.

State-machine note: during the spec-review loop the working artifacts are the
spec and hand-off log on the branch, and the spec's `**Status:**` line tracks
the review state. Read the issue for the `Folder:` and `Branch:` pointers
`/write-spec` recorded.

## Guardrails

- **Full-spec path only.** There is no spec to revise on the fast-track path.
- **Findings come from hand-off.md.** Read Codex's review from the latest
  spec-review entry in the issue folder's `hand-off.md`; work from those
  findings, do not invent them. If the latest entry is not a Codex review, stop
  and say so - the review has not landed yet.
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

## Step 1: Locate the folder and branch

Read the issue for the `Folder:` and `Branch:` pointers, then make sure the
working tree is on that branch:

```bash
cd /c/Users/matts/Projects/tassall
gh issue view <n> --json body -q '.body'          # find Folder: and Branch:
git branch --show-current                          # should be the recorded branch
git checkout <branch>                              # if not already on it
```

Open `issues/<folder>/spec.md` and read it alongside Codex's findings, which are
the latest entry in `issues/<folder>/hand-off.md`.

## Step 2: Adjudicate the findings

Codex's review ends in a **GO / NO-GO** verdict alongside the findings; note it,
it drives the fork in Step 5. Go through the findings one at a time:

- **Accept** - the finding is right; fold it in (Step 3).
- **Reject** - the finding is wrong or out of scope; note why, briefly.
- **Clarify** - the call is substantive or ambiguous; ask the user in plain prose
  with a recommendation, then act on the answer.

## Step 3: Fold into the spec and bump Status

Apply the accepted changes to the spec. Note any decision-log entry (in
`docs/decisions/YYYY-MM.md`; find it via the `docs/DECISIONS.md` index) the
revision supersedes (never silently edit old entries). Then update the
`**Status:**` line.

Status convention (version counts spec-text versions; state is `draft` until
approved, then `GO`):

- After a round that changed the spec text: `draft v<N+1> (review #k folded)`,
  and if a re-review is warranted append `; awaiting re-review`.
- When the spec is approved with no further changes needed: `GO v<N> (approved
  for implementation)`.

## Step 4: Commit the revision

Stage only the issue folder (the spec revision plus any hand-off entries not yet
committed) and commit on the branch; do not push.

```bash
git add issues/<folder>/
git commit -m "<token>: revise spec for #<n> (review #k)

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

If the round folded no changes (a clean review), there may be nothing to commit
beyond the Status bump; commit that so the GO state is recorded.

## Step 5: Decide the fork

Codex's verdict drives this:

- **Re-review** on a **NO-GO**, or whenever this round made **material changes** to
  the spec, to verify the fold landed and get a clean verdict. A clean round with
  a GO does not get one.
- **Implement** when the spec is **GO** with no material changes outstanding:
  either the review came back GO and clean, or a re-review confirmed the fold.

## Step 6: Append the next request to hand-off.md

Append the request for the chosen fork as a new entry at the end of
`issues/<folder>/hand-off.md`, using the templates in `docs/WORKFLOW.md` ->
"The Codex hand-off". Reproduce each template's header and footer verbatim; fill
only the `<...>` middle. Entry headings per the WORKFLOW.md convention, e.g.
`## Spec-review request #<k+1> (Claude, YYYY-MM-DD)` or
`## Implement request (Claude, YYYY-MM-DD)`.

- **Re-review:** the read-only spec-review template, dynamic middle noting this is
  a re-review to confirm review #k folded cleanly and naming what changed. It
  still asks for a **GO / NO-GO** verdict.
- **Implement:** the implement template, with the spec path and `<branch>` filled
  in. It carries the verification bar and the git/GH boundary (Codex commits on
  the branch; no push / PR / merge) and asks for no verdict.

Commit the appended request with the Step 4 commit if convenient, or amend the
staging to include it; either way it is committed before the Codex kick.

## Step 7: Hand off

Tell the user the request is ready and give the one-line Codex kick
(`issue <n>`). Then state the next step:

- Re-review path: `/revise-spec <n>` again once the re-review is in.
- Implement path: `/review-implementation <n>` once Codex reports the
  implementation done.

Do not start the next stage automatically.
