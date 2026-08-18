# AGENTS.md - Repo Entry Point

Read `docs/AGENTS.md` for the development workflow, build status, guardrails,
and testing conventions, and `CLAUDE.md` for the always-in-context essentials.
This root file exists so an agent kicked with nothing but an issue number knows
where to look. The end-to-end pipeline lives in `docs/WORKFLOW.md`.

## Per-issue artifacts

Each issue being worked on has a folder `issues/<num>-<label>-<slug>/`:

- `spec.md` - the spec document, the source of truth for the change
- `hand-off.md` - the inter-agent hand-off log (append-only, newest entry last)

## Hand-off protocol

When you are kicked with an issue number (for example, "issue 206"):

1. Find its folder under `issues/` (it starts with the number) and confirm the
   working tree is on the branch the request names.
2. Read `hand-off.md`. The LAST `##` entry is the active request; earlier
   entries are history. Read `spec.md` when the request refers to it.
3. Act on the request exactly as written. It carries the scope, the
   verification bar, and the git boundary for that piece of work.
4. Append your result to `hand-off.md` as a new `##` entry at the end:
   findings plus a GO / NO-GO verdict for a review; what changed plus
   test / gate results for an implementation. Never edit or delete earlier
   entries.

Boundaries (also restated inside each request):

- **Reviews are read-only.** Modify no file except appending your entry to
  `hand-off.md`.
- **Implementation requests** write code and commit on the named branch, but
  never push, open or update a PR, merge, or touch `main`. Claude owns all
  outward git / GH steps.
