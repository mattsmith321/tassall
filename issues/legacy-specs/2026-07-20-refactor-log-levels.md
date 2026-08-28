# Log Output & Level Tiers — Refactor Proposal

**Status:** Draft for review — not yet approved for implementation
**Author:** Matt Smith (with design discussion assist from Claude)
**Date:** 2026-07-20 (v2 folds in Codex review — 2026-07-21)
**Issue:** #6 — Change log output for log levels

---

## 1. Motivation

A default `tassall <model>` run is noisy. It interleaves two unrelated things:
the **result** the user asked for (the Run Summary) and a running **diagnostic
narrative** of how it was computed (source registration, per-ticker fetch/cache
lines, per-stage row counts). Today all of it shows by default, and the two are
produced by two different mechanisms with no clear rule for which to use:

- **`logging`** — timestamped `HH:MM:SS LEVEL logger.name — message` lines,
  gated by log level (default INFO, DEBUG via `--debug` / `TASSALL_DEBUG`).
- **`print()`** — the `[MODEL] PriceData / Indicators / …` per-stage block and
  the `=== Run Summary ===` block, always shown, ignoring log level entirely.

The consequences: (1) there is no quiet mode — the useful Run Summary is buried
under plumbing; (2) `--debug` is the *only* step up from default and it dumps
whole DataFrames, so there is no "a bit more detail" gear between "normal" and
"firehose"; (3) every new log line forces a "should this be `print` or `log`?"
judgment call with no governing rule.

The runtime property that shapes the fix: **backtests are deterministic and
re-runnable.** Unlike a server that must log defensively because a failure can't
be reproduced, a broken run here is simply re-run with more verbosity. So the
right design is *quiet by default* + *on-demand verbosity*, not *always-on
logging just in case*. Real problems already surface correctly — data gaps are
`logger.warning` (`orchestrator.py:184,194`) and failures are exceptions — so a
quiet default loses nothing important.

## 2. Proposed Design

### 2.1 Three verbosity tiers, mapped 1:1 to log levels

| Invocation | Log level | Intent |
|---|---|---|
| `tassall <model>` *(default)* | **WARNING** | Quiet. Heartbeat + Run Summary + warnings/errors only. |
| `tassall <model> --info` | **INFO** | Pipeline narrative — per-layer summaries + market_data load/cache story, without DataFrame dumps. |
| `tassall <model> --debug` | **DEBUG** | Everything, including DataFrame dumps, per-ticker/plumbing detail, and failure tracebacks. |

The flag name equals the level it selects (`--info` → INFO, `--debug` → DEBUG),
and the quiet default needs no flag. **`--verbose` is deliberately not used** —
it does not map cleanly to a Python level (Python has no VERBOSE level, and in
.NET stacks like Serilog "Verbose" is *deeper* than Debug, the reverse of the
CLI convention), so it would be a naming wart.

### 2.2 The governing rule: two channels

- **`print()` = the product** the user ran the command to see. Always shown,
  every tier, never gated.
- **`logging` = diagnostics** about *how* the result was computed. Gated by tier.

Rule of thumb for any future line: *"Did the user run the command to see this
output? → `print`. Is it about how we got there? → `log`."*

**The always-on `print()` (product) set** — everything else is logging:

| Product print | Call site |
|---|---|
| Per-model heartbeat *(new)* | `orchestrator.run_batch` (§2.5) |
| Run Summary block | `orchestrator.py:492–514` (`_print_summary_block`) |
| Per-run error one-liner | `orchestrator.py:287` |
| Dry-run resolved-model report | `cli.py:445–451` (`_print_dry_run`) |
| "…Excel written → path" confirmations (`--dump-excel` / `--generate-excel` / `--summary-excel`) | `orchestrator.py:613`, `excel.py:276`, `excel.py:2041` |

A direct consequence of the rule: the current per-stage `[MODEL] Indicators /
Signals / …` lines are `print()` today (always shown). To be hideable at the
quiet default they **convert from `print()` → `logger.info()`** — same text,
now tier-gated.

### 2.3 Per-output tier map

| Output (current call site) | Now | quiet | `--info` | `--debug` |
|---|---|:--:|:--:|:--:|
| Per-model heartbeat `[n/total] MODEL` *(new)* | — | ✅ | ✅ | ✅ |
| Run Summary block (`orchestrator.py:492–514`) | `print` | ✅ | ✅ | ✅ |
| Per-run error one-liner (`orchestrator.py:287`) | `print` | ✅ | ✅ | ✅ |
| Dry-run report (`cli.py:445–451`) | `print` | ✅ | ✅ | ✅ |
| Workbook-written confirmations (`orchestrator.py:613`, `excel.py:276,2041`) | `print` | ✅ | ✅ | ✅ |
| Data-gap warnings (`orchestrator.py:184,194`) | `warning` | ✅ | ✅ | ✅ |
| batch / run_id anchors (`orchestrator.py:136,163`) | `info` | ❌ | ✅ | ✅ |
| Per-layer summaries — Indicators, Signals, Decisions, Allocation, Simulation, Analytics, **incl. the buy-and-hold "N/A" variants** (`orchestrator.py:221–259`) | `print`→**`info`** | ❌ | ✅ | ✅ |
| market_data `--info` set (§2.4) | `info` | ❌ | ✅ | ✅ |
| Excel lifecycle "rendering…" (`excel.py:235,275,1926,2040`) | `info` | ❌ | ✅ | ✅ |
| market_data `processing ticker` (`market_data.py:96`) | `info`→**`debug`** | ❌ | ❌ | ✅ |
| Startup plumbing — `Private sources registered` / `SOURCE_REGISTRY built` (`__init__.py:84,88`) | `info`→**`debug`** | ❌ | ❌ | ✅ |
| `[MODEL] PriceData` line (`orchestrator.py:218`) | `print`→**`debug`** | ❌ | ❌ | ✅ |
| Failure traceback (`orchestrator.py:286`) | `exception`→**`debug(exc_info)`** | ❌ | ❌ | ✅ |
| Duplicate debug-workbook `info` (`orchestrator.py:614`) | `info`→**removed** | — | — | — |
| Existing DataFrame/cache debug (`cache.py`, `market_data.py:326+`, `splice.py`, `sources/*`, all layers) | `debug` | ❌ | ❌ | ✅ |

**Blanket rule:** every existing `DEBUG` / `WARNING` / `ERROR` / `exception`
call not named above remains at its current level, unchanged. Only the specific
rows above move.

### 2.4 market_data at `--info` — keep the *what*, drop the redundant

Per the issue owner's line-by-line pass, `--info` shows, for market_data, **how
many tickers and each one's cache outcome** — but not the redundant per-ticker
"processing" echo or the startup plumbing:

**KEEP at INFO:**
- `MarketData: fetching N unique tickers for model 'X'` (`market_data.py:86`)
- each fetcher outcome — `No cache: … — fetching` / `Disk cache hit: …` /
  `Disk cache stale: … — re-fetching` / `Force refresh: …`
  (`fetcher.py:114,119,121,123`) — **unchanged, already INFO**
- `MarketData: windowing to … (warmup start → end_date)` (`market_data.py:103`)

**DEMOTE to DEBUG:**
- `MarketData: processing ticker X` (`market_data.py:96`) — redundant: the
  fetcher's cache line for the same ticker already proves it is being handled.
- `Private sources registered.` / `SOURCE_REGISTRY built: […]`
  (`__init__.py:84,88`) — one-time startup plumbing.

### 2.5 Per-model heartbeat (new, `print`)

To keep a long `--all` run (60+ models) from looking dead at the quiet default,
`run_batch` prints one line per model, with a counter:

```
[ 1/60] TDM
[ 2/60] ADM
```

- `print()`, so it shows at every tier (user-facing progress, not diagnostic).
- **Printed immediately after a successful `load()`**, using the hydrated
  `config.name` — **never** the pre-load `spec.display_name`/`model_name`, which
  may be a `file.ini:SECTION` lookup token (`orchestrator.py:143–159`). This is
  still *before* the market-data fetch, so it announces the slow work.
- A model whose `load()` itself fails produces **no heartbeat** — it is reported
  by the per-run error one-liner (`orchestrator.py:287`) instead.
- Counter derived from `enumerate(runs, 1)` / `len(runs)`; zero-padded to
  `width = len(str(total))` so columns align (`[ 9/60]`, `[10/60]`).
- Single-model runs get a trivial `[1/1] TDM`.
- Metrics are **not** duplicated here — they arrive once, in the Run Summary.

### 2.6 CLI level resolution (`cli.py`)

Extract a **pure, unit-testable helper** — no global logging state:

```python
def _resolve_log_level(debug_flag: bool, info_flag: bool, env: Mapping) -> int:
    if debug_flag or _env_truthy(env.get("TASSALL_DEBUG")):
        return logging.DEBUG
    if info_flag:
        return logging.INFO
    return logging.WARNING
```

- `_env_truthy(v)` → `False` for `None`/empty/`"0"`/`"false"`/`"no"`/`"off"`
  (case-insensitive), else `True`. This fixes today's footgun where
  `TASSALL_DEBUG=0` is truthy.
- **Precedence is combined, not sequential:** DEBUG (flag *or* env) wins over
  `--info`, which wins over the WARNING default. `--info` can never downgrade an
  env-selected DEBUG.
- **Resolve once, then configure once:** parse args → `_resolve_log_level(...)`
  → `basicConfig(level=...)`. No relevant logging occurs before `parse_args()`,
  so the current "basicConfig before parse, setLevel after" dance is dropped.
- Add `--info` (`store_true`, help "Enable INFO level logging"); keep `--debug`.

## 3. Deliberate choices (resolved)

1. **`[MODEL] PriceData` line → DEBUG.** market_data's INFO set (§2.4) already
   conveys ticker count + per-ticker cache + window at `--info`; the PriceData
   line's extra payload (row count, exact post-fetch range) is debug-grade.
2. **Standard log format accepted at `--info`.** Per-layer summaries converted to
   `logger.info` render with the `HH:MM:SS INFO logger.name —` prefix rather than
   today's clean `[MODEL] Layer:` form. Accepted — they *are* logging now.
   Reworking the Formatter is out of scope.
3. **Failure traceback → DEBUG.** The clean `ERROR [MODEL]: <msg>` one-liner
   (`:287`) and the failed Run Summary row stay always-on; the full traceback
   (`logger.exception` → `logger.debug(..., exc_info=True)`) appears only at
   `--debug`. Consistent with the quiet-default, re-run-to-debug philosophy.
4. **Workbook-written / dry-run / error prints are product output** (§2.2) — they
   stay `print()` and show at every tier.

## 4. Resolved decisions (from design discussion)

- Three tiers, not two — the `--info` narrative is worth a gear below the
  DataFrame-dumping DEBUG, for "something is off but I don't need every row."
- `--verbose` rejected in favor of `--info` for clean level mapping.
- Only the §2.2 product set stays `print`; all other output is logging.
- market_data is the deliberate noise exception, trimmed per §2.4.

## 5. Out of scope

- Changing the log Formatter / message wording.
- Routing logs to a file or to stderr vs stdout.
- A `--quiet`/`-q` below WARNING (default is already quiet enough).
- Reworking the `--dump-excel` data-debugging path.

## 6. Acceptance criteria

Levels are assertable with the `_resolve_log_level` helper (pure) and `caplog`;
`print` output with `capsys`. Note: existing orchestrator `capsys` tests cover
only `_print_summary_block` (`tests/test_orchestrator.py:356`) — there are **no**
current assertions on PriceData / stage summaries / N/A lines, so the
`print`→`info` move breaks nothing; **new** tests are required.

1. **Level resolution** (pure helper, no global state): `--debug`→DEBUG;
   `--info`→INFO; neither→WARNING; `--debug` beats `--info`;
   `TASSALL_DEBUG` (truthy) → DEBUG even with no flags; `TASSALL_DEBUG` **with**
   `--info` still → DEBUG; `TASSALL_DEBUG=0` / empty → not DEBUG.
2. **Demotions** (`caplog`): `processing ticker`, both startup-plumbing lines,
   and the `[MODEL] PriceData` content emit at **DEBUG** (absent at INFO).
3. **market_data `--info` set** (`caplog`): `fetching N tickers`, fetcher cache
   lines, `windowing` emit at **INFO**.
4. **Per-layer summaries** (`caplog`), incl. the **buy-and-hold "N/A"** variants,
   emit at **INFO** and are **absent from `capsys`**.
5. **Heartbeat** (`capsys`): `[n/total] MODEL` per model at every tier; uses
   `config.name` for an encoded `file.ini:SECTION` target (never the token);
   correct counter width; **no** heartbeat on a `load()` failure.
6. **Run Summary** still printed (`capsys`) at every tier, including quiet.
7. **Warnings & failures visible at all three tiers**: a data-gap `warning` and a
   failing model's `ERROR` one-liner + failed summary row appear even at quiet;
   the **traceback** appears only at `--debug`.
8. **Quiet is quiet** — assert the *resolved level* is WARNING (via the helper)
   and/or the actual CLI stdout, **not** `caplog`-captured-no-INFO (tautological,
   since the fixture filters by level).
9. Level-resolution tests use the **pure helper**, not repeated `main()` calls,
   to avoid root-logger order dependence (`tests/presentation/test_cli_sweep.py`
   already calls `main()` repeatedly).

## 7. Docs to update (same session)

- `docs/USAGE.md` — the `--info` / `--debug` tiers and the quiet default.
- `docs/ARCHITECTURE.md` — the CLI-flags list (`:338`) currently names `--debug`
  but not `--info`.
- `docs/layers/market-data.md` — authoritative for market-data behavior; update
  its INFO/DEBUG narrative to match §2.4.
- `docs/layers/presentation.md` — the two-channel rule (print = product, logging
  = diagnostics) and where level config lives (`cli.py`).
- `docs/DECISIONS.md` — addendum: 3-tier logging policy, `--info` over
  `--verbose`, print-vs-log rule; **reconcile** the older rationale at `:755`
  that characterizes `print()` as permanent production/test noise.
