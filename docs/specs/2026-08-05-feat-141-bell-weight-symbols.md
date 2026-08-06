# Kickoff: Bell-Curve LBP Weight Symbols (`BC` / `UC` / `FL`)

Issue: **#141**. Label: `feat`. Suggested branch: `feat/bell-weight-symbols`.
**This PR closes #141.**

Read `docs/AGENTS.md` before touching any files. This is a small extension of
the #5 weight-symbol resolver (`src/tassall/model_store/lbp_weights.py`), in the
same shape as the #93 reversed-symbol PR: it adds three new named distribution
builders and nothing else.

---

## What this adds

Three new `lbp_weights` symbols, all **pure functions of `n = len(lbp_lengths)`**,
consistent with the existing computed-not-tabled family (`EQ`/`EX`/`LL`/`LS`/`KW`;
`KW` is the only length-value-dependent one):

| symbol | name | shape |
|--------|------|-------|
| `BC` | symmetric bell (before remainder rounding) | binomial coefficients `C(n-1, i)`, normalized |
| `UC` | symmetric U-curve / inverted bell (before remainder rounding) | reciprocal binomial `1 / C(n-1, i)`, normalized |
| `FL` | front-skewed bell | skewed binomial, `p = 0.4` (peak toward the front) |

These are the **first humped / troughed (non-monotonic) shapes** in the family.
Everything prior is either flat (`EQ`) or monotone (`EX`/`LL`/`LS`/`KW`).

### Two independent axes (why `UC != -BC`)

The family now spans two orthogonal operations:

- **`-` (reverse) is a horizontal mirror** — it reverses the resolved list. This
  is why the down-sloping (left-to-right) `EX`/`LL`/`LS`/`KW` become up-sloping
  under `-EX`/`-LL`/`-LS`/`-KW`. It genuinely changes an **asymmetric** shape and
  is a near-no-op on a **symmetric** one.
- **`BC` vs `UC` is a vertical flip** (peaked vs troughed) that the reverse prefix
  cannot reach. `-BC` is still a bell — reversing a symmetric vector yields the
  same shape (modulo the last-slot remainder wobble): `BC` `n=4` `[13,38,38,11]`
  vs `-BC` `[11,38,38,13]`, both middle-peaked. `UC` `[38,13,13,36]` is
  end-heavy, a different shape. So `UC` is its own builder, not `-BC`.

**`BL` (back-loaded) is intentionally NOT a new symbol.** It is `-FL` for free
via the existing `-` reverse prefix (#93), which established that reverse-mirrors
do not get their own symbol keys. The family then reads: `EQ` flat; `EX`/`LL`/`LS`/`KW`
monotone down (their `-` variants monotone up); `BC` bell; `UC` inverted bell;
`FL` front-skewed bell; `-FL` back-skewed bell. `-BC`/`-UC` mirror the final
rounded vector; each is a no-op only when that vector happens to be palindromic.
They remain allowed for uniformity exactly like `-EQ`/`-LS` and are not
special-cased.

Because every surface - INI hydration (`_parse_lbp_weight_replacement`, followed
by `_lbp_from_fields` or `_seed_and_validate_lbp`), `--set`
(`_coerce_weight_tokens`), `--sweep` symbol sets (`_weight_token_kind` /
`_parse_weight_symbol_set`), and apply-time resolution
(`orchestrator._rebuild_lbp_target`, which delegates to
`ModelStore._seed_and_validate_lbp`) - already routes through `is_weight_symbol` /
`resolve_weight_symbol`, all of them inherit `BC`/`UC`/`FL` (and their `-`
variants) with **no CLI or Orchestrator logic change**. This applies to the
default and all three per-universe weight aliases. The behavioural work is three
set members and three builder-registry entries, plus the three builders
themselves. The remaining work is tests, doc/help-text enumerations, and a
`DECISIONS.md` addendum.

---

## Formulas

Let `n = len(lengths)`. Each symbol produces a raw float vector that the existing
`_distribute_to_100` normalizes and rounds to integers summing to 100 (round-half-up
on the first `n-1`, last slot absorbs the remainder). `units` is ignored by all
three new symbols (only `KW` reads it).

- **BC:** `raw[i] = C(n-1, i)` — the binomial coefficients (`math.comb`). This is
  the discrete Gaussian; symmetric about the center. Uses `from math import comb`.
- **UC:** `raw[i] = 1 / C(n-1, i)` — the reciprocal binomial. Symmetric, heavy on
  both ends and light in the middle: the vertical flip of `BC`. Also uses
  `math.comb`. `C(n-1, i)` is always `>= 1`, so there is no division-by-zero.
- **FL:** `raw[i] = C(n-1, i) * p**i * (1-p)**(n-1-i)` with the module constant
  `p = 0.4`. This is the binomial pmf with success probability `p < 0.5`, which
  shifts the mode toward the front (index 0). Define `_FL_SKEW: float = 0.4` as a
  named module constant with a one-line comment; do not inline the literal.

### Rounding-remainder note (do not "fix")

Because the last slot absorbs the remainder, the final integer `BC` (and `UC`)
vector can be slightly asymmetric even though its raw vector is symmetric. **This
is not an odd/even rule** - it depends on accumulated rounding: `BC` `n=4` is
`[13, 38, 38, 11]`, `n=6` stays symmetric, and odd `n=7` is
`[2, 9, 23, 31, 23, 9, 3]`. `UC` `n=4` is `[38, 13, 13, 36]` (asymmetric) while
`n=5` `[38, 9, 6, 9, 38]` is symmetric. This is correct and intended because it
matches the deterministic rule shared by the whole family. Do not add per-symbol
symmetry correction.

### `< 1` guard

`_distribute_to_100` already raises `ValueError` if any resolved weight is `< 1`.
Under the exact first-`n-1` rounding and final-remainder rule, the guard begins
at:

- `BC` guard fires at **`n >= 9`** (valid for `n = 1..8`; at `n = 9` the leading
  slot rounds to 0).
- `UC` guard fires at **`n >= 10`** (valid for `n = 1..9`; the light middle slots
  round to 0 first).
- `FL` guard fires at **`n >= 6`** (valid for `n = 1..5`; at `n = 6` the final
  remainder slot becomes 0 - the first five rounded weights already sum to 100,
  so it is not a "tail rounds to zero" case).

All three are past real LBP length counts (1–5) and match how `EX`/`LS` already
behave at large `n`. No new guard code is needed; just pin the boundary in tests.

### Expected values (pin these exactly in tests)

`BC`:

| n | vector |
|---|--------|
| 1 | `[100]` |
| 2 | `[50, 50]` (degenerate — a 2-point bell is flat, equals `EQ`) |
| 3 | `[25, 50, 25]` |
| 4 | `[13, 38, 38, 11]` |
| 5 | `[6, 25, 38, 25, 6]` |
| 6 | `[3, 16, 31, 31, 16, 3]` |
| 7 | `[2, 9, 23, 31, 23, 9, 3]` (odd n, not palindromic) |
| 8 | `[1, 5, 16, 27, 27, 16, 5, 3]` (last valid n) |
| 9 | raises `ValueError` (leading slot rounds to 0) |

`UC`:

| n | vector |
|---|--------|
| 1 | `[100]` |
| 2 | `[50, 50]` (degenerate — a 2-point U is flat, equals `EQ`) |
| 3 | `[40, 20, 40]` |
| 4 | `[38, 13, 13, 36]` |
| 5 | `[38, 9, 6, 9, 38]` |
| 6 | `[38, 8, 4, 4, 8, 38]` |
| 9 | `[42, 5, 2, 1, 1, 1, 2, 5, 41]` (last valid n) |
| 10 | raises `ValueError` (middle slots round to 0) |

`FL` (`p = 0.4`):

| n | vector | `-FL` (reverse) |
|---|--------|-----------------|
| 1 | `[100]` | `[100]` |
| 2 | `[60, 40]` | `[40, 60]` |
| 3 | `[36, 48, 16]` | `[16, 48, 36]` |
| 4 | `[22, 43, 29, 6]` | `[6, 29, 43, 22]` |
| 5 | `[13, 35, 35, 15, 2]` | `[2, 15, 35, 35, 13]` |
| 6 | raises `ValueError` (final remainder slot becomes 0) |  |

---

## Implementation

### `src/tassall/model_store/lbp_weights.py`

The **only** behavioural change. Keep every function at xenon rank B or better
(`--max-absolute B`), which three tiny builders easily satisfy.

1. Add the stdlib import at the top: `from math import comb`.

2. Add the skew constant near `_TRADING_DAYS_PER_MONTH`, with a comment:

   ```python
   # Success probability for the FL (front-skewed bell) binomial pmf. p < 0.5
   # shifts the mode toward the front (short lookbacks).
   _FL_SKEW: float = 0.4
   ```

3. Extend the symbol set — add `"BC"`, `"UC"`, and `"FL"`:

   ```python
   WEIGHT_SYMBOLS: frozenset[str] = frozenset(
       {"EQ", "EX", "LL", "LS", "KW", "BC", "UC", "FL"}
   )
   ```

4. Add the three builders alongside `_raw_eq` … `_raw_kw` (same signature
   `(lengths: list[int], units: list[str]) -> list[float]`, ignoring `units`):

   ```python
   def _raw_bc(lengths: list[int], units: list[str]) -> list[float]:
       n = len(lengths)
       return [float(comb(n - 1, i)) for i in range(n)]


   def _raw_uc(lengths: list[int], units: list[str]) -> list[float]:
       n = len(lengths)
       return [1.0 / comb(n - 1, i) for i in range(n)]


   def _raw_fl(lengths: list[int], units: list[str]) -> list[float]:
       n = len(lengths)
       return [
           comb(n - 1, i) * _FL_SKEW**i * (1 - _FL_SKEW) ** (n - 1 - i)
           for i in range(n)
       ]
   ```

5. Register all three in `_RAW_BUILDERS`:

   ```python
   _RAW_BUILDERS = {
       "EQ": _raw_eq,
       "EX": _raw_ex,
       "LL": _raw_ll,
       "LS": _raw_ls,
       "KW": _raw_kw,
       "BC": _raw_bc,
       "UC": _raw_uc,
       "FL": _raw_fl,
   }
   ```

That is the whole behavioural change. `_parse_reverse_prefix`,
`_distribute_to_100`, `resolve_weight_symbol`, `is_weight_symbol`, `EV_STEPS`,
and `enumerate_ev_weights` are untouched — `-BC`/`-UC`/`-FL` and all four
consuming surfaces work through the existing machinery.

### No change to

`contracts.py`, `Model`, `model_store/model_store.py` (hydration already delegates
to the resolver), `presentation/cli.py` **parsing** logic, `orchestrator.py`,
`lbp_override_keys.py`, and every indicator/allocation/simulation layer. The only
`cli.py` edits are help-text enumerations (below), not code paths.

---

## Docs & help text

The three new names must appear in every current user-facing enumeration of the
existing five. Historical specs and prior `DECISIONS.md` entries remain unchanged.
Keep the em-dash-free house style.

- **`src/tassall/presentation/cli.py`** — help/legend strings only:
  - the "weight symbol" type legend line (currently
    `"  weight symbol EQ          (also EX, LL, LS, or KW; prefix - to reverse)\n"`)
    — add `BC`, `UC`, `FL` to the "also" list.
  - Optionally add a `--sweep` example featuring a bell/U symbol
    (e.g. `lbp_weights={BC,UC,FL,-FL}`) near the existing `{EX,-EX,KW,-KW}`
    example. Keep edits minimal; do not restructure help.
- **`docs/layers/model-store.md`** — the "INI LBP weight symbols" table
  (lines ~180–194): change "five" to "eight"; add `BC` (symmetric bell /
  binomial), `UC` (symmetric U-curve / reciprocal binomial), and `FL`
  (front-skewed bell, `p = 0.4`) rows, and note in the surrounding prose that
  `BC`/`UC`/`FL` depend only on the number of lengths, that `UC` is the vertical
  flip of `BC` (not `-BC`, which stays a bell), that `-FL` is the back-skewed
  mirror, and that the final rounded `BC`/`UC` result may be slightly asymmetric
  because the last slot absorbs the remainder. Also update the Build Status
  enumeration near lines ~412–415 (its second listing of the family).
- **`docs/USAGE.md`** — the INI symbol table (lines ~171–175) and the `-` reverse
  section: change "five" to "eight", add the `BC`/`UC`/`FL` rows, and add one
  worked line showing `-FL` as the back-loaded shape. State `BC`/`UC`/`FL` are
  formula-based (binomial, reciprocal binomial, and skewed binomial), so, like the
  other non-`KW` symbols, they depend only on the count. In the `-` reverse
  section, note that `-` is a horizontal mirror (it flips the down-sloping
  `EX`/`LL`/`LS`/`KW` to up-sloping) and therefore cannot turn a symmetric `BC`
  into the `UC` trough — that is a separate symbol.
- **`docs/layers/presentation.md`** — update the complete weight-symbol
  enumeration near line ~272 to include `BC`/`UC`/`FL`. Partial examples containing
  an ellipsis (`{EQ,EX,...}`) need not enumerate every symbol; only complete lists
  do.
- **`docs/DECISIONS.md`** — newest-first addendum (no Status field): `BC`, `UC`,
  and `FL` add the first humped/troughed weight shapes; all are computed (binomial,
  reciprocal binomial, skewed binomial `p = 0.4`), not tabled; `UC` is a distinct
  symbol rather than `-BC` because `-` is a horizontal mirror (a no-op on a
  symmetric bell) while `UC` is the vertical flip; `BL` is deliberately omitted
  because `-FL` already yields it via the #93 reverse prefix; closes #141. Do
  **not** edit the two 2026-07-28 entries that record the then-current five-symbol
  family.

---

## Tests

### Resolver — `tests/model_store/test_lbp_weights.py`

- Pin `BC` for `n = 1..8` to the exact table above; assert `n = 9` raises
  `ValueError` (the leading slot rounds below 1).
- Pin `UC` for `n = 1..6` and `n = 9` to the exact table above; assert `n = 10`
  raises `ValueError` (middle slots round below 1).
- Pin `FL` for `n = 1..5` to the exact table; assert `n = 6` raises `ValueError`.
- `BC`/`UC` symmetry-modulo-remainder: pin palindromic cases (`BC` `n = 3, 5, 6`;
  `UC` `n = 3, 5, 6`) and asymmetric cases (`BC` `n = 4, 7, 8`; `UC` `n = 4`).
  **Do not encode an odd/even symmetry rule** - the asymmetry is an
  accumulated-rounding effect, pinned by value.
- `BC == UC == EQ` at `n = 2` (`[50, 50]`); pin as a documented degeneracy.
- `UC != -BC`: pin `UC` `n = 4` `== [38, 13, 13, 36]` alongside `-BC` `n = 4`
  `== [11, 38, 38, 13]` (still a bell) to lock the vertical-vs-horizontal
  distinction.
- Reverse parity is already covered automatically: the existing
  `test_reversed_symbol_mirrors_final_distribution`, parametrized over
  `sorted(WEIGHT_SYMBOLS)` × `n = 2..5`, picks up `BC`/`UC`/`FL` the moment they
  join the registry. Do not add a duplicate reverse loop. Add only the pinned
  values: `-FL` at `n = 3` `== [16, 48, 36]`, `-BC` at `n = 3` `== [25, 50, 25]`
  (equal to `BC`), and `-UC` at `n = 3` `== [40, 20, 40]` (equal to `UC`).
- `is_weight_symbol` accepts `"BC"`, `"uc"`, `"fl"`, `" -FL "`, `"-bc"`; still
  rejects `"ZZ"`, `"--FL"`, `"- FL"` (internal whitespace), `""`.
- Update `test_weight_symbol_registry_is_exact` to expect all three new members.
- Cover the length/sum invariants for `BC`/`UC`/`FL` across their valid ranges
  without duplicating the existing registry-parametrized reverse test.

### Hydration — `tests/model_store/test_model_store.py`

- `lbp_weights: BC` hydrates `default_lbp.weights` to the symmetric bell vector for
  its length count; `lbp_weights: UC` to the U-curve vector; `lbp_weights: FL` to
  the front-skewed vector.
- A per-universe `possession_lbp_weights: -FL` resolves the back-skewed mirror
  against the **possession** lengths (not model-level).
- An `FL` at a length count that trips the guard (e.g. six lengths) surfaces as a
  `ModelError` naming the (possibly prefixed) field.

### CLI — `tests/presentation/test_cli_sweep.py`

- `--set lbp_weights=BC`, `--set lbp_weights=UC`, and `--set lbp_weights=-FL` pass
  through as the bare symbol strings (parser-only assertion).
- `--sweep "lbp_weights={BC,UC,FL,-FL}"` → 4 specs with labels `lbp_weights=BC`,
  `lbp_weights=UC`, `lbp_weights=FL`, `lbp_weights=-FL`.
- A mixed set `{BC,50}` still errors "must be all symbols or all integers".

### Orchestrator — `tests/test_orchestrator.py`

- `_apply_overrides` with `{"lbp_weights": "FL"}` resolves `default_lbp.weights`
  to the front-skewed vector against the model's lengths; `{"lbp_weights": "UC"}`
  to the U-curve vector; `{"lbp_weights": "-FL"}` to the reverse; a per-universe
  `{"possession_lbp_weights": "BC"}` resolves against possession lengths.

Full suite green before and after: `python -m pytest tests/ -v`.

---

## CI gate (run locally before pushing)

Run the full CI gate set locally before opening the PR — this is a code change,
not docs-only:

```powershell
python -m pytest tests/ -v
python -m xenon --max-absolute B --max-modules B --max-average A src/
python -m ruff format --check .
python -m ruff check .
python -m mypy src/
```

The xenon complexity budget is **max-absolute B, CC ≤ 10**. The three new builders
are trivial comprehensions (rank A), so there is headroom; do not let a helper
refactor push any function past B.

---

## Out of scope

- Any distribution family beyond `BC`/`UC`/`FL` (no `BL` symbol — use `-FL`; no
  separate inverted-bell reverse — `UC` is its own symbol, `-BC` stays a bell).
- Parameterising the skew (`p` is a fixed module constant this PR).
- Relaxing the `< 1` guard so zero-rounded distributions run instead of raising —
  that is deferred to **#142** and must not be touched here; `BC`/`UC`/`FL` keep
  the existing guard behaviour (raising past their valid `n`).
- Reversing `EV`, or any change to `EV`, integer lists, `WEIGHT_SYMBOLS` grammar,
  or the `--set`/`--sweep` token grammar beyond the three new members flowing
  through unchanged.

## Files

- **Modify:** `src/tassall/model_store/lbp_weights.py`,
  `src/tassall/presentation/cli.py` (help text only),
  `tests/model_store/test_lbp_weights.py`,
  `tests/model_store/test_model_store.py`,
  `tests/presentation/test_cli_sweep.py`, `tests/test_orchestrator.py`,
  `docs/layers/model-store.md`, `docs/layers/presentation.md`, `docs/USAGE.md`,
  `docs/DECISIONS.md`
- **Leave alone:** `contracts.py`, `orchestrator.py`,
  `model_store/model_store.py`, `lbp_override_keys.py`, indicator/allocation/
  simulation layers.
