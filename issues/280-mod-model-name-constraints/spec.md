# Constrain model names at Model Store load (#280)

**Type:** mod - load-time validation of model INI section names
**Files:** `src/tassall/model_store/model_store.py`, `tests/model_store/test_model_store.py`, `docs/layers/model-store.md`, `docs/MODEL-CONFIG.md`
**Branch:** mod/model-name-constraints  (this PR closes #280)
**Status:** draft v1 (pre-Codex-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

Model names are free-form INI section names with no validation at load. The
#277 code review demonstrated that the Excel presentation layer cannot fully
protect itself from pathological names:

- A name with a leading `=` (e.g. `[=GEM]`) is dispatched by xlsxwriter as a
  formula on the #277 identity surfaces (Metrics header cells, Trades heading,
  chart titles, series names), producing `#NAME?` cells or a repair-prompt
  workbook. Chart titles and series names have no string-only API, so there is
  no complete presentation-side fix.
- configparser preserves whitespace inside the brackets, so `[ GEM ]` loads as
  model name `" GEM "`. The Excel table-header path (`_safe_table_columns`)
  trims whitespace while chart titles would not, so one model would silently
  render under two different names.

Reject these names once at the Model Store load boundary instead of hardening
every display surface downstream. Presentation keeps its existing graceful
fallbacks (the #277 header dedup stays as defense in depth); this change
prevents the inputs, it does not replace that hardening.

Precedent: #245 already validates MODEL constituent names at this boundary
(`_validate_reference_names` / `_is_safe_excel_name`, raising `ModelError`).

## Scope

In scope:
- Load-time validation of the model section name: reject a leading `=` and
  reject leading/trailing whitespace. Hard `ModelError`, no warning mode.
- Tests for the rejection cases and the pass-through case.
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
- Any broader character blacklist. The constraint set is deliberately minimal
  and can tighten later if a new failure is demonstrated.

## Design

Owner-approved decisions (issue #280 review, 2026-08-29/30):

1. **Constraint set** - exactly two rules:
   - the name must not start with `=` (Excel formula dispatch, the
     demonstrated defect);
   - the name must equal its own `.strip()` (no leading/trailing whitespace;
     this also catches a whitespace-only name).
2. **Enforcement** - hard `ModelError` raised at load, before any fetch or
   compute. Blast radius was verified zero: a full section-name sweep of the
   engine and lab catalogs found no offending names.
3. **Placement** - a `_validate_model_name(model_name)` guard called as the
   first statement inside `_hydrate`'s `try` block
   (`src/tassall/model_store/model_store.py`, `_hydrate`). Every load path
   funnels through `_hydrate` - CLI bare-name resolution, `file:section`
   targets, batch expansion, and the recursive `MODEL|Section` constituent
   loads - so this one gate covers them all, including a composite that
   references a badly named section.
4. **Relationship to #245** - a small parallel check, not a merge with
   `_is_safe_excel_name`. The rule sets barely overlap (worksheet rules do not
   apply to the model's own name) and evolve for different reasons.
5. **Error wording** - house `Model '<name>': ...` prefix, one message per
   rule:
   - `Model '=GEM': model name must not start with '=' (Excel treats it as a formula)`
   - `Model ' GEM ': model name must not have leading or trailing whitespace`

## Implementation

Single commit; no tiers.

1. Add `_validate_model_name` to `ModelStore` (a `@staticmethod` beside the
   other validators is fine):

   ```python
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
   ```

2. Call it as the first statement inside the `try` block of `_hydrate`, before
   the `description` require.

3. Note the whitespace rule runs first so ` =GEM` reports the whitespace
   violation; ordering is otherwise immaterial.

## Tests

Extend `tests/model_store/test_model_store.py` alongside the #245
reference-name tests (`test_reference_name_collisions_and_excel_safety` is the
shape to mirror). INI fixtures via `tmp_path`, per the file's existing
conventions.

Rejection cases (each asserts `ModelError` with a match on the rule's message):
1. `[=GEM]` - leading `=`.
2. `[ GEM]` - leading space.
3. `[GEM ]` - trailing space.
4. `[  ]` (whitespace-only section name) - caught by the whitespace rule.
5. Constituent path: a PORTFOLIO whose `tickers` includes
   `MODEL|<bad-section>` where the referenced section has a leading-`=` name;
   loading the composite fails with the same `ModelError`.

Pass-through case:
6. A normally named section (e.g. `[GEM]`) still loads to a hydrated `Model`.

Acceptance criteria:
- All six cases pass; full suite stays green (both catalogs contain no
  offending names, so no fixture or example config needs changing).
- `tassall TDM` (or any example model) still runs end to end.

## Constraints

- Hard rules in CLAUDE.md apply; this change touches only the Model Store
  layer and crosses no layer boundary.
- xenon complexity gate: max-absolute B, cyclomatic complexity <= 10. The
  guard is two branches; keep it a standalone helper so `_hydrate` gains no
  complexity.
- Plain hyphens in new prose and messages, no em-dashes.

## Docs

Update in the implementation commit:
- `docs/layers/model-store.md` - add the model-name rules to the validation
  material (near the #245 reference-name validation).
- `docs/MODEL-CONFIG.md` - short "section name rules" note where model
  sections are introduced (the constituent-name note around line 152-158 is
  the neighborhood).

At close (Claude's housekeeping, not Codex):
- Decision-log entry in `docs/decisions/2026-08.md` plus its
  `docs/DECISIONS.md` index line (new load-boundary contract on model names).

## Files

- `src/tassall/model_store/model_store.py` - `_validate_model_name` + call in
  `_hydrate`.
- `tests/model_store/test_model_store.py` - six cases above.
- `docs/layers/model-store.md`, `docs/MODEL-CONFIG.md` - doc notes.

## Deferred

- Tightening the constraint set (further Excel-hostile characters) - only on a
  demonstrated failure.
- Presentation-side changes of any kind.
