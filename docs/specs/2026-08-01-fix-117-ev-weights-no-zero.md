# Weight `EV(x)` Excludes Zero-Weight Distributions (#117)

**Type:** Fix (behavior change to model-level weight `EV(x)` enumeration)
**Files:** `src/tassall/model_store/lbp_weights.py` (primary), tests, docs
**Prerequisite:** none. Amends the weight-EV behavior introduced in
`docs/specs/2026-07-28-feat-5-lbp-weight-sweep-tokens.md` and left untouched by
`docs/specs/2026-07-31-feat-114-ticker-sweep-braces-ev.md`.

Read `docs/AGENTS.md` before touching any code.

---

## Context

Model-level `lbp_weights=EV(x)` (`enumerate_ev_weights` in
`src/tassall/model_store/lbp_weights.py:123`) currently builds **every** ordered
non-negative composition of `100/step` over `arity` slots and scales each by
`step`. Its docstring says "Zero-weight slots are included."

```
tassall --config-dir configs/test ev-test --sweep "lbp_weights=EV(10)"
[ 1/11] EV-TEST [lbp_weights=[0, 100]]     <- slot 1 dropped out
...
[11/11] EV-TEST [lbp_weights=[100, 0]]     <- slot 2 dropped out
```

`EV-TEST` has `lbp_lengths: 1 12` (arity 2). A zero-weight slot means that
lookback period contributes nothing to the composite momentum signal, so
`[0, 100]` is not a two-period model tested at a weighting — it is a one-period
model wearing a two-slot costume. Including such corners silently changes the
arity under test and adds lower-arity duplicates as noise.

## Goal

Weight `EV(x)` must enumerate only distributions in which **every LBP slot
receives a strictly positive weight**, so the user can sweep the weighting of a
fixed set of lookback periods without any period dropping out.

---

## Scope

**In scope**
- `enumerate_ev_weights(step, arity)` in
  `src/tassall/model_store/lbp_weights.py` — strictly-positive enumeration plus a
  fail-loud guard for infeasible step/arity.
- One line of `--sweep` help text in `src/tassall/presentation/cli.py`
  (documentation string only — no parsing/plumbing change).
- Unit tests (`tests/model_store/test_lbp_weights.py`) and the CLI sweep tests
  that pin old EV vectors/counts (`tests/presentation/test_cli_sweep.py`).
- Docs: USAGE, model-store layer doc, presentation layer doc, DECISIONS.

**Out of scope**
- **Manually configured zero weights stay legal.** This fix changes only what
  `EV(x)` *generates*. An explicit `lbp_weights: 0 100` in an INI, `--set
  lbp_weights=0,100`, or a programmatic `[0, 100]` override is unaffected — the
  Model/LbpConfig contracts and the orchestrator resolution path do not gain any
  zero-weight validation. `tests/test_orchestrator.py:664` (explicit `[0,100]`
  remains legal) must stay green **unchanged**; do not broaden this fix into LBP
  validation.
- CLI sweep parsing, `_normalize_sweep_*`, `_lbp_length_count_for_ev`,
  orchestration, and all typed contracts — untouched.
- Weight symbols (`EQ/EX/LL/LS/KW`), ticker `EV(pool)`, source/numeric sweeps,
  the `-EV` rejection, the step whitelist, and the EV↔`lbp_lengths` coupling
  guard — all untouched.

**Explicitly deferred**
- No variant-count cap and no fixed-core / min-weight-above-one behavior — large
  positive-only sweeps remain intentional (consistent with the existing EV
  decision). Nothing here is stubbed for later.

---

## Decision: Strictly-Positive Compositions

Enumerate only distributions where **every slot `>= step`** (every slot is a
positive multiple of `step`). First slot stays ascending; ordering and the
`sum == 100` invariant are otherwise unchanged.

Let `T = 100 // step` (exact for every whitelisted step — `100 % step == 0` for
`5/10/20/25`). Strictly-positive compositions of `T` into `arity` parts are the
non-negative compositions of `T - arity` into `arity` parts with `1` added to
every part.

- **Count** becomes `C(T - 1, arity - 1)` (was `C(T + arity - 1, arity - 1)`).
- **Feasibility:** requires `arity <= T`. When `arity > T` there is no
  distribution that fills every slot without a zero — the step is too coarse for
  the arity (e.g. `EV(25)` over 5 slots needs `5 * 25 = 125 > 100`). Model arity
  is **not** capped at 5; the boundary is per-step (`arity > T`), so the guard
  must be expressed generally, not as a hardcoded `(25, 5)` special case.

### Infeasible step/arity fails loud

**Decision (confirmed 2026-08-01):** an infeasible step/arity combination raises
`ValueError` with an actionable message, rather than returning an empty list and
silently running nothing. This matches the project's fail-loud ethos and tells
the user exactly why. The rejected alternative — return `[]` and expand to zero
RunSpecs — is quieter but more confusing.

The message must name the step, the slot count, the product, and the fix, e.g.:

```
EV(25) cannot fill 5 slots without a zero weight
(5 slots * step 25 = 125 > 100); use a smaller step or fewer LBP lengths
```

The check lives inside `enumerate_ev_weights` beside the existing step-whitelist
and `arity >= 1` guards; the CLI already wraps EV expansion in
`except (ModelError, ValueError)` and routes to `parser.error` (`cli.py:945`),
so the message reaches the user as a clean CLI error (`SystemExit`, no
traceback).

### New counts (all-positive, `C(T-1, arity-1)`)

| step | 2 slots | 3 | 4 | 5 |
|------|--------|----|----|----|
| 5  (T=20) | 19 | 171 | 969 | 3876 |
| 10 (T=10) | 9  | 36  | 84  | 126 |
| 20 (T=5)  | 4  | 6   | 4   | 1 |
| 25 (T=4)  | 3  | 3   | 1   | **infeasible (ValueError)** |

`EV(20)` over 5 slots yields exactly `[[20,20,20,20,20]]`. `EV(25)` over 5 slots
raises. In general the feasibility boundary is: at `arity == T` the only vector
is `[[step] * T]`, and at `arity == T + 1` enumeration raises.

---

## What to Build — `src/tassall/model_store/lbp_weights.py`

`enumerate_ev_weights(step, arity)`:

1. Keep the existing `step not in EV_STEPS` and `arity < 1` guards unchanged.
2. Compute `total = 100 // step`. Add the feasibility guard: if `arity > total`,
   raise `ValueError` with the actionable message above (include `step`,
   `arity`, and `arity * step`). This guard also guarantees `total - arity >= 0`
   before the recursion in step 3 — do not rely on `_compositions` to reject a
   negative total (its `arity == 1` base case would return `[[negative]]`).
3. Enumerate strictly-positive compositions by reusing the existing
   `_compositions` helper (first slot ascending, already correct) on
   `total - arity`, then add `1` to every part before scaling by `step`:
   ```python
   units = _compositions(total - arity, arity)
   return [[(part + 1) * step for part in composition] for composition in units]
   ```
   Adding `1` uniformly preserves the first-slot-ascending order.
4. Update the docstring: every step-sized distribution of 100 over `arity`
   ordered slots **in which every slot is strictly positive** (no zero-weight
   slots); first slot ascending; raises `ValueError` if the step is too coarse
   to fill every slot (`arity * step > 100`).

`_compositions` itself is **unchanged** — it stays a general non-negative
composition helper; the `+1` offset and feasibility guard live entirely in
`enumerate_ev_weights`. `resolve_weight_symbol`, the symbol builders,
`_distribute_to_100`, `EV_STEPS`, and `WEIGHT_SYMBOLS` are untouched.

Only the runtime logic in `enumerate_ev_weights` changes in source (plus the one
CLI help-text string in §Docs).

---

## Coverage / Acceptance Criteria

### `tests/model_store/test_lbp_weights.py`

Update the existing EV tests:

- **`test_ev_25_two_slots_exact_order`** →
  `enumerate_ev_weights(25, 2) == [[25, 75], [50, 50], [75, 25]]`.
- **`test_ev_counts_and_vector_invariants`** — replace `expected_counts` with the
  new-counts table (steps `5/10/20`: `[19,171,969,3876]`, `[9,36,84,126]`,
  `[4,6,4,1]`). Keep the `len == arity` and `sum == 100` invariants. **Invert**
  the corner assertions and add the positivity + ascending-first-slot checks:
  ```python
  assert [0] * (arity - 1) + [100] not in vectors
  assert [100] + [0] * (arity - 1) not in vectors
  assert all(all(part >= step for part in vector) for vector in vectors)
  first_slots = [vector[0] for vector in vectors]
  assert first_slots == sorted(first_slots)   # ascending first slot at every arity
  ```
  `EV(25)` arity 5 now raises, so drop the `arity == 5` entry from the `step ==
  25` row here (iterate only feasible arities `2..4`, e.g. a per-arity mapping or
  a separate `25`-only parametrization) and cover the infeasible case in the
  dedicated test below. Implementer's choice of shape; keep it readable.
- **`test_ev_invalid_step_raises`** / **`test_ev_invalid_arity_raises`** stay
  as-is (those guards are unchanged).

Add tests:

- **`test_ev_no_zero_weight_slots`** — parametrized over every *feasible*
  `(step, arity)` in the whitelist: assert `all(part >= step for part in
  vector)`. May be consolidated into the invariant loop above as long as every
  feasible pair stays covered — do not leave a positivity gap.
- **`test_ev_10_two_slots_exact_order`** — pin the issue's own case:
  `enumerate_ev_weights(10, 2) == [[10,90],[20,80],[30,70],[40,60],[50,50],
  [60,40],[70,30],[80,20],[90,10]]`.
- **`test_ev_feasibility_boundary`** — parametrized over **every** whitelist step
  (`5/10/20/25`, with `T = 100 // step`): assert `enumerate_ev_weights(step, T)
  == [[step] * T]` (the exactly-full single vector), and
  `enumerate_ev_weights(step, T + 1)` raises `ValueError`. This generalizes the
  boundary beyond `20/5` and `25/5` and does not assume arity is capped at 5.
- **`test_ev_arity_one_is_full_weight`** — parametrized over every whitelist
  step: `enumerate_ev_weights(step, 1) == [[100]]` (regression: single-slot
  models still resolve to full weight).
- **`test_ev_infeasible_step_arity_raises`** — `enumerate_ev_weights(25, 5)`
  raises `ValueError`; assert the message contains **all** the required
  fragments: `"EV(25)"`, `"5 slots"` (or the slot count), `"125"`, `"> 100"`,
  and the corrective guidance (e.g. `"smaller step"`). Matching only a single
  phrase does not enforce the actionable-message requirement.

### `tests/presentation/test_cli_sweep.py`

Six tests pin the old arity-2 EV(25) corners/counts and must update to the new
three-vector enumeration `[[25,75],[50,50],[75,25]]`:

- **`test_source_crosses_with_ev`** (`:390`) — `len(specs)` `10 → 6`.
- **`test_ev_expands_before_cartesian_product`** (`:401`) — expected vectors
  become `[[25,75],[50,50],[75,25]]`.
- **`TestExistingSweepsUnaffected.test_weight_ev`** (`:921`) — same three vectors.
- **`test_ev_dry_run_loads_default_lbp_arity`** (`:1177`) — `"5 run(s)"` →
  `"3 run(s)"`; replace the corner label assertions (`[0, 100]`/`[100, 0]`) with
  the positive endpoints (`[25, 75]`/`[75, 25]`) and add explicit corner-absence
  (`"lbp_weights=[0, 100]" not in out`).
- **`test_source_set_makes_ev_preflight_source_aware`** (`:1199`) — run-count
  `5 → 3`.
- **`test_source_sweep_crossed_with_ev_uses_preflight_source`** (`:1221`) —
  `"10 run(s)"` → `"6 run(s)"`; endpoint labels
  `source=PV;lbp_weights=[0, 100]` → `source=PV;lbp_weights=[25, 75]` and
  `source=YF;lbp_weights=[100, 0]` → `source=YF;lbp_weights=[75, 25]`.

Add a CLI-level infeasibility test (mirrors the existing `ev_config_dir`
fixture style): a temporary INI with a five-length model swept over
`lbp_weights=EV(25)` `--dry-run` exits via `SystemExit` (argparse `parser.error`)
with the message fragments from `test_ev_infeasible_step_arity_raises` and no
traceback. This proves the `parser.error` coupling rather than leaving it a
manual claim.

Before finalizing, grep `tests/` for other incidental pins of a zero-corner EV
vector or an EV variant count and update them; `tests/test_orchestrator.py:664`
is intentionally **not** one of these (explicit `[0,100]` stays legal).

---

## Docs

- **`docs/USAGE.md`** — update **both** the quick-reference grammar line
  (`:277`, `EV(x)  every model-level LBP weight distribution in steps of x`) to
  say the distributions keep every slot non-zero, **and** the detailed paragraph
  (`~327-333`) — replace "including zero-weight corners" with strictly-positive
  wording (every slot `>= step`, no lookback period drops out) and note that a
  step too coarse for the model's LBP length count (`arity * step > 100`) is
  rejected with an error.
- **`docs/layers/model-store.md`** (`~199-202`) — update the
  `enumerate_ev_weights` description from "every ordered non-negative composition
  of 100" to strictly-positive compositions (every slot `>= step`) plus the
  fail-loud infeasibility guard.
- **`docs/layers/presentation.md`** (`:267`) — this line explicitly says EV
  includes zero-weight corners; update it to positive-only enumeration and
  fail-loud infeasibility.
- **`src/tassall/presentation/cli.py`** help epilog (`~1023`) — extend the
  `EV(x)` line to note distributions keep every slot non-zero. The arity-coupling
  note stays; the infeasibility rule need not be enumerated inline.
- **`docs/DECISIONS.md`** — newest-first addendum dated `2026-08-01`: weight
  `EV(x)` enumerates strictly-positive distributions only (arity-preservation
  rationale), and infeasible step/arity fails loud. It **narratively supersedes
  both** the "ordered non-negative distribution of 100" rule **and** the
  "includes zero-weight corners" clause of the `[2026-07-28] LBP weight symbols
  and EV enumeration in CLI overrides` entry. Also clarify that the
  strictly-positive result set is still **reversal-closed** (the mirror of a
  positive on-grid distribution is another positive on-grid distribution already
  in the set), so the older rationale for rejecting `-EV(x)` — "EV already
  enumerates the full space" — remains valid despite the earlier "full ordered
  simplex" phrasing. **Do not edit the old entry** (ADR convention: no Status
  field, narrative supersession).

---

## Verification

```powershell
# 1. Full suite green
python -m pytest tests/ -v

# 2. The issue's exact repro — now 9 runs, no [0,x] or [x,0]
tassall --config-dir configs/test ev-test --sweep "lbp_weights=EV(10)"
# Expected: [10,90] .. [90,10], nine runs, every slot positive

# 3. Two-slot step 25
tassall --config-dir configs/test ev-test --sweep "lbp_weights=EV(25)"
# Expected: [25,75], [50,50], [75,25] — three runs

# 4. Infeasible step/arity fails loud — exercised by the new CLI test
#    (tests/presentation/test_cli_sweep.py, five-length temp fixture);
#    expect a clean SystemExit naming 5 slots * 25 = 125 > 100, no traceback.

# 5. Weight symbols and other sweeps unaffected
tassall TDM --sweep "lbp_weights={EX,-EX,KW,-KW}"
tassall TDM --sweep "offensive_tickers=EV(SPY VEU VTI)"
```

---

## Hard Constraints

- **Only the runtime logic in `enumerate_ev_weights` changes in source** (plus
  the one CLI help-text string). No parsing/plumbing/orchestration/contract
  changes.
- **Strictly positive means `>= step`, on-grid** — the minimum non-zero weight is
  exactly one `step`; do not introduce a sub-step minimum of `1`.
- **Fail loud on infeasible step/arity** — `ValueError`, never a silent empty
  enumeration; message names `step`, slot count, `step * arity`, and the fix.
- **First slot stays ascending; `sum == 100` per vector.**
- **Manually configured zero weights remain legal** — `test_orchestrator.py:664`
  stays green unchanged; no LBP zero-weight validation is added.
- **No variant-count cap.**

## Files to Modify

- `src/tassall/model_store/lbp_weights.py` — `enumerate_ev_weights` (positive
  compositions + feasibility guard + docstring).
- `tests/model_store/test_lbp_weights.py` — update the two EV vector/count tests;
  add the boundary, arity-one, no-zero, and infeasible-raises tests.
- `tests/presentation/test_cli_sweep.py` — update the six EV tests above; add the
  CLI-level infeasibility test.
- `docs/USAGE.md` — quick-reference line + detailed weight-EV paragraph.
- `docs/layers/model-store.md` — `enumerate_ev_weights` description.
- `docs/layers/presentation.md` — the zero-weight-corner line.
- `src/tassall/presentation/cli.py` — `--sweep` help epilog EV line.
- `docs/DECISIONS.md` — newest-first addendum + narrative supersession of both
  prior clauses + reversal-closed note.

## Files to Leave Alone

- `_compositions` in `lbp_weights.py` — stays a general non-negative helper.
- `src/tassall/presentation/cli.py` sweep parsing/plumbing — unchanged beyond the
  one help-text line.
- `src/tassall/orchestrator.py` and all typed contracts — unchanged.
- `tests/test_orchestrator.py:664` — explicit `[0,100]` stays legal, unchanged.
- All configs, including `configs/test/tdm-test.ini` (the `ev-test` section used
  in the repro).

## Supersession Note

The `[2026-07-28]` DECISIONS entry is not deleted or edited; the new addendum
supersedes its "ordered non-negative distribution" and "zero-weight corners"
clauses, recorded narratively per the ADR convention.
