# feat: per-universe LBP seed-from-default at INI hydration (CLI/INI parity)

**Type:** Feature
**Issue:** #102
**Status of this spec:** v3, GO after two Codex spec reviews (2026-07-29).
- v2: shared-helper design adopted (open Q2 -> B); precise "field present";
  weighting `.strip().upper()`; D3 error enrichment; both `baa.ini` sections; tests.
- v3: error-contract precision so the Orchestrator refactor is provably
  behavior-preserving - verbatim `context` labels, type-branched CLI error paths
  (symbol vs validation), corrected parity-test contract, a units-sensitive KW test,
  and a ConfigParser-cascade test.

**Files:**
`src/tassall/model_store/model_store.py` (hydration + shared helper),
`src/tassall/orchestrator.py` (CLI path refactored to consume the shared helper),
plus docs and tests (listed at the end).

---

## Context

A model's `taa_config` has a model-level `default_lbp` and three optional
per-universe overrides (`possession_lbp`, `offensive_lbp`, `defensive_lbp`).
A universe with no override inherits `default_lbp` wholesale.

**The CLI already seeds from the default** (decision D2 in #86).
`tassall MODEL --set offensive_lbp_lengths="1 3 6"` seeds `offensive_lbp` from the
effective `default_lbp` and overrides only `lengths`. Mechanism (`orchestrator.py`):
`_rebuild_lbp_target(current=None, fallback=default_lbp, group={"lengths": [...]})`
sets `current = fallback`; `_resolve_lbp_override_symbol` resolves any weight symbol
against the effective lengths/units; `dataclasses.replace(current, **group)`; then
`_validate_lbp_override` calls `model_store._validate_lbp` with the label
`"offensive LBP override"` and, on failure, appends the CLI alias hint. A symbol
failure is raised earlier by `_resolve_lbp_override_symbol` as
`"Model 'X': 'lbp_weights' symbol '-KW': <cause>"` with the `ValueError` preserved
as `__cause__`. A length-count mismatch errors in `_validate_lbp`
(confirmed `model_store.py:967`).

**INI hydration does NOT.** `_parse_lbp_config` (`model_store.py:504`) triggers a
per-universe config only when `<prefix>lbp_lengths` is present, builds a *fully
independent* config (unspecified `units` -> `["M"]*n`, `weights` -> equal, never
inheriting the default), and **silently drops** `<prefix>lbp_units`/`_weights`/
`_weighting` when `_lengths` is absent (returns `None` immediately).

## Goal

Give INI hydration the CLI's seed-from-default behavior via a **shared core**, so
the two paths cannot drift (the motivating pain: repeated CLI/INI divergences).

---

## Design decisions

### D1 - Trigger on any per-universe field present (precisely defined)

Present = any of `<prefix>lbp_lengths`, `<prefix>lbp_units`, `<prefix>lbp_weights`,
`<prefix>lbp_weighting` has a **non-empty effective value after the ConfigParser
cascade** (so a value inherited from `[DEFAULT]` counts). Treat blank as absent.
Only non-empty keys enter the `replacements` dict - never pass `lengths=None` into
`dataclasses.replace`. If nothing is present, inherit `default_lbp` (return `None`).

### D2 - Seed from `default_lbp`, override only specified sub-fields

When triggered and a `default_lbp` exists, in this exact order:
1. Parse supplied `lengths`/`units` into `replacements` (non-empty only).
2. Effective lengths/units = supplied value else the seed's.
3. Resolve a supplied weight **symbol** against those *effective* lengths/units; a
   supplied int-list is used as-is; absent -> inherit the seed's weights.
4. Normalize a supplied `weighting` with `.strip().upper()` (D3a).
5. `dataclasses.replace(default_lbp, **replacements)` (single replace).
6. Validate the finished candidate (`_validate_lbp`).

### D3 - Length-count mismatch ERRORS OUT, enriched caller-side

No silent fallback. The **shared helper** raises a neutral `ModelError` from
`_validate_lbp` (which names the display label + the three counts). The **INI
caller** catches it and enriches with the offending prefixed keys
(`offensive_lbp_lengths/_units/_weights`); the **CLI caller** appends its alias
hint (unchanged). Enrichment is caller-side because `_validate_lbp` names the label
+ counts but not the keys.

**Verbatim context label.** The helper passes `context` **verbatim** to
`_validate_lbp` - it does NOT append `" LBP"`. Callers pass the complete label:
- INI caller: `"offensive LBP"` (matches today's INI default-parse label).
- CLI caller: `"offensive LBP override"` (matches today's CLI text exactly).

### D3a - `weighting` normalization

A supplied `<prefix>lbp_weighting` is normalized `.strip().upper()` as the default
parser does; otherwise lowercase `rank` survives and bypasses
`_validate_breadth_not_rank` (which compares `== "RANK"`).

### D4 - No-default case keeps today's behavior (and stops being silent)

No `default_lbp` to seed from: a triggered universe must be self-sufficient -
require non-empty `lengths` (else `ModelError`), then reuse today's independent
parse (`M` units / equal weights / `PERF`). `_validate_lbp_override_completeness`
(no default => all three universes) is preserved. Intended behavior change: a
no-default universe that set only `_weights`/`_units`/`_weighting` (no `_lengths`)
used to be dropped silently and now raises a clear `ModelError` (the bug fix).

### D5 - `default_lbp` parsing (`prefix=""`) is unchanged.

### D6 - Shared core helper with a two-mode error contract (open Q2 -> B)

Extract the seed/replace/symbol-resolve/validate core into a neutral,
**Model-Store-owned** helper consumed by both INI hydration and the CLI
`_rebuild_lbp_target`. Layer-safe (helper lives where `_validate_lbp` and
`resolve_weight_symbol` already live; the Orchestrator already depends on Model
Store). The helper is **CLI-alias-agnostic and ConfigParser-agnostic**.

The helper raises **two distinguishable failure modes** so callers branch by
**type/cause, never by text**:
- **Symbol-resolution failure:** a dedicated internal exception (e.g.
  `LbpSymbolError(ModelError)`) carrying the offending symbol string, with the
  resolver's `ValueError` preserved as `__cause__`.
- **Validation failure:** a plain `ModelError` from `_validate_lbp` (label + counts).

---

## Backward compatibility

Per-universe LBP appears only in `configs/baa.ini`, in two sections - BOTH pinned
in the regression test:
- **`BAA-Aggressive`** - no `default_lbp`; all three universes fully specify
  lengths+units+weights+weighting. Seeding is a no-op (D4 no-default path).
- **`BAA-Balanced`** - model-level `default_lbp`, no per-universe overrides.

No other tracked config sets per-universe LBP keys, so no tracked model changes
behavior. **Owner action:** spot-check `configs/private/` for a model that sets a
`<universe>_lbp_lengths` alone and relies on the equal-weights fallback - it would
now inherit the default's weights (or error on count mismatch). Not readable here.

---

## Implementation sketch

### 1. Shared helper (`model_store.py`, Model Store layer)

```python
def _seed_and_validate_lbp(
    self,
    seed: LbpConfig,
    replacements: dict[str, Any],   # already-parsed subset: lengths/units/weights/weighting
    model_name: str,
    context: str,                   # COMPLETE display label, passed verbatim to _validate_lbp
) -> LbpConfig:
    # effective lengths/units = replacements value else seed value
    # if replacements["weights"] is a weight symbol:
    #     try: resolved = resolve_weight_symbol(sym, eff_lengths, eff_units)
    #     except ValueError as exc: raise LbpSymbolError(sym) from exc
    #     replacements = {**replacements, "weights": resolved}
    # new = dataclasses.replace(seed, **replacements)
    # self._validate_lbp(new.lengths, new.units, new.weights, model_name, context)
    # return new
```

The symbol resolution currently in `orchestrator._resolve_lbp_override_symbol` moves
here. It raises the neutral `LbpSymbolError` (with the `ValueError` as `__cause__`);
the CLI-specific `'lbp_weights' symbol '...'` wording is built by the caller.

### 2. Orchestrator refactor (`orchestrator.py`, behavior-preserving)

`_rebuild_lbp_target` keeps its `current=None -> fallback` seed decision and its
default-target / no-fallback guards, and delegates the core to
`model_store._seed_and_validate_lbp(seed, group, model.name, f"{universe} LBP override")`.
It catches the helper's two modes and reproduces today's exact messages by type:

- `except LbpSymbolError as exc:` ->
  `raise ModelError(f"Model '{model.name}': '{_weight_alias_for_target(target_attr)}' symbol '{exc.symbol}': {exc.__cause__}") from exc.__cause__`
  (preserves the flat-alias substring AND a non-None cause - `test_orchestrator.py:619`).
- `except ModelError as exc:` (validation) ->
  re-raise appending `". Override flags for this target: {aliases}."` (today's
  `_validate_lbp_override` behavior).

`_resolve_lbp_override_symbol` is removed (folded into the helper);
`_validate_lbp_override` collapses into the validation-branch wrapper above. All
existing CLI-override tests must stay green.

### 3. INI hydration (`model_store.py`)

New `_parse_universe_lbp(raw, model_name, prefix, default_lbp)`, called for the
three universes from `_parse_taa_config` (`:643-646`); the `default_lbp` parse
(`prefix=""`) stays on `_parse_lbp_config`:

- Build `replacements` from present-and-non-empty `<prefix>lbp_*` fields (D1);
  normalize `weighting` (D3a). Empty -> `None` (inherit default).
- **Seed path** (`default_lbp is not None`): call
  `_seed_and_validate_lbp(default_lbp, replacements, model_name, f"{universe} LBP")`,
  then enrich by type:
  - `except LbpSymbolError` -> `ModelError` naming `<prefix>lbp_weights` + symbol.
  - `except ModelError` (validation) -> re-raise naming the offending prefixed keys.
- **No-default path** (`default_lbp is None`): require non-empty `lengths` else
  `ModelError`; else reuse today's independent `_parse_lbp_config` behavior (D4).

`_validate_lbp_override_completeness`, `_validate_breadth_not_rank`, and warmup
derivation (`_derive_warmup`) are unchanged.

---

## Tests

**Shared-helper / parity** (`test_orchestrator.py` + `test_model_store.py`):
- Parity: for representative overrides, INI hydration and the CLI `--set` path
  produce the **same** `LbpConfig`; and for a count-mismatch, both raise the same
  exception type with the same observed counts - but INI keeps its prefixed-key
  hint and CLI keeps its override-alias hint (the messages are NOT identical).
- CLI symbol-error regression stays green: flat-alias substring + non-None cause
  (`test_orchestrator.py:619`).

**INI seed behavior** (default lengths `[3,6,12]` units `[M,M,M]` weights `[50,30,20]`):
- Parametrized across possession/offensive/defensive:
  - `<u>_lbp_lengths: 1 3 6` (same count) -> weights `[50,30,20]` + units inherited.
  - `<u>_lbp_weights: EQ` -> lengths/units inherited, EQ resolved against them.
  - **Units-sensitive KW combined:** `<u>_lbp_lengths: 21 3 6` + `<u>_lbp_units: D M M`
    + `<u>_lbp_weights: KW` -> KW `[67,22,11]` (proves resolution uses BOTH effective
    lengths AND units; `D` on the 21 makes it dominate).
  - `<u>_lbp_weighting: RANK` -> everything else inherited.
- **Silent-ignore fixed:** `<u>_lbp_weights: 60 30 10` with no `<u>_lbp_lengths`
  -> overrides weights (was dropped), cardinality matches default's 3.
- **Count mismatch (D3):** `<u>_lbp_lengths: 1 3` with no `<u>_lbp_weights`
  -> `ModelError` naming universe AND prefixed keys.
- **Weighting normalization (D3a):** `possession_lbp_weighting: rank` -> `RANK`;
  with `possession_mode: BREADTH` and no possession lengths, the seeded override
  materializes and is rejected by `_validate_breadth_not_rank`.
- **ConfigParser cascade (D1):** a non-empty `offensive_lbp_weights` in `[DEFAULT]`
  triggers the offensive override in a model section (proves "effective value after
  cascade," which the blank test does not).
- **Blank handling (D1):** a blank `<u>_lbp_weights:` is treated as absent.

**No-default (D4):**
- `BAA-Aggressive`-shape hydrates identically; all-three lengths-only -> `M`/equal/`PERF`.
- No-default universe with `_weights` only (no `_lengths`) -> clear `ModelError`.

**Regression / warmup:**
- Load BOTH `configs/baa.ini:BAA-Aggressive` and `:BAA-Balanced`; assert exact LBP
  slots and `warmup_periods` unchanged.
- Seeding a universe to longer lengths updates `warmup_periods`.
- Flip `test_orphan_prefixed_weight_symbol_is_ignored` (`test_model_store.py:1383`),
  which asserts today's silent-ignore and MUST change or the suite fails.
- All existing CLI-override tests stay green (behavior-preserving refactor).
- xenon stays <= rank B.

## Verification

```powershell
python -m pytest tests/ -v
python -c "from tassall.model_store.model_store import ModelStore; s=ModelStore(); print(s.load('configs/baa.ini:BAA-Aggressive').taa_config.offensive_lbp); print(s.load('configs/baa.ini:BAA-Balanced').taa_config.default_lbp)"
```

## Hard constraints

- Shared helper is CLI-alias-agnostic and ConfigParser-agnostic; parsing + error
  enrichment stay in the two callers.
- `context` is passed **verbatim** to `_validate_lbp` (no `" LBP"` appended).
- Callers branch on exception **type/cause**, never by parsing message text.
- Orchestrator refactor is **behavior-preserving** - existing CLI-override tests
  pass unchanged (same messages, same `__cause__`).
- `default_lbp` parsing (`prefix=""`) unchanged; no silent count-mismatch fallback;
  no new CLI per-universe `weighting`; `LbpConfig`/contract shapes unchanged.

## Files to modify

- `src/tassall/model_store/model_store.py` - `LbpSymbolError`,
  `_seed_and_validate_lbp` (shared), `_parse_universe_lbp` (new) + `_parse_taa_config`
  wiring.
- `src/tassall/orchestrator.py` - `_rebuild_lbp_target` delegates core to the helper
  and branches its two error modes; remove `_resolve_lbp_override_symbol` and fold
  `_validate_lbp_override` into the validation branch.
- `docs/layers/model-store.md`, `docs/USAGE.md`, `docs/DECISIONS.md` (addendum
  extending #86 D2 to INI via a shared core).
- Tests as above.

## Files to leave alone

- `src/tassall/model_store/lbp_override_keys.py`, `contracts.py`.
- `configs/` models.

## Open questions - resolved

1. No-default partial universe: keep D4.
2. Shared helper vs duplication: **B - shared Model-Store-owned core** (owner
   decision).
3. Weight-symbol resolution site: effective post-seed lengths/units; enforced by the
   units-sensitive KW test.
