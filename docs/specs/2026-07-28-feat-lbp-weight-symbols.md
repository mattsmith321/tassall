# Kickoff: LBP Weight Symbol Shortcuts (EQ / EX / LL / LS / KW)

Issue: **#5** (part (a) only - INI-only symbol resolution).
Label: `feat`. Suggested branch: `feat/lbp-weight-symbols`. This PR does **not**
close #5 - part (b) (`EV(x)` enumeration + `--sweep` token integration) remains
open on the same issue.

Read `docs/AGENTS.md` before touching any files.

---

## Scope and non-scope

**In scope (this PR):** resolve a named weight symbol to a concrete
`list[int]` **during model hydration** (`ModelStore`), for the model-level LBP
config and all three per-universe overrides. Real integer weight lists continue
to work exactly as today.

**Out of scope (deferred, do not implement):**

- `--set lbp_weights=EQ` and `--sweep lbp_weights={EQ,...}`. The flat-LBP CLI
  override plumbing **now exists** (shipped by #86, merged as PR #88): the twelve
  flat aliases in `src/tassall/model_store/lbp_override_keys.py` project onto the
  nested `LbpConfig`, `_coerce_value` has an LBP branch, and the Orchestrator
  rebuilds the nested config from the flat override values. But that path is
  **integer-only** and does **not** call the resolver: `_coerce_value` coerces
  each `lbp_weights` token via `int(...)`, so `--set lbp_weights=EQ` raises
  `invalid literal for int() with base 10: 'EQ'` today (verified). There is
  therefore **no free ride** - a future task (#5 part (b), or its own issue) must
  teach that override path to detect a symbol token and call the resolver added
  here against the **effective post-override** `lengths`/`units` (the Orchestrator
  rebuild is where those are known; hydration's `_parse_lbp_weights` is never
  re-invoked for an override). This PR deliberately places the resolver in the
  `model_store` package (alongside `lbp_override_keys.py`) so the Orchestrator
  path can import it later with no layer violation and no CLI/orchestrator change
  now.
- `EV(x)` enumeration and any `--sweep` token grammar (#5 part (b)).
- Any change to `Model`, `contracts.py`, the indicator layer, or the CLI.

---

## Context

`lbp_weights` is the per-lookback weighting inside an `LbpConfig`
(`contracts.py`): one integer per entry in `lbp_lengths`, and the list **must
sum to 100** and match `len(lbp_lengths)`. It weights the lookback *lengths*
(how much a 1-month reading counts vs a 12-month reading), not tickers.

Today an author must spell the list out, e.g. `lbp_weights: 63 21 11 5`
(space-separated in the INI). This PR lets them instead write a **symbol** that
expands to a computed distribution keyed on the number of lengths:

```ini
lbp_lengths: 1 3 6 12
lbp_units:   M M M M
lbp_weights: KW
```

Resolution happens in `ModelStore._parse_lbp_config`, right where lengths and
units are already known. The resolved list then flows through the normal
`_validate_lbp` (length-match + sum-to-100) and into `LbpConfig` unchanged -
every downstream layer sees a plain `list[int]` and needs no change.

---

## Symbol grammar

Five symbols, case-insensitive (normalise to upper-case before matching):

| Symbol | Name | Depends on |
|--------|------|-----------|
| `EQ` | Equal | count only |
| `EX` | Exponential (ratio 2, decreasing) | count only |
| `LL` | Linear, steep | count only |
| `LS` | Linear, gentle | count only |
| `KW` | Keller weighting (annualised) | length **values** + units |

A `lbp_weights` value is a **symbol** iff, after `.strip().upper()`, it equals
one of the five keys. Otherwise it is parsed as an integer list exactly as
today. Anything that is neither a known symbol nor a valid integer list is a
`ModelError`.

`KW` is the only symbol that needs the actual length values (and units), because
its weights are proportional to `1 / length_in_months`. The other four are pure
functions of `n = len(lengths)`.

---

## Formulas

Let `n = len(lengths)`. Every symbol produces a raw float weight vector that is
then normalised and rounded to integers summing to 100 by the shared
`_distribute_to_100` rule below.

- **EQ:** `raw[i] = 1`  (all equal)
- **EX:** `raw[i] = 2 ** (n - 1 - i)`  (geometric ratio 2, descending)
- **LL:** `raw[i] = n - i`  (arithmetic `n, n-1, ..., 1`)
- **LS:** `raw[i] = 100/n + (n - 1) - 2*i`  (equal weights tilted by a fixed
  2-percentage-point step per rank; this vector already sums to 100)
- **KW:** `raw[i] = 1 / months(lengths[i], units[i])`  where
  `months(L, "M") = L`, `months(L, "D") = L / 21`. Any other unit → `ValueError`
  (only `M` and `D` are computable by the indicator layer anyway).
  `months()` **must reject `L <= 0` with `ValueError`** - otherwise `L == 0`
  raises an unwrapped `ZeroDivisionError` (bypassing the caller's
  `except ValueError`), and negative lengths can normalise into
  deceptively-valid positive weights. The `21` mirrors
  `_TRADING_DAYS_PER_MONTH` in `indicators/lbp.py`; it is duplicated
  deliberately rather than imported, to avoid a downward cross-layer dependency
  (`ModelStore` sits above the Indicator layer). Add a one-line comment saying
  so.

**Resolver input contract (all symbols):** `resolve_weight_symbol` raises
`ValueError` if `lengths` is empty, and if `len(units) != len(lengths)`. This
makes its "one weight per length" promise reliable even though the hydration
caller always passes a matching, non-empty pair. `EQ`/`EX`/`LL`/`LS` ignore
`units`; only `KW` reads them.

### Rounding rule - `_distribute_to_100(raw: list[float]) -> list[int]`

Deterministic, "last period absorbs the remainder" (per owner decision):

```
total  = sum(raw)
scaled = [r / total * 100 for r in raw]        # normalise to sum 100
w      = [int(x + 0.5) for x in scaled[:-1]]    # round-half-up, first n-1
w.append(100 - sum(w))                          # last absorbs remainder
```

`int(x + 0.5)` is explicit round-half-up (avoids Python `round()`'s
round-half-to-even). For `n == 1` this yields `[100]`.

**Guard:** if any element of the result is `< 1`, raise `ValueError`
(the symbol does not produce a sensible distribution for that many lengths -
e.g. `LS` goes negative past ~10 lengths, `EX`'s tail rounds to 0). For the
1–5 length range this guard never fires; it is defence against nonsense at
large `n`.

### Expected values (pin these in tests)

| n | EQ | EX | LL | LS |
|---|----|----|----|----|
| 1 | `[100]` | `[100]` | `[100]` | `[100]` |
| 2 | `[50,50]` | `[67,33]` | `[67,33]` | `[51,49]` |
| 3 | `[33,33,34]` | `[57,29,14]` | `[50,33,17]` | `[35,33,32]` |
| 4 | `[25,25,25,25]` | `[53,27,13,7]` | `[40,30,20,10]` | `[28,26,24,22]` |
| 5 | `[20,20,20,20,20]` | `[52,26,13,6,3]` | `[33,27,20,13,7]` | `[24,22,20,18,16]` |

`KW`, lengths `[1,3,6,12]` units all `M` → `[63,21,11,5]`
(the classic 13612W weighting).
`KW`, lengths `[1,3,6]` units all `M` → `[67,22,11]`.

These are computed, not the legacy hand-tuned tables - `LL` at n=2/n=3 and
`EX`/`LS` at small n intentionally differ slightly from the old TASSALL
`Weights` class. Owner has signed off.

---

## Implementation

### 1. New module - `src/tassall/model_store/lbp_weights.py`

Pure, dependency-free (stdlib only). No import from `model_store.py`,
`contracts.py`, or any layer below. Raises plain `ValueError`; the caller wraps
into `ModelError` with model context.

```python
WEIGHT_SYMBOLS: frozenset[str] = frozenset({"EQ", "EX", "LL", "LS", "KW"})

# Mirrors _TRADING_DAYS_PER_MONTH in indicators/lbp.py. Duplicated (not
# imported) to keep ModelStore from reaching down into the Indicator layer.
_TRADING_DAYS_PER_MONTH: int = 21


def is_weight_symbol(value: str) -> bool:
    """True if value (trimmed, upper-cased) is a known weight symbol."""
    return value.strip().upper() in WEIGHT_SYMBOLS


def resolve_weight_symbol(
    value: str, lengths: list[int], units: list[str]
) -> list[int]:
    """
    Resolve a weight symbol to a concrete list[int] summing to 100, one entry
    per length. Assumes is_weight_symbol(value) is True. lengths/units are only
    consulted by KW. Raises ValueError if lengths is empty, if
    len(units) != len(lengths), for an unusable distribution (any weight < 1),
    or for an unsupported/non-positive KW length or unit.
    """
```

Helpers: `_distribute_to_100(raw)` (above) and `_months(length, unit)` for KW.

### 2. `ModelStore._parse_lbp_config` - `model_store.py` (~line 470)

Two changes:

1. **Reorder** so `units` is resolved to its default *before* weights, because
   `KW` needs units. Do **not** simply hoist the `units = units or ["M"] *
   len(lengths)` line above the weights parse - that would run `len(None)` for
   any prefix with no `lbp_lengths` (the normal case for most per-universe
   prefixes), because the absent-lengths guard currently sits *after* it. Use
   this exact order:

   1. Parse `lengths` (`_parse_int_list_optional`).
   2. **If `lengths is None`: return `None`** (unchanged early-out - no override
      for this prefix).
   3. Parse `units`, then apply the monthly default: `units = units or ["M"] *
      len(lengths)`.
   4. Resolve/parse `weights` via the new helper (step 2 below).
   5. Apply the absent-weight equal-weight default, then `_validate_lbp`.

   State explicitly: an **orphan prefixed weight symbol with no matching
   prefixed `lengths`** stays ignored - the prefix returns `None` at step 2
   before weights are ever looked at, matching today's "no lengths means no
   override" behaviour.

2. Replace the direct `weights = self._parse_int_list_optional(...)` for
   `lbp_weights` with a new helper that handles the symbol case:

```python
def _parse_lbp_weights(
    self,
    raw: configparser.SectionProxy,
    key: str,
    lengths: list[int],
    units: list[str],
    model_name: str,
) -> list[int] | None:
    value = raw.get(key, "").strip()
    if not value:
        return None                       # caller applies the equal-weight default
    if is_weight_symbol(value):
        try:
            return resolve_weight_symbol(value, lengths, units)
        except ValueError as exc:
            raise ModelError(
                f"Model '{model_name}': '{key}' symbol '{value}': {exc}"
            )
    # Not a symbol - parse as an explicit integer list (existing behaviour).
    try:
        return [int(x) for x in value.split()]
    except ValueError:
        raise ModelError(
            f"Model '{model_name}': '{key}' is neither a known weight symbol "
            f"({', '.join(sorted(WEIGHT_SYMBOLS))}) nor an integer list: '{value}'"
        )
```

The existing `if weights is None:` equal-weight default at ~line 490 stays
(it is already `EQ` by construction - leave it as-is to minimise the diff).
`_validate_lbp` at ~line 496 runs unchanged on the resolved list; for a symbol
it is a trivially-satisfied invariant check (defence in depth).

This helper is called once per prefix inside `_parse_lbp_config`, so the
model-level default and all three per-universe overrides
(`possession_`/`offensive_`/`defensive_lbp_weights`) get symbol support for
free - each resolves against its own prefix's lengths and units.

### 3. Docs

- `docs/layers/model-store.md` - the LBP hydration section already exists
  (post-#88, around the "Absent `lbp_weights` defaults to an equal split"
  line). Extend it with weight-symbol resolution: the grammar, the five symbols,
  "a symbol is resolved to a concrete list before validation", and that KW is
  length/unit dependent while the other four depend only on the count.
- `docs/USAGE.md` - post-#88 the file has an LBP **CLI override** section
  (`--set`/`--sweep` flat aliases, around lines 134-184) that is **integer-only**.
  It has no INI config-field reference for symbols. Add a dedicated **INI / LBP
  configuration** subsection documenting the five weight symbols with the `KW`
  example above, and state explicitly that symbols are **INI-only** - the
  `--set`/`--sweep` grammar coerces `lbp_weights` tokens to integers and does not
  accept symbols (deferred to #5 part (b)). Add a one-line cross-reference from
  the existing CLI-override section so a reader there is pointed to the INI
  symbol shortcuts.
- `docs/DECISIONS.md` - short addendum (newest-first, no Status field): weight
  symbols are computed from formulas (not the legacy hand-tuned tables),
  resolved in hydration, INI-only for now (the flat-LBP CLI override path
  shipped in #88 is integer-only and does not resolve symbols; wiring symbols
  into `--set`/`--sweep` plus sweep tokens + `EV(x)` are deferred to #5
  part (b)), last period absorbs the rounding remainder, KW ∝ 1/length_in_months.

---

## Worked example

`configs/tdm.ini` today:

```ini
lbp_lengths: 12
lbp_units:   M
lbp_weights: 100
```

A 13612W-style variant using the symbol:

```ini
lbp_lengths: 1 3 6 12
lbp_units:   M M M M
lbp_weights: KW
```

hydrates to `LbpConfig(lengths=[1,3,6,12], units=["M"]*4, weights=[63,21,11,5],
weighting="PERF")` and validates (sum 100, four entries). An author who wants a
custom split still writes the raw list (`lbp_weights: 60 25 10 5`) and it is
untouched.

---

## Tests

New file `tests/model_store/test_lbp_weights.py` (resolver unit tests):

- `EQ`/`EX`/`LL`/`LS` for `n = 1..5` - assert the exact vectors from the table.
- A true half-way boundary that separates round-half-up from Python's
  round-half-to-even: `EQ` at `n = 8` → `[13,13,13,13,13,13,13,9]`.
- `KW` for `[1,3,6,12]`→`[63,21,11,5]` and `[1,3,6]`→`[67,22,11]` (units all M).
- An exact mixed-unit `KW` case, not a trivial `n = 1`:
  `KW([21,3,126,12], ["D","M","D","M"])` → `[63,21,11,5]` (the `D` lengths
  convert to months 1 and 6 via `/21`).
- `KW` with an unsupported unit (e.g. `W`) raises `ValueError`; `KW` with a
  zero or negative length raises `ValueError` (not `ZeroDivisionError`).
- The `< 1` guard fires: `EX` at `n = 8` (tail rounds to 0) and `LS` at
  `n = 12` (goes negative) each raise `ValueError`.
- Resolver input contract: empty `lengths` raises; `len(units) != len(lengths)`
  raises.
- Every result sums to 100 and has `len == n` (property check across symbols/n).
- `is_weight_symbol` is case-insensitive (`"eq"`, `"Eq"`, `" kw "`) and rejects
  non-symbols (`"100"`, `"ZZ"`, `""`).

Extend `tests/model_store/test_model_store.py` (hydration integration):

- A model with `lbp_weights: EQ` hydrates `default_lbp.weights` to the equal
  vector for its length count.
- A per-universe override `possession_lbp_weights: KW` resolves against the
  possession lengths (not the model-level lengths); parameterise the same check
  across `possession_`/`offensive_`/`defensive_` prefixes.
- `KW` with `lbp_units` omitted hydrates against the monthly default (proves the
  step-3 reorder).
- An explicit integer list still hydrates unchanged.
- An unknown symbol (`lbp_weights: ZZ`) and a resolver-level failure surfaced
  through a *known* symbol (e.g. a `KW` with a bad length) each raise
  `ModelError`, and the message names the **prefixed** field
  (`possession_lbp_weights`, not `lbp_weights`) when the failure is on a
  per-universe override.

Full suite green before and after: `python -m pytest tests/ -v`.

---

## Hard constraints

- **No changes** to `contracts.py`, `Model`, the CLI, the orchestrator, or any
  indicator/allocation/simulation code. Resolution lives entirely in the
  `ModelStore` layer.
- The new module imports **stdlib only** - no reach into other layers.
- Existing behaviour for explicit integer `lbp_weights` lists is byte-for-byte
  unchanged; existing tests pass untouched.
- Registry/source keys, naming conventions (`snake_case` files/functions,
  `UPPER_CASE` symbol keys), and the em-dash-free house style apply.

## Files

- **Add:** `src/tassall/model_store/lbp_weights.py`,
  `tests/model_store/test_lbp_weights.py`
- **Modify:** `src/tassall/model_store/model_store.py`,
  `tests/model_store/test_model_store.py`,
  `docs/layers/model-store.md`, `docs/USAGE.md`, `docs/DECISIONS.md`
- **Leave alone:** `contracts.py`, `presentation/cli.py`, `orchestrator.py`,
  everything under `indicators/`, `allocation/`, `simulation/`.
