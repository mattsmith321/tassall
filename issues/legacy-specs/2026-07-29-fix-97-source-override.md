# fix: source override is accepted but never re-resolves tickers

**Type:** Bugfix (with a small additive sweep-grammar and Excel-display rider)
**Issue:** #97
**Status of this spec:** v2, revised after Codex spec review (2026-07-29).
**Files:**
`src/tassall/model_store/model_store.py`,
`src/tassall/orchestrator.py`,
`src/tassall/presentation/cli.py`,
`src/tassall/presentation/excel.py`,
`src/tassall/contracts.py` (docstring only),
plus docs and tests (listed at the end).

---

## Problem

`--set source=PV` and `--sweep "source=..."` look like they work but do not change the data.

```powershell
tassall TDM --excel-results                    # Data Source: TIINGO
tassall TDM --set "source=PV" --excel-results  # Data Source: PV (label only, data still Tiingo)
```

Both runs produce byte-identical tickers, metrics, and Excel output. The run summary prints `Data Source: PV` while every ticker is still Tiingo, which makes the failure actively misleading.

**Root cause is a timing bug, not a missing wire.** `source` is a valid `Model` field, so `--set source=PV` applies via `dataclasses.replace(model, source="PV")` in `_apply_overrides` and correctly relabels the summary (`orchestrator.py:831` reads `config.source`). But `ModelStore` consumes `source` at parse time as the `default_source` for ticker resolution (`model_store.py:394`), threaded into every field in `_parse_core` at `model_store.py:455-470`: `tickers`, `offensive_tickers`, `defensive_tickers`, `possession_tickers`, `risk_free_ticker`, `benchmark_ticker`. By the time overrides are applied post-load (`orchestrator.py:225`), every `TickerConfig.source` is already baked from the original default. Fetching routes per-ticker via `TickerConfig.source` (`fetcher.py:109`) and never reads `model.source`, so the override changes only the label.

A second, separate defect: `--sweep "source={Tiingo,PV}"` does not parse at all today. For a non-numeric field, `_parse_sweep_arg` falls through to the glob path and `_parse_glob("{Tiingo,PV}")` runs `int()` on the tokens and raises. The sweep grammar has no string-enumeration path.

This blocks the core PV-validation workflow (compare TASSALL output against PortfolioVisualizer on the same model; see the `pv-refresh` skill) and makes `source` a second-class citizen next to every other override.

---

## Reconciliation with the prior source decision

The `2026-04-29-fix-set-ticker-coercion.md` spec recorded a decision titled "Source Is Not Overridable via CLI." That decision made two claims:

1. A CLI *ticker token* does not carry a `SOURCE|` prefix. Individual tickers get their source from the model default.
2. `source` is not CLI-overridable, and the INI is the single place source is declared.

This fix **partially supersedes** that decision. Claim 1 is preserved: CLI ticker tokens still never carry a `SOURCE|` prefix. Claim 2 is reversed: the model-level `source` field becomes a real, first-class override, applied at the one place it is consumed (load time). A run's source is still declared in exactly one place per run, but that place is now either the INI or a `--set`/`--sweep source=` that replaces the whole-run default before parse. Record this as a new `docs/DECISIONS.md` addendum that explicitly states it partially supersedes the earlier decision; do not silently edit the old entry.

---

## Design decisions

### D1 - Source is applied at load time, not patched afterward

`source` is categorically different from every other override. `start_date`, `lbp_lengths`, `num_assets`, even a ticker list are terminal values. `source` is a *resolution input*: it changes how other fields resolve. So it is applied at load - the one place ticker resolution happens - and everything downstream flows naturally. Explicit `SOURCE|` prefixes still win, so any explicitly pinned node stays pinned.

Consequence: no per-ticker source-provenance flag is needed. Provenance is implicit in the parse (explicit prefix beats default). This is deliberately simpler than tracking an `explicit` bool on `TickerConfig`.

### D2 - Scope of the override: every bare token, including bare backfill nodes

The override becomes the `default_source` for the entire hydration, so it reaches **every field resolved in `_parse_core`**: the traded-ticker list (`Model.tickers`, used by ASSET/PORTFOLIO), the three TAA universes, `risk_free_ticker`, and `benchmark_ticker`. The `RISKFREE` token re-resolves through the per-source risk-free registry (`riskfree_registry.py`), so `source=PV` changes both the source *and the concrete ticker* (e.g. `TIINGO|BIL` becomes `PV|CASHX`).

**Backfill correction (this is where v1 was wrong).** Backfill chains are *not* always explicitly sourced. `configs/backfills.ini` contains bare nodes (e.g. `SPY > VFINX > LZP|SPY`, `VXUS > VGTSX`), and `_parse_ticker` recursively passes `default_source` into bare backfill tails (`model_store.py:845,858`). So under `source_override="PV"`:

```
SPY  ->  PV|SPY  ->  PV|VFINX  ->  LZP|SPY     (bare nodes adopt PV; the LZP|SPY tail stays pinned)
```

The correct rule is:

> The override applies to every bare ticker token, including bare nodes inside inline or registry backfill chains. Only explicitly source-prefixed nodes (e.g. `LZP|SPY`) stay pinned.

This is the desirable "run the whole model against another source" behavior, and it matches the PV-validation use case. Preserving pre-existing backfill sources would require materially different parsing semantics and is explicitly not wanted.

### D3 - Sweep gains a brace-only scalar string-enum grammar, scoped to `source`

`--sweep source=` needs a string-enumeration path. Grammar is **brace-only** (matches the numeric/weight-set convention and admits strict validation):

```powershell
tassall TDM --sweep "source={TIINGO,PV}"     # brace set of source keys, one variant each
tassall TDM --set   "source=PV"              # singleton: use --set, not a one-element sweep
```

A bare space-separated form (`source=Tiingo PV`) is deliberately **not** accepted, because it cannot be distinguished from a malformed brace set and would let `{}` slip through as the literal token `"{}"` (the v1 bug Codex caught). The parser must strictly reject: empty set `{}`, empty members `{PV,}` / `{PV,,YF}`, unmatched braces, and any comma syntax outside braces.

Each value becomes one variant, yielded as a `list[str]`. It normalizes correctly for free: `_normalize_sweep_groups` returns a `list[str]` as-is (`cli.py:458`). Keep `_parse_glob` integer-only.

### D4 - Excel prints bare tickers, prefix only on mismatch

The Parameters tab (`excel.py:803`, `_build_parameters_rows`) currently prints every ticker as `SOURCE|TICKER` and has no source row. Change to: add a `Source` row (under `Model Identity`, immediately after `Strategy`); print bare tickers by default; add a `SOURCE|` prefix only where `tc.source != model.source`. This is a plain render-time comparison against the *effective run configuration*, no stored provenance. Inherited tickers always match and render bare; a genuinely different pinned source (e.g. `FRED|DGS10`) still shows its prefix.

Accepted limitation: an explicitly pinned ticker whose source equals the run source (e.g. `PV|SPY` in a PV run) renders bare. That hides INI provenance but no execution-relevant information, and surfacing it would require the provenance field D1 rejects.

Implementation cleanup: introduce one single-ticker formatter and reuse it for the universe lists, `Model.tickers`, `benchmark_ticker`, and `risk_free_ticker`, so the bare-unless-differs rule and the `:valid_from:valid_to` decoration are applied consistently. The reference-ticker rows currently omit date bounds; the shared formatter fixes that too. Add a `Traded Tickers` row for `Model.tickers` so ASSET/PORTFOLIO ticker configuration appears on the tab.

---

## Fix 1 - Load-time source injection (`model_store.py`)

Thread an optional `source_override` through the load chain so a run-level source becomes the parse-time default.

- `load(self, model_name, config_dir=None, source_override=None)` - pass through to `load_section`.
- `load_section(self, file_path, section_name, source_override=None)` - pass through to `_hydrate`.
- `_hydrate(...)` at the `source = raw.get("source", "YF").strip().upper()` point (`model_store.py:394`):

```python
raw_source = source_override if source_override is not None else raw.get("source", "YF")
source = raw_source.strip().upper()
```

Everything below is unchanged: `source` continues to thread into `_parse_core` and per-field ticker resolution, and an explicit `SOURCE|` prefix in any token still wins inside `_parse_ticker`. Normalization (`.strip().upper()`) happens only here, so a CLI value is treated exactly like an INI value (` pv ` becomes `PV`).

---

## Fix 2 - Orchestrator extracts source before load (`orchestrator.py`)

In the run loop (`orchestrator.py:210,225`), pull `source` out of the overrides before `load()` and pass it as `source_override`. Apply the remaining overrides post-load exactly as today.

```python
source_override = spec.overrides.get("source") if spec.overrides else None
config = self.model_store.load(
    model_name, config_dir=config_dir, source_override=source_override
)
...
if spec.overrides:
    remaining = {k: v for k, v in spec.overrides.items() if k != "source"}
    if remaining:
        config = _apply_overrides(config, remaining, self.model_store)
```

Because `model.source` is now already the overridden value, any co-specified ticker-list override resolves against the overridden source in `_resolve_override_value` (`orchestrator.py:551,554`). The sweep variant label is computed at expansion time and stored in `RunSpec.variant` (`cli.py:502`), so popping `source` from the run-time overrides dict does not disturb it.

**Related pre-existing hole (`Model.tickers`) - in scope.** `tickers` is a `list[TickerConfig]` field, so `--set tickers=...` is coerced to `list[str]` by `_coerce_value`, but `tickers` is absent from `_TICKER_LIST_FIELDS` (`orchestrator.py:498`) and from the sweep ticker-field set `_TICKER_LIST_FIELD_NAMES` (`cli.py:299`). So a post-load `--set tickers=SPY` override is left as raw strings and never resolved to `TickerConfig`. This is independent of source (load-time injection already covers `Model.tickers` for the source case), but it is adjacent and cheap, and folding it in makes the ordering guarantee ("a co-specified ticker override resolves against the overridden source") actually true for ASSET/PORTFOLIO models. **Fix:** add `"tickers"` to `_TICKER_LIST_FIELDS` (`orchestrator.py:498`) and to `_TICKER_LIST_FIELD_NAMES` (`cli.py:299`), with tests for both `--set tickers=` resolution and `--set source=X --set tickers=...` ordering.

---

## Fix 3 - Sweep scalar string-enum for `source` (`cli.py`)

```python
_SCALAR_ENUM_FIELDS = frozenset({"source"})
```

In `_parse_sweep_arg`, before the glob-token fallthrough, add a brace-only branch:

```python
if param in _SCALAR_ENUM_FIELDS:
    m = re.fullmatch(r"\{([^{}]*)\}", raw)
    if m is None:
        raise ValueError(
            f"--sweep {param} requires a brace set, e.g. {param}={{TIINGO,PV}}; "
            f"got {arg!r}. Use --set for a single value."
        )
    tokens = [t.strip() for t in m.group(1).split(",")]
    if not tokens or any(not t for t in tokens):
        raise ValueError(f"Empty or malformed source set in --sweep argument: {arg!r}.")
    return param, tokens   # list[str], one value per variant
```

This rejects `{}`, `{PV,}`, `{PV,,YF}`, unmatched braces, and un-braced commas.

In `_sweep_override_and_label`, do not wrap a scalar-enum value in a list:

```python
if isinstance(value, str):
    if _is_weight_alias(param) or param in _SCALAR_ENUM_FIELDS:
        override = value            # scalar: store "PV", not ["PV"]
    else:
        override = [value]
    return override, f"{param}={value}"
```

Update the `--help` text and the `_parse_sweep_arg` docstring to document `source={A,B}`.

---

## Fix 4 - EV preflight uses the effective source (`cli.py`)

`_lbp_length_count_for_ev` calls `store.load_section(file_path, section_name)` (`cli.py:733`) with no source. Full hydration is source-dependent (RISKFREE resolution), so `--set source=PV --sweep lbp_weights=EV(25)`, or a source sweep crossed with EV, can preflight against the wrong source and either read a mismatched hydration or fail on a model whose original source cannot hydrate.

LBP arity itself is source-independent, so the preflight only needs a hydratable source. Compute the effective preflight source and pass it through:

```python
def _preflight_source(parsed, base_overrides) -> str | None:
    if "source" in base_overrides:
        return base_overrides["source"]
    for param, values in parsed:            # source is being swept
        if param == "source" and values:
            return values[0]                # arity is source-independent; any variant works
    return None

# ...
model = store.load_section(
    file_path, section_name, source_override=_preflight_source(parsed, base_overrides)
)
```

---

## Fix 5 - Excel Parameters tab (`excel.py`)

In `_build_parameters_rows` (`excel.py:803`):

- Add a `Source` row under `Model Identity`, immediately after `Strategy`, showing `model.source`.
- Introduce a single-ticker formatter and reuse it everywhere:

```python
def _fmt_ticker(tc: TickerConfig, run_source: str) -> str:
    prefix = f"{tc.source}|" if tc.source != run_source else ""
    s = f"{prefix}{tc.ticker}"
    if tc.valid_from or tc.valid_to:
        s += f":{tc.valid_from or ''}:{tc.valid_to or ''}"
    return s
```

- Use it for the three universe rows, a new `Traded Tickers` row for `Model.tickers` (render only when non-empty), and the `Benchmark Ticker` / `Risk-Free Ticker` rows (`excel.py:857-858`), so date bounds render consistently on the reference rows too.

---

## Tests

**Behavior (model_store / orchestrator):**
- `load("TDM", source_override="PV")` and `load_section(path, section, source_override="PV")` both resolve `Model.tickers`, the three universes, benchmark, and risk-free to `PV`.
- RISKFREE re-resolves source *and* concrete ticker: TIINGO run gives `TIINGO|BIL`; PV run gives `PV|CASHX`.
- Bare backfill nodes adopt the override (`SPY` chain becomes PV-sourced at bare nodes) while an explicit `LZP|SPY` tail stays pinned.
- A model with an explicit `FRED|X` token keeps `FRED` under `source=PV`.
- ASSET and PORTFOLIO `Model.tickers` follow the override.
- `--set source=PV` end to end: summary `Data Source` is `PV` and the fetched per-ticker sources are `PV` (assert on the resolved model, and, stronger, that two source variants reach distinct fake source adapters).
- Ordering: `--set source=PV --set offensive_tickers="SPY EFA"` resolves the ticker override against `PV`; likewise `--set tickers=...` once the pre-existing hole is fixed.
- Casing/whitespace: `--set "source= pv "` yields effective source `PV`.

**Sweep grammar (cli):**
- `_parse_sweep_arg("source={TIINGO,PV}")` -> `("source", ["TIINGO", "PV"])`.
- `_sweep_override_and_label("source", "PV")` -> `("PV", "source=PV")` (scalar, not `["PV"]`).
- Rejects `source={}`, `source={PV,}`, `source={PV,,YF}`, unmatched braces, and `source=TIINGO PV`.
- Two-variant sweep produces two RunSpecs with distinct source overrides and labels.
- Source sweep crossed with `lbp_lengths=[6-12]` and, separately, crossed with `lbp_weights=EV(25)` (exercises Fix 4) both expand correctly.
- `--dry-run --sweep "source={TIINGO,PV}"` shows distinct variant labels.

**Batch summary:**
- Each variant's summary record carries its own effective (normalized) source.

**Excel (presentation):**
- Parameters tab has a `Source` row and a `Traded Tickers` row for an ASSET/PORTFOLIO model.
- Inherited tickers render bare; a differing pinned source renders with prefix; an equal-source pin renders bare.
- Date bounds render for both universe/traded lists and the benchmark/risk-free rows.

**No regression:**
- A model with no source override runs with identical execution, metrics, and summary labels. The Parameters tab intentionally changes (bare tickers plus the new `Source` row); assert the new rendering, not byte-identity with today.
- xenon stays <= rank B.

**Cache:** no production change. The session key is `(source, ticker)` and the disk path is `{cache_dir}/{source}/{ticker}.csv`, so a source override selects the correct namespace automatically. A test may assert the cache path/namespace differs between two source variants.

---

## Verification

```powershell
python -m pytest tests/ -v

# The original repro: these two must now differ in tickers and metrics
tassall TDM --excel-results
tassall TDM --set "source=PV" --excel-results

# Sweep across sources; and source crossed with EV (Fix 4)
tassall TDM --sweep "source={TIINGO,PV}"
tassall TDM --set "source=PV" --sweep "lbp_weights=EV(25)"

# Resolved sources, not just the label
python -c "
from tassall.model_store.model_store import ModelStore
m = ModelStore().load('TDM', source_override='PV')
print([t.source for t in m.offensive_tickers], m.risk_free_ticker.source, m.risk_free_ticker.ticker, m.benchmark_ticker.source)
"
# Expected: all PV; risk-free ticker is PV's mapped symbol (e.g. CASHX)
```

---

## Hard constraints

- `_parse_glob` stays integer-only. Source sweeps use their own brace-only branch.
- CLI ticker tokens still do not carry a `SOURCE|` prefix (prior claim 1 preserved).
- No per-ticker source-provenance field on `TickerConfig`.
- Only explicitly source-prefixed nodes are pinned; bare nodes (including bare backfill tails) follow the override.
- Source normalization happens only in `_hydrate`.
- `validate_frequency_compatibility` call site and ordering unchanged.
- Scalar-enum sweep is scoped to `source` only (`_SCALAR_ENUM_FIELDS`).

---

## Files to modify

- `src/tassall/model_store/model_store.py` - `source_override` through `load` / `load_section` / `_hydrate`.
- `src/tassall/orchestrator.py` - extract `source` before load; add `"tickers"` to `_TICKER_LIST_FIELDS` (pre-existing hole, per open question 4).
- `src/tassall/presentation/cli.py` - brace-only scalar-enum sweep path, `_sweep_override_and_label` no-wrap, `_preflight_source` for EV, add `"tickers"` to `_TICKER_LIST_FIELD_NAMES`, help/docstring.
- `src/tassall/presentation/excel.py` - `Source` row, shared `_fmt_ticker`, `Traded Tickers` row.
- `src/tassall/contracts.py` - update the `RunSpec.overrides` docstring (`contracts.py:145+`) to note `source` is the one override consumed at load time; no dataclass shape change.
- `docs/USAGE.md`, `docs/layers/model-store.md`, `docs/layers/presentation.md` - document behavior.
- `docs/DECISIONS.md` - addendum, partial supersession of the prior source decision.
- Tests: `tests/test_cli_sweep.py` (grammar), model_store and orchestrator behavior modules, presentation/Excel module.

## Files to leave alone

- `src/tassall/market_data/` (fetcher already routes and caches per-ticker; no change).
- `configs/` model INIs and `configs/backfills.ini`.

---

## Open questions for review

1. **Sweep grammar (D3):** resolved to brace-only per Codex. Confirm no desire for the bare form.
2. **Source row placement (D4):** under `Model Identity` after `Strategy`. Confirm.
3. **Case normalization:** only in `_hydrate`; variant labels preserve user casing while effective model/summary source keys are uppercase. Confirm.
4. **Pre-existing `--set tickers` hole:** RESOLVED - folded into this issue (see Fix 2).
