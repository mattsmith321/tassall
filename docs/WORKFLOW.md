# WORKFLOW.md - Issue-Lifecycle Workflow

Authoritative reference for how a change moves from an idea to a merged,
closed issue in TASSALL. This is the operational pipeline: the discrete skills
that drive each stage, the hand-offs between them, and the definition of done
per stage.

It complements, and does not duplicate, its neighbours:

| For | See |
|-----|-----|
| The one-token type vocabulary (labels / branches / commits / specs) and the per-issue **folder naming** convention | `docs/AGENTS.md` -> "Type Vocabulary & Naming" |
| The actual PowerShell git / CI commands | `docs/CHEATSHEET.md` |
| CI gates, testing / lint / mypy conventions | `docs/AGENTS.md` |

---

## The pipeline

Seven deliberately-invoked skills. Each is its own document under
`.claude/skills/<name>/SKILL.md`.

```
/open-issue      -> new issue
/review-issue    -> refined issue + Plan (routing decision)
                      |
      +---------------+----------------+
      | full-spec path                 | fast-track path
      v                                v
/write-spec                       /fast-track
/revise-spec                        (cut branch, implement,
[Codex implements]                   self-verify)
/review-implementation                  |
      |                                 |
      +---------------+----------------+
                      v
/close-issue     -> PR merged, main synced, issue closed
```

The routing decision that picks the path is made and recorded by `/review-issue`
(see "The routing decision" below). The **fast-track path** skips the spec and
Codex stages entirely: `/fast-track` cuts the branch and makes the change
directly with a self-check (generally 1-2 files), then `/close-issue` lands it.
`/review-implementation` is full-spec only. If a fast-track change outgrows 1-2
files or turns out to need design, `/fast-track` escalates it back to
`/write-spec`.

Stages are separate and deliberately invoked. A skill never auto-starts the next
one; it reports its outcome and names the next step.

---

## The GitHub issue is the state machine

The workflow carries its state in the **GitHub issue body**, not in the
conversation. This is what lets a change survive fork points, context limits, and
fresh sessions.

- Every stage **reads the issue body** to learn where things stand, does its
  work, and **writes its outcome back to the body** before ending.
- The **body is authoritative.** Refinements edit the body in place; state is not
  scattered across body + comments. Discussion happens in the session, not in
  issue comments.
- The issue body uses the repo's house shape, established by `/open-issue`:
  `## Context`, `## Direction`, `## Open questions`, `## Scope`, `## Origin`, and
  (after `/review-issue`) `## Plan`. Sections that do not apply are omitted, not
  padded.

The through-line is the **direction / open-questions split**: what has been
agreed lives in `## Direction`; undecided how-to lives in `## Open questions` and
waits for the spec. That split is what keeps an issue from drowning in
implementation detail.

---

## The routing decision (`## Plan`)

`/review-issue` owns the "agree the plan before implementing" gate and records it
as a `## Plan` section in the issue body:

```markdown
## Plan
- Spec: full spec + Codex review  |  fast-track (no spec)
- LoE: S | M | L
- Implementer: Codex | direct
```

- **Spec** picks the path. Full spec + Codex review for non-trivial work worth
  the review; fast-track for small, clear changes that would only be slowed by
  heavyweight spec machinery.
- **LoE** makes the rough size visible.
- **Implementer** is Codex (the usual route for non-trivial work) or direct
  in-session (fine for small fast-tracked changes).

The `## Plan` stays in the body permanently, including after the issue closes; it
is concise workflow state, not noise.

---

## The two paths

### Full-spec path

1. **`/write-spec`** turns the agreed direction into a spec at
   `issues/<num>-<label>-<slug>/spec.md` (folder convention in `docs/AGENTS.md`
   -> "Type Vocabulary & Naming"), then writes a **spec-review request** for
   Codex into the folder's `hand-off.md`. The spec records what was
   *decided*, standalone enough for a fresh agent to execute or audit without the
   originating session. At minimum it covers Goal / Context, Scope (in / out),
   Design (with any `docs/DECISIONS.md` supersession noted), Tests / acceptance
   criteria, and Deferred items; fuller specs also carry Implementation,
   Constraints (incl. the xenon gate), Docs, and Files. The full house template
   lives in the `/write-spec` skill.
2. **`/revise-spec`** reads Codex's review from `hand-off.md`, folds it into the
   spec (bumping the spec header note), and appends either a **re-review
   request** (only when the round produced material changes, to verify the fold
   landed) or an **implement request** once the spec is GO.
3. **Implementation** is done by the chosen implementer against the spec as the
   source of truth.
4. **`/review-implementation`** independently verifies and runs `/code-review`.
5. **`/close-issue`** lands it.

### Fast-track path

1. **`/fast-track`** cuts the branch and implements the change directly against
   the refined issue (the issue body carries enough to build from; there is no
   spec), generally 1-2 files. It meets the verification bar itself, since no
   `/review-implementation` follows, and records the `Branch:` pointer on the
   issue. If the change outgrows fast-track or turns out to need design, it
   escalates to `/write-spec`.
2. **`/close-issue`** lands it.

---

## The per-issue artifact folder

Every issue on the full-spec path gets a folder `issues/<num>-<label>-<slug>/`
holding its two artifacts:

- **`spec.md`** - the spec document, the source of truth for the change.
- **`hand-off.md`** - the append-only inter-agent log: requests from Claude,
  reviews and reports from Codex, newest entry last.

Rules:

- The folder is **committed on the feature branch** and **kept permanently**
  after close - it is the decision and review audit trail (squash-merge makes
  the churn free). Specs under the old scheme (dated flat files,
  through 2026-08) are content-frozen and live in `issues/legacy-specs/`
  (moved from `docs/specs/`, #248); the folder scheme applies from #206
  onward.
- The **GitHub issue body remains the state machine** (decisions, routing,
  pointers). `hand-off.md` is stage-level working notes between the agents, not
  a second authority.
- `hand-off.md` is **append-only, newest entry last**, one `##` heading per
  entry naming the entry type, author, and date, e.g.
  `## Spec-review request #1 (Claude, 2026-08-18)`. Standard entry types:
  spec-review request / spec review (with GO / NO-GO), implement request /
  implementation report, fix request / fix report. Never edit or delete an
  earlier entry.

## The Codex hand-off

Spec review and implementation are delegated to OpenAI Codex running
interactively in a separate terminal (`gpt-5.6-sol`), to spread usage across
quotas. The hand-off is **file-based**: the skill appends the request as a new
entry in the issue's `hand-off.md`, Matt kicks Codex with a one-liner ("issue
<n>" is enough - the root `AGENTS.md`, which Codex auto-reads, carries the
protocol), Codex acts on the latest entry and appends its result to the same
file, and Matt tells Claude the result is in. No content is copy-pasted in
either direction. Reviews are read-only; only the implement and fix requests
write code.

Each request has a **fixed frame** (a static header and footer, reproduced
verbatim every time) around a **dynamic middle** (the change-specific `<...>`
content). The fixed frame is the anti-drift mechanism: do not reword it per
change, only fill the middle. Keep the verification bar, the git/GH boundary, and
(for reviews) the GO / NO-GO verdict constant.

**Writing a request.** Append it to `hand-off.md` under its own entry heading;
the fixed-frame text is the entry body, with nothing else mixed in. After
writing, tell Matt the request is ready and give the exact one-line kick to type
into Codex.

### Spec-review request (read-only; ends in GO / NO-GO)

Header and footer verbatim; fill only the `<...>` middle.

```
Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: <spec path> (on branch <branch>, its first commit).
Scrutinize especially:
<the pointed, change-specific risks to check for this spec>

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs/AGENTS.md) and the relevant docs/layers/*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.
```

**Re-review** reuses this same template; the dynamic middle states that this is a
re-review to confirm review #k folded cleanly and names the items that changed. It
still ends in GO / NO-GO.

### Implement request (writes code; no verdict)

Header and footer verbatim; fill only the `<...>` middle.

```
Repo access assumed. The spec at <spec path> is the source of truth.
<any change-specific sequencing or emphasis for this implementation, or omit>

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
- Work on the existing branch <branch> (already created; the issue folder is its
  first commit). Commit your implementation there with a clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.
```

**Fix request** (from `/review-implementation`, when a substantial miss goes back
to Codex) reuses the implement frame; the dynamic middle names the specific gaps
to fix instead of an implementation emphasis.

---

## Definition of done + git/GH end-state per stage

| Stage | Done when | Git / GH end-state |
|-------|-----------|--------------------|
| `/open-issue` | Issue filed, house shape, one primary type label | New issue open; no branch |
| `/review-issue` | Body refined, label confirmed, `## Plan` recorded | Issue body updated in place; no branch |
| `/write-spec` | Spec written, spec-review request appended to `hand-off.md` | Claude cuts the branch off pushed `main`; the issue folder is its first commit |
| `/revise-spec` | Review folded, spec GO, implement request appended | Spec + hand-off log updated on the branch |
| implementation (full-spec) | Change built, verification bar met | Codex commits on the branch (no push / PR / merge) |
| `/review-implementation` (full-spec) | Suite green, e2e run done, `/code-review` clean or fixes applied | Branch ready to merge |
| `/fast-track` (fast-track) | Change built + verification bar met by Claude | Claude cuts the branch off pushed `main`; change committed; no push |
| `/close-issue` (both paths) | PR merged, main synced, issue closed | Squash-merged, branch deleted, local `main` == `origin/main`, issue closed |

Cross-cutting rules (commands in `docs/CHEATSHEET.md`):

- **Branch from pushed main.** Ensure local `main` == `origin/main` before
  cutting a branch, so nothing unrelated gets swept into the squash.
- **Prefix mirrors the label.** Branch / commit / PR prefix uses the issue's
  primary type token (a `chore` issue gets `chore/...`, `chore:`, not a different
  valid type). Vocabulary in `docs/AGENTS.md`.
- **CI precheck before push.** Run the full local gate set (ruff format, ruff
  check, mypy src/, pytest, xenon, pip-audit) before pushing; do not rely on CI
  to catch what the precheck would.
- **Issue-tracked work goes through a PR** (`Closes #N`), not a direct commit to
  `main`. Truly trivial, non-issue edits may go straight to main.
- **Push / PR / merge are outward steps** that wait for Matt's go.
- Close out: update touched `docs/layers/*.md`; for an architectural change,
  append an entry to the current `docs/decisions/YYYY-MM.md` shard and add its
  line to `docs/DECISIONS.md` (never silently edit old entries); refresh any
  guardrail the change touched.

### Branch ownership and the spec commit

Claude owns branch creation and teardown; Codex only writes code.

- **Claude creates the feature branch** off pushed `main`, with the **issue
  folder (`spec.md` + `hand-off.md`) as its first commit**. One branch / PR
  carries the spec, the hand-off log, and the implementation and closes the
  issue together, so the decision record and the code share one review surface.
  This settles the earlier inconsistency (some specs landed as separate
  kickoff commits, others were bundled into the implementation commit).
- **Codex implements on that branch and commits there.** It does not push, open a
  PR, merge, or touch `main`; the implement hand-off says so explicitly. Because
  Codex shares the local working tree, its branch commits are visible to Claude
  directly, so no push or PR is needed for review.
- **Claude takes it from there:** CI precheck, `/review-implementation`, then push
  -> PR (`Closes #N`) -> squash-merge -> delete branch -> sync `main`.

### One active git session per working tree

The shared working tree cuts both ways. Because a single working tree has one
`HEAD`, two sessions doing git in the same repo at once (for example, a Claude
session running a workflow skill while a Codex session, or a second Claude
session, commits or switches branches) collide: a `checkout` or `commit` from
either moves `HEAD` for both, so a commit can land on the wrong branch. Branching
does not protect against this; only sequencing does. Run one git-touching session
at a time per working tree; finish or pause one stream before starting another. A
change committed on the wrong branch is recoverable (cherry-pick it onto the
intended branch, `git branch -f` the other back), but avoid it by not overlapping.
