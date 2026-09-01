## Spec-review request #1 (Claude, 2026-09-01)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/293-mod-role-signal-winner-cf/spec.md (on branch mod/role-signal-winner-cf, its first commit).
Scrutinize especially:
- Whether the CF formula construction (literal ticker name, $ column lock, row auto-adjust) will produce correct xlsxwriter output for both num_assets=1 and num_assets>1 paths.
- Whether the CF layering order (winner after sign CF) is correct for xlsxwriter's registration-order precedence model.
- Whether the test count updates for test_per_universe_rank_mode_suppresses_only_its_sign_cf are accurate given the test fixture's ticker count per universe.
- Whether the unconditional application of winner CF (not gated on has_sign_cf) is correct - i.e., RANK-weighted tabs should still highlight the selected asset.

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
