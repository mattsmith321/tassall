# `EV()` Enumeration for `lbp_lengths` — Strictly-Increasing Combinations (#118)

**Type:** Feature (new `--sweep` grammar for `lbp_lengths`)
**Files:** `src/tassall/presentation/cli.py` (primary), tests, docs
**Prerequisite:** none. Extends the `EV()` grammar established by
`docs/specs/2026-07-31-feat-114-ticker-sweep-braces-ev.md` (ticker powerset) and
`docs/specs/2026-07-28-feat-5-lbp-weight-sweep-tokens.md` (weight simplex), and
sits beside the strictly-positive weight change in
`docs/specs/2026-08-01-fix-117-ev-weights-no-zero.md`.

Read `docs/AGENTS.md` before touching any code.

---

## Context

`lbp_lengths` can already be swept over multiple slots with the numeric grammar:

```
tassall --config-dir configs/test ev-test --sweep "lbp_lengths=[1-12] [1-12]"
```

This takes the full Cartesian product of the per-slot pools (144 combinations for
two `[1-12]` slots) and includes combinations that are duplicates or reversed
permutations of each other — `[1,1]`, `[2,1]`, `[3,3]`, `[3,2]`, and so on:

```
[  1/144] EV-TEST [lbp_lengths=[1, 1]]  -- duplicate slot
[ 13/144] EV-TEST [lbp_lengths=[2, 1]]  -- descending
[ 14/144] EV-TEST [lbp_lengths=[2, 2]]  -- duplicate slot
```

(Each glob is a separate space-separated group; `[1-12] [1-12]` is two `[1-12]`
groups. The brace-wrapped form `{[1-12] [1-12]}` is **not** two groups — it is one
malformed integer set and raises today. The braceless form is the one producing
the 144-run product above.)

LBP lengths are lookback periods; the canonical form is a set of **distinct
periods in ascending order** (short to long). Permutations and duplicates are
noise in a length sweep — technically they run, and may differ under an
asymmetric `lbp_weights`, but the user wants the canonical ordered set only.

## Goal

Add a third `EV()` form, on `lbp_lengths`, that enumerates the same multi-slot
space but keeps only **strictly-increasing** combinations, dropping duplicates
and reversed permutations:

```
tassall --config-dir configs/test ev-test --sweep "lbp_lengths=EV([1-12] [1-12])"
```

For two `[1-12]` slots this yields the 66 strictly-increasing pairs (`C(12,2)`):
`[1,2], [1,3], …, [1,12], [2,3], …, [11,12]`.

---

## Scope

**In scope**
- A new `EV([glob] [glob] …)` form for `lbp_lengths` in the `--sweep` grammar,
  parsed entirely in `src/tassall/presentation/cli.py`. Each group is an existing
  glob token (`[lo-hi]`, `[lo-hi:step]`, `{a,b,c}`); the number of groups is the
  slot count; the result is the Cartesian product filtered to strictly-increasing
  tuples.
- Strict parsing of the `EV(...)` body and wrapper (no silent fall-through on
  malformed input).
- Explicit rejection of `EV(...)` length syntax on any numeric field other than
  `lbp_lengths` that reaches length-EV detection, and of `-EV(...)`.
- Fail-loud on an empty result set.
- Tests and docs (USAGE, presentation layer doc, DECISIONS).

**Out of scope**
- **`lbp_lengths` only** — the per-universe length aliases
  (`possession_lbp_lengths`, `offensive_lbp_lengths`, `defensive_lbp_lengths`)
  do **not** get length EV. This mirrors weight EV, which is model-level-only
  ("per-universe EV is rejected"). `EV(...)` on those fields is a `ValueError`.
- No change to the numeric glob grammar, the ticker `EV(pool)`, the weight
  `EV(x)`, source/symbol sweeps, or any typed contract.
- No change to the Orchestrator's nested LBP consistency validation. A length-EV
  sweep whose slot count differs from the model's configured units/weights arity
  fails there exactly as any lengths sweep does today — that is existing behavior,
  not part of this feature.

**Explicitly deferred**
- No variant-count cap (consistent with the other EV forms — large intentional
  sweeps are the point).
- No "choose k from one pool" shorthand (e.g. `EV([1-12], 2)`); the repeated-group
  form covers it and is consistent with weight EV's positional slots.

---

## Decision

### 1. Filter rule — strictly increasing

A combination is kept iff every slot is strictly greater than the previous
(`t[i] < t[i+1]` for all `i`). This single rule drops duplicates (`[1,1]`) and
out-of-order tuples (`[2,1]`) and yields the canonical short→long ordering. It is
equivalent to "sorted ascending and all-distinct". (Confirmed 2026-08-01.)

### 2. Group semantics — k groups define k slots; pools sorted; output lexicographic

`EV(g1 g2 … gk)` where each `gi` is any existing glob token. The slot count is the
number of groups. Each pool is **deduped and sorted ascending** before the
product, then the result is `itertools.product(*pools)` filtered to
strictly-increasing tuples. Sorting is a deliberate divergence from ticker EV
(which preserves first-seen pool order): LBP lengths have a natural numeric order,
so the canonical output is lexicographic **regardless of how the set was written**
— `EV({3,1,2} {3,1,2})` yields `[[1,2],[1,3],[2,3]]`, identical to
`EV([1-3] [1-3])`.

Identical ranges give "choose k from n" (`EV([1-12] [1-12])` → `C(12,2)` = 66);
**differing ranges are allowed and meaningful** (`EV([1-6] [6-12])` → every
ascending pair with the first in 1..6 and the second in 6..12). A single group
(`EV([1-3])`, arity 1) is well-defined and allowed — its tuples are trivially
strictly-increasing, so it yields the three singletons. Because each surviving
tuple is internally distinct across positions, no two survivors can be equal, so
the output has no duplicate combinations.

### 3. Scope — `lbp_lengths` only, others rejected loud

`EV(...)` length syntax is honored only for `lbp_lengths`. Any **numeric-field**
`EV(...)` that reaches the length-detection point is accepted only for
`lbp_lengths`; every other numeric field raises
`ValueError("EV length enumeration is supported only for lbp_lengths")` **before**
the generic numeric findall. (Ticker and weight EV forms are consumed by their own
earlier branches and never reach here; `source` and other scalar-enum fields
raise their own established brace-grammar error earlier. So this reject fires for
fields like `possession_lbp_lengths`, `offensive_lbp_lengths`,
`defensive_lbp_lengths`, and `num_assets`.)

This must be an **explicit reject**, not a silent fall-through: the generic
numeric glob-finder (`re.findall(r"\[[^\]]+\]|\{[^}]+\}", raw)`) would otherwise
strip the `EV( )` wrapper and parse `possession_lbp_lengths=EV([1-3] [1-3])` as a
plain unfiltered product — a silent footgun.

### 4. Strict parsing — no silent acceptance of malformed input

The `re.findall` glob-finder silently ignores unrecognized text, so
`EV([1-3] foo)` would keep `[1-3]` and drop `foo`, and `EV([1-3])junk` /
`EV([1-3]` / `EV ([1-3])` / `--EV([1-3])` would fail an exact-prefix full-match
and fall through to numeric parsing. All are footguns. The parser must:
- **Commit to EV on an EV-*like* prefix**, not the exact `EV(`: detect
  `-*\s*EV\b` (leading dashes/whitespace then `EV`), then require the canonical
  full-match `(-?)EV\((.*)\)`. A prefix match that is not a clean canonical
  full-match raises a malformed-EV error — it must never fall through to numeric.
  This catches `EV ([1-3])` (space) and `--EV([1-3])` (double dash), which the
  exact prefix would miss.
- **Validate gaps, not the whole body, for commas and junk.** Tokenize with
  `finditer` over the glob pattern; commas *inside* a matched `{...}` span are
  valid (`{1,3,6,12}`), so the comma check applies only to the gaps between/around
  spans. For each gap: a comma → the space-separated hint; any other
  non-whitespace → the unrecognised-text error.
- **Require a nonempty whitespace separator between consecutive tokens** — reject
  adjacent tokens (`EV([1-3][1-3])`), which the declared whitespace-separated
  grammar does not allow. Leading/trailing gaps may be empty or whitespace;
  inter-token gaps must contain at least one whitespace character and nothing else.
- Distinguish an empty/whitespace body (empty-pool error) from a non-empty body
  with no valid glob (malformed error).

### 5. Empty result — fail loud

If the filter yields zero combinations (e.g. `EV([1-1] [1-1])` → only `[1,1]`,
filtered out; or `EV([5-5] [3-3])` → `[5,3]`, not increasing), raise `ValueError`
naming the argument, rather than silently expanding to zero runs. Consistent with
the #117 fail-loud decision.

### 6. Reversal — rejected

`-EV(...)` on `lbp_lengths` raises `ValueError("EV cannot be reversed")`, same as
the other EV forms.

### 7. Interplay with weight EV — already guarded, no new code

Length EV **is** an `lbp_lengths` override, so combining `lbp_lengths=EV(...)`
with `lbp_weights=EV(x)` correctly trips the existing guard in
`_lbp_length_count_for_ev` (`cli.py:899`): when a weight EV is present it rejects
any `lbp_lengths` sweep with "EV cannot be combined with an lbp_lengths override".
No change to that guard's logic or to `_has_ev_sweep` is needed — a length-only EV
sweep carries the new marker (not the `_EV_MARKER` step), so `_ev_step` returns
`None`, `_has_ev_sweep` stays `False`, and `lbp_length_count` stays unused
(correct, since length EV needs no model info and must not trigger model
preflight loading).

---

## What to Build — `src/tassall/presentation/cli.py`

Length EV is a pure sweep-grammar concern (product + filter over integer globs,
no domain meaning), so it lives entirely in the CLI layer beside `_parse_glob`
and `_powerset_nonempty` — **not** in `model_store` (contrast weight EV's
`enumerate_ev_weights`, which is domain logic about distributions summing to 100).

### A. New marker + helpers

```python
_LENGTHS_EV_MARKER = "__LENGTHS_EV__"
```

```python
def _strictly_increasing_combos(pools: list[list[int]]) -> list[list[int]]:
    """Cartesian product of per-slot pools, keeping strictly-increasing tuples."""
    return [
        list(combo)
        for combo in itertools.product(*pools)
        if all(a < b for a, b in zip(combo, combo[1:]))
    ]
```

`_parse_lengths_ev_sweep(body: str, arg: str) -> list[Any]` — strict body parse.
Note the comma check is **gap-level**, not whole-body, because valid explicit-set
globs (`{1,3,6,12}`) legitimately contain commas:
- If `body.strip()` is empty → `ValueError(f"EV length pool is empty in --sweep argument: {arg!r}")`.
- Tokenize with `matches = list(re.finditer(r"\[[^\]]+\]|\{[^}]+\}", body))`. If
  the (non-empty) body yields no matches → the malformed error below.
- **Validate the gaps** — the leading gap (`body[:matches[0].start()]`), each
  inter-token gap (`body[matches[i].end():matches[i+1].start()]`), and the trailing
  gap (`body[matches[-1].end():]`):
  - a gap containing `,` → `ValueError` with the space-separated hint
    ("EV length groups are space-separated, not comma-separated; use
    EV([1-3] [4-6]), not EV([1-3],[4-6])"),
  - else a gap containing any other non-whitespace →
    `ValueError(f"Unrecognised text in EV length pool: {arg!r}")`,
  - and each **inter-token** gap must additionally be non-empty (contain ≥1
    whitespace char) → reject adjacent tokens `EV([1-3][1-3])` with
    `ValueError` ("EV length groups must be whitespace-separated"). Leading/trailing
    gaps may be empty.
- Parse each matched token's text with the existing `_parse_glob` (so `[lo-hi]`,
  `[lo-hi:step]`, and `{a,b,c}` all work, and a malformed *matched* glob such as
  `[1-x]` still raises `_parse_glob`'s existing error).
- **Dedupe and sort ascending** each pool: `sorted(dict.fromkeys(pool))`.
- `combos = _strictly_increasing_combos(pools)`.
- If `not combos` → `ValueError(f"EV produced no strictly-increasing lbp_lengths combinations: {arg!r}")`.
- Return `[(_LENGTHS_EV_MARKER, combos)]`.

`_lengths_ev_combos(groups: list[Any]) -> list[list[int]] | None`:
- Return the carried combos only if `groups` is a single-element list whose element
  is a 2-tuple with first item `_LENGTHS_EV_MARKER` **and second item a `list`**,
  else `None`. Mirror the full payload-type check in `_ev_step` (`cli.py:548`,
  which also checks `isinstance(marker[1], int)`) — the list check keeps the return
  type concrete under strict mypy and hardens the marker-collision guarantee.

### B. `_parse_sweep_arg` — detect and gate EV before the numeric findall

After the ticker branch, the weight-alias branch, and the `_SCALAR_ENUM_FIELDS`
branch, and **before** the generic `re.findall(...)` numeric handling
(`cli.py:536`), add EV detection with a required full-match:

```python
if re.match(r"-*\s*EV\b", raw, flags=re.IGNORECASE):
    ev = re.fullmatch(r"(-?)EV\((.*)\)", raw, flags=re.IGNORECASE | re.DOTALL)
    if ev is None:
        raise ValueError(
            f"Malformed EV(...) argument: {arg!r}. "
            "Expected EV([lo-hi] [lo-hi] ...)."
        )
    if ev.group(1):
        raise ValueError("EV cannot be reversed")
    if param != "lbp_lengths":
        raise ValueError(
            "EV length enumeration is supported only for lbp_lengths; "
            f"got {param}"
        )
    return param, _parse_lengths_ev_sweep(ev.group(2), arg)
```

The **EV-like** prefix `-*\s*EV\b` (not the exact `EV(`) commits any plausible EV
attempt to EV parsing, so `EV([1-3])junk`, `EV([1-3]`, `EV ([1-3])`, and
`--EV([1-3])` all raise malformed-EV (or "cannot be reversed" for a single leading
`-`) instead of silently falling through to the numeric finder and extracting
`[1-3]`. `\b` prevents a false hit on values like `EVANESCENT` (no word boundary
after `EV`), and numeric glob values start with `[`/`{`, so the detector never
mis-fires on a genuine numeric sweep. The ticker and weight-alias branches already
consumed their own EV forms and returned before this point, so this only ever sees
numeric-field EV.

### C. `_normalize_sweep_groups` — pass the enumerated combos through

Add a length-EV branch alongside the existing ticker and weight-EV branches
(`cli.py:578`), before the numeric `itertools.product` fallback:

```python
def _normalize_sweep_groups(param, groups, lbp_length_count):
    if _is_ticker_list_field(param) or _is_ticker_single_field(param):
        return groups
    combos = _lengths_ev_combos(groups)
    if combos is not None:
        return combos               # already enumerated + filtered at parse time
    step = _ev_step(groups)
    ...                             # unchanged weight-EV / symbol / numeric logic
```

The combos are `list[list[int]]`; `_expand_parsed_sweeps` cross-products them with
any other swept param and `_build_sweep_spec` zips each `[1, 2]` in as the
`lbp_lengths` override. **No change needed** to `_sweep_override_and_label`: a list
value that is not a ticker field and not a str already labels as
`lbp_lengths=[1, 2]` and stores the list override (`cli.py:624`); an arity-1 combo
`[5]` labels as `lbp_lengths=5` and stores `[5]`, consistent with existing
single-value numeric sweeps.

### D. Docstring disambiguation

Now that three EV overloads exist, update the docstrings of `_ev_step`,
`_has_ev_sweep`, and `_lbp_length_count_for_ev` to say **"weight EV"** where they
currently say a bare "EV" — their generic wording is now ambiguous. Also extend
`_parse_sweep_arg`'s docstring/examples to document the third form
(`lbp_lengths=EV([1-3] [1-3])` → strictly-increasing combinations).

### E. Help text

- Epilog `--sweep glob formats` block (`cli.py:1012`): add a line for
  `EV([lo-hi] …)  strictly-increasing lbp_lengths combinations` near the existing
  `EV(x)` / `EV(A B C)` lines, and add an example under Examples
  (`tassall TDM --sweep "lbp_lengths=EV([1-12] [1-12])"`).
- `--sweep` argument `help=` string (`cli.py:1093`): one sentence that
  `lbp_lengths` accepts `EV([glob] [glob] …)` for strictly-increasing
  combinations, `lbp_lengths` only.

---

## Coverage / Acceptance Criteria — `tests/presentation/test_cli_sweep.py`

Add a `TestLbpLengthsEv` class exercising `_expand_sweeps` (RunSpec overrides +
labels), matching the style of `TestTickerEvPowerset` / the weight-EV tests:

- `EV([1-3] [1-3])` → 3 specs; overrides `[[1,2],[1,3],[2,3]]` in that order.
- `EV([1-12] [1-12])` → **66** specs (`C(12,2)`); first override `[1,2]`, last
  `[11,12]`; assert the full list is lexicographically ascending, every override is
  strictly increasing, and **cross-result uniqueness**:
  `len(overrides) == len({tuple(v) for v in overrides})`.
- differing ranges `EV([1-2] [2-3])` → `[[1,2],[1,3],[2,3]]` (drops `[2,2]`).
- step glob inside `EV([1-6:2] [1-6:2])` → pools `[1,3,5]` → `[[1,3],[1,5],[3,5]]`.
- explicit set inside `EV({1,3,6,12} {1,3,6,12})` → `C(4,2)` = 6 combos.
- **unsorted pool ordering** `EV({3,1,2} {3,1,2})` → `[[1,2],[1,3],[2,3]]` — pins
  the sort-ascending semantics (distinguishes it from a first-seen-order impl,
  which would give `[[1,3],[1,2],[2,3]]`).
- single group `EV([1-3])` → `[[1],[2],[3]]` (arity 1); labels `lbp_lengths=1`, …
- three groups `EV([1-4] [1-4] [1-4])` → `C(4,3)` = 4 combos, each strictly
  increasing.
- pool dedupe `EV({1,1,2} {1,1,2})` → `[[1,2]]` (one combo, no duplicates).
- variant label: a two-slot combo labels `lbp_lengths=[1, 2]` (numeric path).
- cross-product: `EV([1-3] [1-3])` × `source={TIINGO,PV}` → 6 specs, lengths and
  source both varying.

Errors / rejects:
- empty filter `EV([1-1] [1-1])` raises `ValueError` (no strictly-increasing
  combos); message names the argument.
- descending-only `EV([5-5] [3-3])` raises `ValueError` (empty result).
- empty pool `EV()` and whitespace-only `EV( )` raise `ValueError` (empty pool).
- **residual junk** `EV([1-3] foo)` raises `ValueError` (unrecognised text) — the
  strict-body test.
- **comma groups** `EV([1-3],[1-3])` raises `ValueError` (space-separated hint) —
  the comma is in an inter-token gap. But an explicit-set comma is fine:
  `EV({1,3,6,12} {1,3,6,12})` (above) must succeed, proving the comma check is
  gap-level, not whole-body.
- **adjacent tokens** `EV([1-3][1-3])` raises `ValueError` (whitespace-separated) —
  no separator between spans.
- **inner padding accepted** `EV( [1-3]   [1-3] )` → 3 specs `[[1,2],[1,3],[2,3]]`
  (leading/trailing/inter whitespace all tolerated).
- **spaced / double-dashed wrapper** `EV ([1-3])` and `--EV([1-3])` each raise
  `ValueError` (malformed EV) — proving the EV-like prefix commits them instead of
  falling through to the numeric finder and silently extracting `[1-3]`.
- **nonempty body, no glob** `EV(foo)` raises `ValueError` (malformed, not empty).
- **trailing wrapper junk** `EV([1-3])junk` and **unmatched wrapper** `EV([1-3]`
  each raise `ValueError` (malformed EV) — proving no fall-through to the numeric
  finder.
- malformed matched glob `EV([1-x] [1-3])` raises `ValueError` (from `_parse_glob`).
- `-EV([1-3] [1-3])` raises `ValueError("EV cannot be reversed")`.
- **non-`lbp_lengths` rejection**, parametrized over `possession_lbp_lengths`,
  `offensive_lbp_lengths`, `defensive_lbp_lengths`, **and `num_assets`**:
  `<field>=EV([1-3] [1-3])` raises `ValueError` naming "supported only for
  lbp_lengths". `num_assets` pins the general numeric anti-footgun; the per-universe
  aliases alone do not.

Preflight / marker (direct, modeled on the ticker-EV preflight test):
- parse a length-only EV sweep, then assert `_lbp_length_count_for_ev(...)` returns
  `None` **and** `store.load_section` was not called (length EV must not trigger
  model preflight loading).
- extend the existing parametrized guard test `test_ev_lbp_lengths_coupling_guard`
  (`tests/presentation/test_cli_sweep.py:1315`) with a new `override_args` case
  `["--sweep", "lbp_lengths=EV([1-3] [1-3])"]`; it must exit with
  "EV cannot be combined with an lbp_lengths override".

Regression (cite, do not re-add): the unfiltered numeric path
`lbp_lengths=[1-2] [1-2]` is already pinned by the existing test at
`tests/presentation/test_cli_sweep.py:260` (full product incl. duplicate/descending
tuples). Length EV must not alter it; reference that test rather than duplicating a
nine-case product test.

---

## Verification

```powershell
# 1. Full suite green
python -m pytest tests/ -v

# 2. The issue's case — 66 strictly-increasing pairs, no [1,1]/[2,1]/[3,3]
tassall --config-dir configs/test ev-test --sweep "lbp_lengths=EV([1-12] [1-12])" --dry-run
# Expected: 66 runs, [1,2]..[11,12], every pair ascending and distinct

# 3. Differing ranges
tassall --config-dir configs/test ev-test --sweep "lbp_lengths=EV([1-6] [6-12])" --dry-run

# 4. Rejected: EV on a per-universe length field
tassall --config-dir configs/test ev-test --sweep "possession_lbp_lengths=EV([1-3] [1-3])"
# Expected: clean error, "supported only for lbp_lengths"

# 5. Rejected: malformed / junk
tassall --config-dir configs/test ev-test --sweep "lbp_lengths=EV([1-3] foo)"
# Expected: clean error, "Unrecognised text in EV length pool"

# 6. Rejected: combined with weight EV
tassall --config-dir configs/test ev-test --sweep "lbp_lengths=EV([1-3] [1-3])" --sweep "lbp_weights=EV(25)"
# Expected: "EV cannot be combined with an lbp_lengths override"

# 7. Unchanged: plain product still includes all 9
tassall --config-dir configs/test ev-test --sweep "lbp_lengths=[1-3] [1-3]" --dry-run
```

---

## Hard Constraints

- **Length EV lives in `cli.py` only** — no `model_store` change; it is generic
  glob combinatorics, not distribution domain logic.
- **`lbp_lengths` only** — `EV(...)` length syntax on any other *numeric* field
  reaching length-EV detection is a loud `ValueError`, never a silent unfiltered
  product. (Ticker and weight fields keep their own earlier EV dispatch and never
  reach here.)
- **Strict body + wrapper parse** — malformed input (residual junk, gap-level
  commas, adjacent tokens, spaced/double-dashed wrapper, trailing/unmatched
  wrapper, nonempty-no-glob) raises; never falls through to the numeric finder or
  silently drops tokens. The comma check is gap-level so explicit-set globs
  (`{1,3,6,12}`) stay valid; consecutive tokens require whitespace separation.
- **Strictly increasing; pools deduped and sorted ascending** — output is
  lexicographic and duplicate-free regardless of input order.
- **Fail loud on empty** — zero surviving combinations raises, never zero runs.
- **Marker dispatch, not value-shape sniffing** — the enumerated combos travel
  under `_LENGTHS_EV_MARKER` so `_normalize_sweep_groups` passes them through
  instead of re-producting; do not distinguish them from numeric groups by element
  type.
- **Weight EV, ticker EV, numeric/source/symbol sweeps unchanged** — all existing
  sweep tests pass unmodified; the existing unfiltered-product test at `:260` stays
  green.
- **No variant-count cap.**

## Files to Modify

- `src/tassall/presentation/cli.py` — `_LENGTHS_EV_MARKER`,
  `_strictly_increasing_combos`, `_parse_lengths_ev_sweep`, `_lengths_ev_combos`;
  EV detection/gating in `_parse_sweep_arg` (+ its docstring/examples); the
  length-EV branch in `_normalize_sweep_groups`; the "weight EV" docstring
  disambiguation on `_ev_step` / `_has_ev_sweep` / `_lbp_length_count_for_ev`;
  `--sweep` help epilog + arg help string.
- `tests/presentation/test_cli_sweep.py` — new `TestLbpLengthsEv` class; the
  direct preflight test; the extended `test_ev_lbp_lengths_coupling_guard`
  parametrization.
- `docs/USAGE.md` — sweep grammar quick-reference line, a paragraph for length EV
  (beside the ticker/weight EV paragraphs), **and** a length-EV command in the
  example block.
- `docs/layers/presentation.md` — the `--sweep PARAM=GLOB` table row (`:225`), and
  the EV narrative so the weight/ticker paragraphs and the two-overload comparison
  (`:298-303`) describe all **three** forms.
- `docs/DECISIONS.md` — newest-first addendum: third EV overload (length globs →
  deduped/sorted pools → strictly-increasing product), `lbp_lengths`-only scope,
  strict parsing, fail-loud empty, reversal rejected. Note the EV token is now
  overloaded three ways by field (ticker pool / weight step / length globs),
  extending the "intentionally overloaded by field" rationale from the 2026-07-31
  entry. Do not edit prior entries.

## Files to Leave Alone

- `src/tassall/model_store/lbp_weights.py` — weight EV and `enumerate_ev_weights`
  untouched; length EV is not a model_store concern.
- `src/tassall/orchestrator.py` and all typed contracts — unchanged; nested LBP
  consistency validation already handles arity mismatches.
- `_parse_glob`, `_powerset_nonempty`, the numeric findall path — reused, not
  modified (the numeric path must still product without filtering).
- All configs, including `configs/test/tdm-test.ini`.

## DECISIONS Addendum Note

The 2026-07-31 entry already frames `EV` as "intentionally overloaded by field."
This feature adds a third overload; the addendum extends that rationale narratively
rather than editing the prior entry (ADR convention: no Status field, narrative
supersession).
