# Kickoff: LBP Weight Symbols in CLI Overrides + EV(x) Enumeration (#5 part b)

Issue: **#5** (part (b) - the remaining scope). Part (a) shipped in PR #90
(INI symbol resolution in hydration). **This PR completes #5 and should close
it.**
Label: `feat`. Suggested branch: `feat/lbp-weight-sweep-tokens`.

Read `docs/AGENTS.md` before touching any files. This builds directly on the
part (a) resolver (`src/tassall/model_store/lbp_weights.py`) and the #88 flat-LBP
override path (`lbp_override_keys.py`, `orchestrator._apply_lbp_overrides`).

---

## What this adds

Three related capabilities, all sharing the part (a) resolver:

1. **Scalar `--set` symbols** - `tassall TDM --set lbp_weights=EQ` (one run).
2. **Symbol-set sweeps** - `tassall TDM --sweep lbp_weights={EQ,EX,LL,LS}`
   (one run per symbol).
3. **`EV(x)` enumeration** - `tassall TDM --sweep lbp_weights=EV(25)` runs every
   weight distribution over the model's lengths in steps of `x`.

(1) and (2) work on **all four** weight aliases (`lbp_weights` and the three
`{universe}_lbp_weights`). **`EV(x)` is model-level `lbp_weights` only** in this
PR; per-universe EV is deferred (see Out of scope).

---

## Background: the two hook points

- **Part (a) resolver** (`model_store/lbp_weights.py`): `is_weight_symbol(value)`
  and `resolve_weight_symbol(value, lengths, units) -> list[int]`. Pure, already
  tested. We reuse it verbatim and add `EV_STEPS` + `enumerate_ev_weights` beside
  it.
- **#88 override path**: a flat alias like `lbp_weights` is coerced by
  `_coerce_value` (`cli.py`), carried in `RunSpec.overrides`, then rebuilt into
  the nested `LbpConfig` by `orchestrator._apply_lbp_overrides` ->
  `_rebuild_lbp_target` (`orchestrator.py:595`), which does
  `dataclasses.replace(current, **group)` then `_validate_lbp_override`. That
  path is **integer-only today**: `_coerce_value` runs each `lbp_weights` token
  through `int(...)`, so `--set lbp_weights=EQ` raises `int('EQ')`.

Symbols (1, 2) resolve at **apply time** in `_rebuild_lbp_target`, against the
*effective* post-override lengths/units - so a symbol swept alongside an
`lbp_lengths` change still resolves against the right count. `EV(x)` (3) is
different: it enumerates concrete integer lists **up front** during sweep
expansion, so it needs the arity then and there, which forces the model load and
the coupling guard.

---

## Grammar and semantics

### Symbols via `--set` (all four weight aliases)

`--set lbp_weights=EQ` (or `EX`/`LL`/`LS`/`KW`, case-insensitive). Exactly one
symbol token. `--set lbp_weights=EQ,EX` (multiple symbols) is an error:
*"a weight symbol must be a single value"*. A plain integer list
(`--set lbp_weights=50,30,20`) is unchanged.

### Symbol-set sweeps (all four weight aliases)

`--sweep lbp_weights={EQ,EX,LL,LS}` -> one variant per symbol; variant label
`lbp_weights=EQ`, etc. Set elements must be **all symbols** (mixing symbols and
integers in one `{...}` is an error: *"weight sweep set must be all symbols or
all integers"*). The existing integer `{a,b,c}` / `[lo-hi]` weight sweep is
untouched. Symbol-set sweeps **may** be combined with an `lbp_lengths` sweep or
`--set` (each symbol resolves against that variant's effective lengths/units at
apply time).

### `EV(x)` enumeration (model-level `lbp_weights` only)

`--sweep lbp_weights=EV(x)` enumerates every distribution of 100 over the model's
`default_lbp` lengths, in steps of `x`, including 0-weight corners
(`[0,100]`...`[100,0]`).

- **`x` whitelist: `{5, 10, 20, 25}`.** Anything else -> plain error:
  *"EV step must be one of 5, 10, 20, 25"*. (The whitelist is exactly the
  divisors of 100 in the 5-25 range; 15 is excluded because it does not divide
  100 and so cannot sum to exactly 100. The floor is 5 and the ceiling 25 per
  owner decision; there is intentionally **no variant-count cap** - large counts
  are used selectively.)
- **Arity** = the count of `model.taa_config.default_lbp.lengths` on the loaded,
  un-overridden model. You type only `EV(x)`.
- **Coupling guard:** `EV(x)` on `lbp_weights` **cannot** be combined with any
  `lbp_lengths` override (`--set lbp_lengths=...` or `--sweep lbp_lengths=...`).
  Error: *"EV cannot be combined with an lbp_lengths override"*. (Weights and
  the length count are coupled; changing the count would make EV's slot count
  ambiguous. A different length count is a different model.)
- `EV(x)` **may** be combined with non-shape overrides (`--set start_date=...`,
  `start_balance`, etc.) - those do not change the weight-slot count.
- **`EV(x)` is `lbp_weights`-only.** The weight-alias parser branch is reached by
  all four aliases, but `EV(...)` on a per-universe alias
  (`possession_lbp_weights=EV(25)`, etc.) is rejected immediately at parse time:
  *"EV is supported only for lbp_weights"*. (Without this, a per-universe EV
  marker would reach expansion with no arity and fail internally.)
- **A weights alias may appear in at most one `--sweep` arg.** Enforce this on the
  normalized, parsed parameter names before expansion, for all four weight
  aliases - otherwise a repeated alias silently enters the Cartesian product and
  `_build_sweep_spec` overwrites the earlier value, yielding redundant runs with
  misleading labels. Repeating an alias (two symbol sets, or `EV(x)` mixed with a
  `{...}` set for the same alias) is an error in either argument order.

### EV variant math

For step `x`, let `k = 100 // x` and `n = arity`. Enumerate all ordered
compositions of `k` into `n` non-negative parts; each part `* x` is a weight.
First-slot-ascending order (matches the issue example):

```
EV(25), n=2  ->  [0,100], [25,75], [50,50], [75,25], [100,0]     (5 variants)
EV(25), n=4  ->  35 variants;  EV(10), n=4 -> 286;  EV(5), n=5 -> 10626
```

Each variant is a plain `list[int]` summing to 100, so it flows through the
existing #88 integer override path with no symbol handling. `_validate_lbp`
accepts 0-weight entries (it checks only count-match and sum-to-100), so the
corners are valid.

---

## Implementation

### 1. `model_store/lbp_weights.py` - add EV helpers (pure, stdlib only)

```python
EV_STEPS: frozenset[int] = frozenset({5, 10, 20, 25})


def enumerate_ev_weights(step: int, arity: int) -> list[list[int]]:
    """
    All distributions of 100 over `arity` slots in units of `step`, ordered by
    ascending first slot. Raises ValueError if step not in EV_STEPS or arity < 1.
    """
```

Implementation: guard `step in EV_STEPS` (else `ValueError`) and `arity >= 1`;
`k = 100 // step`; recursively/`itertools`-generate compositions of `k` into
`arity` non-negative parts (ascending first part); return `[[p * step for p in
comp] for comp in comps]`. Keeps all weight math in one module.

### 2. `cli.py` - `_coerce_value`: symbol pass-through for weight aliases

In the existing `if param in LBP_OVERRIDE_KEYS:` branch, when the sub-field is
`weights`: split into tokens as today; if any token is a weight symbol
(`is_weight_symbol`), require exactly one token and return it as a **bare
string** (not a list); otherwise int-coerce as today. This makes
`--set lbp_weights=EQ` -> `"EQ"` and `--set lbp_weights=50,30,20` -> `[50,30,20]`.

### 3. `cli.py` - sweep parsing for weight aliases

Add a weight-alias branch to `_parse_sweep_arg` (before the generic glob path),
reached when `param` is one of the four weight aliases:

- `EV(<int>)` (regex `EV\((\d+)\)`) -> **reject unless `param == "lbp_weights"`**
  (*"EV is supported only for lbp_weights"*); otherwise an internal EV marker
  carrying the step, e.g. the group `[("__EV__", step)]`. (Do not expand yet -
  arity is unknown here.)
- `{...}` whose elements are all weight symbols -> a symbol-set: `groups` is the
  list of upper-cased symbol strings (each one variant). Mixed symbol/integer
  set -> error.
- Otherwise -> fall through to the existing numeric glob parsing unchanged.

**Duplicate-alias guard.** In `_expand_sweeps`, after parsing all `--sweep` args,
reject any weight alias that appears in more than one arg (check the normalized
parsed parameter names before building the Cartesian product). Extract this into
a small named helper.

### 4. `cli.py` - EV expansion needs arity; thread it in

`EV(x)` is model-level only, so its arity comes from the single resolved model's
`default_lbp`. In `_build_run_specs` (sweep branch, `cli.py:587`):

- Detect whether any `--sweep` arg is an `EV(...)` token on `lbp_weights`.
- If so: enforce the **coupling guard** using the **normalized parsed parameter
  names** (not raw strings): reject if the exact model-level `lbp_lengths` alias
  appears in `base_overrides` or in any `--sweep` arg. Per-universe
  `*_lbp_lengths` aliases are **not** coupled to model-level EV arity and do not
  trigger the guard. Then load the single resolved model and read
  `len(model.taa_config.default_lbp.lengths)`; pass that count into
  `_expand_sweeps`.
- **Model load + error conversion.** `_build_run_specs` already has the resolved
  `(file_path, section_name)`; load via `store.load_section(file_path,
  section_name)` (avoids re-resolving the target). `ModelStore.load*` raises
  `ModelError` and a missing `taa_config`/`default_lbp` should raise too - the
  sweep branch currently converts only `ValueError` to `parser.error`, so widen
  it to also convert `ModelError` into a clean argparse error (no traceback).
- `_expand_sweeps` gains a `lbp_length_count: int | None = None` param. During
  normalization, an `__EV__` marker is expanded via `enumerate_ev_weights(step,
  lbp_length_count)` into the list of integer-list combos (each one variant).
  **The marker must be intercepted before `itertools.product`** - otherwise the
  `("__EV__", step)` tuple is treated as a normal iterable and split into combos.

`_build_run_specs` gains a `store: ModelStore` parameter (thread `store` from
`main()`; it already exists there at `cli.py:769`). Only load the model when an
EV token is present - normal sweeps keep their current no-load behaviour.

### 5. `cli.py` - `_build_sweep_spec`: bare-string symbols for weight aliases

`_build_sweep_spec` (`cli.py:353`) currently wraps any `str` combo value in a
list (ticker fields). Add: when `param` is a weight alias and the value is a
`str`, set `overrides[param] = value` (bare symbol string, no wrap) with label
`f"{param}={value}"`. EV/integer combos are `list[int]` and use the existing
numeric branch untouched.

### 6. `orchestrator.py` - resolve weight symbols at apply time

In `_rebuild_lbp_target` (`orchestrator.py:595`), before
`dataclasses.replace(current, **group)`: if `group` contains a `weights` value
that is a symbol string (`is_weight_symbol`), resolve it against the effective
lengths/units *after* any length/unit override in the same group:

```python
weights = group.get("weights")
if isinstance(weights, str) and is_weight_symbol(weights):
    eff_lengths = group.get("lengths", current.lengths)
    eff_units = group.get("units", current.units)
    try:
        group = {**group, "weights": resolve_weight_symbol(weights, eff_lengths, eff_units)}
    except ValueError as exc:
        raise ModelError(
            f"Model '{model.name}': '{weights_alias}' symbol '{weights}': {exc}"
        ) from exc
```

The error must name the actual **flat alias** the user typed
(`lbp_weights`, `possession_lbp_weights`, ...), not the internal target attr
(`default_lbp`) - derive it from `target_attr` the same way
`_validate_lbp_override` builds its `aliases` list (the `weights` alias for that
target). Preserve the chain with `from exc`.

Import `is_weight_symbol`, `resolve_weight_symbol` from
`tassall.model_store.lbp_weights` (orchestrator already depends on the
`model_store` package - no layer violation). `current` is already the
fallback-seeded config for unset per-universe targets, so `current.lengths` is
correct. After resolution the value is a normal `list[int]`; the existing
`_validate_lbp_override` runs unchanged.

### 7. Help text + docs

- `cli.py` `--sweep`/`--set` help: add the symbol and `EV(x)` forms with a note
  that `EV` is `lbp_weights`-only and cannot combine with an `lbp_lengths`
  override.
- `docs/USAGE.md`: extend the LBP override section (it currently says weight
  symbols are "not accepted by `--set`/`--sweep`" - that note is now obsolete).
  Document `--set`/`--sweep` symbols and `EV(x)` (step whitelist, arity, coupling
  guard, no variant cap).
- `docs/layers/presentation.md`: the sweep-grammar section gains the weight-alias
  token forms.
- `docs/layers/model-store.md`: note `EV_STEPS`/`enumerate_ev_weights` live in
  `lbp_weights.py`.
- `docs/DECISIONS.md`: newest-first addendum - symbols now resolve at apply time
  in the override path; `EV(x)` step whitelist `{5,10,20,25}` (divisors of 100 in
  5-25; 15 excluded); EV arity from the model + coupling guard; no variant cap
  (owner decision); closes #5.

---

## Tests

Resolver/EV unit tests (`tests/model_store/test_lbp_weights.py`):

- `enumerate_ev_weights`: `EV(25)` n=2 -> the exact 5 vectors in order; counts
  for n=2..5 at each step match the composition formula (21/231/1771/10626,
  11/66/286/1001, 6/21/56/126, 5/15/35/70); every vector sums to 100 and has
  `len == arity`; 0-corners present.
- Invalid step (e.g. `15`, `3`, `50`) raises `ValueError`; `arity < 1` raises.

CLI parse/expand tests (`tests/presentation/test_cli_sweep.py`):

- `--set lbp_weights=EQ` -> `"EQ"` (and case-insensitive: `eq`, `Kw`);
  parameterize the scalar-symbol pass-through across **all four** weight aliases;
  `--set lbp_weights=50,30,20` -> `[50,30,20]`; `--set lbp_weights=EQ,EX` errors.
- `--sweep lbp_weights={EQ,EX,LL}` -> 3 specs with bare-string overrides and the
  right labels; case-insensitive set members; `{EQ,50}` mixed set errors;
  `{EQ,ZZ}` unknown-symbol set errors.
- **Duplicate alias:** two `--sweep lbp_weights=...` args (two symbol sets, or a
  set plus `EV(25)`) error in **both** argument orders.
- `EV(25)` expands with a supplied arity to the expected specs (list[int]
  overrides) and is intercepted before `itertools.product` (no marker leakage
  into combos); bad step errors; EV + `lbp_lengths` `--set`/`--sweep` errors; EV
  on a model without `default_lbp` errors (as a clean argparse error, not a
  traceback).
- **Per-universe EV rejected:** `possession_lbp_weights=EV(25)` (and the
  offensive/defensive aliases) error with the "EV is supported only for
  lbp_weights" message.
- Per-universe symbol-set sweep (`possession_lbp_weights={EQ,EX}`) parses.

Orchestrator apply tests (`tests/test_orchestrator.py`):

- `_apply_overrides` with `{"lbp_weights": "EQ"}` resolves to the equal vector on
  `default_lbp`; with `{"lbp_weights": "KW"}` resolves against the model's
  lengths/units; combined `{"lbp_lengths": [1,3,6], "lbp_weights": "EQ"}` resolves
  the symbol against the **new** length count; a bad symbol/length surfaces as
  `ModelError` naming the alias; per-universe `{"possession_lbp_weights": "KW"}`
  resolves against possession (or fallback) lengths.

Full suite green before and after. `python -m xenon --max-absolute B
--max-modules B --max-average A src/` must pass - keep new CLI/orchestrator
functions at rank B or better (extract helpers rather than growing the existing
branchy functions).

---

## Out of scope / deferred

- **Per-universe `EV(x)`** (`possession_lbp_weights=EV(25)`, etc.). Symbols and
  symbol-sets cover all four aliases; EV stays model-level `lbp_weights` here.
- Any change to `contracts.py`/`Model`/`RunSpec` shape, or to the indicator/
  allocation/simulation layers.
- Sweeping `lbp_units` as symbols; changing the existing integer/ticker sweep
  grammar.

## Hard constraints

- Reuse the part (a) resolver unchanged; EV helpers join it in `lbp_weights.py`
  (stdlib only).
- Integer `lbp_weights` lists and all existing sweep/`--set` behaviour stay
  byte-for-byte unchanged.
- No em-dashes anywhere (prose, comments, help strings, log lines); plain
  hyphens. `snake_case`/`UPPER_CASE`/`PascalCase` conventions as usual.
- Watch xenon: `_parse_sweep_arg` B(6), `_expand_sweeps` B(7), and
  `_build_run_specs` B(7) are already near the ceiling. Extract each new
  responsibility into its own named helper rather than adding inline branches:
  EV-token detection, the duplicate-alias guard, the EV coupling guard,
  weight-set parsing, EV marker normalization/expansion, and the apply-time
  symbol resolution in `_rebuild_lbp_target`. Run `python -m xenon
  --max-absolute B --max-modules B --max-average A src/` before opening the PR
  (it is a required CI gate).

## Files

- **Modify:** `src/tassall/model_store/lbp_weights.py` (EV helpers),
  `src/tassall/presentation/cli.py` (coerce, sweep parse, EV arity/guards,
  build-spec), `src/tassall/orchestrator.py` (apply-time symbol resolution),
  `tests/model_store/test_lbp_weights.py`, `tests/presentation/test_cli_sweep.py`,
  `tests/test_orchestrator.py`, `docs/USAGE.md`, `docs/layers/presentation.md`,
  `docs/layers/model-store.md`, `docs/DECISIONS.md`
- **Leave alone:** `contracts.py`, `model_store/model_store.py` (hydration is
  part (a); `_validate_lbp`/`_rebuild` reused as-is),
  `model_store/lbp_override_keys.py`, indicator/allocation/simulation layers.
