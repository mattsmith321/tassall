# Ticker Sweep: Brace-Set Grammar with Blanks + EV() Powerset (#114)

**Type:** Feature (breaking change to existing ticker-sweep grammar)
**Files:** `src/tassall/presentation/cli.py` (primary), tests, docs
**Prerequisite:** none. Supersedes the ticker-sweep grammar defined in
`docs/specs/2026-04-29-feat-ticker-sweep.md` (that spec's bare space-separated
form is removed by this one).

Read `docs/AGENTS.md` before touching any code.

---

## Goal

Give ticker fields a `--sweep` grammar that can express **multi-ticker
universes** and **blank/inherited variants** from a single INI, and add
`EV()` powerset enumeration. The grammar is made consistent with the existing
`lbp_weights` and `source` brace-set convention.

Affected fields (all dispatched by name, already recognised in `cli.py`):
- list fields: `tickers`, `offensive_tickers`, `defensive_tickers`,
  `possession_tickers` (`_TICKER_LIST_FIELD_NAMES`)
- single fields: `risk_free_ticker`, `benchmark_ticker`, `inflation_ticker`
  (`_TICKER_SINGLE_FIELD_NAMES`)

---

## Why the Current Grammar Is Insufficient

Today (`_parse_sweep_arg`, ticker branch):

```python
if _is_ticker_list_field(param) or _is_ticker_single_field(param):
    tokens = [t.strip() for t in raw.split() if t.strip()]
    return param, tokens  # each token = one single-ticker variant
```

`offensive_tickers=SPY EFA IEF` yields three **single-ticker** variants. There
is no way to sweep a multi-ticker universe (`SPY VEU` as one variant) and no
way to express a blank variant (`possession_tickers` unset, which inherits
`offensive_tickers` in the Signal layer). The `if t.strip()` filter silently
drops empties, so blanks are unreachable.

---

## Design: Three Consistent Forms

### 1. Explicit variant set — `{v1, v2, ...}`

```powershell
tassall tdm --sweep "offensive_tickers={SPY VEU, SPY VXUS, SPY VTI}"
```

- **Comma** separates variants.
- **Whitespace within** an element is a multi-ticker universe.
- Elements are stripped; internal runs of whitespace collapse on `split()`.
- The set must contain **at least one non-blank element** (see blank rules).

**Blank elements are restricted to `possession_tickers`.** A blank element
(`{SPY,}` → `[]`) means "blank the field," which is only semantically
meaningful for `possession_tickers` — the Signal/Indicator layers inherit
`offensive_tickers` when possession is empty (`signals.py:148`, `lbp.py:374`).
`Model` has **no `__post_init__` validation** (`contracts.py:342` is a plain
dataclass), and overrides are applied *after* Model Store hydration, so a blank
`offensive_tickers`/`defensive_tickers`/`tickers` is NOT caught — it would fail
confusingly deep in the stack. Therefore a blank element on any list field
other than `possession_tickers` is a **parse-time `ValueError`**. This is the
fail-loud choice and matches the only real use case.

> **Decision (confirmed 2026-07-31):** blanks are allowed on
> `possession_tickers` only, and rejected at parse time with a loud
> `ValueError` on every other field. The rejected alternative was to permit
> blanks everywhere and let non-possession blanks fail downstream.

| Raw | Field | Variants |
|---|---|---|
| `{SPY VEU, SPY VXUS}` | offensive | `[["SPY","VEU"], ["SPY","VXUS"]]` |
| `{SPY,}` | possession | `[["SPY"], []]` |
| `{,SPY}` | possession | `[[], ["SPY"]]` (leading blank) |
| `{SPY, VEU, VTI}` | offensive | `[["SPY"], ["VEU"], ["VTI"]]` |
| `{SPY,}` | offensive | `ValueError` (blank on non-possession) |
| `{}` / `{ }` / `{,}` | any | `ValueError` (no non-blank element) |

Blank-set grammar is explicit because `"".split(",")` yields one blank element,
not zero: `{}` → `[""]`, `{,}` → `["", ""]`, `{,SPY}` → `["", "SPY"]`. Rule:
after splitting and stripping, require ≥1 non-blank element; then apply the
per-field blank rule above.

**Single-ticker fields** use the same brace-set form but each element must be
exactly one token (no whitespace-multi, no blank): `inflation_ticker={CUSTOM|CPI,
CUSTOM|ALT_CPI}` → two variants, each a single string. A multi-token or blank
element on a single field is a `ValueError`.

### 2. Powerset enumeration — `EV(pool)`

```powershell
tassall tdm --sweep "offensive_tickers=EV(SPY VEU VTI)"
```

Enumerates every **non-empty subset** (combinations, unordered) of the
space-separated pool: `2^n - 1` variants.

```
EV(SPY VEU VTI) →
  [SPY] [VEU] [VTI] [SPY VEU] [SPY VTI] [VEU VTI] [SPY VEU VTI]
```

- Pool is deduped; input order preserved for stable labels.
- Combinations, **not permutations** — a universe is unordered, so
  `[VEU SPY]` would be a redundant duplicate of `[SPY VEU]`.
- **List fields only.** `EV(...)` on a single-ticker field is a `ValueError`
  ("EV enumerates multi-ticker subsets; not valid for a single-ticker field").
- **No reversal.** `-EV(...)` is rejected, same rationale as weights
  (EV already enumerates the full space).

### 3. Bare / no-brace — error

`offensive_tickers=SPY` (or `SPY EFA`) with no `{...}` and no `EV(...)` is a
`ValueError` pointing the user to `--set` for a single value, or `{...}` /
`EV(...)` to sweep. This matches how `source` already refuses non-brace input
(`_parse_scalar_enum_sweep`). **The old space-separated form is removed.**

---

## The EV Argument-Shape Wrinkle (document explicitly)

`EV()` now carries **different arguments depending on the field**, disambiguated
by field name at parse time. This is deliberate and must be documented in the
help text, USAGE.md, and a DECISIONS.md addendum so it is not a latent surprise:

| Field | Token | Argument | Pool source | Ordering |
|---|---|---|---|---|
| `lbp_weights` | `EV(25)` | integer *step* (whitelist 5/10/20/25) | implicit (model LBP arity) | ordered (positional slots) |
| ticker list field | `EV(SPY VEU VTI)` | the *pool* itself | explicit in token | unordered (subsets) |

Consequences:
- Ticker `EV()` **expands immediately at parse time** — the pool is fully
  specified in the token, so there is no model-arity deferral (unlike weight
  EV, which defers until `lbp_length_count` is known).
- The two weight-EV guards stay **weights-only** and must not touch the ticker
  branch: the step whitelist, and "EV cannot combine with an `lbp_lengths`
  override" (arity coupling). Neither has meaning for tickers.
- The weight EV regex is `EV\((\d+)\)` (digits only); it will not match a
  ticker pool. Ticker EV needs its own capture (`EV\((.*)\)`) in the ticker
  branch.

---

## What to Build — `src/tassall/presentation/cli.py`

### A. Ticker branch of `_parse_sweep_arg()`

Replace the current ticker branch (lines ~428–430) with a dispatch to a new
`_parse_ticker_sweep(param, raw, arg)` helper:

```python
if _is_ticker_list_field(param) or _is_ticker_single_field(param):
    return param, _parse_ticker_sweep(param, raw, arg)
```

`_parse_ticker_sweep` returns the fully-enumerated **variant list**:
- list field → `list[list[str]]` (each inner list is one variant's tickers;
  `[]` allowed)
- single field → `list[str]` (each element one ticker)

Grammar handled inside:

1. `EV(...)` marker (reject reversed `-EV(...)`; reject on single field). Use
   `.*` (not `.+`) so `EV()` and whitespace-only `EV( )` match and reach the
   empty-pool error rather than silently falling through to the brace path:
   ```python
   if re.fullmatch(r"-EV\(.*\)", raw, flags=re.IGNORECASE):
       raise ValueError("EV cannot be reversed")
   ev = re.fullmatch(r"EV\((.*)\)", raw, flags=re.IGNORECASE)
   if ev is not None:
       if _is_ticker_single_field(param):
           raise ValueError(
               "EV enumerates multi-ticker subsets; not valid for a "
               f"single-ticker field ({param})"
           )
       if "," in ev.group(1):  # EV pool is space-separated, not {a,b}
           raise ValueError(
               "EV pool is space-separated, not comma-separated — use "
               f"EV(SPY VEU), not EV(SPY,VEU); got {arg!r}"
           )
       pool = _dedupe_preserve_order(ev.group(1).split())
       if not pool:  # EV(), EV( ), EV(  ) all land here
           raise ValueError(f"EV pool is empty in --sweep argument: {arg!r}")
       return _powerset_nonempty(pool)   # list[list[str]]
   ```
   with:
   ```python
   def _powerset_nonempty(pool: list[str]) -> list[list[str]]:
       return [
           list(combo)
           for r in range(1, len(pool) + 1)
           for combo in itertools.combinations(pool, r)
       ]
   ```

2. Brace set `{...}`:
   ```python
   match = re.fullmatch(r"\{(.*)\}", raw, flags=re.DOTALL)
   if match is None:
       raise ValueError(
           f"--sweep {param} requires a brace set (e.g. "
           f"{param}={{SPY VEU, SPY VXUS}}) or EV(...); got {arg!r}. "
           "Use --set for a single value."
       )
   elements = [e.strip() for e in match.group(1).split(",")]
   # list field: each element split on whitespace; blank element -> []
   # single field: each element must be exactly one token, no blanks
   ```
   Rules after `[e.strip() for e in split(",")]`:
   - Require **≥1 non-blank element** (rejects `{}`, `{ }`, `{,}`); else
     `ValueError`.
   - **List field:** each non-blank element `.split()` → its ticker list; a
     blank element → `[]` **only if `param == "possession_tickers"`**, otherwise
     `ValueError` (blank not allowed on this field).
   - **Single field:** every element must be exactly one token — reject any
     element that is blank or contains whitespace.

### B. `_normalize_sweep_groups()` — key off field name, not value shape

`_normalize_sweep_groups` currently sniffs value shape (`isinstance(groups[0],
str)`) to decide passthrough vs cross-product. Ticker list variants are now
`list[list[str]]` and can contain a leading `[]`, which breaks shape sniffing.
**Thread `param` through and branch on field identity** — this is the robust
fix and avoids fragile element-type inspection:

```python
def _normalize_sweep_groups(param, groups, lbp_length_count):
    if _is_ticker_list_field(param) or _is_ticker_single_field(param):
        return groups          # already the fully-enumerated variant list
    step = _ev_step(groups)
    ...                        # existing weight EV / symbol / numeric logic
```

`_normalize_sweep_combos` already iterates `(param, groups)` — pass `param` in.
The existing symbol passthrough (`isinstance(groups[0], str)`) stays for weight
aliases; do not remove it.

### C. `_sweep_override_and_label()` — ticker-list override + label

Add a ticker-list branch before the generic list handling (line ~522). The
override for a list field **is** the variant list (no re-wrapping):

```python
if _is_ticker_list_field(param):
    label_val = "+".join(value) if value else "none"
    return value, f"{param}={label_val}"
```

- multi-ticker `["SPY","VEU"]` → `offensive_tickers=SPY+VEU`
- blank `[]` → `possession_tickers=none`

**Labels are descriptive, not identity keys.** Variant labels are NOT used in
Excel filenames — those are `{model_name}_Results_{timestamp}`
(`orchestrator.py:223`). Labels appear in the console/summary line
(`orchestrator.py:204,221`) and in the summary **CSV row** (`orchestrator.py:890`),
so they must **avoid commas** (which `+`-join and `none` satisfy). Do not
attempt to make labels collision-proof: `+`-join can in principle alias a
literal ticker containing `+`, and `none` a literal ticker named `none`; both
are descriptive-only and out of scope, consistent with the existing numeric
label (`lbp_lengths=[1, 2, 3]`).

Single-ticker field values remain plain strings and use the existing
`f"{param}={value}"` path (already handled by the `isinstance(value, str)`
branch, since `_is_ticker_single_field` is in its override passthrough set).

### D. Resolution — empty list already passes through (no code change)

`_resolve_override_value` (`orchestrator.py:583`) already handles both cases and
needs **no change**:
- non-empty `list[str]` → its guard `key in _TICKER_LIST_FIELDS and
  isinstance(value, list) and value and isinstance(value[0], str)` is true →
  each token resolved to `TickerConfig` via `model.source`.
- `[]` → the `and value` term is false (empty list is falsy) → falls through to
  `return value`, passing `[]` to `dataclasses.replace` unchanged.

So the resulting Model carries `possession_tickers == []`. Inheritance of
`offensive_tickers` happens **downstream** in the Indicator/Signal layers
(`lbp.py:374`, `signals.py:148`), not at the Model level. Do not add validation
in the sweep or resolution path — blank on non-possession fields is already
rejected at parse time (§A/§B), so **from `--sweep`** `[]` only ever reaches
here for `possession_tickers`. (Other entry points are unchanged: `--set
offensive_tickers=` and programmatic overrides can still pass `[]` for any
field; the resolver handles those the same way, and this feature does not touch
that path.) Add a verification test only.

---

## Tests — `tests/presentation/test_cli_sweep.py`

Replace the existing `TestTickerSweep` (old space-separated grammar) with:

### `TestTickerBraceSweep` (list fields)
- `{SPY VEU, SPY VXUS}` → 2 specs; overrides `["SPY","VEU"]`, `["SPY","VXUS"]`
- `{SPY, VEU, VTI}` → 3 single-ticker-list specs
- multi-ticker variant label is `offensive_tickers=SPY+VEU`
- model name / base `--set` overrides preserved across variants
- cross-product: `{SPY VEU, SPY VXUS}` × `lbp_lengths=[6-12:6]` → 4 specs
- exercise **`tickers`** and **`defensive_tickers`** too, not just
  `offensive_tickers` (preserve dispatch coverage the old suite had)
- `{}`, `{ }`, `{,}` each raise `ValueError` (no non-blank element)

### `TestTickerSingleFieldBrace`
- `inflation_ticker={CUSTOM|CPI,CUSTOM|ALT_CPI}` → 2 specs, overrides are the
  plain strings `"CUSTOM|CPI"` / `"CUSTOM|ALT_CPI"`
- bare `inflation_ticker=CPI` (no brace) raises `ValueError`
- multi-token element `benchmark_ticker={SPY VEU}` raises `ValueError`
- blank element `risk_free_ticker={CASH,}` raises `ValueError`

### `TestTickerBlank` (possession only)
- `possession_tickers={SPY,}` → 2 specs; second override is `[]`
- `possession_tickers={,SPY}` → 2 specs; **first** override is `[]`
  (exercises the leading-`[]` case that would break value-shape sniffing in
  `_normalize_sweep_groups` — the reason for name-based dispatch)
- blank variant label is `possession_tickers=none`
- **parameterized** over every non-possession list field — `tickers={SPY,}`,
  `offensive_tickers={SPY,}`, `defensive_tickers={SPY,}` each raise
  `ValueError` (blank on non-possession)
- direct `_apply_overrides(model, {"possession_tickers": []}, store)` →
  returns a Model with `possession_tickers == []` (no exception, no resolution
  of an empty list)

### `TestTickerEvPowerset`
- `EV(SPY VEU VTI)` → 7 specs; the exact 7 subsets in documented order
- `EV(A B)` → 3 specs (`[A]`, `[B]`, `[A B]`)
- pool dedupe: `EV(SPY SPY VEU)` → 3 specs (deduped to `[SPY, VEU]`)
- `EV()` and whitespace-only `EV( )` raise `ValueError` (empty pool)
- `EV(SPY,VEU)` raises `ValueError` (comma in pool — space-separated only)
- `-EV(SPY VEU)` raises `ValueError("EV cannot be reversed")`
- `EV(...)` on `risk_free_ticker` (single field) raises `ValueError`
- `EV(SPY VEU)` × `lbp_lengths=[6-12:6]` cross-products (6 specs) and does
  **not** trip the weight-only arity guard — proves the "EV cannot combine with
  lbp_lengths" guard stays scoped to `lbp_weights`

### `TestTickerSweepErrors`
- bare `offensive_tickers=SPY` (no brace, no EV) raises `ValueError` whose
  message names `--set`, `{...}`, and `EV(...)`
- bare `offensive_tickers=SPY EFA` raises `ValueError`

### `TestExistingSweepsUnaffected` (regression)
- weight `EV(25)` on `lbp_weights` still produces its documented vectors
- `source={TIINGO,PV}` unchanged
- numeric `lbp_lengths=[1-3]` unchanged
- `lbp_weights={EX,-EX}` symbol set unchanged

Also add an orchestrator/integration check (or extend an existing one): a
`possession_tickers={SPY,}` sweep produces two Models, the blank one carrying
`possession_tickers == []`. Assert at the **Model** level — do not assert the
Model itself inherits offensive; inheritance is Indicator/Signal behavior
(`lbp.py:374`, `signals.py:148`) and is already covered there. An optional
end-to-end run may assert the blank variant's possession signal uses the
offensive universe.

---

## Verification

```powershell
# 1. Full suite green
python -m pytest tests/ -v

# 2. Multi-ticker universe sweep
tassall tdm --sweep "offensive_tickers={SPY VEU, SPY VXUS, SPY VTI}"
# Expected: 3 runs, each a 2-ticker offensive universe

# 3. Blank variant
tassall tdm --sweep "possession_tickers={SPY,}"
# Expected: 2 runs; run 2 inherits offensive_tickers for possession

# 4. Powerset
tassall tdm --sweep "offensive_tickers=EV(SPY VEU VTI)"
# Expected: 7 runs

# 5. Old form now errors
tassall tdm --sweep "offensive_tickers=SPY EFA"
# Expected: clear ValueError pointing to --set / {...} / EV(...)

# 6. Weight EV unaffected
tassall tdm --sweep "lbp_weights=EV(25)"
# Expected: unchanged behaviour
```

---

## Hard Constraints

- **Weight `EV(x)` behaviour is completely unchanged** — step whitelist,
  arity coupling guard, ordered simplex enumeration, `-EV` rejection.
- **`source` / symbol / numeric sweeps unchanged** — all existing
  `TestParseGlob` / weight / scalar-enum tests pass unmodified.
- **No hard cap, no warning, no confirmation prompt** for large variant counts
  (decided — large intentional sweeps are the point).
- **No subset-size bounds, no fixed-core** — not built, not stubbed.
- **Combinations, not permutations** for `EV(pool)`.
- **Blanks are restricted to `possession_tickers` at parse time** — blank on any
  other list field, or on a single field, is a `ValueError`. Beyond that the
  sweep layer does not judge ticker validity (unknown tickers still fail at
  resolution/fetch as today); `Model` has no `__post_init__` to lean on.
- **Field-name dispatch, not value-shape sniffing** for ticker normalization
  (a variant list can begin with `[]`).

## Files to Modify

- `src/tassall/presentation/cli.py` — `_parse_sweep_arg` ticker branch +
  `_parse_ticker_sweep`, `_powerset_nonempty`, `_dedupe_preserve_order`;
  `_normalize_sweep_groups`/`_normalize_sweep_combos` (thread `param`);
  `_sweep_override_and_label` (ticker-list branch); `--sweep` help epilog + arg
  help text (add `{...}` ticker set, `{SPY,}` blank, `EV(pool)`; note the
  EV-shape difference and that bare ticker sweeps error).
- `tests/presentation/test_cli_sweep.py` — replace `TestTickerSweep`; add the
  suites above.
- `docs/USAGE.md` — ticker sweep section (replace old space-separated form).
- `docs/layers/presentation.md` — sweep grammar description.
- `docs/DECISIONS.md` — addendum (newest-first): brace-set ticker grammar,
  blank-via-empty-element, `EV(pool)` powerset, and the EV argument-shape
  overload rationale. Do not edit prior entries.

## Files to Leave Alone

- `src/tassall/orchestrator.py` — resolution already handles `list[str]`
  ticker overrides; only verify empty-list passthrough, do not restructure.
- `src/tassall/model_store/lbp_weights.py` — weight EV untouched.
- All configs.

## Supersession Note

`docs/specs/2026-04-29-feat-ticker-sweep.md` is not deleted or edited; this
spec supersedes its grammar. The DECISIONS.md addendum records the supersession
narratively (per the ADR convention: no Status field, narrative supersession).
