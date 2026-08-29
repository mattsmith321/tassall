---
name: review-implementation
description: >
  Independently verify and review a full-spec-path implementation on its feature
  branch: run the full suite, a real CLI run for any runtime surface, and the
  local CI gate set; review the branch diff; then own the fork - apply small
  contained fixes directly, or hand a substantial miss back to Codex - leaving
  the branch ready to merge. Use when Codex reports a spec implementation done and
  it needs checking before close. (The fast-track path uses /fast-track, which
  self-verifies.)
---

# review-implementation

The full-spec path's verification stage, after Codex implements the spec and
before `/close-issue`. It independently confirms the change is correct and
complete, reviews it, and owns the ready-vs-fix fork. The fast-track path does
not pass through here; `/fast-track` self-verifies. See `docs/WORKFLOW.md` for
how this stage sits in the pipeline.

State-machine note: read the issue for the `Branch:` and `Folder:` pointers
(the spec is `issues/<folder>/spec.md`; Codex's implementation report is the
latest entry in `issues/<folder>/hand-off.md`). The branch is the artifact under
review; leave it ready to merge for `/close-issue`.

## Guardrails

- **Verify independently.** Do not trust the implementer's "done" report; run the
  suite and, for any runtime surface, a real CLI run yourself. Codex reporting
  green is a claim to check, not verification.
- **Small fixes direct; substantial rework back to Codex.** Apply only small,
  contained fixes in-session. If the implementation broadly misses the spec or
  the agreed direction, do not hand-patch it: produce a fix hand-off for Codex.
- **Claude owns git.** Commit any fixes on the branch, do not push. Push / PR /
  merge belong to `/close-issue`.
- **Review against the spec.** The full-spec path always has a spec; review the
  change against it and the issue's `## Direction`.

## Step 1: Locate the branch and the change

```bash
cd /c/Users/matts/Projects/tassall
gh issue view <n> --json body -q '.body'     # find Branch: and Folder:
git checkout <branch>
git log --oneline main..HEAD                  # the implementation commits
git diff --stat main...HEAD                    # what changed
```

Confirm the implementation is actually present on the branch before reviewing.

## Step 2: Independent verification

Run the verification bar (`docs/WORKFLOW.md`) and record pass/fail honestly:

```bash
python -m pytest tests/                        # full suite must be green
```

- For a change with a **runtime surface**, do a real CLI run (e.g.
  `tassall TDM --excel-results` or the relevant target), not just unit tests.
- Run the local **CI gate set** (the precheck), all clean before this stage can
  pass: `ruff format .`, `ruff check .`, `mypy src/`, `pytest`, `xenon`
  (max-absolute B, cyclomatic complexity <= 10), `pip-audit`.

## Step 3: Review the diff

Review `main...HEAD` for correctness, spec/direction adherence, simplification
opportunities, guardrail and layer-boundary conflicts, and test coverage. Verify
the **spec-required doc updates landed** (the spec's Docs section; the touched
`docs/layers/*.md`) - a missing spec'd doc update is a fix here. The final
decision-log addendum (shard entry + `docs/DECISIONS.md` index line) and
guardrail refresh belong to `/close-issue`.

Note: `/code-review` is user-invoked and cannot be launched from inside a skill.
Do a thorough manual review of the branch diff here, and suggest the user run
`/code-review` (or `/code-review ultra`) for the heavier multi-agent pass when the
change warrants it.

## Step 4: Own the fork

- **All-clear** - suite green, gates clean, review clean: the branch is ready to
  merge. Go to Step 5.
- **Small, contained fixes** - apply them directly, commit on the branch, re-run
  the affected checks, then Step 5.

  ```bash
  git add <files>
  git commit -m "<token>: <fix> (#<n>)

  Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
  ```

- **Substantial miss** - the change broadly diverges from the spec/direction:
  append a **fix request** to `issues/<folder>/hand-off.md` using the implement
  frame in `docs/WORKFLOW.md` -> "The Codex hand-off" (header/footer verbatim;
  the `<...>` middle names the specific gaps to fix), heading
  `## Fix request #k (Claude, YYYY-MM-DD)`, commit it on the branch, and give
  the user the one-line Codex kick (`issue <n>`). Re-review when the fix report
  is in. Do not hand-patch large gaps.

## Step 5: Hand off

Report the verification results and the fork outcome, then state the next step:
`/close-issue <n>` once the branch is ready to merge. Do not start it
automatically; push / PR / merge are `/close-issue`'s job.
