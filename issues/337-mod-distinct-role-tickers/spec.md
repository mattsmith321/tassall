# Reject a ticker repeated within one model role (#337)

**Type:** mod - a ticker listed more than once in the same ticker list of a
model becomes a hard `ModelError`, at load and after CLI overrides
**Files:** `src/tassall/model_store/model_store.py`,
`src/tassall/orchestrator.py`, `src/tassall/allocation/allocation.py`
(docstring only), tests, docs (see Docs)
**Branch:** mod/distinct-role-tickers  (this PR closes #337)
**Status:** GO v3 (approved for implementation)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

The engine accepts the same ticker more than once inside one ticker list of a
model. Nothing rejects `offensive_tickers: SPY SPY VEU`, in the INI or through
`--set` / `--sweep`. Neither catalog uses this (see Evidence), and the result
is never what a user meant.

Measured on `main` (91a1041), 2026-12-04:

| Run | Result |
|---|---|
| `TDM`, `offensive_tickers=SPY SPY VEU`, `num_assets` 1 | Identical to plain TDM. |
| Same, `num_assets=2` | Runs with no warning and gives different numbers (CAGR 9.57% vs 8.75%): both slots can hold SPY, so the model is silently concentrated. |
| Same, `num_assets=2`, with `--excel-dump` | Crashes: `'DataFrame' object has no attribute 'str'`. |
| `TDM`, `defensive_tickers=BND BND` | Identical to plain TDM. |
| `TDM`, `possession_tickers=SPY SPY` | Identical to plain TDM. |
| `PV-Growth`, `tickers=VTI VTI BND LSGBX` | Crashes: `The truth value of a Series is ambiguous`. |

So a repeat is a silent wrong result in one case, an unreadable crash in two,
and harmless only by accident in the rest.

This change makes a repeat within one role a hard error on every model, with
one message that names the model, the list and the ticker. It replaces two
narrower checks that already exist: the screened-model check added by #335 and
the duplicate `MODEL|` constituent check.

### Evidence that nothing depends on repeats

With a throwaway prototype of the rule in place (since reverted), every
catalog section hydrated cleanly on 2026-12-04: 82 of 82 in this repo's
default scan scope and 229 of 229 in the maintainer's research workspace.
Codex's review #1 independently hydrated all 91 sections returned by
`ModelStore.resolve_all(Path("configs"), with_excluded=True)` (the 82 plus
the 9 sections in the `*-test.ini` files, which an explicit `config_dir`
scan includes) and found no within-role casefold collision. This is evidence
about the catalogs examined, not a claim that no such configuration can run
(see D1). The full test suite ran 2,642
passed, 5 failed, 1 skipped; the five failures are the tests listed under
Tests -> "Existing tests that change", and no others.

## Scope

In scope:

- One validator that rejects a ticker repeated within any one of the four
  list roles of a model.
- Calling it at hydration and on the final model of every override path.
- Removing the two checks it supersedes.
- A docstring note in Allocation and the doc updates listed under Docs.

Out of scope:

- The same ticker in two different roles of one model (for example one ticker
  in both `offensive_tickers` and `defensive_tickers`, the risk-free ticker
  listed as a possession asset, or the benchmark ticker in the offensive
  list). Ordinary cross-role reuse stays legal and must keep working
  unchanged. It remains subject to the two existing cross-role rules, which
  this change does not touch: a universe-file member may not also appear in
  another role (`validate_universe_role_disjointness`), and a `MODEL|`
  reference name may not collide with a reserved output name or a real
  ticker, or differ only in spelling from a `MODEL|` benchmark
  (`_validate_reference_names`).
- A `Model` built directly in code. Like the other load-time validators, the
  rule guards the two input paths a user can reach. `Model.__post_init__` and
  `contracts.py` are not changed.
- Allocation's repeated-slot weighting (`_build_weights`, k of n) and
  Analytics' matching `_canonicalize_holdings`. Their behaviour is unchanged.
- Hardening the debug dump or the PORTFOLIO run against repeated columns.
  Both crashes become unreachable from any config.
- The single-ticker roles (`risk_free_ticker`, `benchmark_ticker`,
  `inflation_ticker`).
- Tightening the universe-file parser's own per-line duplicate check
  (`universe_file._validate_tickers`, exact spelling). The model-level rule
  covers the expanded list.
- The same ticker name from two sources in two different roles (a
  pre-existing price-column collision, not examined here).

## Design

All decisions below are owner-approved (2026-12-01, 2026-12-04, 2026-12-05).

### D1. The rule

For each of the four list fields of a hydrated `Model`, in this fixed order:

1. `tickers`
2. `offensive_tickers`
3. `defensive_tickers`
4. `possession_tickers`

two entries are a **repeat** when their `TickerConfig.ticker` values are equal
after `str.casefold()`. Nothing else is compared: `source`, `valid_from`,
`valid_to`, `backfill` and `membership` are ignored.

A model with at least one repeat in at least one role fails with `ModelError`.

Why name-only: price columns are keyed by the exact ticker spelling, with no
source in the key. For two entries with identical spelling:

- same source: `MarketData._collect_configs` keeps the first config for
  the `(ticker, source)` pair, so a second entry with different date bounds
  or a different backfill chain is ignored. It does not implement a
  hand-over.
- different sources: `MarketData.fetch` writes both into the same
  `raw_by_ticker[config.ticker]` key, so they collide.

So identically spelled repeats never give two usable series.

**Case-insensitive matching is an intentional input restriction, not a
description of today's behaviour.** Two entries that differ only by case can
occupy separate price columns today: review #1 loaded a PORTFOLIO overridden
to `tickers: YF|spy CSV|SPY` with 50/50 weights, and both columns survived
real Market Data assembly with distinct prices. This rule deliberately
rejects that configuration (owner decision: `spy` and `SPY` in one list are
treated as the same ticker). Likewise the `num_assets=2` row of the Goal
table is an executable configuration whose results change when it is
rejected. The compatibility claim is therefore limited to the catalogs
examined (see Evidence): none of them contains a within-role repeat under
this definition. No price-key or weighting code changes.

Consequences that follow from the rule and need no special code:

- **`MODEL|Section` entries are covered.** A `MODEL|` entry's
  `TickerConfig.ticker` is the section name, so `tickers: MODEL|Core
  MODEL|core` is a repeat, and so is `tickers: MODEL|spy SPY` (a model
  reference and a real ticker with the same name in one list).
- **`RISKFREE` is covered.** `_parse_ticker` rewrites `RISKFREE` to its
  concrete token before the `TickerConfig` is built, so a list holding
  `RISKFREE` and the ticker it resolves to for the model's source is a repeat,
  reported under the resolved name.
- **Universe-file lists are covered.** `_apply_universe_file` builds one
  `TickerConfig` per distinct key of `load_universe_file`'s result. A member
  that leaves and re-enters is one entry with several `membership` windows and
  is not a repeat. Two file symbols that differ only by case (for example
  `aapl` and `AAPL`, on one line or on different lines) produce two entries
  and are a repeat, reported under the role the file populates
  (`tickers` for PORTFOLIO, `offensive_tickers` for XDM / BAA).
- **`EV(...)` sweep pools can still produce a repeat.**
  `cli._parse_ticker_ev_pool` de-duplicates identical raw tokens only
  (`_dedupe_preserve_order` on the split string), before any ticker parsing
  or case folding. So `EV(SPY SPY VEU)` collapses to the pool `SPY VEU` and
  is unaffected, but a pool whose distinct tokens resolve to the same name is
  not collapsed: `offensive_tickers=EV(SPY YF|SPY)` expands to three variants
  whose resolved lists are `[SPY]`, `[SPY]` and `[SPY, SPY]`, and
  `EV(spy SPY)` keeps both spellings in its pair. Under D1 the two singleton
  variants pass and the pair variant fails with the D2 message, isolated like
  any other failed variant (D4). **The EV expansion and its exact-token
  de-duplication are not changed**: changing the parser would alter the sweep
  population, and the failure is correct and visible.
- **Hand-written lists** (`--set "offensive_tickers=SPY SPY VEU"`, or a brace
  element such as `{SPY SPY VEU,SPY VEU}`) carry a repeat exactly as written.

### D2. The error message

One `ModelError` lists every offending role and ticker. Exact format:

```
Model '<name>': a ticker may appear only once in a list - '<role>' repeats <T1>[, <T2>...][; '<role>' repeats ...]
```

- Roles appear in the D1 order; only roles with a repeat appear; roles are
  joined with `; `.
- Within a role, each repeated ticker appears once, spelled as its **first**
  occurrence in the list is spelled, in order of first occurrence, joined
  with `, `.
- The separator after "list" is a plain hyphen with a space on each side. No
  em-dash.
- Order is by **first occurrence**, not by the position of the second
  occurrence. In `spy VEU veu SPY spy` the first repeat encountered while
  scanning is `veu` (position 3), but `spy` occurs first (position 1), so the
  message reads `repeats spy, VEU`. An implementation that appends a name
  when it meets its second occurrence gets this wrong.

Examples:

| Model lists | Message |
|---|---|
| `offensive_tickers: SPY SPY VEU` | `Model 'TDM': a ticker may appear only once in a list - 'offensive_tickers' repeats SPY` |
| `offensive_tickers: spy VEU veu SPY spy` | `... - 'offensive_tickers' repeats spy, VEU` |
| `offensive_tickers: SPY SPY`, `defensive_tickers: BND BND` | `... - 'offensive_tickers' repeats SPY; 'defensive_tickers' repeats BND` |
| `tickers: MODEL|Core MODEL|core` | `... - 'tickers' repeats Core` |
| `offensive_tickers: YF|SPY CSV|SPY` | `... - 'offensive_tickers' repeats SPY` |

### D3. The validator

A new module-level function in `src/tassall/model_store/model_store.py`, next
to `validate_universe_role_disjointness`:

```python
def validate_distinct_role_tickers(model: Model) -> None:
    """Reject a ticker repeated within any one ticker-list role."""
```

It is pure (reads the model, raises or returns `None`), takes no store state,
and is importable by the Orchestrator the same way
`validate_universe_role_disjointness` and `validate_period_loss_threshold`
are. Keep its cyclomatic complexity within the xenon gate (see Constraints); a
small private helper that returns the repeated names of one list is the
expected shape.

### D4. Where it runs

Two call sites, the same two seams every other cross-field validator uses.

1. **Hydration.** In `ModelStore._finish_hydration`, as the **first**
   statement, before `validate_universe_role_disjointness`,
   `validate_period_loss_threshold` and `validate_model_references`. It runs
   whether or not `validate_references` is true, so a `MODEL|` constituent
   hydrated through `ModelStore._load_unvalidated_reference`
   (`_validate_references=False`) is checked too.
2. **After overrides.** In `orchestrator._validate_model_overrides`, on the
   override-applied model, **before** the call to
   `model_store.validate_model_references(...)` and before
   `validate_universe_role_disjointness(...)`.

Both placements put the new rule ahead of reference validation. That ordering
is deliberate: a repeat in a PORTFOLIO's `tickers` is reported by this rule,
before any constituent section is hydrated.

Paths this covers, all verified against the current code:

- INI load of any section (`load`, `load_section`), including
  `source_override` re-hydration, since the source is applied inside
  `_hydrate` before `_finish_hydration`.
- Universe-file models (`_apply_universe_file` runs inside `_hydrate`).
- `--set` and every `--sweep` variant (`Orchestrator._run_one_spec` calls
  `_apply_overrides`, whose three return paths all go through
  `_validate_model_overrides`, including a combined portfolio ticker and
  weight override). Serial execution and batch workers both call
  `_run_one_spec`, and `--verify` runs through `run_batch`.
- Constituent imposition (`_apply_overrides` with `start_date` / `end_date`
  in the composite path) - a redundant re-check, harmless.

Review #1 confirmed there is no other in-repo caller of the two superseded
checks (D5) and no runnable user path that bypasses both seams.

A failing sweep variant is isolated the way any other invalid variant is:
`_run_one_spec` turns the `ModelError` into a failed `RunSummaryRecord` carrying
the message, and sibling variants still run. No market data is fetched for the
failed variant, because `_apply_overrides` runs before `_execute_loaded_run`.

Note on ordering inside `_hydrate`: strategy-specific parsing
(`_parse_strategy_specific`) still runs before `_finish_hydration`. So an
ASSET section with `tickers: SPY SPY` keeps its existing "exactly one ticker"
error, and a PORTFOLIO whose weight count does not match its ticker count
keeps that error. This is accepted: the rule is the first cross-field check on
the built `Model`, not the first check of any kind.

### D5. Checks removed because this rule supersedes them

1. **#335's narrow check.** Delete `_validate_distinct_offensive_tickers` and
   its call at the end of `validate_period_loss_threshold`. A screened model's
   repeated offensive ticker is now rejected by D1 with the D2 message, at
   both seams, before `validate_period_loss_threshold` runs (at hydration) or
   before `_finalize_screen_override` runs (after overrides). Nothing else in
   `validate_period_loss_threshold` changes.
2. **The duplicate `MODEL|` constituent check.** In
   `ModelStore._validate_reference_names`, delete the
   `duplicates = self._duplicate_folded_names(ticker_names)` block and its
   `ModelError` ("duplicate MODEL constituent name(s)"), and delete the
   `_duplicate_folded_names` static method (its only caller). D4's ordering
   means this check can no longer fire through either seam. `ticker_names` is
   still needed by `_validate_benchmark_reference_spelling`; keep it.

Remove the `Counter` import from `model_store.py` only if nothing uses it
after the change.

Not removed: the reserved-name check in `_validate_reference_names`
(`_reserved_reference_names`, "collides with a reserved output name or real
ticker"). It still catches a `MODEL|` reference whose name matches a real
ticker in a **different** role (for example `tickers: MODEL|spy AGG` with
`benchmark_ticker: SPY`), which D1 does not look at.

### D6. Downstream handling that stays

Allocation's `_build_weights` (a ticker in k of n filled slots gets k/n) and
Analytics' `_canonicalize_holdings` keep their behaviour and their tests
(`tests/allocation/test_allocation.py::TestDuplicateSlots` and the Trades
tests). They guarantee weights sum to 1.0 whatever arrives in the slots, and
they are exercised by building slots directly, not through a config.

One docstring sentence is added to `_build_weights` so the next reader knows
the state of things: since #337 a loaded or overridden model cannot produce a
repeated slot, and the k/n rule is kept as a guarantee for directly built
inputs and any future Decision override. No code in `allocation.py` or
`analytics.py` changes.

### D7. Decision log

This rule supersedes the narrow check described in the
"[2026-12-01] One-period offensive loss screen (#335)" entry of
`docs/decisions/2026-12.md` ("a repeated offensive ticker name ... the broader
rule for every model and universe is #337"). That entry is not edited. A new
entry is appended at close-out (see Docs).

## Implementation

One commit is fine. Suggested order:

1. Add `validate_distinct_role_tickers` and its tests.
2. Wire the two call sites (D4).
3. Remove the two superseded checks (D5) and update the tests that pinned
   them.
4. Docstring note (D6) and docs.

## Tests

Follow `docs/AGENTS.md` -> Testing Conventions. New tests go in a new file
`tests/model_store/test_distinct_role_tickers.py` unless a case clearly
belongs beside an existing test named below.

### New: the rule at hydration

- Each of the four roles rejects a repeat at load (parametrized): `tickers`
  on a PORTFOLIO (with a matching `portfolio_weights` count so the weights
  check passes first), and `offensive_tickers`, `defensive_tickers`,
  `possession_tickers` on an XDM section. Each asserts `ModelError` and the
  exact D2 message for that role.
- A repeat is detected regardless of the rest of the token (parametrized on
  one role): different sources (`YF|SPY CSV|SPY`), date bounds
  (`SPY:2000-01-01:2010-12-31 SPY:2011-01-01`), an inline backfill chain
  (`SPY>VFINX SPY`), and case (`spy SPY`).
- `RISKFREE`: a list holding `RISKFREE` and the concrete ticker it resolves to
  for the model's source is rejected, and the message names the resolved
  ticker. Build this on a catalog whose source has a risk-free mapping: with
  the shipped `configs/riskfree.ini`, source `YF` maps to `BIL` (so
  `RISKFREE BIL` under `source: YF` repeats `BIL`) and `PV` maps to `CASHX`.
  The `FRED` source used by `_CONFIGURED_DEFAULTS` in
  `tests/model_store/test_model_store.py` has no shipped mapping and cannot
  be used for this case.
- Message shape: `offensive_tickers: spy VEU veu SPY spy` fails with a message
  whose exact suffix is `'offensive_tickers' repeats spy, VEU` (first
  spelling, order of first occurrence, a ticker listed three times appears
  once; see D2 for why this input and not a simpler one). Repeats in two
  roles produce one error with both roles in D1 order joined by `; `.
- Whole catalog: for every `(file_path, section)` returned by
  `ModelStore().resolve_all(Path("configs"), with_excluded=True)` (91 today:
  the 82 default-scope sections plus the 9 in `*-test.ini`),
  `load_section(file_path, section, config_dir=Path("configs"))` hydrates
  without error. Assert the list is non-empty; do not pin the count. The
  existing shipped-model tests cover two membership sections and temporary
  catalogs only, so this explicit check is new.
- Cross-role reuse stays legal (each loads without error): one ticker in both
  `offensive_tickers` and `defensive_tickers`; the offensive ticker also in
  `possession_tickers`; the benchmark ticker in `offensive_tickers`; the
  risk-free ticker in `possession_tickers` or `defensive_tickers`.
- Universe file: a file whose symbols include `aapl` and `AAPL` is rejected at
  model load with the D2 message under the owned role. A file where a member
  leaves and re-enters still loads with one entry for that member carrying two
  membership windows (assert `len` of the role and the windows).
- Constituent path: a PORTFOLIO host that references `MODEL|Inner`, where
  `Inner`'s own list repeats a ticker, fails to load, and the message names
  `Inner` (the rule ran on the constituent hydrated with
  `_validate_references=False`).

### New: the rule after overrides

- For each of the four roles, `_apply_overrides(model, {<role>: [...repeat...]},
  store)` raises `ModelError` with the D2 message (use a PORTFOLIO base model
  for `tickers`, with a matching `portfolio_weights` override or count).
- A clean ticker-list override still returns a model (no false positive).
- The check runs on all three `_apply_overrides` return paths: flat-only,
  with a scalar TAA override (for example `possession_mode`), and with an LBP
  override (for example `lbp_lengths`), each combined with a repeated
  `offensive_tickers` list.
- Batch isolation, in `tests/test_orchestrator.py` beside the existing
  failed-variant test that asserts `"BREADTH" in records[1].error_msg`: two
  specs for one model from `_expand_sweeps(..., ["offensive_tickers={SPY VEU,SPY SPY VEU}"])`
  yield one successful record and one failed record whose `error_msg`
  contains `'offensive_tickers' repeats SPY`, and
  `orch._execute_loaded_run.call_count == 1`.
- Batch isolation for a resolved-collision EV pool, in the same place:
  `_expand_sweeps(..., ["offensive_tickers=EV(SPY YF|SPY)"])` yields three
  specs; running them gives two successful records and one failed record
  (the pair variant) whose `error_msg` contains
  `'offensive_tickers' repeats SPY`, and
  `orch._execute_loaded_run.call_count == 2`. Both batch-isolation tests use
  a model with `period_loss_threshold` unset and assert the D2 text, so they
  exercise this rule and cannot pass on any screen-specific check.
- `tests/presentation/test_cli_sweep.py::...::test_pool_is_deduped_in_input_order`
  stays as is and still passes: the EV expansion and its exact-token
  de-duplication are unchanged (D1).

### New: `MODEL|` entries

- `tickers: MODEL|Core MODEL|core` fails with `'tickers' repeats Core`.
- `tickers: MODEL|spy SPY` fails with `'tickers' repeats spy`.
- `tickers: MODEL|spy AGG` with `benchmark_ticker: SPY` still fails with the
  existing "reserved output" message (cross-role collision, D5).

### Existing tests that change

These are the five tests the prototype run failed, and the complete set.

1. `tests/model_store/test_model_store.py::TestModelConstituentValidation::test_reference_name_collisions_and_excel_safety`,
   parameter `("spy", "SPY", "reserved output")`. Its list `MODEL|spy SPY` now
   hits D1 first. Change the case so the real `SPY` sits in a different role
   and the "reserved output" assertion still holds: use `other = "AGG"` and
   rely on the catalog's `benchmark_ticker: SPY` (`_CONFIGURED_DEFAULTS`
   already sets it), or set `benchmark_ticker: SPY` explicitly on the section.
   The other four parameters are unaffected.
2. `tests/model_store/test_model_store.py::TestModelConstituentValidation::test_duplicate_reference_is_case_insensitive`.
   Change the expected match from `"duplicate MODEL"` to the D2 message
   (`'tickers' repeats Core`).
3. `tests/model_store/test_period_loss_threshold.py::test_invalid_section`,
   parameter `("offensive_tickers: YF|SPY PV|SPY", "distinct offensive")`.
   Change the expected match to the D2 message
   (`'offensive_tickers' repeats SPY`).
4. `tests/model_store/test_period_loss_threshold.py::test_invalid_final_overrides`,
   parameter `({"offensive_tickers": ["SPY", "SPY"]}, "distinct offensive")`.
   Change the expected match the same way.
5. `tests/model_store/test_period_loss_threshold.py::test_only_screened_within_role_repeats_fail`.
   Its first assertion (an unscreened `offensive_tickers: SPY SPY` loads) is
   now false. Replace the test with one named for what remains true: a
   screened model with `defensive_tickers: SPY` (a cross-role reuse of an
   offensive ticker) still loads with `period_loss_threshold == 10`. The
   unscreened-repeat rejection is covered by the new file.

No test may be left asserting the removed messages "distinct offensive" or
"duplicate MODEL".

### Unchanged and must stay green

- `tests/allocation/test_allocation.py::TestDuplicateSlots` (k/n weights,
  built directly).
- The Trades / `_canonicalize_holdings` tests.
- `tests/test_universe_membership.py` (membership windows, role
  disjointness).

### Acceptance

- Full suite green.
- Every section in `configs/`, including excluded sections and the
  `*-test.ini` files, still loads: the new whole-catalog test above passes.
  No shipped INI changes.
- With no repeat present, every output is identical to `main`: the change
  only adds a rejection. A `tassall TDM --excel-results` run on the branch
  matches `main` on the summary line.
- Real CLI runs (the Goal table, re-run on the branch):
  - `tassall TDM` succeeds with unchanged numbers.
  - `tassall TDM --set "offensive_tickers=SPY SPY VEU"`,
    the same with `--set num_assets=2`,
    `tassall TDM --set "defensive_tickers=BND BND"`,
    `tassall TDM --set "possession_tickers=SPY SPY"` and
    `tassall PV-Growth --set "tickers=VTI VTI BND LSGBX"`
    each fail with the D2 message for the right role, and none reaches a data
    fetch. What to check: batch mode reports a failure the same way for a
    single run as for many, so look for the `ERROR [<model>]: <D2 message>`
    line and the failed row in the printed run summary, not for a traceback.
  - `tassall TDM --sweep "offensive_tickers={SPY VEU,SPY SPY VEU}"` runs the
    first variant and reports the second as a failed summary row carrying the
    D2 message.
  - `tassall TDM --sweep "offensive_tickers=EV(SPY YF|SPY)"` runs the two
    singleton variants and reports the pair variant as a failed summary row
    carrying the D2 message.

## Constraints

- All dataclasses stay in `contracts.py`; this change adds none and edits
  none.
- Model Store owns the rule. The Orchestrator only calls it at the override
  seam, as it does for the other validators. No other layer learns about it.
- `validate_frequency_compatibility` placement, `shift(1)`, warmup truncation
  and every other hard rule in `CLAUDE.md` are untouched.
- The error is a `ModelError` at both seams.
- xenon gate: max-absolute B, cyclomatic complexity <= 10 for every function,
  including `validate_distinct_role_tickers`, `_finish_hydration` and
  `_validate_model_overrides` after the change.
- `ruff format`, `ruff check`, `mypy src/`, `pytest`, `pip-audit` clean.
- Plain hyphens in all prose, code comments and messages. No em-dashes.

## Docs

Implementer updates (same commit as the code):

- `docs/layers/model-store.md`
  - "Hydration Pipeline": state that once the `Model` is built, the first
    cross-field check is the distinct-tickers-per-role rule, ahead of
    universe-role disjointness, the period-loss checks and reference
    validation.
  - "`MODEL|Section-Name` pseudo-source": the sentence listing what section
    names are casefold-checked against currently includes "duplicates within
    the `tickers` role". Reword it: duplicates within `tickers` are now
    rejected by the general per-role rule before reference validation runs.
  - "Validation and Errors": add a bullet for the rule (four roles,
    name-only, case-insensitive as a deliberate input restriction, same check
    after CLI overrides, ordinary cross-role reuse still legal subject to the
    existing disjointness and `MODEL|` reference rules) with the message
    format.
  - "Period-loss threshold": remove "and distinct resolved offensive ticker
    names. Repeated names with different sources still collide in the
    ranking." and say instead that the general per-role rule applies to
    screened models like any other.
  - "Layer Decisions": one condensed bullet for this decision (2026-12).
- `docs/MODEL-CONFIG.md`
  - `period_loss_threshold` row: remove "Requires distinct offensive ticker
    names."
  - State the rule once where a config author will see it: beside the
    "Ticker token grammar" pointer (it applies to `tickers` too), with a
    one-line reminder in "Ticker roles - TAA strategies". Say what counts as
    a repeat (same name ignoring case, whatever the source, dates or
    backfill), and that ordinary reuse of one ticker in two different roles
    is fine, subject to the existing universe-member disjointness rule and
    the existing `MODEL|` reference collision and spelling rules. Do not
    write an unqualified "cross-role reuse is always legal".
  - In the `universe_file` paragraph: symbols must be spelled consistently
    across snapshots. Two spellings that differ only by case are two members
    and fail the per-role rule, and the error names the role the file
    populates (`offensive_tickers` on XDM / BAA, `tickers` on PORTFOLIO),
    not the CSV.
- `docs/USAGE.md`: in the ticker-sweep paragraph, state that a variant whose
  list repeats a ticker fails that variant and the rest of the sweep runs.
  This applies to a hand-written brace element and also to an `EV(...)`
  pool: `EV` removes identical tokens only, so a pool such as
  `EV(SPY YF|SPY)` or `EV(spy SPY)` still yields a failing pair variant. Do
  not write that EV pools are immune.
- `docs/layers/allocation.md` (weights step) and `docs/layers/analytics.md`
  (holding episodes / `ModelTrade.assets`): one sentence each that since #337
  a loaded model cannot produce a repeated slot and the k/n rule is kept as a
  guarantee.

Claude writes at `/close-issue` (not the implementer):

- A new entry appended to `docs/decisions/2026-12.md` and its line in the
  `docs/DECISIONS.md` index, recording the rule and that it supersedes the
  narrow check in the #335 entry.

No change is expected to `CLAUDE.md`, `docs/AGENTS.md` or
`docs/ARCHITECTURE.md`: none of them mentions the narrow check.

## Files

- `src/tassall/model_store/model_store.py` - add
  `validate_distinct_role_tickers`; call it first in `_finish_hydration`;
  delete `_validate_distinct_offensive_tickers` and its call; delete the
  duplicate block in `_validate_reference_names` and `_duplicate_folded_names`.
- `src/tassall/orchestrator.py` - import and call the validator in
  `_validate_model_overrides`.
- `src/tassall/allocation/allocation.py` - `_build_weights` docstring
  sentence only.
- `tests/model_store/test_distinct_role_tickers.py` (new).
- `tests/model_store/test_model_store.py`,
  `tests/model_store/test_period_loss_threshold.py`,
  `tests/test_orchestrator.py` - the changes listed under Tests.
- `docs/layers/model-store.md`, `docs/MODEL-CONFIG.md`, `docs/USAGE.md`,
  `docs/layers/allocation.md`, `docs/layers/analytics.md`.

## Deferred

- A repeated possession ticker under `possession_mode: BREADTH` was not
  measured before this change. It is rejected by the rule like any other
  repeat; what it used to do is not investigated.
- Whether the same ticker name from two different sources in two different
  roles should be rejected (the price columns collide there too). Not part of
  this issue.
- Making the universe-file parser's per-line duplicate check
  case-insensitive. The model-level rule already rejects the result.
