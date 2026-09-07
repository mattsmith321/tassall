# Scalar unwrap for flat int Model fields in --sweep (#244)

**Type:** fix - `--sweep "num_assets={1,2,3}"` crashes; generalize the sweep
scalar unwrap to flat int-typed Model fields and fail fast for non-int flat
fields reached by the numeric glob grammar
**Files:** `src/tassall/presentation/cli.py`,
`tests/presentation/test_cli_sweep.py`, `docs/layers/presentation.md`,
`docs/USAGE.md`
**Branch:** fix/num-assets-sweep  (this PR closes #244)
**Status:** GO v2 (review #1 folded; approved for implementation)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

Sweeping `num_assets` fails while setting it works:

    tassall mjs-blend --sweep "num_assets={1,2,3}"
    -> 'list' object cannot be interpreted as an integer

    tassall mjs-blend --set "num_assets=2"    # works

Root cause (verified against current code): the generic integer-glob sweep
grammar (`_parse_numeric_sweep`, cli.py) produces each cross-product
combination value as a single-element list (e.g. `[2]`).
`_sweep_override_and_label` unwraps that list to a scalar only via
`_scalar_projection_override`, whose predicate is
`TAA_OVERRIDE_TYPES.get(param) is int` - true only for
`possession_breadth_threshold` today. `num_assets` is a flat int field on the
`Model` dataclass (contracts.py:505), so the list `[2]` is stored verbatim in
`RunSpec.overrides`, lands on the int field via `dataclasses.replace` in the
Orchestrator's flat-override path, and crashes downstream at first integer
use. `--set` works because `_coerce_value` coerces per resolved Model field
type via `_model_field_types()`.

Deliverable: `--sweep "num_assets={1,2,3}"` expands into per-value scalar
variants labeled `num_assets=1` / `num_assets=2` / `num_assets=3`, exactly as
`possession_breadth_threshold` sweeps do; and any flat Model field that is
NOT int-typed now fails fast at parse time with a clear "not sweepable"
message instead of an opaque glob error or a downstream list crash.

## Scope

In scope:
- Generalizing the sweep scalar unwrap to flat int-typed Model dataclass
  fields, keyed by resolved field type (no hardcoded `num_assets` special
  case).
- A parse-time rejection for known flat Model fields reached by the generic
  numeric glob grammar whose resolved scalar type is not int (satisfies the
  issue's "or fails fast with a clear message" clause; covers
  `start_balance`, `trading_frequency`, etc.).
- Tests through `_parse_sweep_arg` / `_expand_sweeps`, plus one real-CLI
  acceptance run.
- Doc updates: the presentation.md sentence that documents the current
  limitation, and a USAGE.md sweep-grammar line + example.

Out of scope:
- Float-field sweep EXPANSION (`start_balance`): decided at spec time - the
  glob grammar is integer-only and no float field is worth sweeping (balance
  scales linearly); float fields get the clear rejection, not expansion.
- Every special sweep grammar dispatched before the numeric path
  (`_parse_special_sweep`: ticker fields, `source`, `possession_mode`,
  `trade_execution`, weighting aliases, weight aliases, LBP length syntax,
  `portfolio_weights`) - behavior unchanged.
- The multi-asset results-workbook rendering defects (#298) and the Trades
  gate (#299).

## Design

All changes live in `src/tassall/presentation/cli.py`. Presentation-layer
only; `RunSpec.overrides` for `num_assets` becomes a scalar int, which is the
exact shape the Orchestrator's flat-override path already consumes from
`--set` (proven path; no Orchestrator change).

### D1. Int-typed-field predicate

Add a small helper (name suggestion: `_is_scalar_int_sweep_field`) that
returns True when the sweep param targets a scalar int:

- `TAA_OVERRIDE_TYPES.get(param) is int` (current behavior, preserved), OR
- `param` is a key of `_model_field_types()` (the cached
  `typing.get_type_hints(Model)` dict - REQUIRED because contracts.py uses
  `from __future__ import annotations`, so `dataclasses.fields(...).type` is
  the string `"int"`, not the type) whose `_unwrap_optional(...)` base hint
  `is int`.

Notes verified against current code:
- Exact `is int` excludes `bool` (`open_run`): `get_type_hints` yields
  `bool`, and `bool is int` is False. No isinstance checks (bool is an int
  subclass).
- The only int-typed flat Model fields are `num_assets` and `warmup_days`
  (enumeration done at spec time). `warmup_days` unwraps at parse time but
  keeps its existing rejection in the Orchestrator's `_partition_overrides`
  ("Derived Model field 'warmup_days' cannot be overridden"); the unwrap
  must not bypass it (it cannot - rejection keys on the override name).

### D2. Generalized unwrap

`_scalar_projection_override` replaces its first-line predicate
(`TAA_OVERRIDE_TYPES.get(param) is not int`) with the D1 helper. Everything
else in the function stays verbatim: the `len(value) != 1` guard (which
already produces the clear "scalar and requires exactly one value per
combination" error for multi-glob sweeps like `num_assets=[1-2] [3-4]`) and
the `f"{param}={scalar}"` label.

`_sweep_override_and_label` is untouched - it already calls
`_scalar_projection_override` first, so the generalized predicate is the
whole unwrap change.

### D3. Parse-time rejection for non-int flat fields

In `_parse_sweep_arg`, after `_parse_special_sweep` returns None and before
`_parse_numeric_sweep` runs: if `param` is a key of `_model_field_types()`
and the D1 predicate is False, raise
`ValueError(f"--sweep {param!r} is not sweepable via the numeric glob "
"grammar; use --set for a single value.")` (exact wording may be polished at
implementation; it must name the param and point to `--set`).

Verified blast radius:
- Every param with a working sweep grammar is dispatched inside
  `_parse_special_sweep` BEFORE this point (`_TICKER_LIST_FIELD_NAMES`,
  `_TICKER_SINGLE_FIELD_NAMES`, `portfolio_weights`, weight aliases,
  `_SCALAR_ENUM_FIELDS` = source/possession_mode/trade_execution/weighting
  aliases, LBP length syntax). None of them can reach the gate.
- LBP alias keys (`lbp_lengths` etc.) and `possession_breadth_threshold` are
  NOT Model field names, so the `_model_field_types()` membership test never
  fires for them; their numeric-grammar behavior is unchanged.
- Fields newly caught by the gate previously either died on an opaque
  `Unrecognised sweep glob token` error (string values, e.g.
  `trading_frequency={ME,W}`) or expanded into a latent downstream list
  crash (`start_balance={10000,20000}`). No currently-working invocation
  changes behavior.
- Unknown param names (not Model fields, not aliases) keep today's contract:
  they pass parse and are rejected by the Orchestrator's
  `_partition_overrides` unknown-field error. The gate must not add its own
  unknown-field rejection.
- Known cosmetic imperfection, accepted: for `name` the message says "use
  --set", and `--set name=` is itself rejected (#280 identity rule). The
  second error is correct and clear; do not special-case.

### No decision-log entry

This is a defect fix; the presentation.md line being rewritten ("no generic
scalar-integer unwrapping is performed") documented the limitation, not an
ADR. No `docs/decisions/` entry. (Codex: challenge this if you disagree.)

## Implementation

Single tier, one commit is fine:
1. D1 helper + D2 predicate swap + D3 gate in cli.py.
2. Tests (below).
3. Doc edits (below).

## Tests

All in `tests/presentation/test_cli_sweep.py` unless noted; follow the
file's existing conventions (docstring style, helper reuse).

1. `num_assets={1,2,3}` through `_expand_sweeps`: exactly 3 RunSpecs;
   `overrides["num_assets"]` is the scalar int 1/2/3 (assert
   `type(...) is int`, guarding against both list wrap and bool); variants
   are `num_assets=1` / `num_assets=2` / `num_assets=3`.
2. Range-glob form `num_assets=[1-3]`: same three scalar variants.
   NOTE (review #1): the existing
   `test_num_assets_sweep_keeps_legacy_list_shape` pins the list-shaped
   behavior this fix removes - rewrite/replace it as part of cases 1-2; do
   not leave a contradictory regression test in place.
3. Cross-parameter product: `num_assets={1,2}` plus an `lbp_lengths` sweep
   -> product count; each spec carries a scalar `num_assets` and the length
   override unchanged.
4. Multi-glob rejection: `num_assets=[1-2] [3-4]` raises the existing
   "requires exactly one value per combination" ValueError.
5. Non-int flat-field rejection (float): `start_balance={10000,20000}`
   raises the new not-sweepable ValueError at parse time.
6. Non-int flat-field rejection (str): `trading_frequency={ME,W}` raises
   the same error (this asserts the gate outranks the old
   "Unrecognised sweep glob token" failure mode).
7. Non-int flat-field rejection (bool): `open_run={0,1}` raises the same
   error (review #1: pins the exact-`is int` bool exclusion against a
   future predicate regression).
8. Regression: `possession_breadth_threshold={1,2}` still expands to scalar
   ints (extend/confirm the existing test rather than duplicating it).
9. `warmup_days` guard (REQUIRED - review #1 verified this coverage is
   absent): expansion of `warmup_days={1,2}` succeeds at parse (int-typed)
   and the resulting scalar override still raises the Orchestrator's
   derived-field error through `_partition_overrides`. The existing
   `test_explicit_warmup_days_override_rejected` covers direct scalar and
   mixed overrides only, not the sweep-expansion-to-Orchestrator join; add
   the join test.
10. `--set` path untouched: no `_coerce_value` changes; existing suite
    covers.

Acceptance (real CLI, engine root):
- `tassall TDM --sweep "num_assets={1,2}"` completes both variants and the
  batch summary lists `num_assets=1` and `num_assets=2` rows.
- Control: `tassall TDM --set "num_assets=2"` output is field-identical to
  the `num_assets=2` sweep variant (same overrides reaching the model).

## Constraints

- xenon complexity gate: max-absolute B, CC <= 10 for every touched function
  (`_parse_sweep_arg` gains a call; keep the gate logic in its own helper if
  it threatens the budget).
- No new dataclasses (contracts.py untouched).
- Plain hyphens in all prose/messages, no em-dashes.
- Full local CI gate set before hand-back (`docs/AGENTS.md`).

## Docs

- `docs/layers/presentation.md` (~line 508-509): replace "Other Model
  integer fields retain their legacy list-shaped sweep behavior; no generic
  scalar-integer unwrapping is performed." with a sentence stating the new
  contract: flat int-typed Model fields (num_assets) sweep via the numeric
  glob grammar and store scalar ints; non-int flat Model fields are rejected
  at parse time with a not-sweepable error pointing at `--set`.
- `docs/USAGE.md` "Parameter Sweeps" section: add
  `tassall TDM --sweep "num_assets={1,2,3}"` to the examples block and a
  one-line note on the flat-int rule / non-int rejection.
- cli.py `--sweep` help epilog: add the `num_assets={1,2,3}` example line
  alongside the existing ones.
- No decision-log entry (see Design).

## Files

- `src/tassall/presentation/cli.py` - D1 helper, D2 predicate swap, D3 gate,
  help-epilog example.
- `tests/presentation/test_cli_sweep.py` - cases 1-7 (8 if absent).
- `docs/layers/presentation.md` - contract sentence rewrite.
- `docs/USAGE.md` - example + note.

## Deferred

- Float-field sweep expansion (`start_balance`) - rejected as pointless;
  revisit only with a real use case.
- Any orchestrator-side type validation of flat overrides (out of scope;
  `--set` parity is the contract).
- Multi-asset workbook rendering (#298) and the Trades gate (#299).
