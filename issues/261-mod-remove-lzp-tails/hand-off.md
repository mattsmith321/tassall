# Hand-off log - #261 remove LZP chain tails from the engine backfill catalog

## Spec-review request #1 (Claude, 2026-08-29)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/261-mod-remove-lzp-tails/spec.md (on branch
mod/remove-lzp-tails, its first commit).
Scrutinize especially:
- The chain-edit table: verify against configs/backfills.ini that exactly 28
  entries carry LZP tails, that the 21 truncations and 7 deletions listed are
  complete and correct, and that no listed truncation drops a non-LZP segment.
- Hidden test coupling: confirm no test reads the real configs/backfills.ini
  and asserts chain shape or depth (the spec claims engine tests use inline
  strings and mocked registries for LZP; e.g. the source_override="PV" tests
  hydrate configs/tdm.ini through the real registry - check whether any of
  them asserts a backfill structure that the truncations would change).
- Hidden code coupling: confirm nothing under src/ special-cases the LZP
  string or assumes registry entries exist for the seven deleted tickers
  (BNDX, CWB, EFV, EMB, LQD, PFF, VT), and that riskfree.ini's TIINGO = BIL
  mapping (unsuppressed chain) resolves cleanly through the truncated
  BIL = BIL>FRED|DTB3.
- The backfills.ini header rewrite: the current header names
  docs/AssetBackfills.xlsx as source of truth; that workbook moved to the lab
  repo in the #70 inversion. Check the proposed replacement framing (engine
  catalog = frozen, engine-shipped sources only, deliberately diverged from
  the lab's workbook-backed catalog) is accurate and does not contradict
  CLAUDE.md or docs/layers/model-store.md.
- Acceptance criteria: the CLI run list (TDM, ADM, DS-Lazy, FA-Ultimate,
  HB-Permanent after clearing .tassall_cache/LZP and .tassall_cache/PV)
  claims to cover truncated chains, deleted entries, and surviving
  FRED|DTB3 / YF|GC=F segments - check the coverage claim and that
  status: excluded sections do run when named explicitly.
- House prose style in all new comment/header text: plain hyphens, no
  em-dashes.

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
