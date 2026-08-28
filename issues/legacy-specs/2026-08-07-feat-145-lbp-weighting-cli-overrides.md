# Kickoff: expose lbp_weighting to --set and --sweep (nested LBP bridge)

Issue: **#145** (`feat`). Suggested branch: `feat/145-lbp-weighting-cli-overrides`.
This PR closes #145.

Read `docs/AGENTS.md` before touching any files.

---

## Problem

`weighting` (PERF / RANK) is a real, hydrated field of every `LbpConfig`
(`contracts.py:295`; parsed by `ModelStore._lbp_from_fields` and
`_collect_universe_lbp_replacements` from the INI `{prefix}lbp_weighting` keys),
but it is **not reachable from the CLI**:

- The flat LBP aliases in `LBP_OVERRIDE_KEYS`
  (`model_store/lbp_override_keys.py`) cover only `lengths` / `units` /
  `weights` sub-fields, not `weighting`.
- `_SCALAR_ENUM_FIELDS` (`cli.py:41`) is `{source, possession_mode}` - no
  weighting key.
- `weighting` is nested inside `LbpConfig` (under `taa_config`), so a bare
  `--set lbp_weighting=RANK` matches no flat `Model` field and today raises
  `Unknown Model field: 'lbp_weighting'`.

So the only way to try PERF vs RANK is to hand-edit the INI, which blocks
sweeping it as an exploration dimension.

This is the direct analogue of #86 (the LBP `lengths`/`units`/`weights` bridge)
and #128 (the scalar `TaaConfig` possession bridge): the field already hydrates;
only the CLI bridge is missing. It differs from both in one way that drives the
whole design (see below): the **field is nested per-universe** (LBP-alias
shaped, four scopes) but its **value is a scalar enum** (`possession_mode`
shaped, PERF/RANK).

---

## Scope

**In scope:** bridge `weighting` through both the CLI coercion step (`--set`),
the sweep parse step (`--sweep`), and the orchestrator application step, across
all four LBP scopes, mirroring the existing `lengths`/`units`/`weights` aliases:

| Flat key                     | `LbpConfig` target       | sub-field   | value  |
|------------------------------|--------------------------|-------------|--------|
| `lbp_weighting`              | `taa_config.default_lbp` | `weighting` | enum   |
| `possession_lbp_weighting`   | `taa_config.possession_lbp` | `weighting` | enum |
| `offensive_lbp_weighting`    | `taa_config.offensive_lbp`  | `weighting` | enum |
| `defensive_lbp_weighting`    | `taa_config.defensive_lbp`  | `weighting` | enum |

Scope decision (owner-approved): **all four**, not model-level only. The field
is structurally parallel to the three existing per-universe sub-fields, so the
four scopes fall out of the same grammar for free, and multi-length exploration
is exactly what wants an independent per-universe weighting knob.

Both paths deposit a **scalar PERF/RANK string** under the flat key in
`RunSpec.overrides`, and the orchestrator routes it through the existing LBP
rebuild path onto the nested `LbpConfig.weighting`, re-running the same semantic
validation the INI loader runs (so a CLI override can never produce a state the
INI loader would have rejected).

**`--set` vs `--sweep` grammar (owner-approved).**

- `weighting` is a **scalar enum**, so it rides the **scalar-enum brace-set
  sweep grammar** (`_parse_scalar_enum_sweep`, the path `source` and
  `possession_mode` already use): `--sweep "lbp_weighting={PERF,RANK}"`. It
  cannot use the numeric-glob path (`_parse_glob` does `int(token)` and would
  raise) nor the weight-symbol path (its sub-field is `weighting`, not
  `weights`, so `_is_weight_alias` is `False`).
- `--set lbp_weighting=RANK` (and the three per-universe forms) also work.

**Folded-in validation gap (owner-approved, closes a latent hole).** `weighting`
is unvalidated everywhere today: `_lbp_from_fields` (`model_store.py:579`) does
`fields.get("weighting") or "PERF"` then `.strip().upper()` with **no membership
check**, and the consumer (`indicators/lbp.py:130`) treats anything-not-`PERF`
as `RANK`. So an INI typo like `lbp_weighting = RNAK` silently runs as **RANK**
today - the opposite of PV's "Weight by performance" default. This spec adds a
single shared validator and wires it into the CLI override path and every INI
hydration path so a **present-but-invalid** value can never reach a constructed
`LbpConfig` through hydration or a weighting alias.

The default/blank semantics are **path-specific** - do not overstate them as a
uniform "blank -> PERF" (they are not):

| Path | absent | blank | invalid |
|------|--------|-------|---------|
| INI standalone default / no-default universe (`_lbp_from_fields`) | `PERF` | `PERF` | raise |
| INI seeded per-universe (`_collect_universe_lbp_replacements` -> `_seed_and_validate_lbp`) | inherit seed | **inherit seed** (blank drops the field, so weighting inherits the seed's value, possibly `RANK`) | raise |
| CLI `--set` | n/a | **rejected** by presentation (empty token) | raise (at override application) |
| CLI `--sweep` | n/a | rejected (empty brace element) | raise per-variant (at override application) |

Membership validation lives in the Model Store **override-application / hydration**
step, not at the "CLI boundary" (presentation only coerces the token type and
rejects empties). This mirrors the `possession_mode` precedent (absent ->
`ABSOLUTE` default; present-but-invalid -> `ModelError`, never silently
defaulted), including that the seeded-per-universe INI path inherits on blank
rather than resetting to the standalone default.

**Out of scope (do not implement):**

- Any change to `contracts.py` **dataclasses** (field lists / shapes). `weighting`
  already exists on `LbpConfig`. Adding two module-level string constants
  (`LBP_WEIGHTING_PERF` / `LBP_WEIGHTING_RANK`, next to `POSSESSION_MODE_*` at
  `contracts.py:37-38`) is allowed and expected; it is not a dataclass change. A
  docstring-only edit to `RunSpec.overrides` is allowed (see Docs).
- Any change to the indicator / allocation / simulation / signals layers, incl.
  `indicators/lbp.py`. The PERF/RANK consumer logic is unchanged; adopting the
  new constants there is a tempting cleanup but is out of scope (no behavioral
  change to indicators). The literal `"PERF"`/`"RANK"` in `lbp.py:130,177` stay.
- Bridging any other `LbpConfig` or `TaaConfig` field.
- Any new numeric-glob / ticker / weight-symbol grammar. The only sweep-side
  touches are: adding the four weighting keys to `_SCALAR_ENUM_FIELDS`,
  generalizing `_parse_scalar_enum_sweep`'s case-normalization to cover them, and
  extending `_SCALAR_ENUM_EXAMPLES`.
- No behavioral change to warmup: `weighting` does not affect warmup, and the
  existing LBP-branch warmup recompute stays as-is (a no-op re-derivation when
  only weighting changed, since lengths are untouched).

---

## Design decisions (owner-approved)

**D1 - extend the existing LBP grammar constant; do not invent a new one.** Add
the four weighting keys to `LBP_OVERRIDE_KEYS`
(`model_store/lbp_override_keys.py`), each mapping to
`("<scope>_lbp", "weighting")` (default scope maps to `("default_lbp",
"weighting")`), and add `"weighting": str` to `LBP_OVERRIDE_ITEM_TYPE`. This is
the single source of truth already consumed by `_coerce_value` (`--set`),
`_split_override_groups` / `_group_lbp_overrides` (orchestrator application), and
the `_rebuild_lbp_target` alias-list diagnostic - so the four keys become valid
override keys, partition as LBP overrides, and appear in the "Override flags for
this target" hint automatically. Pure, stdlib only.

**D2 - `weighting` is an LBP-alias by target, a scalar-enum by value; keep those
two facts in the layers that own them.**

- **Target routing** (which nested `LbpConfig` to rebuild, all four scopes) is
  owned by `LBP_OVERRIDE_KEYS` and the existing orchestrator LBP path. Reuse it
  unchanged in shape: `_group_lbp_overrides` sets
  `groups[target_attr]["weighting"] = <scalar str>`, and `_seed_and_validate_lbp`
  applies it via `dataclasses.replace(seed, weighting=...)`.
- **Value coercion** is scalar, not a list. Unlike `lengths`/`units`/`weights`,
  a weighting value is one token. So `_coerce_lbp_override` (`cli.py:163`) grows
  a `sub_field == "weighting"` branch that requires **exactly one** token and
  returns it as a plain `str` (no membership check here - that is the apply
  step's job, mirroring how `possession_mode` coercion leaves normalization to
  the orchestrator). A multi-token `--set lbp_weighting=PERF,RANK` raises a clear
  "requires a single value" error, directing multi-value use to `--sweep`.
- **Sweep parse** is scalar-enum. Add the four keys to `_SCALAR_ENUM_FIELDS`
  (`cli.py:41`) so `_parse_sweep_arg` routes them to `_parse_scalar_enum_sweep`.

Net effect: `RunSpec.overrides` carries a **scalar PERF/RANK string** under each
weighting key on both `--set` and `--sweep`, and the orchestrator LBP path
handles both identically.

**D3 - one shared validator, reused by CLI override and INI hydration (closes
the folded gap).** Add `ModelStore._normalize_and_validate_weighting(model_name,
weighting, field_label="lbp_weighting") -> str`:

- `None` or empty/whitespace -> `LBP_WEIGHTING_PERF` (the PV-aligned default;
  only reached where a default is appropriate - see the callers below).
- else `.strip().upper()`; if not in `(LBP_WEIGHTING_PERF, LBP_WEIGHTING_RANK)`,
  raise `ModelError(f"Model '{model_name}': '{field_label}' must be PERF or "
  f"RANK, got {normalized!r}")`. `field_label` lets a per-universe failure name
  the actual key (e.g. `possession_lbp_weighting`), not a generic `lbp_weighting`
  (see the diagnostic note below).

Reuse boundary (Codex-corrected): this closes the gap for **all INI hydration
paths and all four weighting aliases**. It does **not** turn `weighting` into a
universal `LbpConfig` invariant - a direct `LbpConfig(...)` construction, a direct
flat `taa_config` override, or the flat-only fast-path
`dataclasses.replace` (`orchestrator.py:901`) still bypass it. That is acceptable
for this CLI app (dataclass-level validation is prohibited by the hard rules);
the spec claims coverage of the hydration and alias paths, not "no path can
smuggle a value past."

Call it wherever a `weighting` value is finalized on those paths:

- `_lbp_from_fields` (`model_store.py:579`): replace `weighting =
  fields.get("weighting") or "PERF"` + `.strip().upper()` with
  `weighting = self._normalize_and_validate_weighting(model_name,
  fields.get("weighting"), field_label=<weights_key-derived weighting key>)`.
  Covers the INI **default** parse and the **no-default per-universe** parse
  (absent/blank -> PERF here, which is correct for standalone construction). This
  is the behavior change that closes the gap (invalid now raises instead of
  silently RANK). Derive the field label from the same prefix `_lbp_from_fields`
  already receives via `weights_key` (e.g. `possession_lbp_weighting`) so a
  no-default `possession_lbp_weighting=FOO` names the real key.
- `_seed_and_validate_lbp` (`model_store.py:588`): when `"weighting"` is among
  `replacements`, normalize+validate the resolved `candidate.weighting` and store
  the normalized value. Covers the INI **seeded per-universe** parse **and every
  CLI override** (both `default_lbp` and per-universe rebuilds flow through
  `_rebuild_lbp_target` -> `_seed_and_validate_lbp`). Gate on `"weighting" in
  replacements` so existing no-weighting override paths are byte-for-byte
  unchanged. Pass the alias/key as `field_label` (the caller knows the target).
- `_collect_universe_lbp_replacements` (`model_store.py:660,669-670`): unchanged
  in behavior - a **blank** `{prefix}lbp_weighting` still drops the field so the
  seed's weighting is inherited (per the D-scope table); a **present** value is
  stored (drop the local `.upper()` and let `_seed_and_validate_lbp` be the single
  normalization site).

**Per-universe diagnostic (Codex-required).** Two current call paths would
otherwise mislabel a per-universe failure:

- The seeded-universe wrapper in `_parse_universe_lbp`
  (`model_store.py:721-725`) appends only `{lengths,units,weights}` keys to the
  error - it **omits `{prefix}lbp_weighting`**. Add the weighting key to that
  appended list.
- The no-default universe path returns `_lbp_from_fields` **before** that wrapper
  (`model_store.py:701-706`), so its error must already carry the right key - hence
  the `field_label` derivation in `_lbp_from_fields` above.

The `ModelError` a bad **override** raises inside `_seed_and_validate_lbp` is
caught by `_rebuild_lbp_target`'s `except ModelError` (`orchestrator.py:715`) and
re-raised with the per-target alias list appended - which now automatically
includes `<scope>_lbp_weighting` via D1.

**D4 - re-run the BREADTH+RANK cross-check after a weighting-affecting override.
This is the crux, and it is where #145 diverges from #128.** #128's D3 note
argued that "an LBP-only override can never newly trip BREADTH+RANK - no LBP
alias changes `LbpConfig.weighting`." **That premise stops being true the moment
this feature ships**, because `lbp_weighting` / `possession_lbp_weighting` are
now LBP aliases that change exactly that. `_validate_breadth_not_rank`
(`model_store.py:755`) rejects a BREADTH possession model whose effective
possession weighting (`possession_lbp or default_lbp`) is RANK. Two new CLI
trip-vectors:

- `--set lbp_weighting=RANK` on a BREADTH model with `possession_lbp = None`:
  the possession universe falls back to the now-RANK default -> must be rejected.
- `--set possession_lbp_weighting=RANK` on a BREADTH model -> must be rejected.
- (`offensive_lbp_weighting` / `defensive_lbp_weighting` never touch the
  possession universe, so they never trip it - but see the gating below; a
  simple "any weighting override present" gate is safe because the check itself
  is scoped to the possession universe.)

Today `_apply_lbp_overrides` never calls `_validate_breadth_not_rank`; only
`_apply_taa_scalar_overrides` (the `possession_mode` path from #128) does. So an
**LBP-weighting-only** batch (no TAA override) on an already-BREADTH INI model
would sail straight through. Close it.

**Chosen mechanism: a single final cross-check in `_apply_overrides`, run against
the fully-composed `taa_config`.** Move the `_validate_breadth_not_rank` call out
of `_apply_taa_scalar_overrides` and run it **once** at the end of
`_apply_overrides`, after both the LBP rebuild (step 3) and the scalar TAA
overrides (step 4), whenever the run took the taa_config-rebuild branch (i.e.
`lbp_overrides or taa_overrides`). Rationale:

- Correctness against a mode change in the same batch. The check **must** see the
  final possession_mode, not a stale one. Consider `--set
  possession_lbp_weighting=RANK --set possession_mode=ABSOLUTE` on a BREADTH-INI
  model: the final config is ABSOLUTE+RANK, which is **valid**. A check run early
  (inside the LBP branch, against the not-yet-overridden BREADTH mode) would
  wrongly reject it. Conversely `--set lbp_weighting=RANK --set
  possession_mode=BREADTH` on an ABSOLUTE-INI model composes to BREADTH+RANK and
  **must** be rejected. Only a single check against the final config is correct
  for both. Centralizing it removes the gating subtlety entirely.
- It **relocates** (does not duplicate) #128's check. `_apply_taa_scalar_overrides`
  keeps doing the mode/threshold normalize-and-replace via
  `_normalize_and_validate_possession_fields`; it just no longer runs the
  cross-check itself. The final `_apply_overrides` check backstops every path:
  LBP-only weighting, TAA-only mode, and the composed case. This is a small,
  deliberate touch to freshly-merged #128 code - call it out in the PR.

The check reads the final `new_taa`:
`model_store._validate_breadth_not_rank(model.name, new_taa.possession_mode,
new_taa.possession_lbp, new_taa.default_lbp)`. It is idempotent and cheap; a
non-weighting, non-mode rebuild (e.g. `lbp_lengths` only) re-runs it against an
unchanged-weighting config and passes, exactly as hydration would - no behavior
change for those.

(Alternative considered and rejected: keep #128's in-`_apply_taa_scalar_overrides`
check and add a separately-gated LBP-branch check for the TAA-absent case. Per
Codex, that alternative is **also correct** - `_apply_taa_scalar_overrides` runs
after the LBP rebuild, so it already sees the final LBP state, and gating the
extra check on "no TAA override present" makes the two checks mutually exclusive,
each seeing the correct final mode; there is no stale-mode bug. The single final
check is preferred purely on **maintainability**: one invariant owned in one
place, no fragile mutually-exclusive gating to keep in sync as paths evolve. The
stale-mode hazard is real only for a naive check placed *early inside* the LBP
branch, which is not the alternative being weighed - do not use "the alternative
is incorrect" as the rationale.)

**D5 - per-variant sweep errors, not a batch crash.** A `--sweep
"lbp_weighting={PERF,RANK}"` on a BREADTH model must produce a clean **failed
run row** for the RANK variant (surfacing the `_validate_breadth_not_rank`
`ModelError`) while the PERF variant runs, not abort the batch. Failure isolation
lives in `run_batch`'s per-RunSpec try/except (`orchestrator.py:206`), **not** in
`_apply_overrides` - so per Codex, the pinning test must be a real `run_batch`
end-to-end assertion, not two separate `_apply_overrides` calls (those only prove
apply raises, not that the batch survives and records a failed row). See Tests.

**D6 - canonical stored values and labels.** Sweep tokens are uppercased at parse
time so the stored value and the Excel/summary variant label are canonical.
Generalize `_parse_scalar_enum_sweep` (`cli.py:573`): today it uppercases only
for `param == "possession_mode"`. Uppercase for the four weighting keys too;
leave `source` untouched (its registry keys are case-sensitive external
contracts). Implement with a small predicate/constant, e.g.
`_CASE_NORMALIZED_ENUM_FIELDS = {"possession_mode", "lbp_weighting",
"possession_lbp_weighting", "offensive_lbp_weighting",
"defensive_lbp_weighting"}`, rather than growing the inline `if`. Add
`_SCALAR_ENUM_EXAMPLES` entries (`cli.py:44`) so the "requires a brace set"
diagnostic reads `lbp_weighting={PERF,RANK}` (one entry per weighting key, all
`"PERF,RANK"`).

`_sweep_override_and_label` (`cli.py:750`) needs **no change**: weighting keys are
not in `TAA_OVERRIDE_TYPES` (so `_scalar_projection_override` returns `None`), not
ticker-list fields, and arrive as `str`, so they hit the existing scalar-str
branch. That branch already stores the scalar (not `[value]`) when `param in
_SCALAR_ENUM_FIELDS` - which now includes the weighting keys - and labels
`f"{param}={value}"`. Verify with a test; do not edit the function.

---

## Implementation

### 1. Constants + grammar - `contracts.py`, `model_store/lbp_override_keys.py`

- `contracts.py`: add `LBP_WEIGHTING_PERF = "PERF"` / `LBP_WEIGHTING_RANK =
  "RANK"` next to `POSSESSION_MODE_*` (`contracts.py:37-38`). Constants only; no
  dataclass change.
- `lbp_override_keys.py`: add the four `<scope>_lbp_weighting` keys to
  `LBP_OVERRIDE_KEYS` and `"weighting": str` to `LBP_OVERRIDE_ITEM_TYPE`.

### 2. Model Store - `model_store/model_store.py`

- Add `_normalize_and_validate_weighting(model_name, weighting,
  field_label="lbp_weighting") -> str` (D3), using the new constants (no
  duplicated string literals).
- Wire it into `_lbp_from_fields` (deriving `field_label` from the prefix) and
  `_seed_and_validate_lbp` (gated on `"weighting" in replacements`, passing the
  alias as `field_label`); defer normalization in
  `_collect_universe_lbp_replacements` (D3).
- Widen the seeded-universe error wrapper in `_parse_universe_lbp`
  (`model_store.py:721-725`) to include `{prefix}lbp_weighting` in the appended
  field list (D3 diagnostic).
- No signature change to `_validate_breadth_not_rank`; it is reused as-is by D4.

### 3. Presentation - `presentation/cli.py`

- `_SCALAR_ENUM_FIELDS` (`cli.py:41`): add the four weighting keys.
- `_SCALAR_ENUM_EXAMPLES` (`cli.py:44`): add `"PERF,RANK"` for each (D6).
- `_coerce_lbp_override` (`cli.py:163`): add the `sub_field == "weighting"`
  scalar branch (exactly one token -> `str`; multi-token raises) (D2).
- `_parse_scalar_enum_sweep` (`cli.py:573`): generalize case-normalization to the
  weighting keys via the new `_CASE_NORMALIZED_ENUM_FIELDS` predicate (D6).
- Update `_coerce_value` docstring (weighting is a scalar-str LBP alias). No
  change to `_parse_set_arg`, `_sweep_override_and_label`, or any numeric/ticker
  path.
- `--help` epilog (`cli.py:1126`): add examples
  `tassall TDM --set lbp_weighting=RANK` and
  `tassall TDM --sweep "lbp_weighting={PERF,RANK}"`; extend the `--set` value-format
  block with a `str` weighting example. Keep the single-length no-op caveat in
  USAGE, not `--help` (too verbose for the epilog).

### 4. Orchestrator - `orchestrator.py`

- `_apply_overrides` (`orchestrator.py:865`): after building `new_taa` from the
  LBP rebuild (step 3) and the scalar TAA overrides (step 4), run the **single**
  `_validate_breadth_not_rank(model.name, new_taa.possession_mode,
  new_taa.possession_lbp, new_taa.default_lbp)` whenever the rebuild branch was
  taken (`lbp_overrides or taa_overrides`) (D4). Extract into a tiny helper if
  needed to hold complexity.
- `_apply_taa_scalar_overrides` (`orchestrator.py:826`): **remove** its own
  `_validate_breadth_not_rank` call (relocated to `_apply_overrides`); keep the
  mode/threshold normalize-and-replace. Update its docstring.
- No change to `_split_override_groups`, `_group_lbp_overrides`,
  `_rebuild_lbp_target`, `_apply_lbp_overrides`, or `_resolve_override_value`
  (the weighting value is a scalar str already handled by the LBP grouping;
  `_group_lbp_overrides`'s empty-list guard is skipped for a scalar).

---

## Tests

**Mapping pin (`tests/model_store/test_lbp_override_keys.py`):** assert the four
new `LBP_OVERRIDE_KEYS` weighting entries and their `("<scope>_lbp", "weighting")`
targets, and `LBP_OVERRIDE_ITEM_TYPE["weighting"] is str`.

**`tests/presentation/test_cli_sweep.py`** (CLI coercion + sweep parse):

- `_coerce_value("lbp_weighting", "RANK")` -> `"RANK"` (str, unchanged - no
  membership/uppercase here). Same for `possession_lbp_weighting`.
- `_coerce_value("lbp_weighting", "rank")` -> `"rank"` (normalization deferred).
- `_coerce_value("lbp_weighting", "")` raises (empty).
- `_coerce_value("lbp_weighting", "PERF,RANK")` / `"PERF RANK"` raises
  ("single value"; direct to `--sweep`).
- `_parse_sweep_arg("lbp_weighting={PERF,RANK}")` -> `("lbp_weighting",
  ["PERF","RANK"])`; case-insensitive `{perf,rank}` -> `["PERF","RANK"]` (D6).
- Non-brace `lbp_weighting=PERF` raises "requires a brace set" naming
  `lbp_weighting` with the `{PERF,RANK}` example (D6); empty brace `{}` raises
  naming the field.
- `_expand_sweeps("<model>", ["lbp_weighting={PERF,RANK}"], ...)` -> two
  RunSpecs whose `overrides["lbp_weighting"]` store the **scalar** `"PERF"` /
  `"RANK"`, labels `lbp_weighting=PERF` / `=RANK`.
- Per-universe: `_parse_sweep_arg("possession_lbp_weighting={PERF,RANK}")` and
  its `_expand_sweeps` analogue.

**`tests/test_orchestrator.py`** (end-to-end onto a real `Model` with a
`default_lbp` present):

- `_apply_overrides(model, {"lbp_weighting": "RANK"}, store)` ->
  `taa_config.default_lbp.weighting == "RANK"`; other scopes unchanged.
- Case-insensitive `{"lbp_weighting": "rank"}` -> `"RANK"`; whitespace `" rank "`
  same.
- Invalid `{"lbp_weighting": "FOO"}` -> raises `ModelError` "must be PERF or
  RANK", with the per-target alias list appended (from `_rebuild_lbp_target`).
- `{"possession_lbp_weighting": "RANK"}` on a model with `possession_lbp = None`
  and an ABSOLUTE possession mode -> materializes `possession_lbp` seeded from
  the default with `weighting == "RANK"`; accepted (ABSOLUTE).
- **BREADTH+RANK, the D4 cases:**
  - BREADTH-INI model, all PERF, `possession_lbp = None`. `{"lbp_weighting":
    "RANK"}` -> possession falls back to the now-RANK default -> **raises**
    (LBP-only override newly trips it: the #145 delta from #128).
  - Same model, `{"possession_lbp_weighting": "RANK"}` -> **raises**.
  - Same model, `{"offensive_lbp_weighting": "RANK"}` -> **accepted** (offensive
    weighting never touches the possession universe).
  - Composed, mode->BREADTH: ABSOLUTE-INI model, `{"lbp_weighting": "RANK",
    "possession_mode": "BREADTH"}` -> final BREADTH+RANK -> **raises** (proves the
    check runs against the final composed config).
  - Composed, mode->ABSOLUTE (the correctness case): BREADTH-INI model,
    `{"possession_lbp_weighting": "RANK", "possession_mode": "ABSOLUTE"}` ->
    final ABSOLUTE+RANK -> **accepted** (proves the check uses the final, not the
    stale, possession_mode - this is what breaks under any early/gated LBP-branch
    check).
  - **Explicit-PERF-possession acceptance (Codex-added):** BREADTH-INI model with
    an explicit PERF `possession_lbp` (non-None), `default_lbp.weighting` left at
    default. `{"lbp_weighting": "RANK"}` -> **accepted** (the default is not the
    effective possession config, so the possession universe stays PERF).
- **All-four-scope routing (Codex-added):** a parameterized test that each of
  `{lbp_weighting, possession_lbp_weighting, offensive_lbp_weighting,
  defensive_lbp_weighting}` = `"RANK"` lands on the correct nested `LbpConfig`
  and leaves the others untouched (explicitly include `defensive_lbp_weighting`,
  the scope with no other coverage).
- **Warmup no-op:** a weighting-only override leaves `warmup_periods` equal to the
  pre-override derived value.
- **#128 relocation regression guard (two distinct cases, Codex-clarified):**
  (a) a possession_mode-only override that composes to BREADTH+RANK still
  **raises**; (b) a possession_mode-only override on a self-consistent model still
  **passes**. Both must behave exactly as before the `_validate_breadth_not_rank`
  relocation.

**INI hydration (folded gap, `tests/model_store/test_model_store.py`):**

- INI `lbp_weighting = RANK` hydrates `default_lbp.weighting == "RANK"`
  (behavior preserved); `= rank` -> `"RANK"`.
- INI `lbp_weighting = FOO` -> **raises** `ModelError` naming `lbp_weighting`
  (was silently RANK before - the intentional behavior change).
- **Per-universe diagnostic, both paths (Codex-required):**
  - Seeded (model has a default LBP): INI `possession_lbp_weighting = FOO` ->
    **raises**, and the message names `possession_lbp_weighting` (from the widened
    `_parse_universe_lbp` wrapper), not generic `lbp_weighting`.
  - No-default universe (model has no default LBP but full per-universe fields):
    INI `possession_lbp_weighting = FOO` with `possession_lbp_lengths` present ->
    **raises**, message names `possession_lbp_weighting` (from the
    `field_label` derivation in `_lbp_from_fields`).
- **Seeded-blank inheritance (Codex-required):** a model whose default weighting
  is `RANK` and a per-universe section that sets other fields but leaves
  `possession_lbp_weighting` **blank** -> the seeded `possession_lbp.weighting`
  **inherits `RANK`** (blank drops the field), it does **not** reset to `PERF`.
  Pins the path-specific blank semantics.
- Absent (standalone) -> `PERF` default (unchanged).

**Per-variant sweep error (D5, mandatory `run_batch` end-to-end, Codex-required).**
Not two `_apply_overrides` calls - a real `run_batch` over the two RunSpecs from
`_expand_sweeps(..., ["lbp_weighting={PERF,RANK}"])` against a BREADTH model whose
possession universe falls back to the default (so RANK trips). Assert:

- two records returned;
- the PERF record succeeded (`failed` is False);
- the RANK record has `failed == True`, preserves its `lbp_weighting=RANK` variant
  label, and its error carries the BREADTH/RANK message;
- downstream execution ran only for the PERF spec (the batch did not abort).

**Real CLI verification** per `docs/AGENTS.md` (targets named per Codex; confirm
they resolve):

- Multi-length divergence (force multi-length so PERF != RANK, on an ABSOLUTE
  model): `tassall TDM --set lbp_lengths=3,6,12 --sweep "lbp_weighting={PERF,RANK}"
  --excel-summary` -> **two successful runs with distinct results**. Capture the
  summary block.
- Single-length no-op caveat (both identical): `tassall TDM --sweep
  "lbp_weighting={PERF,RANK}" --excel-summary` (TDM default is single length) ->
  two successful runs with **identical** results - demonstrates the documented
  no-op.
- Per-variant failure isolation: `tassall BAA-Balanced --sweep
  "lbp_weighting={PERF,RANK}"` -> **PERF row succeeds, RANK row is a clean failed
  row**, batch does not crash. (`BAA-Balanced` is BREADTH with no explicit
  possession LBP, so its RANK variant falls back to the now-RANK default and trips
  BREADTH+RANK; `configs/baa.ini:31`. `BAA-Aggressive` has an explicit PERF
  possession LBP and would *not* demonstrate the failure.)
- `tassall TDM --set lbp_weighting=RANK` -> completes, no failed row.
- `tassall TDM --set lbp_weighting=FOO` -> clean argparse/error message.

Full suite green before and after: `python -m pytest tests/ -v`.

---

## Docs

- `docs/layers/presentation.md`: the four weighting aliases; `--set` scalar
  coercion + `--sweep` scalar-enum brace-set grammar (`{PERF,RANK}`); the reused
  `_SCALAR_ENUM_FIELDS` / `_parse_scalar_enum_sweep` path and case-normalization.
- `docs/layers/model-store.md`: `LBP_OVERRIDE_KEYS` now includes the `weighting`
  sub-field across four scopes; the shared `_normalize_and_validate_weighting`
  validator reused by INI hydration **and** CLI override (closing the prior
  silent-invalid gap); the BREADTH+RANK cross-check now re-run for
  weighting-affecting overrides.
- `docs/USAGE.md`: `--set` / `--sweep` examples for `lbp_weighting` and the
  per-universe forms; **the single-length no-op caveat** (on a single-length LBP
  config, PERF and RANK are behaviorally identical - rank is a monotonic relabel
  of the one return - so the payoff is in multi-length models); note the
  PV-aligned `PERF` default and that an invalid value is now rejected.
- `docs/ARCHITECTURE.md` orchestration section: `_apply_overrides` now bridges
  `weighting` onto the nested `LbpConfig`, and the BREADTH+RANK invariant is
  validated once against the fully-composed `taa_config`.
- `docs/DECISIONS.md`: addendum (newest-first, no Status field): the `weighting`
  CLI bridge (LBP-target + scalar-enum-value hybrid, four scopes, D1/D2); the
  shared validator closing the INI silent-invalid gap (D3); relocation of the
  BREADTH+RANK cross-check to a single final check in `_apply_overrides` so a
  weighting-only or mode-composed override is validated against the final config
  (D4). Reference that this revisits #128's "LBP overrides never trip
  BREADTH+RANK" note, now superseded.
- `contracts.py` **docstring only** if `RunSpec.overrides` does not already cover
  weighting as a projection key: note the four weighting aliases. No dataclass
  change.

---

## Hard constraints

- **No changes** to `contracts.py` **dataclasses** (only the two module-level
  constants) or to the indicator / allocation / simulation / signals layers
  (incl. `lbp.py`). Sweep-grammar changes are limited to `_SCALAR_ENUM_FIELDS`,
  `_SCALAR_ENUM_EXAMPLES`, and `_parse_scalar_enum_sweep`'s case-normalization.
- The INI hydration validators are **reused** (the new
  `_normalize_and_validate_weighting` is shared by hydration and override;
  `_validate_breadth_not_rank` reused as-is, only relocated), never reimplemented
  in the orchestrator.
- **Intentional behavior changes**, both to be called out in the PR: (a) an
  invalid `weighting` value in an INI now raises instead of silently running as
  RANK; (b) `_validate_breadth_not_rank` is relocated from
  `_apply_taa_scalar_overrides` to a single final check in `_apply_overrides` and
  now also fires for weighting-affecting LBP-only overrides. Ordinary valid
  flat-only, LBP-only (non-weighting), and possession-mode override behavior is
  otherwise unchanged.
- Naming: `snake_case` files/functions, `UPPER_CASE` constants. Content docs are
  lowercase kebab-case.
- **Style (Matt's preference, not a repo-enforced rule):** avoid em-dashes in new
  prose, comments, and log strings; use plain hyphens. Applies to new text only.

## Complexity (xenon gate: max-absolute B, CC <= 10)

Run the full local CI set before pushing (ruff, mypy, the xenon complexity gate,
pytest). New branches must land in helpers, not inflate existing functions.
Codex-measured current CC (all within the B / CC<=10 budget, headroom confirmed):

| Function                    | Current CC |
|-----------------------------|-----------:|
| `_coerce_lbp_override`      |          6 |
| `_parse_scalar_enum_sweep`  |          8 |
| `_seed_and_validate_lbp`    |          4 |
| `_apply_overrides`          |          8 |
| `_sweep_override_and_label` |          9 |
| `_resolve_override_value`   |         10 |

- `_coerce_lbp_override` (6) - the weighting branch is one added `if`; fine.
- `_parse_scalar_enum_sweep` (8) - route case-normalization through the
  `_CASE_NORMALIZED_ENUM_FIELDS` predicate instead of growing the inline `if`.
- `_apply_overrides` (8) - the final cross-check is one call; wrap in a helper if
  it pushes CC over budget.
- `_seed_and_validate_lbp` (4) - the gated normalize is one `if`; ample headroom.
- **`_resolve_override_value` is at the ceiling (10) - do not touch it** (it needs
  no change here anyway).

Re-measure with radon before/after and confirm `xenon` passes locally before
pushing.

## Files

- **Modify:** `contracts.py` (two constants + optional RunSpec docstring),
  `src/tassall/model_store/lbp_override_keys.py`,
  `src/tassall/model_store/model_store.py`,
  `src/tassall/presentation/cli.py`, `src/tassall/orchestrator.py`,
  `tests/model_store/test_lbp_override_keys.py`,
  `tests/model_store/test_model_store.py`,
  `tests/presentation/test_cli_sweep.py`, `tests/test_orchestrator.py`,
  `docs/layers/presentation.md`, `docs/layers/model-store.md`,
  `docs/ARCHITECTURE.md`, `docs/USAGE.md`, `docs/DECISIONS.md`
- **Leave alone:** `contracts.py` dataclass shapes; everything under
  `indicators/`, `allocation/`, `simulation/`, `signals/`; the numeric-glob,
  ticker, and weight-symbol sweep parse/expand paths in `cli.py`;
  `_sweep_override_and_label` (verified by test, not edited).
