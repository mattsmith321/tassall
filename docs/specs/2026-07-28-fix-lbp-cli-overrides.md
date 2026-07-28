# Kickoff: fix --set/--sweep on LBP fields (nested taa_config bridge)

Issue: **#86** (`fix`). Suggested branch: `fix/lbp-cli-overrides`.
This PR closes #86.

Read `docs/AGENTS.md` before touching any files.

---

## Problem

`--set` and `--sweep` on the LBP parameters error at runtime. The
`2026-05-05` model-config-unification refactor moved LBP params off the flat
`Model` into the nested `model.taa_config`, which holds four optional
`LbpConfig` slots (`default_lbp` + `possession_/offensive_/defensive_lbp`, each
`None`-able), every present one bundling `lengths`, `units`, `weights`,
`weighting`. The CLI override plumbing still assumes the old flat `Model`
fields, so it breaks in two places:

1. **`_coerce_value` (`presentation/cli.py`, ~line 157)** validates the param
   against `dataclasses.fields(Model)`. `lbp_*` are no longer Model fields, so
   `--set lbp_weights=...` raises `ValueError: Unknown Model field: 'lbp_weights'`.

2. **`_apply_overrides` (`orchestrator.py`, ~line 574)** has the same
   `valid_fields = {f.name for f in dataclasses.fields(model)}` gate and then a
   flat `dataclasses.replace(model, ...)`. `--sweep` parses cleanly to a
   `RunSpec` but dies here with
   `Unknown Model field(s) in sweep overrides: ['lbp_lengths']`.

The cli.py help text already advertises LBP `--set`/`--sweep` examples, but some
of them (multi-length) will still error under the strict-consistency rule (D1)
and must be corrected, not merely unblocked (see Docs -> "Fix the false
examples").

---

## Scope

**In scope:** bridge the twelve flat LBP override keys through both the CLI
coercion step and the orchestrator application step into the nested
`taa_config.*_lbp` `LbpConfig`. The twelve keys are the cartesian product of
the three sub-fields and the four targets:

| Flat key prefix   | Target `taa_config` attribute |
|-------------------|-------------------------------|
| (none)            | `default_lbp`                 |
| `possession_`     | `possession_lbp`              |
| `offensive_`      | `offensive_lbp`               |
| `defensive_`      | `defensive_lbp`               |

Sub-fields: `lbp_lengths` -> `lengths` (`list[int]`),
`lbp_units` -> `units` (`list[str]`), `lbp_weights` -> `weights` (`list[int]`).

**`--set` vs `--sweep` reach.** All twelve aliases work with `--set` (which
routes through `_coerce_value`). `--sweep` uses the existing integer-glob grammar
only (it bypasses `_coerce_value` and emits `list[int]` values), so it can drive
the `lbp_lengths` and `lbp_weights` aliases but **not** `lbp_units` (a string
list). Sweeping units would require a new string-sweep grammar, which is out of
scope. In practice `lbp_lengths` is the sensible sweep target; a `lbp_weights`
sweep produces single-value weight vectors that fail the sum-to-100 check (D1)
unless the run happens to be single-length summing to 100, so it is mechanically
supported but rarely useful.

**Out of scope (do not implement):**

- `lbp_weighting` override (not requested in #86; PERF/RANK stays INI-only).
- `lbp_weights` **symbol** strings (`EQ`/`KW`/...). In #86, `lbp_weights`
  coerces as an integer list only; a symbol string fails integer parsing and
  errors. Symbol resolution is #5's job and rides this same override path once
  #5 part (a) lands.
- Any change to `contracts.py` dataclasses, the indicator/allocation/
  simulation layers, or the sweep grammar itself.
- An **INI-level** "seed a per-universe LBP from the default and override just
  one sub-field" shorthand. This came up while deciding D2 below and is a
  genuinely useful convenience, but it is a separate feature from the CLI
  bridge (INI hydration parses each universe's LBP fields independently today).
  Tracked as a deferred idea in open-threads, not implemented here.

---

## Design decisions (owner-approved)

**D1 - strict consistency on partial override.** `LbpConfig` requires
`len(lengths) == len(units) == len(weights)` and `weights` summing to 100.
Overriding one sub-field can break the invariant (e.g. `--set lbp_lengths=3,6,12`
against a `([12],[M],[100])` default -> 3 lengths vs 1 unit / 1 weight). The fix
applies the override(s), then **re-runs the existing `_validate_lbp`** and
raises a clear error if inconsistent. **No auto-fill of units or weights.**
The dominant sweep case (`--sweep lbp_lengths=[1-12]`, one length per run) keeps
count at 1, so `[100]` stays valid and it works unchanged. What errors:
count-changing partial overrides (a new `lbp_lengths` count without matching
units/weights) **and** invalid weight totals (a `lbp_weights` override that no
longer sums to 100). The error names the missing/mismatched flags for the target.

**D2 - seed-from-fallback for an unset per-universe target.** Overriding a
per-universe sub-field when that universe's `LbpConfig` is `None` (so it
currently falls back to `default_lbp`) materializes a new per-universe config
from the resolved fallback, then applies the override. Example:
`default_lbp=([12],[M],[100])`, `possession_lbp=None`,
`--set possession_lbp_lengths=6` -> `possession_lbp=([6],[M],[100])`; offensive
and defensive still fall back to default. If the fallback itself is unresolvable
(no `default_lbp` either), the resolve raises and the error surfaces.

**D2 ordering (batch with both a default and a per-universe override).** The
seed source must be the *effective new default*, not the original, and iteration
order must not decide it. The rebuild is therefore **two-phase**: build and
validate the overridden `default_lbp` first (if `default_lbp` is targeted), then
seed any unset per-universe target from that effective default before applying
its own sub-field overrides. A batch like
`--set lbp_lengths=6 --set possession_lbp_weights=...` seeds possession from the
already-overridden `([6],...)` default, not the original.

**D5 - recompute `warmup_periods` after any LBP override.** `warmup_periods` is a
**derived** `Model` field (`ModelStore._derive_warmup` = max LBP length across all
four configs) that Market Data uses to size the pre-start fetch window
(`n = warmup_periods + 1`). Rebuilding `taa_config` without recomputing it would
silently under-fetch after a longer lookback override (insufficient warmup data)
or over-fetch after a shorter one. So the final `Model` replacement **must** set
`warmup_periods = model_store._derive_warmup(new_taa_config)` whenever any LBP key
is present. Because `warmup_periods` is derived, an override batch that contains
**both** an LBP key and an explicit `warmup_periods` key is **rejected** with a
clear error (an explicit value could silently under-fetch against the new
lookbacks); override the LBP fields and let warmup re-derive. `_derive_warmup`
mirrors hydration exactly (max of raw `lengths`, unit-agnostic) - reuse it, do not
reimplement.

**D3 - non-TAA model.** Any `lbp_*` override on a model whose
`taa_config is None` (e.g. ASSET / PORTFOLIO strategies) raises a clear error:
the model has no LBP config to override. Overriding a `default_lbp` sub-field
when `default_lbp is None` (a TAA model configured only per-universe) likewise
errors -- there is no default to seed from.

**D4 - `lbp_weights` int-list only.** Symbol strings are deferred to #5 (see
scope).

---

## Implementation

### 1. New module - `src/tassall/model_store/lbp_override_keys.py`

Single source of truth for the flat-key grammar, shared by the presentation
and orchestrator layers (both already import from `model_store`). Pure, stdlib
only, no reach into other layers or into `model_store.py`.

```python
# Flat CLI/sweep override key -> (taa_config attribute, LbpConfig field).
# The empty prefix targets default_lbp; possession_/offensive_/defensive_
# target the matching per-universe LbpConfig.
LBP_OVERRIDE_KEYS: dict[str, tuple[str, str]] = {
    "lbp_lengths": ("default_lbp", "lengths"),
    "lbp_units": ("default_lbp", "units"),
    "lbp_weights": ("default_lbp", "weights"),
    "possession_lbp_lengths": ("possession_lbp", "lengths"),
    "possession_lbp_units": ("possession_lbp", "units"),
    "possession_lbp_weights": ("possession_lbp", "weights"),
    "offensive_lbp_lengths": ("offensive_lbp", "lengths"),
    "offensive_lbp_units": ("offensive_lbp", "units"),
    "offensive_lbp_weights": ("offensive_lbp", "weights"),
    "defensive_lbp_lengths": ("defensive_lbp", "lengths"),
    "defensive_lbp_units": ("defensive_lbp", "units"),
    "defensive_lbp_weights": ("defensive_lbp", "weights"),
}

# Per-sub-field list item type, used by CLI coercion.
LBP_OVERRIDE_ITEM_TYPE: dict[str, type] = {
    "lengths": int,
    "units": str,
    "weights": int,
}
```

(Build the dict programmatically from the prefixes/sub-fields if preferred, as
long as the twelve keys and their targets match this table.)

### 2. CLI coercion - `presentation/cli.py`

In `_coerce_value` (before the `_model_field_types()` lookup that raises
"Unknown Model field"), add an LBP-key branch:

- If `param in LBP_OVERRIDE_KEYS`, look up the sub-field, coerce `raw` to a
  `list[<item type>]` by splitting on commas/whitespace (reuse the existing
  list-coercion style at cli.py ~line 117-119; a non-parseable integer raises
  the usual `ValueError`, which is what makes a `lbp_weights=EQ` symbol string
  fail cleanly per D4), and return it.
- **Empty value guard:** an empty / whitespace-only raw value (e.g.
  `--set lbp_lengths=`) tokenizes to `[]`. Reject it here with a clear
  `ValueError` - an empty list must never reach `_validate_lbp`, which
  early-returns on empty `lengths` (model_store.py:906) and would silently skip
  every consistency check.
- Otherwise fall through to the existing Model-field path unchanged.
- Update the `_coerce_value` docstring to document the LBP-alias branch, and
  extend the "Unknown Model field" diagnostic to also list the supported LBP
  aliases (a user who typos `lpb_lengths` should see both valid Model fields and
  valid LBP aliases).

No change to `_parse_set_arg` / `_parse_sweep_arg` / `_expand_sweeps`: sweep
already emits list-valued override dicts keyed by these flat names, so both
`--set` and `--sweep` reach `_apply_overrides` with `list` values. (Sweep values
are already `list[int]`; they never pass through the empty-value guard above, but
a defensive empty-list check in the orchestrator rebuild is cheap - see step 3.)

### 3. Orchestrator application - `orchestrator.py`

Rework `_apply_overrides` with an explicit step ordering so precedence is
deterministic (unknown-key errors must win over a warmup conflict, so a typo is
never masked):

1. **Partition** the `overrides` dict into LBP keys (`key in LBP_OVERRIDE_KEYS`)
   and everything else. **Reject genuinely unknown keys first:** a non-LBP key
   that is also not a `Model` field raises the "Unknown Model field(s)"
   diagnostic. Keep that diagnostic's Model-field list, but also list the
   supported LBP aliases so a near-miss (`possesion_lbp_lengths`) is legible.
2. **Mixed derived-field batch (D5):** if the batch contains both an LBP key and
   an explicit `warmup_periods` key, raise a clear `ValueError` now (after the
   unknown-key check, before any resolution) - `warmup_periods` is derived and an
   explicit value would silently under-fetch against the new lookbacks.
3. **Resolve flat values** (existing `_resolve_override_value`, unchanged) and
   **rebuild the LBP config** (below), then apply both in one final replace.

Nested rebuild (new helper, e.g. `_apply_lbp_overrides(model, lbp_overrides,
model_store) -> TaaConfig`):

1. If `model.taa_config is None` -> `ValueError` (D3), naming the model and
   that it has no LBP config.
2. Group the LBP overrides by target attribute (`default_lbp`,
   `possession_lbp`, ...). Each group is `{sub_field: value}`. Defensively
   reject any empty-list value here too (belt-and-braces with the CLI guard, and
   the only guard on the sweep path). Initialize an empty `replacements` map.
3. **Phase 1 - default once.** If `default_lbp` is in the targeted groups, build
   and validate its replacement, store it in `replacements["default_lbp"]`, and
   set `effective_default` to it. Otherwise `effective_default` is the original
   `taa_config.default_lbp` (possibly `None`). The default is built here and
   **only** here.
4. **Phase 2 - the three per-universe groups only** (never `default_lbp` again).
   For each targeted per-universe attribute:
   - `current = getattr(taa_config, attr)`.
   - If `current is None`, seed from `effective_default` (D2). If
     `effective_default is None`, raise a clear "no fallback" error.
   - Build the replacement `LbpConfig` via `dataclasses.replace(current_or_seed,
     **group)` and store it in `replacements[attr]`.
   - Validate each replacement with `model_store._validate_lbp(new.lengths,
     new.units, new.weights, model.name, context)` (D1). `_validate_lbp` emits
     `"{context} lbp_lengths/lbp_units/lbp_weights ..."` and raises `ModelError`;
     it cannot itself produce the prefixed alias names. So the helper **catches
     that `ModelError` and re-raises a `ModelError`** whose message appends a
     target-specific hint listing the exact flat aliases for that target, e.g.
     `"Override flags for this target: possession_lbp_lengths,
     possession_lbp_units, possession_lbp_weights."` Preserve `ModelError` as the
     exception type. (Reusing `_validate_lbp` is deliberate reuse of Model Store
     validation; the orchestrator already reaches into `model_store` privates via
     `_parse_ticker`.)
5. `new_taa = dataclasses.replace(taa_config, **replacements)`.

Fold the rebuilt `taa_config` and the recomputed warmup into the single final
replace (D5):

```python
new_taa = _apply_lbp_overrides(model, lbp_overrides, model_store)
warmup = model_store._derive_warmup(new_taa)
return dataclasses.replace(
    model, taa_config=new_taa, warmup_periods=warmup, **resolved_flat_overrides
)
```

so flat and LBP overrides apply together in one pass and warmup always tracks the
resulting lookbacks.

`_resolve_override_value` is unchanged (LBP values are already the right type
by this point; they never enter that function).

Update the `_apply_overrides` docstring to describe the LBP-alias partition,
seed-from-fallback, strict validation, and warmup recomputation.

---

## Tests

The gap #86 calls out: no test drives an LBP override through `_apply_overrides`
onto a real `Model`. Close it.

**`tests/presentation/test_cli_sweep.py`** (or the CLI coercion test module):

- `_coerce_value("lbp_lengths", "3,6,12")` -> `[3, 6, 12]`.
- `_coerce_value("lbp_units", "M,M,M")` -> `["M", "M", "M"]`.
- `_coerce_value("lbp_weights", "63,21,11,5")` -> `[63, 21, 11, 5]`.
- A per-universe key (`possession_lbp_lengths`) coerces the same way.
- `_coerce_value("lbp_weights", "EQ")` raises `ValueError` (D4 - symbol strings
  are not yet supported).
- **Whitespace / mixed separator:** `_coerce_value("lbp_lengths", "3 6 12")`
  and `"3, 6 ,12"` both -> `[3, 6, 12]` (the spec promises comma-or-whitespace
  splitting).
- **Empty value:** `_coerce_value("lbp_lengths", "")`, whitespace-only `"  "`,
  and separator-only `","` all raise `ValueError` (empty-list guard), never
  return `[]`.

**Twelve-key mapping (`tests/model_store/` or wherever the new module is tested):**

- One exact assertion pinning the **full** `LBP_OVERRIDE_KEYS` mapping (all four
  targets x three sub-fields, with their `(attr, sub_field)` tuples), so a typo
  in any offensive/defensive or units/weights entry is caught. `LBP_OVERRIDE_ITEM_TYPE`
  likewise pinned.

**`tests/test_orchestrator.py`** (end-to-end onto a real `Model` -- the missing
coverage). Parameterize across targets/sub-fields where noted rather than testing
only `possession`/`lengths`. **Starting models must be internally consistent:**
the local `make_model` (test_orchestrator.py:63) builds `lengths=[12]` but leaves
`warmup_periods` at the default `0`; any test that asserts warmup must start from
a model with `warmup_periods=12` (matching its lengths) or the deltas below are
meaningless.

- Single-length sweep value: apply `{lbp_lengths: [6]}` to a model with
  `default_lbp=([12],[M],[100])` -> `default_lbp.lengths == [6]`, units/weights
  unchanged, still valid, and `warmup_periods` recomputed (see below).
- Multi-length without units/weights: `{lbp_lengths: [3,6,12]}` -> raises,
  message names the count mismatch (D1).
- **Sum-to-100 invariant (D1, was uncovered):** `{lbp_weights: [50]}` on a
  single-length default -> raises the sum-to-100 error.
- Multi-length with matching trio: `{lbp_lengths:[3,6,12], lbp_units:[M,M,M],
  lbp_weights:[50,30,20]}` -> new `default_lbp` with all three applied, valid.
- **Full mapping application:** parameterized over all four targets x three
  sub-fields, assert each override lands on the right nested `LbpConfig` field.
  Use a self-consistent trio whose values **differ from the baseline** so the
  assertion actually proves where the value landed (e.g. override to
  `lengths=[3,6]`, `units=[M,M]`, `weights=[70,30]` from a `[12]/[M]/[100]`
  baseline - not a no-op like `weights=[100]` onto an already-`[100]` config).
- Seed-from-fallback (D2), parameterized over possession/offensive/defensive:
  model with `default_lbp` set and the target `None`, apply the target's
  `..._lbp_lengths:[6]` -> that per-universe config materialized from the default
  with `lengths==[6]`; the **other** per-universe configs still `None`; and the
  inherited `units`, `weights`, `weighting` come from the default.
- **D2 ordering:** batch `{"lbp_lengths": [6], "possession_lbp_weights": [100]}`
  where `possession_lbp=None` -> possession is seeded from the *overridden*
  default and asserts `possession_lbp.lengths == [6]` (proves the seed was the
  new default, not the original `[12]`).
- **Prefixed error message (D1):** a possession count mismatch -> the raised
  `ModelError` message contains `possession_lbp_lengths`,
  `possession_lbp_units`, `possession_lbp_weights` (the target-specific hint),
  not just the unprefixed flags.
- **Unresolvable fallback (D2):** per-universe override with `default_lbp=None`
  and no usable fallback -> raises a clear error.
- Non-TAA model (`taa_config is None`) with any LBP override -> raises (D3).
- `default_lbp is None` with a `lbp_lengths` override -> raises (D3 edge).
- **Warmup recompute (D5)**, starting from a consistent model
  (`default_lbp=([12],...)`, `warmup_periods=12`), pin exact results:
  - `{lbp_lengths:[24]}` -> `warmup_periods == 24`.
  - `{lbp_lengths:[6]}` -> `warmup_periods == 6`.
  - default shrinks to `[6]` while a per-universe config holds `[24]` ->
    `warmup_periods == 24` (per-universe max wins).
  - `{lbp_lengths:[6], warmup_periods:20}` (LBP + explicit warmup) -> raises
    (rejected).
- Mixed batch: an LBP override plus a flat field override
  (`{lbp_lengths:[6], start_balance:50000}`) applies both in one pass.

**End-to-end join (parse -> apply), the connection #86 is really about:**

- `_parse_set_arg("lbp_lengths=6")` result fed into `_apply_overrides` lands on
  the nested config.
- `_expand_sweeps([...], ...)[0].overrides` fed into `_apply_overrides` lands on
  the nested config (proves the sweep path, not just hand-built dicts).
- **Real CLI verification** per `docs/AGENTS.md`, against a real single-length
  TAA model so the override stays valid under D1. `TDM` (`configs/tdm.ini`,
  `lbp_lengths: 12`) is the natural target:
  - `tassall TDM --set lbp_lengths=6` -> completes with **no failed summary row**.
  - `tassall TDM --sweep lbp_lengths=[6-7]` -> **two successful runs**, one per
    length.
  Capture the outcome (summary block). If the model name shifted in the TDM
  rework, pick any resolvable single-length TAA model; do not invent a config dir
  or fixture model that does not exist.

Full suite green before and after: `python -m pytest tests/ -v`.

---

## Docs

(There is no `docs/layers/orchestrator.md`; the real targets are below.)

- `docs/layers/presentation.md`: CLI coercion of the LBP aliases, the
  `--set` vs `--sweep` reach split, and supported syntax.
- `docs/layers/model-store.md`: the new `lbp_override_keys.py` grammar module and
  the deliberate reuse of `_validate_lbp` / `_derive_warmup` for override-time
  validation and warmup recompute.
- `docs/ARCHITECTURE.md` orchestration section: `_apply_overrides` now bridges
  flat LBP aliases onto nested `LbpConfig` and re-derives `warmup_periods`.
- `docs/USAGE.md`: fix the LBP `--set`/`--sweep` examples so they are valid under
  D1 (see below), and add the per-universe key form.
- `docs/DECISIONS.md`: addendum (newest-first, no Status field): LBP CLI
  override bridge; strict consistency, no auto-fill (D1); seed-from-fallback with
  default-first ordering (D2); non-TAA / no-default error (D3); `lbp_weights`
  int-list only, symbols deferred to #5 (D4); `warmup_periods` re-derived, mixed
  explicit-warmup batch rejected (D5); INI-level seed shorthand noted as deferred.
- **`contracts.py` docstring only:** `RunSpec.overrides` (contracts.py:146)
  currently states every key must be a valid `Model` field. That is no longer
  true - the twelve LBP aliases are projection keys. Update the docstring to say
  so. **Docstring text only; no dataclass field or shape change** (the
  contracts.py hard rule is about dataclass definitions, which are untouched).

**Fix the false examples (finding #4).** The current cli.py help and
`docs/USAGE.md:131` advertise multi-length examples that now *error* under D1
(e.g. `--set lbp_lengths=3,6,12` alone; `--sweep lbp_lengths=[1-3] [1-3]`;
`--sweep lbp_weights=[1-3]`). Replace them with valid ones, e.g.:

```
tassall TDM --set lbp_lengths=3,6,12 --set lbp_units=M,M,M --set lbp_weights=50,30,20
tassall TDM --sweep lbp_lengths=[1-12]
```

The spec's earlier framing that this merely "makes existing help true" was
inaccurate; single-length sweeps become true, but the multi-length examples must
be corrected, not just unblocked.

---

## Hard constraints

- **No changes** to `contracts.py` **dataclasses** (field lists / shapes), the
  indicator/allocation/simulation layers, or the sweep grammar. A docstring-only
  edit to `RunSpec.overrides` is allowed (see Docs). The bridge lives in the CLI
  coercion step, the new key-grammar module, and the orchestrator application
  step.
- Successful flat non-LBP override resolution and application remain unchanged;
  existing `_apply_overrides` tests pass untouched. The unknown-field diagnostic
  is intentionally extended to also list the LBP aliases (so it is not
  byte-for-byte identical), and the key-partition/warmup-conflict checks run
  ahead of resolution per the step ordering above.
- Naming: `snake_case` files/functions, `UPPER_CASE` constants. Content docs are
  lowercase kebab-case.
- **Style (Matt's preference, not a repo-enforced rule):** avoid em-dashes in new
  prose, comments, and log strings - use plain hyphens. The existing codebase is
  not consistently em-dash-free; this applies to new text only.

## Files

- **Add:** `src/tassall/model_store/lbp_override_keys.py`
- **Modify:** `src/tassall/presentation/cli.py`, `src/tassall/orchestrator.py`,
  `src/tassall/contracts.py` (RunSpec docstring only),
  `tests/presentation/test_cli_sweep.py`, `tests/test_orchestrator.py`,
  a test for the new module (`tests/model_store/`),
  `docs/layers/presentation.md`, `docs/layers/model-store.md`,
  `docs/ARCHITECTURE.md`, `docs/USAGE.md`, `docs/DECISIONS.md`
- **Leave alone:** `contracts.py` dataclass shapes, everything under
  `indicators/`, `allocation/`, `simulation/`; the sweep parse/expand functions
  in cli.py.
