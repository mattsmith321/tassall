# Kickoff: fix --set/--sweep on possession TaaConfig fields (nested bridge)

Issue: **#128** (`fix`). Suggested branch: `fix/128-taa-possession-cli-overrides`.
This PR closes #128.

**Revision: v2 (post-Codex review).** Design settled: scalar-sweep shape is
normalized in presentation (D2); hydration validators are reused via an extracted
`_normalize_and_validate_possession_fields` (D3); warmup recomputed on the LBP
branch only, plus a direct-`taa_config` conflict guard (D5); possession_mode
uppercasing mandatory (D6).

Read `docs/AGENTS.md` before touching any files.

---

## Problem

`possession_mode` and `possession_breadth_threshold` are valid model INI fields
(hydrated by `ModelStore._parse_taa_config`, `model_store.py:775`) but are
rejected by both `--set` and `--sweep`, so BREADTH possession parameters can only
be changed by editing the INI, not explored from the CLI.

Repro:

```
tassall adm-mjs --sweep "possession_breadth_threshold={1,2}" --excel-summary
ERROR [ADM-MJS [possession_breadth_threshold=1]]: Unknown Model field(s) in
sweep overrides: ['possession_breadth_threshold']. ...
```

Root cause: both fields live on the nested `TaaConfig` dataclass
(`contracts.py:306-307`), not on the flat `Model`. The model-store parser routes
the flat INI keys into `Model.taa_config` at construction, but both override
validators only recognize top-level `Model` fields:

- **`--sweep`**: `_partition_overrides` (`orchestrator.py:771`) builds
  `valid_fields = {f.name for f in dataclasses.fields(model)}` and raises
  "Unknown Model field(s) in sweep overrides" for anything outside that set
  (plus `LBP_OVERRIDE_KEYS`) at `orchestrator.py:787`.
- **`--set`**: `_coerce_value` (`cli.py:198-203`) uses the same
  `{fields(Model)} | LBP_OVERRIDE_KEYS` set and raises "Unknown Model field".

The nested LBP configs are accepted because `LBP_OVERRIDE_KEYS` bridges them into
the nested `LbpConfig`. The two `TaaConfig` scalar fields have no equivalent
bridge, so they fall through to the "unknown field" error. This is the direct
analogue of #86 (the LBP bridge), one level up: those fields target sub-fields of
a nested `LbpConfig`; these target scalar fields of `TaaConfig` itself.

---

## Scope

**In scope:** bridge the two scalar `TaaConfig` possession fields through both the
CLI coercion step (`--set`) and the orchestrator application step (`--set` and
`--sweep`) onto `model.taa_config`:

| Flat key                        | `TaaConfig` field                 | Type  |
|---------------------------------|-----------------------------------|-------|
| `possession_mode`               | `possession_mode`                 | `str` |
| `possession_breadth_threshold`  | `possession_breadth_threshold`    | `int` |

Both paths must apply the override onto `taa_config` and re-run the same semantic
validation the INI hydration path already performs (mode membership, threshold
floor, and the BREADTH+RANK cross-check), so a CLI override can never produce a
model state that the INI loader would have rejected.

**`--set` vs `--sweep` reach and grammar (owner-approved).**

- `possession_breadth_threshold` (int) rides the **existing numeric-glob sweep
  grammar** (`{1,2}`, `[1-3]`, `[1-4:2]`), consistent with every other numeric
  field. `--set possession_breadth_threshold=2` also works.
- `possession_mode` (str) rides the **scalar-enum brace-set grammar**
  (`_parse_scalar_enum_sweep`, the path `source` already uses), e.g.
  `--sweep possession_mode={ABSOLUTE,BREADTH}`. It cannot use the numeric-glob
  path (`_parse_glob` does `int(token)` and would raise). `--set
  possession_mode=BREADTH` also works.

**Out of scope (do not implement):**

- Any change to `contracts.py` **dataclasses** (field lists / shapes). The two
  fields already exist; only the CLI bridge is missing. A docstring-only edit to
  `RunSpec.overrides` is allowed (see Docs).
- Any change to the indicator / allocation / simulation / signals layers. **No
  behavioral change to INI hydration** beyond mechanically extracting the existing
  mode/threshold checks into `_normalize_and_validate_possession_fields`;
  `_parse_taa_config` calls that shared helper in the same early position, and
  `_validate_breadth_not_rank` is reused unchanged.
- Bridging any other `TaaConfig` field. The LBP slots already have their own
  bridge (#86); `weighting` and the per-universe `LbpConfig` values are out of
  scope here.
- Changing the sweep parse/expand grammar beyond: adding `possession_mode` to
  `_SCALAR_ENUM_FIELDS`, making `_parse_scalar_enum_sweep`'s diagnostics
  parameter-driven (plus possession_mode uppercasing), and the scalar-threshold
  normalization in `_sweep_override_and_label`. The numeric-glob and ticker
  parse/expand paths are untouched.

---

## Design decisions (owner-approved)

**D1 - single source of truth for the bridge.** Add a small grammar constant
alongside `LBP_OVERRIDE_KEYS`, in the same module
(`src/tassall/model_store/lbp_override_keys.py`) or a sibling module in
`model_store`, mapping each flat key to its Python coercion type:

```python
# Flat CLI/sweep override key -> Python type for coercion.
# These target scalar fields of TaaConfig directly (not a nested LbpConfig).
TAA_OVERRIDE_TYPES: dict[str, type] = {
    "possession_mode": str,
    "possession_breadth_threshold": int,
}
```

Consumed by (a) both validators to mark the keys valid, (b) `_coerce_value` for
`--set` type coercion, (c) the orchestrator apply step to route values onto
`taa_config`. Choose the module home that keeps the import graph clean (both the
presentation and orchestrator layers already import `LBP_OVERRIDE_KEYS` from
`model_store`); co-locating with `LBP_OVERRIDE_KEYS` is the natural choice.

**D2 - normalize the scalar sweep shape in presentation, so `RunSpec.overrides`
stays scalar and the orchestrator never sees a transport artifact.** `--set`
reaches `_apply_overrides` with an already-scalar value (`_coerce_value` coerces
`"2"` -> `int 2`, `"BREADTH"` -> `str "BREADTH"`). The `--sweep` numeric-glob
pipeline, however, internally produces single-element lists for the int field:

```
_parse_sweep_arg("possession_breadth_threshold={1,2}")  -> [[1, 2]]
_normalize_sweep_combos(...)                             -> [[1], [2]]
```

`[1]` is meaningful for `lbp_lengths` (a genuine list field) but is merely a sweep
transport artifact for a scalar threshold. Letting it escape into
`RunSpec.overrides` would weaken that contract and force the orchestrator to
understand presentation-specific shapes. So **unwrap in `_sweep_override_and_label`**
(`cli.py:711`), not in `_apply_overrides`: recognize `possession_breadth_threshold`
as a scalar-int projection (via `TAA_OVERRIDE_TYPES`), require exactly one element,
and store the scalar `1` / `2`. A multi-glob combination
(`possession_breadth_threshold=[1-2] [1-2]` -> `[1, 1]`, ...) has length != 1 and
**raises a clear ValueError** naming the field, before execution. `possession_mode`
already comes through the scalar-enum str branch as a scalar; no unwrap needed.

Net effect: `_apply_overrides` receives a **scalar** for both fields on both paths.
It does the semantic validation (D3); it does not handle list shapes. `_coerce_value`
(`--set` only) does type coercion **only** (str / int); it does not validate
membership or the threshold floor. This mirrors the LBP split (cli.py coerces the
value type; the orchestrator runs the Model Store validators) and, per Codex's
review, keeps `_apply_overrides` simpler than an in-orchestrator unwrap would.

**D3 - reuse the INI hydration validators; do not reimplement.** After building
the overridden `taa_config`, run exactly the checks `_parse_taa_config` runs, so a
CLI override and an INI edit are validated identically:

- **possession_mode** is normalized `.strip().upper()` and must be in
  `("ABSOLUTE", "BREADTH")` (reuse `POSSESSION_MODE_ABSOLUTE` /
  `POSSESSION_MODE_BREADTH`, `contracts.py:37-38`). Normalization is authoritative
  in the apply step, so `--set possession_mode=breadth` is accepted and stored as
  `"BREADTH"`; an invalid value (`--set possession_mode=GARBAGE`) raises a
  `ValueError`/`ModelError` with the same wording as hydration
  (`model_store.py:779-783`).
- **possession_breadth_threshold** must be a scalar `int` and `>= 1`; a value
  `< 1` raises with the hydration wording (`model_store.py:785-789`).
- **BREADTH + RANK cross-check (the subtle one).** `_validate_breadth_not_rank`
  (`model_store.py:750`) rejects a BREADTH possession model whose possession
  (or fallback default) LBP uses `weighting == "RANK"` - rank scores are always
  positive, so the breadth count would never fail and the model would never go
  defensive. A CLI override can newly trigger this (e.g.
  `--set possession_mode=BREADTH` onto a model whose possession LBP resolves to
  RANK). **Re-run this check against the final overridden `taa_config` whenever a
  TAA override is present** and surface the same `ModelError`. Reuse the existing
  method; do not duplicate its logic.

  Note (Codex, confirmed): re-run it gated on a **TAA** override being present, not
  on every `taa_config` rebuild. An LBP-only override can never *newly* trip
  BREADTH+RANK - no LBP alias changes `LbpConfig.weighting`, every rebuild (incl.
  seed-from-fallback materializing a missing `possession_lbp`) preserves the
  governing weighting, and a model that would violate the rule could not have
  hydrated. So no LBP-only override needs BREADTH+RANK revalidation; ordinary valid
  LBP-only behavior is unchanged. (The one intentional change to an existing LBP
  edge is the direct-`taa_config` conflict guard in D5, which turns a latent
  duplicate-keyword `TypeError` into a clear `ValueError`.)

Extraction (Codex-preferred): pull the **mode + threshold** normalize-and-validate
into a shared `ModelStore` method, e.g.
`_normalize_and_validate_possession_fields(model_name, possession_mode,
possession_breadth_threshold) -> tuple[str, int]`, that uppercases/validates the
mode against `POSSESSION_MODE_ABSOLUTE`/`POSSESSION_MODE_BREADTH` (no duplicated
string literals) and floors the threshold, preserving the current early
error-ordering of `_parse_taa_config`. Call it from both `_parse_taa_config`
(replacing the inline checks, behavior unchanged) and the orchestrator apply step.
Keep `_validate_breadth_not_rank` as the separate final cross-check both callers
run after the config is assembled - do **not** fold it into the same method, since
hydration runs it only once the LBP configs are resolved. Do not name the shared
method `_validate_taa_overrides` (hydration consumes it too, so an override-specific
name would mislead).

**D4 - non-TAA model guard.** A `possession_mode` / `possession_breadth_threshold`
override on a model whose `taa_config is None` (ASSET / PORTFOLIO strategies)
raises a clear `ValueError` naming the model and that it has no TAA config to
override, mirroring the existing `_apply_lbp_overrides` guard
(`orchestrator.py:731-732`).

**D5 - compose with LBP overrides into one taa_config replacement; recompute
warmup only when an LBP override is present.** A run may combine a possession
override with an LBP override in the same batch (e.g.
`--set possession_breadth_threshold=2 --sweep possession_lbp_lengths=[6-12]`, or
`--set possession_mode=BREADTH --set possession_lbp_weights=EQ`). Both must fold
into a single rebuilt `taa_config`, not clobber each other. Ordering: run the
existing LBP rebuild first (it may replace `possession_lbp` / `default_lbp`), then
apply the scalar possession overrides onto that result, then run the D3 validators
(so the BREADTH+RANK check sees the final, LBP-overridden possession weighting).

**Warmup and the duplicate-keyword hazard (Codex).** The scalar possession fields
do not affect warmup. The final `replace(...)` must supply `warmup_periods=warmup`
**only when `lbp_overrides` is non-empty** - i.e. keep the existing structure where
warmup is recomputed and passed on the LBP branch only. A TAA-scalar-**only** batch
must **not** add `warmup_periods` to the replace, because a user may legitimately
pass `--set possession_breadth_threshold=2 --set warmup_periods=20`; if the apply
step also injected `warmup_periods=warmup`, `dataclasses.replace(model,
warmup_periods=warmup, **resolved_flat_overrides)` would raise `TypeError: got
multiple values for keyword argument 'warmup_periods'`. The composed case
(LBP + explicit `warmup_periods`) is still rejected by the existing
`_partition_overrides` guard (`orchestrator.py:792`), so recomputing warmup on the
LBP branch never collides with a flat `warmup_periods`.

**New conflict guard - direct `taa_config` flat override.** `taa_config` is itself
a `Model` field, so `--set taa_config=...` currently partitions as a flat override.
Combined with any LBP or TAA projection key, the final replace would pass
`taa_config=` twice and raise the same duplicate-keyword `TypeError` (a latent hole
on today's LBP path too). Reject in `_partition_overrides`: a direct `taa_config`
flat override combined with any `LBP_OVERRIDE_KEYS` or `TAA_OVERRIDE_TYPES`
projection key raises a clear `ValueError` (override the nested fields, not the
whole config).

**D6 - variant labels and canonical stored values (mandatory).** Sweep variant
labels come from `_sweep_override_and_label` (`cli.py:711`).
`possession_breadth_threshold={1,2}` labels as `possession_breadth_threshold=1` /
`=2` (numeric path, now storing the unwrapped scalar per D2).
`possession_mode={ABSOLUTE,BREADTH}` labels via the scalar-enum str branch
(`cli.py:716-726`). **Uppercase `possession_mode` tokens at parse time** (in
`_parse_scalar_enum_sweep`, guarded by `param == "possession_mode"` so `source`
tokens are untouched) so a lowercase sweep (`possession_mode={absolute,breadth}`)
stores and labels the canonical `ABSOLUTE`/`BREADTH`. This is required, not
optional: the apply step normalizes the applied value regardless, but without
parse-time normalization the stored sweep value and the Excel/summary label would
disagree with the applied value.

---

## Implementation

### 1. Grammar constant - `src/tassall/model_store/lbp_override_keys.py`

Add `TAA_OVERRIDE_TYPES` (D1) next to `LBP_OVERRIDE_KEYS` / `LBP_OVERRIDE_ITEM_TYPE`.
Pure, stdlib only. (If a different module name reads better now that the file
holds more than LBP keys, a rename is acceptable but not required; keep the import
sites updated and the change minimal.)

### 2. CLI coercion and sweep - `presentation/cli.py`

- **`_coerce_value` (`--set`):** before the `_model_field_types()` lookup that
  raises "Unknown Model field", add a `TAA_OVERRIDE_TYPES` branch that coerces
  `raw` to the mapped type: `int(raw)` for the threshold (a non-integer raises the
  usual `ValueError`), `raw` (str, unchanged) for the mode. **No membership / floor
  validation here** (D2) - that is the orchestrator's job so both paths share it.
  To keep `_coerce_value` under the xenon gate, factor the existing LBP-alias
  branch into `_coerce_lbp_override(param, raw)` and the new branch into
  `_coerce_taa_override(param, raw)` (see Complexity).
- Extend the "Unknown Model field" diagnostic (`cli.py:200-203`) so its valid-field
  list also includes `TAA_OVERRIDE_TYPES` keys (a user who typos
  `posession_mode` should see them listed alongside Model fields and LBP aliases).
- **`--sweep possession_mode`:** add `"possession_mode"` to `_SCALAR_ENUM_FIELDS`
  (`cli.py:40`) so it routes through `_parse_scalar_enum_sweep` and
  `_sweep_override_and_label`'s scalar-str branch. **Generalize
  `_parse_scalar_enum_sweep`'s diagnostics** (`cli.py:552-563`): today they hardcode
  a source-specific example (`{TIINGO,PV}`) and wording ("source set"). Make the
  brace-set example and the "empty or malformed ... set" message `param`-driven so
  a `possession_mode` error names `possession_mode`, not `source`. This is an
  allowed change to that helper (see Hard constraints).
- **`--sweep possession_breadth_threshold`:** needs no sweep-*parse* change (it
  falls through to the numeric-glob path), but `_sweep_override_and_label`
  (`cli.py:711`) must unwrap it to a scalar (D2). Add a scalar-int-projection
  branch: when `param in TAA_OVERRIDE_TYPES` and its mapped type is `int`, require
  the combo value to be a length-1 list, store `value[0]` (scalar), and label
  `f"{param}={value[0]}"`; a length != 1 raises a clear `ValueError` naming the
  field (rejects multi-glob `[1-2] [1-2]`). Extract this into a small helper
  (e.g. `_scalar_projection_override(param, value)`) so `_sweep_override_and_label`
  stays under the gate.
- **(D6) mandatory:** uppercase `possession_mode` tokens in `_parse_scalar_enum_sweep`
  guarded by `param == "possession_mode"` (leave `source` tokens untouched) so
  stored value and label are the canonical `ABSOLUTE`/`BREADTH`.
- Update the `_coerce_value` and `_sweep_override_and_label` docstrings.

No change to `_parse_set_arg`.

### 3. Orchestrator application - `orchestrator.py`

- **`_partition_overrides`**: partition into three groups - flat / LBP
  (`LBP_OVERRIDE_KEYS`) / TAA (`TAA_OVERRIDE_TYPES`). Include TAA keys in
  `valid_fields` and in the "Unknown Model field(s) in sweep overrides" diagnostic
  list. Keep the existing LBP+`warmup_periods` guard, and add the **direct
  `taa_config` conflict guard** (D5): a flat `taa_config` override combined with any
  LBP or TAA projection key raises a clear `ValueError`. To hold complexity down
  (this function is already CC 9), extract the group-splitting into a small
  `_split_override_groups(overrides)` helper (or a single loop) rather than three
  conditional comprehensions (see Complexity). Return the three groups.
- **`_apply_overrides`**: build the final `taa_config` from **both** the LBP
  rebuild and the scalar possession overrides (D5):
  1. Partition (above). If there are neither LBP nor TAA overrides, the existing
     flat-only fast path is unchanged.
  2. If any LBP or TAA override is present and `model.taa_config is None`, raise
     the non-TAA guard (D4).
  3. `new_taa = model.taa_config`. If `lbp_overrides`, `new_taa =
     _apply_lbp_overrides(model, lbp_overrides, model_store)` (unchanged).
  4. If `taa_overrides`, apply them via a dedicated helper (e.g.
     `_apply_taa_scalar_overrides(new_taa, taa_overrides, model, model_store)`)
     that: validates each value is the mapped scalar type (values arrive scalar per
     D2 - defensively reject a stray list here), then **handles a partial override
     (only mode, or only threshold) correctly** by seeding both candidate scalars
     from `new_taa` (`new_taa.possession_mode`, `new_taa.possession_breadth_threshold`)
     and overlaying only the keys present in `taa_overrides`. Pass both final
     candidates through the shared `_normalize_and_validate_possession_fields` (mode
     uppercase + membership, threshold floor), `dataclasses.replace` both normalized
     results onto `new_taa`, then run `_validate_breadth_not_rank` against the
     result. Seeding from `new_taa` (not `model.taa_config`) matters when an LBP
     override in step 3 already rebuilt the config.
  5. **Final replace, warmup gated on the LBP branch (D5):**
     - if `lbp_overrides`: `warmup = model_store._derive_warmup(new_taa);
       return dataclasses.replace(model, taa_config=new_taa,
       warmup_periods=warmup, **resolved_flat_overrides)`.
     - else (TAA-only, no LBP): `return dataclasses.replace(model,
       taa_config=new_taa, **resolved_flat_overrides)` - **do not** pass
       `warmup_periods` (avoids the duplicate-keyword TypeError when the user also
       set `warmup_periods` flat).
- `_resolve_override_value` is unchanged (TAA scalar values are validated in the
  apply step, not there).
- Update the `_apply_overrides` docstring to describe the TAA-scalar partition, the
  reused validators, the LBP composition, and the warmup gating.

---

## Tests

**`tests/presentation/test_cli_sweep.py`** (CLI coercion + sweep parse):

- `_coerce_value("possession_breadth_threshold", "2")` -> `2` (int).
- `_coerce_value("possession_mode", "BREADTH")` -> `"BREADTH"` (str, unchanged;
  no uppercasing here - normalization is the apply step's job).
- `_coerce_value("possession_breadth_threshold", "x")` raises `ValueError`.
- The "Unknown Model field" diagnostic for a typo (`posession_mode`) lists the two
  TAA keys.
- **Scalar unwrap (D2):** `_expand_sweeps("<model>",
  ["possession_breadth_threshold={1,2}"], ...)` -> two RunSpecs whose `overrides`
  store the **scalar** `1` / `2` (not `[1]` / `[2]`), with labels
  `possession_breadth_threshold=1` / `=2`.
- **Multi-glob rejection (D2):** `_expand_sweeps("<model>",
  ["possession_breadth_threshold=[1-2] [1-2]"], ...)` raises `ValueError` naming
  the field.
- `_expand_sweeps("<model>", ["possession_mode={ABSOLUTE,BREADTH}"], ...)` -> two
  RunSpecs storing scalar `"ABSOLUTE"` / `"BREADTH"`; a non-brace form
  (`possession_mode=BREADTH`) raises the "requires a brace set" error naming
  **possession_mode** (not source), directing to `--set`.
- **Canonical labels (D6):** `possession_mode={absolute,breadth}` stores and labels
  `ABSOLUTE` / `BREADTH` (parse-time uppercasing).
- **Malformed brace (generalized diagnostics):** an empty/malformed
  `possession_mode` brace set raises a message mentioning `possession_mode`, not
  `source`.

**Mapping pin (`tests/model_store/test_lbp_override_keys.py`):**

- One exact assertion pinning `TAA_OVERRIDE_TYPES` (both keys and their types).

**`tests/test_orchestrator.py`** (end-to-end onto a real `Model`). Start from a
self-consistent TAA model (a `default_lbp` present so warmup/LBP invariants hold):

`_apply_overrides` receives **scalars** for both fields on both paths (D2), so
tests pass scalar values:

- `_apply_overrides(model, {"possession_breadth_threshold": 2}, store)` ->
  `taa_config.possession_breadth_threshold == 2`, everything else unchanged.
- Defensive: `{"possession_breadth_threshold": [2]}` (a stray list reaching the
  apply step) -> raises (the apply step enforces the scalar contract; unwrap is
  presentation's job).
- `{"possession_breadth_threshold": 0}` -> raises (threshold floor, D3).
- `{"possession_mode": "breadth"}` -> stored as `"BREADTH"` (normalization /
  lowercase, D3) on a model whose possession weighting is PERF (so BREADTH+RANK
  does not trigger). Whitespace (`" breadth "`) normalizes the same way.
- `{"possession_mode": "GARBAGE"}` -> raises (membership, D3).
- **BREADTH+RANK cross-check (D3), expressible cases:**
  - Baseline ABSOLUTE, `default_lbp.weighting="RANK"`, `possession_lbp=None`. Apply
    `{"possession_mode": "BREADTH", "possession_lbp_weights": "EQ"}` -> the weights
    override materializes `possession_lbp` from the RANK default; final validation
    raises the `_validate_breadth_not_rank` `ModelError` (proves the D5 ordering:
    scalar mode change composed with the LBP rebuild before the cross-check).
  - **Inverse acceptance:** baseline `default_lbp.weighting="RANK"` but an explicit
    `possession_lbp.weighting="PERF"` in the fixture. Apply
    `{"possession_mode": "BREADTH"}` -> **accepted** (the check resolves the
    possession universe's PERF weighting, not the RANK default).
- **Non-TAA model (D4):** `taa_config is None`, apply either possession override
  -> raises.
- **LBP composition (D5):** batch `{"possession_breadth_threshold": 2,
  "possession_lbp_lengths": [6]}` on a model with `possession_lbp=None` and a
  `default_lbp` -> `possession_lbp` materialized with `lengths==[6]` **and**
  `possession_breadth_threshold==2`, both applied; `warmup_periods` re-derived from
  the resulting lengths.
- **Warmup no-op:** a possession-scalar-only override leaves `warmup_periods`
  equal to the pre-override derived value.
- **TAA-scalar + explicit warmup_periods (D5 duplicate-kwarg):**
  `{"possession_breadth_threshold": 2, "warmup_periods": 20}` -> applies both,
  `warmup_periods == 20` (no LBP override, so the apply step does not inject warmup
  and there is no duplicate-keyword TypeError).
- **Direct taa_config conflict guard (D5):** `{"taa_config": <anything>,
  "possession_mode": "BREADTH"}` (and the LBP variant
  `{"taa_config": ..., "lbp_lengths": [6]}`) -> raises the conflict `ValueError`.

**End-to-end join (parse -> apply):**

- `_parse_set_arg("possession_breadth_threshold=2")` fed into `_apply_overrides`
  lands on `taa_config`.
- `_expand_sweeps("<model>", ["possession_breadth_threshold={1,2}"], ...)`
  RunSpec overrides (scalar per D2) fed into `_apply_overrides` land on
  `taa_config`.
- `_expand_sweeps("<model>", ["possession_mode={ABSOLUTE,BREADTH}"], ...)` -> two
  RunSpecs applying `"ABSOLUTE"` / `"BREADTH"`.

**Real CLI verification** per `docs/AGENTS.md`, against a real BREADTH-capable
model (the issue used `adm-mjs`; confirm the resolvable name in `configs/adm.ini`,
`possession_mode: BREADTH`, `possession_breadth_threshold: 1`):

- `tassall <model> --sweep "possession_breadth_threshold={1,2}" --excel-summary`
  -> **two successful runs**, no failed summary row. Capture the summary block.
- `tassall <model> --set possession_mode=ABSOLUTE` -> completes with no failed row.

Full suite green before and after: `python -m pytest tests/ -v`.

---

## Docs

- `docs/layers/presentation.md`: CLI coercion of the two TAA-scalar aliases, the
  `--set` vs `--sweep` grammar split (numeric-glob for the threshold, scalar-enum
  brace-set for the mode), and supported syntax.
- `docs/layers/model-store.md`: the `TAA_OVERRIDE_TYPES` grammar constant and the
  deliberate reuse of the hydration validators (mode / threshold /
  `_validate_breadth_not_rank`) for override-time validation.
- `docs/ARCHITECTURE.md` orchestration section: `_apply_overrides` now also
  bridges the two scalar `TaaConfig` possession fields onto `taa_config` and
  composes them with LBP overrides.
- `docs/USAGE.md`: add `--set` / `--sweep` examples for `possession_mode` and
  `possession_breadth_threshold`.
- `docs/DECISIONS.md`: addendum (newest-first, no Status field): TAA possession CLI
  override bridge; scalar-sweep shape normalized in presentation so
  `RunSpec.overrides` stays scalar (D2); hydration-validator reuse incl. the
  BREADTH+RANK cross-check (D3); non-TAA guard (D4); LBP composition with
  warmup recomputed on the LBP branch only + the direct-`taa_config` conflict
  guard (D5).
- `contracts.py` **docstring only** if `RunSpec.overrides` (contracts.py:146) does
  not already cover projection keys after #86: note the two TAA-scalar aliases are
  also valid projection keys. Docstring text only; no dataclass change.

---

## Hard constraints

- **No changes** to `contracts.py` **dataclasses** (field lists / shapes) or the
  indicator / allocation / simulation / signals layers. Sweep-grammar changes are
  limited to: adding `"possession_mode"` to `_SCALAR_ENUM_FIELDS`, generalizing
  `_parse_scalar_enum_sweep`'s source-specific diagnostics to be `param`-driven
  (incl. the possession_mode uppercasing), and the scalar-int unwrap branch in
  `_sweep_override_and_label`. The `_parse_taa_config` hydration validators are
  **reused** (mode/threshold extracted into a shared `ModelStore` method with
  behavior unchanged; `_validate_breadth_not_rank` reused as-is), never
  reimplemented in the orchestrator.
- Ordinary valid flat-only and LBP-only `_apply_overrides` behavior is unchanged;
  the new TAA partition only activates when a TAA key is present, and
  `_validate_breadth_not_rank` re-runs only when a TAA override is present. The one
  intentional change to an existing edge is the direct-`taa_config` conflict guard
  (D5), which turns a latent duplicate-keyword `TypeError` (LBP or TAA projection
  combined with a flat `taa_config` override) into a clear `ValueError`. The
  unknown-field diagnostic is intentionally extended to also list the TAA keys.
- Naming: `snake_case` files/functions, `UPPER_CASE` constants. Content docs are
  lowercase kebab-case.
- **Style (Matt's preference, not a repo-enforced rule):** avoid em-dashes in new
  prose, comments, and log strings; use plain hyphens. Applies to new text only.

## Complexity (xenon gate: max-absolute B, CC <= 10)

Run the full local CI set before pushing. Radon baselines (Codex-measured) and the
prescribed factoring - the new branches must land in helpers, not inflate these:

| Function                     | Current CC |
|------------------------------|-----------:|
| `_apply_overrides`           |          3 |
| `_partition_overrides`       |          9 |
| `_coerce_value`              |          9 |
| `_resolve_override_value`    |         10 |
| `_sweep_override_and_label`  |          8 |

- `_coerce_value`: extract the existing LBP-alias branch into
  `_coerce_lbp_override` and the new TAA branch into `_coerce_taa_override`
  (adding a branch inline would sit it at exactly 10).
- `_partition_overrides` (already 9): split the three groups with a small
  `_split_override_groups` helper or one loop, not three conditional comprehensions;
  put the new `taa_config`-conflict and existing warmup guards behind a helper if
  needed.
- `_sweep_override_and_label` (already 8): put the scalar-int unwrap/reject in
  `_scalar_projection_override`.
- `_apply_overrides`: keep the TAA replace+validate in
  `_apply_taa_scalar_overrides` so the function body stays flat.
- Do **not** touch `_resolve_override_value` (already at the ceiling, 10).

Confirm `xenon` (the configured command) passes locally before pushing.

## Files

- **Modify:** `src/tassall/model_store/lbp_override_keys.py` (add
  `TAA_OVERRIDE_TYPES`), `src/tassall/presentation/cli.py`,
  `src/tassall/orchestrator.py`,
  `src/tassall/model_store/model_store.py` (extract
  `_normalize_and_validate_possession_fields`, called by `_parse_taa_config` and
  the orchestrator; behavior unchanged), `contracts.py` (RunSpec docstring only, if
  needed), `tests/presentation/test_cli_sweep.py`, `tests/test_orchestrator.py`,
  `tests/model_store/test_lbp_override_keys.py`, `docs/layers/presentation.md`,
  `docs/layers/model-store.md`, `docs/ARCHITECTURE.md`, `docs/USAGE.md`,
  `docs/DECISIONS.md`
- **Leave alone:** `contracts.py` dataclass shapes; everything under
  `indicators/`, `allocation/`, `simulation/`, `signals/`; the numeric-glob and
  ticker sweep parse/expand functions in cli.py. The only sweep-side touches are
  `_SCALAR_ENUM_FIELDS`, `_parse_scalar_enum_sweep` (generalized diagnostics +
  possession_mode uppercasing), and `_sweep_override_and_label` (scalar-int unwrap).
