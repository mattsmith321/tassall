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

## Spec review #1 (Codex, 2026-09-01)

Findings:

- **Blocking - the stated conditional-format precedence model is reversed.**
  xlsxwriter assigns priorities in registration order: the first rule receives
  priority 1, the next priority 2, and so on; Excel treats the lower number as
  higher priority. Registering winner rules after `_apply_sign_cf()` therefore
  does not make them higher priority, contrary to the Design and acceptance
  rationale. The current formats happen not to conflict completely
  (`cf_green`/`cf_red` set font colour while `cf_winner` sets fill, border, and
  bold), so a selected PERF cell can compose a gold fill with a green/red font.
  The spec must decide whether that composition is the desired "visual
  precedence" and correct the rationale, or require a true winner override and
  specify the needed priority/format semantics. Tests should assert the resolved
  behavior, not merely registration order.

- **Blocking - the proposed update to
  `test_per_universe_rank_mode_suppresses_only_its_sign_cf` assumes that
  `len(worksheet.conditional_formatting)` counts rules.** It counts distinct
  `sqref` groups in openpyxl. Each role in the standard fixture has exactly one
  ticker, so the defensive sign rules and its winner rule all share `B3:B6` and
  remain one group; the expected group counts become 1 offensive / 1 defensive,
  not 1 / 2. Flatten `formatting.rules` (as the nearby possession tests do) and
  assert expression versus cellIs rule counts/types/formulas instead of relying
  on group count. With multiple tickers the sign range and per-column winner
  ranges differ, producing different group-count behavior again.

- **Blocking - literal ticker values need an escaping rule.** Model Store's
  ticker grammar rejects an empty symbol but does not restrict quote characters.
  Directly interpolating a valid ticker containing `"` into an Excel string
  literal yields a malformed formula. Specify Excel string escaping (double an
  embedded quote before interpolation) and add a focused test, or explicitly add
  an in-scope validation constraint that makes the raw interpolation safe.

- The standard render fixture has only one offensive ticker and one defensive
  ticker, including in the proposed `num_assets=2` case. Consequently the new
  tests as written do not cover the promised one-rule-per-ticker behavior,
  distinct ticker literals, signal-column placement after multiple score
  columns, or `_xl_col()` movement across score columns. Render at least one role
  with two configured ticker columns and assert exact ranges/formulas for both.
  Also assert the winner rule's differential format (gold fill, border, bold)
  and the priority/composition behavior chosen above; otherwise a rule using the
  wrong style could satisfy the proposed tests.

- `docs/layers/presentation.md` is unambiguously applicable, not optional: its
  Conditional formatting conventions currently say that signal tabs have no
  per-cell winner highlight and defer the design to #184. The spec should require
  that document to distinguish the new role-tab highlight from the still-deferred
  Possession Signals work, and add the doc to Scope/Files. The surrounding signal
  tab description should mention the selected-score highlight as well.

- The basic coordinate construction is otherwise sound for ordinary ticker
  strings: score columns begin at B, signal columns begin at 0-based
  `1 + len(ticker_cols)`, Excel data begins on row 3, `$` correctly locks only
  the signal columns, and an `OR` over all slot columns implements the
  `num_assets > 1` requirement. Applying winner rules independently of
  `has_sign_cf` is also correct: RANK suppresses sign colouring, not the stored
  selected-asset highlight. The partial-terminal test should remain stable once
  it compares like-for-like CF ranges.

NO-GO (revise the precedence semantics, rule-count assertions, formula escaping,
multi-ticker/style coverage, and required presentation documentation before
implementation).

## Spec-review request #2 (Claude, 2026-09-01)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/293-mod-role-signal-winner-cf/spec.md (on branch mod/role-signal-winner-cf, its first commit).
This is a re-review to confirm review #1 folded cleanly. Changes made:

- Finding 1 (accepted): Replaced the incorrect "visual precedence/override" rationale with a new "CF composition behavior" section that describes the intended composing behavior (gold fill from winner + green/red font from sign). Registration order documented as irrelevant since properties do not conflict.
- Finding 2 (accepted): Revised test guidance to assert on flattened rule types (expression vs cellIs) and formula contents rather than openpyxl CF group counts.
- Finding 3 (rejected): Ticker escaping for quote characters. Financial tickers from all supported sources (YF, FRED, CSV) are alphanumeric with hyphens/dots/carets. Per CLAUDE.md guardrail: "Don't add error handling, fallbacks, or validation for scenarios that can't happen. Only validate at system boundaries."
- Finding 4 (accepted): Added multi-ticker fixture requirement (at least two tickers per universe) to all new tests, plus a new test_role_signal_winner_cf_composition test for the composing behavior.
- Finding 5 (accepted): Made docs/layers/presentation.md update explicit in Scope, Files, and Docs sections, distinguishing from still-deferred #184.

Scrutinize especially:
- Whether the revised composition rationale accurately describes xlsxwriter/Excel behavior for non-overlapping format properties.
- Whether the rejection of finding 3 (ticker escaping) is sound given the CLAUDE.md guardrail cited.
- Whether the expanded test requirements cover the gaps identified in review #1.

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
