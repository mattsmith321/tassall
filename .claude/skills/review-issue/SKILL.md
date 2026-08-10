---
name: review-issue
description: >
  Refine an existing tassall GitHub issue with the user and agree the plan: read
  the issue, pressure-test that it is grounded in a real need (recommend closing
  it if not), sharpen the Context / Direction / Open questions / Scope, reconsider
  the label, and record the routing decision (full spec vs fast-track, rough LoE,
  implementer). Writes the refined state back to the issue body. Use when the user
  wants to review, refine, or work up an issue by number before it is specced.
---

# review-issue

The second stage of the issue-lifecycle workflow, after `/open-issue`. It takes
an issue number, refines it with the user, and agrees the plan, then routes it
onward. Its two jobs that no other stage does: **pressure-test whether the issue
should exist at all**, and **decide how it gets built** (full spec vs fast-track).

State-machine note: the GitHub issue body is the single source of truth for the
workflow. This skill reads the current body, refines it through discussion, and
writes the refined body back. The body always reflects where things stand;
discussion happens in the conversation, not in issue comments.

Boundary: this stage settles the *direction* (the agreed approach and which
questions are decided vs deferred). It does not write the full spec. Detailed
how-to work stays for `/write-spec`, unless the plan is to fast-track, in which
case the issue itself carries enough to implement from.

## Guardrails

- **Ground it first, before refining.** The first question is whether this is a
  real current need, not how to do it. If it is not well-grounded, recommend
  closing it (`wontfix` / `invalid` / `duplicate`) with a one-line reason. Do
  NOT manufacture a scaled-down version just to have something to do; a
  low-value issue closed is a good outcome.
- **The body is authoritative.** Refine by editing the issue body, not by piling
  up comments. Do not scatter the current state across body + comments; the next
  stage reads the body and must see the whole agreed picture there.
- **Surface decisions as plain prose, one at a time.** For each design decision,
  state it plainly, spell out the impact, and give a recommendation, then let the
  user respond before moving to the next. Do not batch them into dense
  multi-option modals.
- **Direction, not spec.** Capture the agreed approach and mark what is decided
  vs deferred. Do not resolve every implementation detail here; that is
  `/write-spec`'s job (unless fast-tracking).
- **One issue, one concern.** If refining reveals the issue is really several
  separable pieces, recommend splitting: keep the primary here and file the
  others with `/open-issue`. Do not let it sprawl.

## Step 1: Read the issue

```bash
cd /c/Users/matts/Projects/tassall
gh issue view <n> --json number,title,labels,body,state -q '"[\(.state)] #\(.number) \(.title)\nLABELS: \([.labels[].name]|join(","))\n\n\(.body)"'
```

Understand its current Context / Direction / Open questions / Scope and its
label before discussing anything.

## Step 2: Pressure-test grounding

Ask whether the issue is grounded in a real current need. If it is thin,
speculative, or overtaken by events, say so and recommend closing rather than
working it up:

```bash
gh issue close <n> --reason "not planned" --comment "<one-line reason>"
# and set the fitting label if useful: gh issue edit <n> --add-label wontfix
```

Only proceed to refine once the issue clearly earns the work. This is a hard
gate, not a formality.

## Step 3: Refine with the user

Work through the issue interactively, one decision at a time (see guardrails):

- **Sharpen Context** so the problem and why-it-matters are unambiguous.
- **Establish or confirm Direction** - the agreed approach. Raise each open
  design decision as plain prose with a recommendation; record what is decided.
- **Narrow Open questions** - move anything now-decided into Direction; leave
  genuinely deferred how-to as Open questions for the spec.
- **Set Scope** - what is explicitly in and out.
- **Reconsider the label.** Review can reveal the issue is really a different
  type (filed `feat`, actually `mod`; or a defect, so `fix`). Update it if so,
  because the label is the branch/commit/PR prefix downstream.

## Step 4: Agree the plan (routing decision)

This is the "agree the plan before implementing" gate, and it is what
`/review-issue` owns. Decide and record:

- **Spec path** - does this warrant a full spec + Codex review (`/write-spec`),
  or is it small and clear enough to **fast-track** straight to implementation?
  Do not drag a trivial change through heavyweight spec machinery.
- **Rough LoE** - a rough size (e.g. S / M / L) so the effort is visible.
- **Implementer** - who implements: Codex (the usual route for non-trivial work)
  or done directly here (fine for small fast-tracked changes).

## Step 5: Write the refined state back

Write the refined body to a scratchpad file (avoids shell-quoting problems on
Windows) and update the issue in place. Preserve the house shape and append a
`## Plan` section capturing the routing:

```markdown
## Context
...

## Direction
...

## Open questions
...

## Scope
...

## Plan
- Spec: full spec + Codex review  |  fast-track (no spec)
- LoE: S | M | L
- Implementer: Codex | direct
```

```bash
gh issue edit <n> --body-file "<scratchpad>/issue-body.md"
# plus any label change agreed in Step 3, e.g.:
# gh issue edit <n> --remove-label feat --add-label mod
```

Keep prose in plain hyphens, no em-dashes.

## Step 6: Hand off

Report the refined issue and the routing decision, then state the next step:

- **Full spec path:** `/write-spec <n>` when ready.
- **Fast-track path:** proceed to implementation on a branch whose prefix mirrors
  the label, by the agreed implementer, then `/review-implementation` and
  `/close-issue`. There is no `/write-spec` step in this path.

Do not start the next stage automatically; the stages are separate, deliberately
invoked steps.
