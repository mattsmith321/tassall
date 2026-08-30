# Constrain model names at Model Store load (#280)

**Type:** mod - load-time validation of model INI section names
**Files:** `src/tassall/model_store/model_store.py`, `src/tassall/orchestrator.py`, `tests/model_store/test_model_store.py`, orchestrator override tests, `docs/layers/model-store.md`, `docs/MODEL-CONFIG.md`
**Branch:** mod/model-name-constraints  (this PR closes #280)
**Status:** GO v4 (approved for implementation; review #3 GO, editorial fix folded)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

Model names are free-form INI section names with no validation at load. The
#277 code review demonstrated that the Excel presentation layer cannot fully
protect itself from pathological names:

- Worksheet `write()` dispatches a leading-`=` string (e.g. from `[=GEM]`) and
  a `{=...}`-wrapped string (e.g. from `[{=GEM}]`) as formulas on the #277
  identity surfaces (Performance Summary, Parameters, Metrics header cells,
  Trades heading), producing `#NAME?` cells or a repair-prompt workbook.
- Chart series names and prefixed chart titles route through
  `Chart._process_names()`, which treats any name matching
  `^=?[^!]+!\$?[A-Z]+\$?\d+` (e.g. `[GEM!A1]`; the regex is not end-anchored)
  as a formula. Chart names have no string-only API, so there is no complete
  presentation-side fix.
- configparser preserves whitespace inside the brackets, so `[ GEM ]` loads as
  model name `" GEM "`. The Excel table-header path (`_safe_table_columns`)
  trims whitespace while chart titles would not, so one model would silently
  render under two different names.

Reject these names once at the Model Store load boundary instead of hardening
every display surface downstream, and close the post-hydration bypass by
making `name` a non-overridable identity field. Presentation keeps its
existing graceful fallbacks (the #277 header dedup stays as defense in depth);
this change prevents the inputs, it does not replace that hardening.

Precedent: #245 already validates MODEL constituent names at this boundary
(`_validate_reference_names` / `_is_safe_excel_name`, raising `ModelError`).

## Scope

In scope:
- Load-time validation of the model section name: reject leading/trailing
  whitespace and the three xlsxwriter formula-dispatch forms (see Design).
  Hard `ModelError`, no warning mode.
- Make `Model.name` non-overridable: explicit `ValueError` in
  `_partition_overrides` (same pattern as `open_run` and `warmup_days`),
  reached by the `--set` route.
- Tests for the rejection cases, the pass-through case, and the override
  rejection.
- Doc updates (see Docs).

Out of scope:
- Any further presentation-side hardening for pathological names (explicitly
  declined in the #277 review).
- A ticker-collision rule (model name == its own ticker). Every `assets.ini`
  entry is an ASSET model whose section name is its ticker, by design; this is
  the catalog's dominant pattern, not a pathology.
- Worksheet-name rules for the model's own name (31-char cap, `[]:*?/\`,
  reserved `History`). The model name never becomes a worksheet name: results
  tabs are fixed constants plus per-asset tabs named by ticker.
- URL-shaped names. Worksheet `write()` auto-dispatches recognized URL
  prefixes as hyperlinks, not formulas - a softer failure class than the
  repair-prompt/wrong-cell class driving this change (review #1 concurred).
- Any broader character blacklist beyond the formula-dispatch principle below.
- CLI sweep-parser changes. A string `name` sweep (e.g.
  `--sweep "name={=GEM,GEM}"`) already fails at parse time today - `name` is
  not a sweepable string field, so `_parse_numeric_sweep()` raises a
  `ValueError` before any `RunSpec`, model load, or `_partition_overrides()`
  exists. That pre-existing rejection is retained unchanged (owner decision,
  review #2): the operation is refused either way, so upgrading its error
  message is not worth adding `cli.py` to scope. Defense in depth stands
  regardless - if the parser ever admitted a `name` sweep, the partition
  guard would still reject it.

## Design

Owner-approved decisions (issue #280 review 2026-08-29/30; review #1
adjudication 2026-08-30):

1. **Constraint principle** - reject any name xlsxwriter would dispatch as a
   formula on the workbook's display surfaces, plus surrounding whitespace.
   Concretely, four rules:
   - the name must equal its own `.strip()` (no leading/trailing whitespace;
     also catches a whitespace-only name);
   - the name must not start with `=` (worksheet `write()` formula dispatch);
   - the name must not start with `{=` and end with `}` (worksheet `write()`
     array-formula dispatch);
   - the name must not match `^=?[^!]+!\$?[A-Z]+\$?\d+` (chart
     `_process_names()` formula dispatch; mirror the regex verbatim,
     deliberately not end-anchored, matching xlsxwriter 3.2.9).
   Nothing else without a demonstrated failure.
2. **Enforcement** - hard `ModelError` raised at load, before any fetch or
   compute. Blast radius verified zero: section-name sweeps of the engine and
   lab catalogs (38 INI files, review #1 re-verified) found no offending
   names, including no `{=...}` or cell-reference-shaped names.
3. **Placement** - a `_validate_model_name(model_name)` guard called as the
   first statement inside `_hydrate`'s `try` block
   (`src/tassall/model_store/model_store.py`). Every production section
   hydration funnels through `_hydrate`: `load()`/`load_section()`, ordinary
   and batch CLI execution, sweep EV preflight, verify targets that have a
   baseline, and recursive `MODEL|Section` constituent loads (the constituent
   `ModelError` is re-raised unchanged). The only production `Model(...)`
   construction is inside `_hydrate`. Deliberate non-coverage: dry-run and
   target resolution do not load models, and `raw_verify_values()` reads
   metadata without hydration, so `--verify` can skip a no-baseline bad
   section without validating its name. Docs and acceptance wording must not
   imply validation at resolution or raw-metadata scan time.
4. **`name` is a non-overridable identity field** - `_partition_overrides`
   (`src/tassall/orchestrator.py`) rejects `name` wherever it appears in the
   override dict with an explicit `ValueError`, the same pattern as `open_run`
   and `warmup_days`. In practice the `--set` route (`--set name==GEM` parses
   fine) is what reaches this guard; a string `--sweep name=...` dies earlier
   in the CLI sweep parser (see Scope) and keeps that existing rejection.
   Rationale: overriding the model's identity has no legitimate use (sweep
   combinations get `RunSpec.variant` labels; ambiguous bare names get
   `RunSpec.display_name`), and allowing it would bypass the load-time gate
   via `dataclasses.replace(model, name=...)`. This keeps name validation
   single-sited in Model Store.
5. **Relationship to #245** - a small parallel check, not a merge with
   `_is_safe_excel_name`. The rule sets barely overlap (worksheet rules do not
   apply to the model's own name) and evolve for different reasons.
6. **Error wording** - house `Model '<name>': ...` prefix, one message per
   rule, whitespace checked first (so `' =GEM'` reports the whitespace
   violation):
   - `Model ' GEM ': model name must not have leading or trailing whitespace`
   - `Model '=GEM': model name must not start with '=' (Excel treats it as a formula)`
   - `Model '{=GEM}': model name must not be wrapped as '{=...}' (Excel treats it as an array formula)`
   - `Model 'GEM!A1': model name must not look like a cell reference such as 'GEM!A1' (Excel charts treat it as a formula)`

   Override rejection (ValueError, matching the neighboring wording):
   - `Model field 'name' is the model's identity and cannot be overridden; rename the INI section instead.`

## Implementation

Single commit; no tiers.

1. Add a module-level compiled pattern and the validator to `ModelStore`:

   ```python
   _CHART_FORMULA_NAME = re.compile(r"^=?[^!]+!\$?[A-Z]+\$?\d+")

   @staticmethod
   def _validate_model_name(model_name: str) -> None:
       """Reject section names Excel display surfaces cannot render safely."""
       if model_name != model_name.strip():
           raise ModelError(
               f"Model '{model_name}': model name must not have leading "
               "or trailing whitespace"
           )
       if model_name.startswith("="):
           raise ModelError(
               f"Model '{model_name}': model name must not start with '=' "
               "(Excel treats it as a formula)"
           )
       if model_name.startswith("{=") and model_name.endswith("}"):
           raise ModelError(
               f"Model '{model_name}': model name must not be wrapped as "
               "'{=...}' (Excel treats it as an array formula)"
           )
       if _CHART_FORMULA_NAME.match(model_name):
           raise ModelError(
               f"Model '{model_name}': model name must not look like a cell "
               "reference such as 'GEM!A1' (Excel charts treat it as a formula)"
           )
   ```

2. Call it as the first statement inside the `try` block of `_hydrate`, before
   the `description` require.

3. In `_partition_overrides`, extend the non-overridable set to
   `{"open_run", "warmup_days", "name"}` (so `name` also drops out of the
   `valid_fields` error listing) and add the explicit check alongside the
   `open_run` / `warmup_days` ones, raising the `ValueError` worded in Design
   item 6.

## Tests

Extend `tests/model_store/test_model_store.py` alongside the #245
reference-name tests (`test_reference_name_collisions_and_excel_safety` is the
shape to mirror), plus the orchestrator override tests for the `name` guard.
INI fixtures via `tmp_path`, per the file's existing conventions.

Load-route pinning (review #1 finding 5): `resolve()` strips bare targets and
the section half of `file.ini:SECTION`, so whitespace-named sections cannot be
selected through either spelling - they would fail resolution before
`_hydrate`. The whitespace rejection cases must therefore call
`load_section()` directly with the exact stored name, and at least one case
must go through file expansion (the `file.ini` target form), which preserves
parser-returned section names and pins the claimed batch-expansion path.

Rejection cases (each asserts the rule's specific message; `ModelError` unless
noted):
1. `[=GEM]` - leading `=` (any load route).
2. `[{=GEM}]` - array-formula wrap.
3. `[GEM!A1]` - chart cell-reference form.
4. `[ GEM]` - leading space, via `load_section()` with the exact stored name.
5. `[GEM ]` - trailing space, via file expansion (`file.ini` target through
   `resolve()` + `load_section()`), pinning the batch path.
6. `[  ]` (whitespace-only section name) - caught by the whitespace rule, via
   `load_section()`.
7. Constituent path: a PORTFOLIO whose `tickers` includes
   `MODEL|<bad-section>` where the referenced section has a leading-`=` name;
   loading the composite fails with the same `ModelError`.
8. Override guard: a `--set`-style override dict `{"name": "=GEM"}` rejected
   by `_partition_overrides` with the identity `ValueError` - pinning the
   deliberate rejection, not post-override validation. No CLI sweep test: the
   parser-level rejection of string `name` sweeps is pre-existing behavior,
   out of scope (Scope / Design item 4).

Pass-through cases:
9. A normally named section (e.g. `[GEM]`) still loads to a hydrated `Model`.
10. Near-miss names that an over-broad blacklist would wrongly reject each
    load to a hydrated `Model`, pinning the exact dispatch conditions:
    - `[GEM!note]` - embedded `!` but no trailing cell reference;
    - `[GEM!a1]` - lowercase cell-ref shape, pinning the deliberately
      case-sensitive regex;
    - `[{=GEM} suffix]` - starts with `{=` but does not end with `}`, so it
      is not array-formula-wrapped.

Acceptance criteria:
- All cases pass; full suite stays green (both catalogs contain no offending
  names, so no fixture or example config needs changing).
- `tassall TDM` (or any example model) still runs end to end.
- No claim - in code comments, docs, or messages - that validation happens at
  resolution or raw-metadata scan time (Design item 3).

## Constraints

- Hard rules in CLAUDE.md apply. The Model Store change stays inside its
  layer; the orchestrator change touches only the existing override-partition
  guard, no new cross-layer reach.
- xenon complexity gate: max-absolute B, cyclomatic complexity <= 10. The
  validator is a flat guard chain (CC ~5); keep it a standalone helper so
  `_hydrate` gains no complexity.
- Plain hyphens in new prose and messages, no em-dashes.

## Docs

Update in the implementation commit:
- `docs/layers/model-store.md` - add the model-name rules to the validation
  material (near the #245 reference-name validation), including the
  formula-dispatch principle and the non-overridable `name` note. Respect the
  Design item 3 wording boundary (load-time gate, not resolution-time).
- `docs/MODEL-CONFIG.md` - short "section name rules" note where model
  sections are introduced (the constituent-name note around line 152-158 is
  the neighborhood).

At close (Claude's housekeeping, not Codex):
- Decision-log entry in `docs/decisions/2026-08.md` plus its
  `docs/DECISIONS.md` index line (new load-boundary contract on model names +
  `name` becoming non-overridable).

## Files

- `src/tassall/model_store/model_store.py` - `_CHART_FORMULA_NAME`,
  `_validate_model_name`, call in `_hydrate`.
- `src/tassall/orchestrator.py` - `name` in the non-overridable set +
  explicit guard in `_partition_overrides`.
- `tests/model_store/test_model_store.py` - cases 1-7, 9-10 above.
- Orchestrator override tests (existing file for `_partition_overrides`
  partition overrides) - case 8.
- `docs/layers/model-store.md`, `docs/MODEL-CONFIG.md` - doc notes.

## Deferred

- Tightening the constraint set further (URL-shaped names, other character
  classes) - only on a demonstrated failure of the same hard-failure class.
- Presentation-side changes of any kind.
