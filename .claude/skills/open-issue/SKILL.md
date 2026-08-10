---
name: open-issue
description: >
  Distill the current conversation into a single well-formed GitHub issue in the
  tassall repo: a clear problem statement, why it matters, and any early
  direction already agreed, under exactly one primary type label. Files directly
  from the conversation without a proofread gate, but never invents scope. Use when the user
  wants to open, file, create, or "make an issue" for something discussed in the
  conversation.
---

# open-issue

The entry point of the issue-lifecycle workflow. It captures a problem that came
up in conversation as a GitHub issue so it becomes tracked state, then hands off
to `/review-issue`. It does NOT design a solution or write a spec: that is the
job of `/review-issue` and `/write-spec` downstream. Keep the issue about *what*
and *why*, not *how*.

State-machine note: the whole workflow uses the GitHub issue as its shared
state. This skill writes the issue's opening state; every later skill reads it,
acts, and writes its outcome back. So the issue body is a starting point meant to
be refined, not a finished spec.

## Guardrails

- **File directly; no proofread gate.** The conversation is sufficient context,
  so draft the issue and file it without waiting for the user to approve the
  wording. Later stages (`/review-issue` onward) catch any edits. This is about
  the issue *text*, not the decision of whether to file at all (see the next
  bullet).
- **Do not manufacture scope.** Only capture what the conversation actually
  established. If a point was not discussed, leave it out rather than inventing
  it. If the thing does not seem grounded in a real current need, say so and
  recommend not filing rather than dressing it up (a low-value issue is worse
  than none).
- **One issue, one concern.** If the conversation raised several separable
  threads, do not cram them into one issue. Name them and ask which to file, or
  file the primary and note the rest.
- **The label is a downstream contract.** The primary type label chosen here
  propagates to the branch, commit, and PR prefix for the whole lifecycle, so
  pick it deliberately (see Step 2). Pick exactly one primary type.

## Step 1: Identify the actionable core

From the conversation, extract the single actionable thing worth tracking, sorted
into the house sections below (see Step 3 for the template). The one rule that
matters most: **separate what was agreed from what is still open.**

- **Context** - what is wrong, missing, or desired, plus why it matters, in a
  few sentences. If you cannot state the problem in a sentence, the idea is not
  ready to file; ask the user to sharpen it first.
- **Direction** - only decisions actually reached in the conversation. This is
  where discussion-derived detail belongs, including specifics, because the user
  wants those captured while they are fresh. Mark them as agreed/locked. If no
  direction was reached, omit it; `/review-issue` establishes it later.
- **Open questions** - implementation points that came up but were not decided.
  Park them here rather than resolving them inline. This is the boundary that
  keeps the issue from drowning in implementation detail: undecided how-to work
  waits for `/write-spec`, it does not get invented here.
- **Scope** - anything explicitly ruled in or out, if stated.

## Step 2: Choose exactly one primary type label

Map the issue to one label from the repo taxonomy. This is the primary type and
becomes the conventional-commit prefix downstream, so it must match intent:

| Label      | Use for                                   | Prefix   |
|------------|-------------------------------------------|----------|
| `feat`     | New application capability                 | `feat:`     |
| `fix`      | Correcting a defect                        | `fix:`      |
| `mod`      | Change to existing behavior (not a defect) | `mod:`      |
| `refactor` | Restructure, behavior preserved            | `refactor:` |
| `docs`     | Documentation only                         | `docs:`     |
| `chore`    | Deps, tooling, agent/workflow config        | `chore:`    |
| `question` | Needs discussion before it is actionable    | `question:` |

Notes: agent tooling and workflow skills are `chore`, not `feat` (that is app
capability). If it is genuinely unclear whether the work is a defect or a desired
behavior change, ask rather than guessing. Run `gh label list` if you need to
confirm the current taxonomy.

## Step 3: Draft

Draft the issue in the repo's house shape. Omit any section the conversation did
not fill, rather than padding it. This skeleton matches the recent closed issues
(e.g. #114, #146, #154); older issues were terser, but this is the shape the repo
has settled into.

```markdown
## Context
<what is wrong / missing / desired, and why it matters>

## Direction
<only decisions actually agreed in the discussion; mark them agreed/locked.
 Omit entirely if no direction was reached yet.>

## Open questions
<implementation points raised but deliberately left for the spec. Omit if none.>

## Scope
<explicit in/out, if stated. Omit if none.>

## Origin
<one line: filed from this discussion, plus links to related issues (#n).>
```

Notes on the shape:
- **Acceptance criteria are usually deferred at open time** (recent issues write
  "Deferred until design decided"). Only include an Acceptance section if
  concrete criteria were actually agreed; otherwise leave it for `/write-spec`.
- Keep the split honest: agreed detail in **Direction**, undecided how-to in
  **Open questions**. Do not resolve open questions to fill the section.
- Keep prose in plain hyphens, no em-dashes.

## Step 4: File it

Write the drafted body to a scratchpad file (avoids shell-quoting problems on
Windows) and create the issue:

```bash
gh issue create \
  --title "<title>" \
  --label <label> \
  --body-file "<scratchpad>/issue-body.md"
```

Then report the issue URL and number, and state the next step: `/review-issue
<number>` when the user is ready to refine it and agree a solution direction.
Do not start `/review-issue` automatically; opening and reviewing are separate,
deliberately-invoked stages.
