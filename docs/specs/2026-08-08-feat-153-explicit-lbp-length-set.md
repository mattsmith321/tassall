# Explicit `lbp_lengths` Tuple-Set × Weight `EV` — Beam Refine for Lengths/Weights (#153)

**Type:** Feature (new `--sweep` grammar for `lbp_lengths` + a relaxation of the
weight-EV coupling guard)
**Files:** `src/tassall/presentation/cli.py` (primary), tests, docs
**Prerequisite:** none. Extends the `EV()` / brace-set grammar established by
`docs/specs/2026-07-31-feat-114-ticker-sweep-braces-ev.md` (ticker brace-set +
powerset) and `docs/specs/2026-08-01-feat-118-lbp-lengths-ev.md` (length EV), and
relaxes the coupling guard those specs left in place.

Read `docs/AGENTS.md` before touching any code.

---

## Context

The beam-search / shortlist-then-refine workflow for co-optimizing LBP lengths and
weights needs two stages:

1. **Stage 1 (works today):** broad `lbp_lengths=EV([1-12] [1-12] ...)` ranked
   under a fixed `{symbols}` weight set, keep the top-K length tuples.
2. **Stage 2 (blocked today):** give **each** shortlisted tuple its full weight
   `EV(step)` optimization, then pick the best `(length, best-weights)` pair.

Stage 2 wants to sweep `lbp_lengths={t1, t2, ...}` (an explicit set of K tuples)
crossed with `lbp_weights=EV(step)`. Two things block it:

- **No grammar for an explicit length tuple-set.** Today `lbp_lengths` in a
  `--sweep` accepts only per-slot globs (`[1-12] [1-12]`, a positional Cartesian
  **product**) and `EV([...] [...])` (strictly-increasing combos). There is no way
  to enumerate a hand-picked **set of whole tuples** like `{1 3 4 11, 1 2 11 12}`.
- **The weight-EV coupling guard hard-blocks any `lbp_lengths` override.**
  `_lbp_length_count_for_ev` (`cli.py:1055`) raises
  `"EV cannot be combined with an lbp_lengths override"` whenever weight EV is
  present alongside any `lbp_lengths` sweep or `--set`. Weight `EV(step)` needs the
  LBP **arity** (slot count) and reads it as a single number from the model's
  `default_lbp.lengths`; any length override makes that arity ambiguous, so it
  bails. The guard protects two real hazards: **variable arity**
  (`{1 3 6, 1 3 6 12}` mixes 3 and 4 slots) and **accidental explosion**
  (`EV([1-12]...) × EV(5)` ≈ 877k runs).

The zero-code workaround today is N model sections (one per survivor), each swept
with `lbp_weights=EV(step)`. This feature removes the N-sections tax for the
bounded, user-enumerated case.

## Goal

Add an explicit **length tuple-set** sweep form and a **narrow carve-out** in the
coupling guard so that `lbp_lengths={t1, t2, ...} × lbp_weights=EV(step)` is
allowed **when all tuples share one arity N**, deriving the weight-EV arity from N
(not the model default). The result is a bounded `K × EV(N)` cross-product — K is
exactly what the user enumerated.

```
tassall TDM --sweep "lbp_lengths={1 3 4 11, 1 2 11 12, 3 6 9 12}" \
            --sweep "lbp_weights=EV(5)"
# 3 length tuples (each arity 4) × EV(5)-at-arity-4 weight vectors
```

The full-joint grid (495 × 1,771 ≈ 877k) stays out of reach; K is the beam width.

---

## Scope

**In scope**
- A new **explicit length tuple-set** form for `lbp_lengths` in `--sweep`:
  `{t1, t2, ...}` where commas separate tuples (variants) and whitespace separates
  the integer slots **within** a tuple. Mirrors the ticker brace-set grammar
  exactly (`{SPY VEU, SPY VXUS}`). Parsed entirely in `cli.py`.
- **Uniform arity is an invariant of the form:** a tuple-set of non-uniform arity
  raises at parse time, always (not only when combined with weight EV). A model has
  a single fixed units/weights arity, so mixed-arity variants can never all validate
  against it — rejecting at parse is strictly better UX than N per-run failures.
- A carve-out in `_lbp_length_count_for_ev`: when weight EV is present **and** the
  **sole** `lbp_lengths` override is an explicit tuple-set, allow it and return its
  (uniform, by construction) arity N as the weight-EV slot count. All other
  length-override combinations — and any tuple-set that is not the sole override —
  stay blocked (see below).
- **Clean per-universe rejection:** tuple-set syntax on a non-`lbp_lengths` numeric
  field raises an explicit "supported only for lbp_lengths" error (mirroring
  length-EV's #118 pattern), not a raw `int()` conversion error.
- Tests and docs (USAGE, presentation layer doc, DECISIONS).

**Out of scope / still blocked (deliberate)**
- **Glob-product lengths × weight EV** stays blocked: `lbp_lengths=[1-12] [1-12]`
  (or any bracket-glob form) combined with weight EV still raises. Confirmed with
  Matt 2026-08-08: keep the accidental-explosion guard on the glob path.
- **Length `EV([...])` × weight EV** stays blocked (the unbounded ~877k path).
- **`--set lbp_lengths=... ` × weight EV** stays blocked (unchanged). A single fixed
  tuple has the one-run/`--set`-per-section workaround; the multi-survivor beam case
  is the sweep tuple-set. Un-blocking `--set` is a natural sibling but is
  **deferred** to keep this change minimal and the existing guard test intact. If
  wanted later it is a one-line follow-up (derive arity from `base_overrides`).
- **Per-universe length aliases** (`possession_lbp_lengths`, `offensive_lbp_lengths`,
  `defensive_lbp_lengths`) do **not** get the tuple-set form — `lbp_lengths` only,
  mirroring weight-EV and length-EV scope. A tuple-set on those fields raises the
  clean "supported only for lbp_lengths" error.
- **Repeated `lbp_lengths` sweeps** are not newly validated by this feature. A
  tuple-set that is one of two-or-more `lbp_lengths` overrides does **not** get the
  carve-out (it hits the existing override block). The pre-existing "last repeated
  param wins" behavior for two same-named numeric sweeps is untouched and out of
  scope.
- No change to weight EV itself, ticker EV, length EV, the numeric glob grammar,
  source/symbol/scalar sweeps, or any typed contract.
- No soft cap / warning on `K × EV(N)`. Confirmed with Matt 2026-08-08: K is
  user-enumerated, so the explosion risk the guard exists for does not apply here.
- No change to the Orchestrator's nested-LBP consistency validation. A tuple-set
  whose arity does not match the model's configured units/weights arity fails there
  exactly as any lengths override does today.

---

## Decision

### 1. Grammar — the tuple-set mirrors the ticker brace-set exactly

`lbp_lengths={t1, t2, ...}`: **comma separates variants (whole tuples), whitespace
separates the integer slots within a tuple.** This is the identical rule already
used for ticker list fields (`offensive_tickers={SPY VEU, SPY VXUS}`), so there is
one universal brace-set convention across every field, not two dialects. No quotes
(confirmed with Matt 2026-08-08).

```
{1 3 4 11, 1 2 11 12}  → [[1, 3, 4, 11], [1, 2, 11, 12]]   (2 variants, arity 4)
{1 3 6}                → [[1, 3, 6]]                        (1 variant, arity 3)
{6, 9}                 → legacy pool form (see Decision 2)
```

### 2. Trigger — whitespace-within-an-element, so the change is purely additive

The legacy single-brace form `{a,b,c}` already parses via `_parse_glob` as one
per-slot pool: `lbp_lengths={1,3,6}` today yields three **arity-1** sweeps
`[[1],[3],[6]]`. To avoid disturbing that, the tuple-set path is entered only when
**both** hold:

1. The raw value is a **single top-level brace containing no nested braces** —
   matched with `re.fullmatch(r"\{([^{}]*)\}", raw)`, **not** `r"\{(.*)\}"`. The
   greedy `.*` form is a bug: on the legacy multi-group value `{1,3} {4,6}` it
   fullmatches with body `1,3} {4,6`, which then trips the whitespace trigger and
   mis-parses. The `[^{}]*` body cannot span the `} {`, so `{1,3} {4,6}` fails the
   fullmatch and falls through to the glob path as two groups (product), unchanged.
   (Verified 2026-08-08.)
2. At least one comma-separated element contains **internal whitespace** (i.e.
   `element.split()` yields more than one token). A brace whose every element is a
   single token (`{1,3,6}`, `{6}`, `{1, 3, 6}` with only padding) falls through
   untouched to the glob path.

Consequence — a deliberate, ticker-consistent asymmetry:
- `{1,3,6}` = three arity-1 length variants (legacy pool, unchanged).
- `{1 3 6}` = one arity-3 tuple (new; this raised in `_parse_glob` before).
- `{1 3, 4 6}` = two arity-2 tuples (new).
- `{1,3} {4,6}` = legacy two-group product `[[1,4],[1,6],[3,4],[3,6]]` (not a single
  no-brace fullmatch → glob path, unchanged).

Because comma-only single braces and multi-group values never enter the new path,
**every existing brace input is byte-identical** — no legacy behavior changes, and
the three existing coupling-guard cases (`--set`, `{3,6}`, length-`EV`) still raise
unchanged.

**Malformed empty/blank braces keep their legacy errors.** `{}`, `{ }`, and `{,}`
have no whitespace-containing element, so they never reach the tuple-set parser;
they raise their existing `_parse_glob` errors. The tuple-set parser's own
blank-member check is reachable only once the trigger fires — e.g. `{1 3,}` (a real
tuple plus a trailing blank) does reach it. Both paths are pinned in tests.

### 3. Marker dispatch, not value-shape sniffing

The enumerated variants are `list[list[int]]` — the same shape as length-EV combos
and as legacy multi-group products, which `_normalize_sweep_groups` would otherwise
`itertools.product` again. They therefore travel under a distinct marker
`_LENGTHS_SET_MARKER = "__LENGTHS_SET__"`, exactly paralleling `__LENGTHS_EV__`, so
normalization passes them through instead of re-producting. Do **not** distinguish
them from numeric groups by element type.

### 4. Coupling-guard carve-out — narrow eligibility, arity from the set

`_lbp_length_count_for_ev` gains **one** branch, checked **before** the existing
override-block, that delegates to a focused helper
`_length_set_arity_for_weight_ev(parsed, base_overrides)`. The carve-out fires
**only** when every one of these holds:

1. `lbp_lengths` is **not** in `base_overrides` (no `--set` override), and
2. there is **exactly one** parsed `lbp_lengths` sweep, and
3. that sole sweep carries the `__LENGTHS_SET__` marker.

Then it returns the tuple-set's arity N (uniform by construction — Decision 5),
which becomes the weight-EV slot count; the model default is **not** consulted and
the model is **not** preflight-loaded. The downstream `K × EV(N)` cross-product is
coherent because every length tuple has exactly N slots and every weight vector has
N.

If **any** condition fails — `lbp_lengths` in `base_overrides`, two-or-more
`lbp_lengths` sweeps, or the sole sweep is a length-`EV` / glob-product / comma-pool
form — the helper returns `None` and control falls to the **unchanged** existing
raise: `"EV cannot be combined with an lbp_lengths override"`. This is the fix for
the "repeated override bypass" hole: a tuple-set paired with a second `lbp_lengths`
sweep (glob, length-EV, or another tuple-set, possibly a different arity) or a
`--set` override never reaches the carve-out, so the later-wins application order
can never silently mismatch the derived arity.

### 5. Uniform arity is a parse-time invariant of the tuple-set form

A tuple-set of non-uniform arity raises **at parse time in `_parse_lengths_set_sweep`,
always** — independent of whether weight EV is present. Rationale: a model carries a
single fixed units/weights arity (`model_store` seeds all three counts and requires
them to match), so a mixed-arity variant can never validate against it; every such
variant is a guaranteed per-run failure. Rejecting at parse is strictly better than
emitting N doomed runs. This also keeps the carve-out helper trivial: by the time
variants carry the `__LENGTHS_SET__` marker they are already uniform, so
`_length_set_arity_for_weight_ev` just reads `len(variants[0])`.

The error names the conflicting slot counts, not a generic parse failure:

```
lbp_lengths tuple-set must share one arity, but mixes 3-slot and 4-slot tuples:
{1 3 6, 1 3 6 12}
```

### 6. Cross-product machinery — already sufficient, no new expansion code

`_expand_parsed_sweeps` (`cli.py:882`) already `itertools.product`s the per-param
normalized combo lists. Once the tuple-set is passed through (K variants) and
weight EV is expanded to M vectors at arity N, the product yields exactly the
`K × M` `(tuple_i, weights_j)` specs — which **is** stage-2 beam-refine. Score
ranking then picks the winner. No change to `_expand_parsed_sweeps`,
`_build_sweep_spec`, `_sweep_override_and_label`, `RunSpec`, or the Orchestrator.

Labeling reuses the numeric path unchanged: a variant `[1, 3, 6]` labels
`lbp_lengths=[1, 3, 6]` and stores the list; an arity-1 variant `[6]` labels
`lbp_lengths=6` and stores `[6]` (scalar projection), identical to length-EV.

---

## What to Build — `src/tassall/presentation/cli.py`

**Complexity note (xenon B, CC ≤ 10).** Measured current CC:
`_parse_sweep_arg` = 9, `_normalize_sweep_groups` = 9, `_lbp_length_count_for_ev`
= 7 (Codex 2026-08-08). Adding naive branches would push the first two to 10 with
zero headroom. So the decomposition below **replaces** the existing length-EV
dispatch/normalization branches with composite helpers rather than adding parallel
ones — net zero new branches in `_parse_sweep_arg` and `_normalize_sweep_groups`.

### A. Marker + parse helpers (beside the length-EV helpers, `cli.py:343-430`)

```python
_LENGTHS_SET_MARKER = "__LENGTHS_SET__"
```

`_parse_lengths_set_sweep(body: str, arg: str) -> list[Any]` — the tuple-set body
parser (body is the inside of the `{...}`):
- `elements = [e.strip() for e in body.split(",")]`.
- If `not any(elements)` → `ValueError` ("lbp_lengths set must contain at least one
  non-blank tuple: {arg!r}").
- For each element: reject blank (`ValueError`, "blank tuple in lbp_lengths set");
  tokenize with `element.split()`; convert each token to `int`, raising a clear
  `ValueError` naming the bad token / arg on non-integer (`{1 x, 2 3}`).
- Build `variants: list[list[int]]`.
- **Enforce uniform arity (Decision 5):** if `len({len(v) for v in variants}) > 1`,
  raise the mixed-arity error naming the two smallest conflicting slot counts and
  echoing the set. This is the single home of the arity invariant.
- Return `[(_LENGTHS_SET_MARKER, variants)]`.

`_parse_special_length_syntax(param: str, raw: str, arg: str) -> list[Any] | None`
— **one composite dispatch replacing the current `_parse_length_ev_if_present`
call** in `_parse_sweep_arg`. It tries, in order, and returns the first hit (else
`None`):
1. **Length-EV** — the existing `_parse_length_ev_if_present` body (unchanged
   behavior), which already rejects EV on non-`lbp_lengths` fields loudly.
2. **Tuple-set** — the gate below.

Tuple-set gate (inside the composite helper):
- `m = re.fullmatch(r"\{([^{}]*)\}", raw)` — **no-brace body**, DOTALL not needed.
  If `None` → not a single top-level brace (multi-group `{1,3} {4,6}`, or a
  bracket glob) → tuple-set does not apply.
- Split `m.group(1)` on commas, strip; if **no** element has internal whitespace
  (`all(len(e.split()) <= 1 ...)`) → tuple-set does not apply (legacy comma-pool
  `{1,3,6}`, or malformed `{}` / `{,}` — both left to the glob path's existing
  errors).
- **Clean per-universe rejection:** if the whitespace trigger fires but
  `param != "lbp_lengths"`, raise
  `ValueError("explicit length tuple-set is supported only for lbp_lengths; got {param}")`
  — mirroring the length-EV non-`lbp_lengths` reject (#118), so
  `possession_lbp_lengths={1 3, 4 6}` gives guidance, not a raw `int()` error.
- Otherwise → `_parse_lengths_set_sweep(m.group(1), arg)`.

`_preexpanded_length_variants(groups: list[Any]) -> list[list[int]] | None` — **one
helper replacing the current `_lengths_ev_combos` branch** in
`_normalize_sweep_groups`. Returns the carried combos/variants for **either**
`__LENGTHS_EV__` **or** `__LENGTHS_SET__` (single-element list → 2-tuple → marker in
{both} → `isinstance([1], list)`), else `None`. Both are already-final length lists
that must pass through without re-producting.

### B. `_parse_sweep_arg` — swap the length-EV call for the composite

In `_parse_sweep_arg` (`cli.py:679-681`), replace the `_parse_length_ev_if_present`
call with `_parse_special_length_syntax`. **Net zero new branches** — the one
existing `if ... is not None: return` branch now covers both length-EV and
tuple-set. Ticker / weight-alias / scalar-enum branches still run first.

### C. `_normalize_sweep_groups` — swap the length-EV branch for the composite

In `_normalize_sweep_groups` (`cli.py:733-735`), replace the `_lengths_ev_combos`
branch with `_preexpanded_length_variants`. **Net zero new branches.**

### D. `_lbp_length_count_for_ev` — the narrow carve-out (`cli.py:1055`)

```python
def _lbp_length_count_for_ev(parsed, base_overrides, store, file_path, section_name):
    if not _has_ev_sweep(parsed):
        return None
    set_arity = _length_set_arity_for_weight_ev(parsed, base_overrides)  # N or None
    if set_arity is not None:
        return set_arity
    if "lbp_lengths" in base_overrides or any(
        param == "lbp_lengths" for param, _ in parsed
    ):
        raise ValueError("EV cannot be combined with an lbp_lengths override")
    # ... unchanged: load model, return len(default_lbp.lengths)
```

`_length_set_arity_for_weight_ev(parsed, base_overrides) -> int | None` — the exact
eligibility check (Decision 4), so `_lbp_length_count_for_ev` stays near CC 7:
- `length_sweeps = [g for p, g in parsed if p == "lbp_lengths"]`.
- Grant only if **all**: `"lbp_lengths" not in base_overrides`,
  `len(length_sweeps) == 1`, and `_preexpanded_length_variants(length_sweeps[0])`
  is a tuple-set (carries `__LENGTHS_SET__`). Otherwise → `None` (falls to the
  existing raise).
- Variants are uniform by construction (Decision 5) → `return len(variants[0])`.

No change to `_has_ev_sweep` or `_ev_step` — a tuple-set carries the new marker,
not `_EV_MARKER`, so weight-EV detection is unaffected. (If distinguishing the two
markers inside `_preexpanded_length_variants` for the tuple-set-only check is
awkward, keep a thin `_is_length_set_groups(groups) -> bool` predicate; do **not**
reintroduce a full second normalization branch.)

### E. Docstrings + help text

- Extend `_parse_sweep_arg`'s docstring/examples with the tuple-set form and its
  contrast with the pool form (`{1,3,6}` = 3 arity-1 variants vs `{1 3 6}` = one
  arity-3 tuple).
- Epilog `--sweep glob formats` block: add a line for the explicit tuple-set
  (`{t1, t2, ...}  explicit lbp_lengths tuple set (whitespace within, comma
  between)`), and an Examples line for the `{...} × lbp_weights=EV(step)`
  beam-refine command.
- `--sweep` arg `help=` string: one sentence that `lbp_lengths` accepts an explicit
  brace tuple-set and that it may combine with `lbp_weights=EV(step)` when all
  tuples share one arity.
- Update the "Cannot combine with an lbp_lengths override" help/comment lines
  (`cli.py:1197`, `:1279`) to note the uniform-arity tuple-set exception.

---

## Coverage / Acceptance Criteria — `tests/presentation/test_cli_sweep.py`

Add a `TestLbpLengthsSet` class exercising `_expand_sweeps` (RunSpec overrides +
labels), matching the style of `TestLbpLengthsEv` / `TestTickerEvPowerset`:

Parse / expand:
- `{1 3 6, 1 2 4}` → 2 specs; overrides `[[1,3,6],[1,2,4]]` in order; labels
  `lbp_lengths=[1, 3, 6]`, `lbp_lengths=[1, 2, 4]`.
- `{1 3 6}` (single tuple) → 1 spec, override `[1,3,6]`.
- **uniform** arity-1 set `{1 3, 4 6}` → 2 arity-2 specs (whitespace in both).
- inner padding tolerated `{ 1 3 6 ,  1 2 4 }` → same as unpadded.
- duplicate tuples `{1 3 6, 1 3 6}` → **decide and pin**: default is preserve as two
  identical runs (matches how the sweep machinery treats duplicate numeric values —
  do not silently dedupe unless there is a cited precedent that does). State the
  chosen semantics in the test name.
- **backward-compat pins** (must stay on the legacy path, unchanged — reference the
  existing behavior, assert identical): `{1,3,6}` → 3 arity-1 specs `[[1],[3],[6]]`;
  `{6}` → 1 spec `[6]`; `{1, 3, 6}` (comma padding only) → 3 arity-1 specs;
  **`{1,3} {4,6}` → legacy two-group product** `[[1,4],[1,6],[3,4],[3,6]]` (the
  greedy-regex regression — must NOT be treated as a tuple-set).
- cross-product with weight EV (arity from the set, not the model): `{1 3 6, 3 6 9}
  × lbp_weights=EV(25)` at a model whose default arity ≠ 3 → K×M specs where **M =
  EV(25)-at-arity-3**. Assert every weight vector has length 3 (proves arity came
  from the set), and every `(length, weights)` pair is present exactly once.
- cross-product with a non-EV param: `{1 3, 4 6} × source={TIINGO,PV}` → 4 specs.

Errors / rejects:
- **mixed arity raises at parse, always** (uniform-arity invariant, Decision 5):
  - `{1 3 6, 1 3 6 12} × lbp_weights=EV(25)` raises naming both slot counts (3, 4)
    and echoing the set.
  - `{1 3 6, 1 3 6 12}` **alone** (no weight EV) **also** raises the same error —
    pins that the invariant is not weight-EV-gated.
  - `{6, 1 3}` (arity 1 vs 2) raises — a single-token element still counts toward
    arity.
- non-integer token `{1 x, 2 3}` raises `ValueError` naming the bad token.
- blank member `{1 3,}` (trigger fires, then blank check) raises `ValueError`.
- **empty/malformed braces keep legacy `_parse_glob` errors** (never reach the
  tuple-set parser): `{}`, `{ }`, `{,}` each raise their existing glob error. Pin
  each separately so the routing is documented.
- **clean per-universe rejection**: `possession_lbp_lengths={1 3, 4 6}` (and the
  offensive/defensive aliases, parametrized) raises the explicit
  "supported only for lbp_lengths" error — **not** a raw `int()` conversion error.

Coupling guard — repeated / combined overrides (the untested holes Codex flagged):
- **Leave the three existing `test_ev_lbp_lengths_coupling_guard` cases unchanged**
  (`--set lbp_lengths=3,6`, `--sweep lbp-lengths={3,6}`,
  `--sweep lbp_lengths=EV([1-3] [1-3])`) — each still exits with "EV cannot be
  combined with an lbp_lengths override".
- **New negative cases — carve-out must NOT fire when the tuple-set is not the sole
  override** (each still raises "EV cannot be combined with an lbp_lengths
  override"):
  - `--set lbp_lengths=3,6` + `{1 3 6}` tuple-set + `lbp_weights=EV(25)`.
  - tuple-set + a second `lbp_lengths=[1-3] [1-3]` glob-product + weight EV.
  - tuple-set + `lbp_lengths=EV([1-3] [1-3])` + weight EV.
  - two tuple-set `lbp_lengths` sweeps (same and different arity) + weight EV.
  - both argument orders (tuple-set before vs after `lbp_weights=EV(...)`) — assert
    order-independence of the guard/carve-out decision.
- **New positive case:** sole tuple-set `{1 3 6, 3 6 9} × lbp_weights=EV(25)` does
  **not** raise and produces `K × EV(3)` runs.
- **Arity too large for the step:** `{1 3 6 9 12, ...} × lbp_weights=EV(25)`
  (arity 5, `5 × 25 > 100`) raises `enumerate_ev_weights`' existing
  "cannot fill … slots" error — pins that arity flows into the weight expansion.

Direct `_lbp_length_count_for_ev` / `_length_set_arity_for_weight_ev` unit tests
(modeled on the existing ones at `:1049`, `:1227`):
- sole tuple-set uniform arity + weight EV → returns N, and `store.load_section` is
  **not** called (arity from the set, no model preflight load).
- sole tuple-set present but **no** weight EV → returns `None` (no arity work).
- tuple-set + any second `lbp_lengths` override (or a `--set`) + weight EV → returns
  `None` from the eligibility helper, so the caller raises the override error.

Runtime coherence (not just dry-run expansion) — new small integration test:
- run/apply a sole-tuple-set `× lbp_weights=EV(step)` sweep against a model whose
  configured units/weights arity **matches** the tuple arity, and assert the
  generated specs' lengths + units + weights validate together (no per-run failure).
  Distinct from the arity-derivation test above, which deliberately uses a
  mismatched-arity model only to prove the model was not consulted.

---

## Verification

```powershell
# 1. Full suite green
python -m pytest tests/ -v

# 2. The issue's stage-2 case — K length tuples × EV(step), bounded
#    (EV step must be one of 5, 10, 20, 25; arity 3 × step 25 is valid)
tassall --config-dir configs/test ev-test \
  --sweep "lbp_lengths={1 3 6, 1 2 4, 3 6 9}" \
  --sweep "lbp_weights=EV(25)" --dry-run
# Expected: 3 × (EV(25)-at-arity-3) runs; every length tuple gets the full weight sweep

# 3. Mixed arity — clear error, at parse, with or without weight EV
tassall --config-dir configs/test ev-test \
  --sweep "lbp_lengths={1 3 6, 1 3 6 12}" --sweep "lbp_weights=EV(25)"
tassall --config-dir configs/test ev-test --sweep "lbp_lengths={1 3 6, 1 3 6 12}" --dry-run
# Both expected: "lbp_lengths tuple-set must share one arity ... mixes 3-slot and 4-slot tuples"

# 4. Still blocked: glob-product × weight EV
tassall --config-dir configs/test ev-test \
  --sweep "lbp_lengths=[1-12] [1-12]" --sweep "lbp_weights=EV(25)"
# Expected: "EV cannot be combined with an lbp_lengths override"

# 5. Still blocked: length EV × weight EV, and tuple-set that is NOT the sole override
tassall --config-dir configs/test ev-test \
  --sweep "lbp_lengths=EV([1-3] [1-3])" --sweep "lbp_weights=EV(25)"
tassall --config-dir configs/test ev-test \
  --set lbp_lengths=3,6 --sweep "lbp_lengths={1 3 6}" --sweep "lbp_weights=EV(25)"
# Both expected: "EV cannot be combined with an lbp_lengths override"

# 6. Backward compat: comma-pool and multi-group product unchanged
tassall --config-dir configs/test ev-test --sweep "lbp_lengths={1,3,6}" --dry-run   # 3 arity-1 runs
tassall --config-dir configs/test ev-test --sweep "lbp_lengths={1,3} {4,6}" --dry-run  # 4-run product

# 7. Clean per-universe rejection
tassall --config-dir configs/test ev-test --sweep "possession_lbp_lengths={1 3, 4 6}"
# Expected: "supported only for lbp_lengths"
```

---

## Hard Constraints

- **Tuple-set lives in `cli.py` only** — pure sweep-grammar (int parsing over a
  brace set), no `model_store` or contract change.
- **`lbp_lengths` only** — per-universe length aliases do not get the tuple-set.
- **Purely additive trigger** — the tuple-set path is entered only via a **no-brace**
  single-brace fullmatch (`\{([^{}]*)\}`, not `\{(.*)\}`) with internal whitespace in
  an element. Every comma-only brace and every multi-group value (`{1,3} {4,6}`)
  stays on the untouched glob path, so all existing brace inputs are byte-identical.
- **Marker dispatch** — variants travel under `__LENGTHS_SET__`; do not re-product
  them and do not sniff them by element type.
- **Carve-out is narrow** — weight EV is un-blocked **only** when the tuple-set is the
  **sole** `lbp_lengths` override (no `--set`, exactly one `lbp_lengths` sweep,
  carrying the tuple-set marker). Glob-product, length-`EV`, comma-pool, `--set`, and
  any tuple-set combined with another `lbp_lengths` override stay blocked. The three
  existing coupling-guard cases stay green.
- **Arity from the set** — when the carve-out fires, the weight-EV slot count comes
  from the tuple-set's N, and the model is **not** preflight-loaded.
- **Uniform arity is a parse-time invariant** — a mixed-arity tuple-set raises at
  parse, always (with or without weight EV), in `_parse_lengths_set_sweep`.
- **No soft cap.**
- **Weight EV, length EV, ticker EV, numeric/source/symbol sweeps, the Orchestrator,
  and all contracts unchanged.**

## Files to Modify

- `src/tassall/presentation/cli.py` — `_LENGTHS_SET_MARKER`,
  `_parse_lengths_set_sweep` (with the uniform-arity invariant),
  `_parse_special_length_syntax` (composite EV+tuple-set dispatch, **replacing** the
  `_parse_length_ev_if_present` call in `_parse_sweep_arg`),
  `_preexpanded_length_variants` (**replacing** the `_lengths_ev_combos` branch in
  `_normalize_sweep_groups`); the narrow carve-out + `_length_set_arity_for_weight_ev`
  in `_lbp_length_count_for_ev`; `_parse_sweep_arg` docstring/examples; `--sweep` help
  epilog + arg help string + the two "cannot combine" help/comment lines. Keep
  `_parse_sweep_arg` and `_normalize_sweep_groups` at **net-zero new branches**
  (CC ≤ 10, no headroom — see the complexity note above).
- `tests/presentation/test_cli_sweep.py` — new `TestLbpLengthsSet`; the new positive +
  the several new negative coupling-guard cases (repeated/combined overrides, both
  arg orders); the direct `_lbp_length_count_for_ev` /
  `_length_set_arity_for_weight_ev` cases; the runtime-coherence integration test.
- `docs/USAGE.md` — sweep grammar quick-reference line + a paragraph for the
  explicit length tuple-set (beside ticker/weight/length EV), including the
  beam-refine `{...} × lbp_weights=EV(step)` example.
- `docs/layers/presentation.md` — the `--sweep PARAM=GLOB` grammar table row and the
  EV/brace narrative, describing the tuple-set form and the uniform-arity carve-out.
- `docs/DECISIONS.md` — newest-first addendum: explicit `lbp_lengths` tuple-set
  (no-brace single-brace mirror of ticker grammar, whitespace-triggered so additive),
  uniform-arity as a parse-time invariant of the form, the narrow weight-EV carve-out
  (sole tuple-set override only; glob-product/length-EV/`--set`/repeated-override stay
  blocked), arity-from-set, no soft cap. Do not edit prior entries.

## Files to Leave Alone

- `src/tassall/model_store/lbp_weights.py` — `enumerate_ev_weights` untouched; it is
  simply called with the set-derived arity.
- `src/tassall/orchestrator.py` and all typed contracts — nested-LBP consistency
  validation already handles arity mismatches.
- `_parse_glob`, the numeric findall path, length-EV, ticker/weight parsing —
  reused, not modified. The legacy comma-pool path must stay byte-identical.
- All configs, including `configs/test/*.ini`.

## DECISIONS Addendum Note

`EV`/brace grammar is "intentionally overloaded by field" (2026-07-31 entry). This
adds an explicit length tuple-set and narrows — not removes — the weight-EV coupling
guard. The addendum extends that rationale narratively (ADR convention: no Status
field, narrative supersession); do not edit the prior entries.
