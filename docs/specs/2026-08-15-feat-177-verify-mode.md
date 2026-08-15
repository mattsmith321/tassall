# Per-model `--verify` mode with a `verify:` INI baseline field (#177)

**Type:** feat - a per-model result baseline pinned in the INI plus a `--verify` run mode that re-checks it against live data.
**Files:** `src/tassall/contracts.py`, `src/tassall/model_store/model_store.py`, `src/tassall/orchestrator.py`, `src/tassall/presentation/cli.py`, `docs/MODEL-CONFIG.md`, `docs/USAGE.md`, `docs/layers/*.md` (loader + presentation/orchestration), plus tests.
**Branch:** feat/verify-mode  (this PR closes #177)
**Status:** draft v1 (pre-Codex-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

Nothing today catches a whole-model regression. Unit tests check layers in
isolation; the single analytics golden verifies analytics math from a fixed
return series, not a live end-to-end run. So a refactor (for example #172) can
silently shift a model's final balance or CAGR with the whole suite green.

Deliver a low-friction, model-level way to pin a model's expected end-to-end
results and re-check them on demand against live data:

- A per-model INI metadata field `verify:` holding a copy-pasteable slice of the
  run-summary row.
- A `--verify` CLI mode that, for each targeted model with a baseline, runs it at
  the pinned window and initial balance, compares the resulting metrics to the
  pinned values, prints a compact pass/fail table, and exits non-zero on any
  mismatch.

The baseline lives in the INI (one place to review when something breaks).
Blessing a baseline is: run, copy the columns, paste. Re-blessing is editing the
line by hand. There is no capture tooling.

## Scope

**In:**
- A `verify:` INI metadata field, surfaced raw on `Model`.
- A `--verify` run mode (new CLI flag + orchestrator entry + compare + table +
  exit code).
- Docs: `MODEL-CONFIG.md` field row, `USAGE.md` mode section, touched layer docs.

**Out (deferred / non-goals):**
- CI integration (manual trigger with live data only).
- A `--bless` / capture command.
- A separate baseline file (baseline lives in the INI).
- Frozen / hermetic data snapshots.
- Multiple baselines per model (single `verify:`; cross-source PV verification is
  handled by a separate `configs/pv.ini`, out of scope here).
- Pinning the full permutation space (the baseline set is curated: base models,
  `-Best`, a few representative variants).

## Design

### The `verify:` field

Nine comma-separated fields, in this exact order, a direct contiguous slice
(columns 5-13) of the run-summary CSV:

```
verify: start, end, initial, final, CAGR, MaxDD, Sortino, UPI, source
```

Example:

```
verify: 1970-01-01,2026-07-31,1000,2152909,0.1453,-0.2124,1.4243,2.4205,TIINGO
```

Mapping to the emitter header in `orchestrator.py` (`_SUMMARY_HEADER`):

| # | Field | Summary column | Format the emitter uses |
|---|-------|----------------|--------------------------|
| 1 | start   | Start Date       | date string (see decoration note) |
| 2 | end     | End Date         | date string (see decoration note) |
| 3 | initial | Initial Balance  | `.0f` |
| 4 | final   | Final Balance    | `.0f` |
| 5 | CAGR    | CAGR             | `.4f` |
| 6 | MaxDD   | Max. Drawdown    | `.4f` |
| 7 | Sortino | Sortino Ratio    | `.4f` |
| 8 | UPI     | UPI              | `.4f` |
| 9 | source  | Data Source      | verbatim string |

So blessing = run the model, copy those nine columns from the printed Run
Summary row, paste after `verify:`.

### Storage and parsing (parse-in-verify-mode)

- `Model` gains `verify: str = ""` (raw string, mirroring `notes`/`link`).
  Populated in `ModelStore` hydration via `raw.get("verify", "").strip()`. The
  loader stores it verbatim and **ignores it for a normal backtest** — a normal
  `tassall TDM` run is completely unaffected by the presence, absence, or
  malformedness of a `verify:` line.
- Parsing into a typed baseline happens **only in verify mode**, when the field
  is actually consumed. A typo in a pin therefore surfaces exactly when you
  `--verify`, not on ordinary runs.

Parsing rules (all violations are hard errors in verify mode, each naming the
canonical nine-field order):

- Exactly nine comma-separated fields. Any other count is a hard error. Only the
  trimmed nine-field slice is accepted; the full ~21-column row is **not**
  accepted.
- Each field is stripped before parsing (whitespace-tolerant, so
  `1000, 2026-07-31` works).
- `start` / `end` must be plain ISO dates. An asterisk (effective-window
  shortfall decoration) in a pinned date is an unclean field -> hard error.
- `initial` / `final` must parse as numbers; `CAGR` / `MaxDD` / `Sortino` / `UPI`
  must parse as floats.
- `source` is a bare data-source key string.

### Comparison (exact rounded match on every field)

The compare operates purely on the already-built `RunSummaryRecord` plus the
parsed baseline — no recomputation. For each field, format the record's value to
the **same displayed precision the emitter uses** and require exact equality:

- `initial`, `final`: `format(value, ".0f")` (whole dollars).
- `CAGR`, `MaxDD`, `Sortino`, `UPI`: `format(value, ".4f")`.
- `source`: assert-only. Compare `record.data_source` to the pinned `source`
  string. A different resolved source is a **fail**, never a silent re-fetch.
- `start`, `end`: string-equality against the record's emitted (possibly
  asterisk-decorated) date string. Because pinned dates are always clean, a run
  that emits a decorated date (a new coverage shortfall appeared) will not match
  and correctly fails.

No epsilon, no relative tolerance, no last-dollar slack. A moved dollar is a
deliberate re-bless, not a tolerated drift.

### Override threading (reuse the existing `--set` seam)

The pinned `start` / `end` / `initial` reuse the existing override path with no
new mechanism. `--set start_date=`, `--set end_date=`, and `--set start_balance=`
already thread through `RunSpec.overrides` -> `_apply_overrides`. Verify mode
auto-generates those three overrides per model from its baseline line, exactly as
if the user had typed them. This is how the pinned window overrides the INI dates
**and** any app-config `end_date`, through the same seam and precedence `--set`
uses.

- `start` -> `start_date` override
- `end` -> `end_date` override
- `initial` -> `start_balance` override

`source` is **not** injected as an override (it is assert-only). The model
resolves its own source as configured; the baseline `source` is checked against
what the run resolved.

### Ownership and control flow

The compare is post-run **reporting**, living beside `_print_summary_block` in
`orchestrator.py` (the same reporting seam that renders the summary). It is
**not** in Analytics, which computes metrics and knows nothing about baselines.

New thin orchestrator entry `Orchestrator.run_verify(...)`:

1. Resolve targets (already done by the CLI; `run_verify` receives the resolved
   targets / specs like `run_batch` does).
2. Peek-load each target to read its `Model.verify` field.
3. Partition: targets **with** a baseline vs targets **without**.
   - Named target without a baseline -> a visible note ("no verify: line,
     nothing to check"), not a silent skip.
   - Unnamed target (from `--all` / filename expansion) without a baseline ->
     silent skip.
4. For each target with a baseline, parse it (hard error on malformed) and build
   a pinned `RunSpec` (start_date / end_date / start_balance overrides).
5. Run the pinned specs via the unchanged `run_batch`.
6. Compare each returned `RunSummaryRecord` to its baseline; collect per-model
   pass/fail plus per-field diffs on mismatch.
7. Return a verify result the CLI renders.

`main()`'s `--verify` branch calls `run_verify`, prints the compact table, and
`sys.exit(1)` on any mismatch. This is a **new exit-code path** — `main()`
currently never sets a non-zero exit.

### Output (compact pass/fail, diff-on-mismatch)

In verify mode the normal Run Summary block is **replaced** by a Verify block.
The models still run normally, so `--excel-results` / `--excel-dump` /
`--excel-summary` continue to function if passed; only the console tail changes.

- One row per verified model: `PASS` or `FAIL`.
- On `FAIL`, the diverging fields are shown inline as `field: expected -> actual`
  (only the fields that differ; passing fields are not listed).
- Footer tally: `N passed, M failed`, or `nothing to verify` when no targeted
  model had a baseline.
- Per-target "no verify: line" notes for explicitly-named targets that lacked
  one are printed alongside.

### Exit codes

- Any metric / source / date mismatch -> exit `1`.
- A malformed `verify:` line on a targeted model -> hard error (non-zero).
- "Nothing to verify" (no targeted model has a baseline) -> exit `0` with the
  `nothing to verify` note. An empty check is not a failure.
- All verified models pass -> exit `0`.

### Supersession

This supersedes the retired per-model result-block convention (hand-maintained
pasted result tables for eyeballing only). No `docs/DECISIONS.md` entry is being
silently edited; add a new dated addendum on close recording the `verify:`
machine-checked baseline convention.

## Implementation

Single tier (no staged rollout):

1. **Contract** - add `Model.verify: str = ""` in `contracts.py`, documented as
   raw metadata with no backtest effect.
2. **Loader** - populate `verify` from `raw.get("verify", "").strip()` in
   `ModelStore` hydration, alongside `notes`. No parsing at load.
3. **Verify baseline parse + compare** - a small, self-contained unit
   (functions or a tiny helper) beside `_print_summary_block` in
   `orchestrator.py`: `parse_verify_baseline(str) -> VerifyBaseline` and
   `compare_baseline(record, baseline) -> VerifyResult` (pass flag + per-field
   diffs). Keep both under the xenon complexity budget.
4. **Orchestrator entry** - `run_verify(...)`: peek-load, partition, pin specs,
   `run_batch`, compare, return results.
5. **CLI** - add `--verify` flag; a `--verify` branch in `main()` that calls
   `run_verify`, renders the compact table, and sets the exit code.
6. **Docs** - `MODEL-CONFIG.md` metadata-field row; `USAGE.md` verify-mode
   section; touched layer docs (loader doc for the new field, the
   presentation/orchestration doc for the verify block + compare).

## Tests

Per `docs/AGENTS.md` Testing Conventions. Cover:

**Parsing (verify-mode only):**
- A well-formed nine-field line parses to the expected typed baseline.
- Whitespace after commas is tolerated.
- Wrong field count (8, 10, full-row paste) -> hard error naming the canonical
  order.
- Non-ISO / asterisk-decorated date -> hard error.
- Non-numeric `initial` / `final` / ratio field -> hard error.
- A malformed `verify:` line does **not** affect a normal (non-verify) load/run.

**Comparison:**
- Exact rounded match passes when the run reproduces the pinned rounded values.
- A one-dollar final-balance difference -> FAIL (no slack).
- A 4th-dp ratio difference -> FAIL.
- `source` mismatch -> FAIL (assert-only; not re-fetched).
- Emitted asterisk-decorated date vs clean pinned date -> FAIL.
- Diff output lists only the diverging fields as `expected -> actual`.

**Mode / control flow (CLI or orchestrator level):**
- Override threading: verify mode runs at the pinned start/end/initial, and the
  pinned window overrides an INI date and an app-config `end_date`.
- Model without a `verify:` line: silently skipped under `--all`; visibly noted
  when explicitly named.
- Exit code: `0` when all pass, `0` with note when nothing to verify, `1` on any
  mismatch.

**Acceptance:** full suite green; a real `tassall <model> --verify` run against
live data shows a PASS for a correctly-blessed baseline and a FAIL (with diff and
non-zero exit) for a deliberately-wrong one.

## Constraints

- Full test suite green.
- The CI gate set passes locally before push (per `docs/AGENTS.md` /
  `ci-precheck`), including the **xenon complexity gate** (max-absolute B,
  cyclomatic complexity <= 10). The parse/compare/run_verify functions must stay
  within budget - decompose rather than growing one large function.
- Layer boundaries respected: the compare is reporting (orchestrator seam beside
  `_print_summary_block`), never Analytics. Pinned overrides use the existing
  `RunSpec.overrides` / `_apply_overrides` path - no new override mechanism, no
  reaching across layers.
- `validate_frequency_compatibility` and the existing run flow are unchanged;
  verify mode routes through the unchanged `run_batch`.
- No em-dashes in prose, logs, or output (house style).

## Docs

- `docs/MODEL-CONFIG.md` - add the `verify` row to the metadata-field table,
  documenting the nine-field order, that it is ignored for a normal backtest, and
  that it is consumed only by `--verify`.
- `docs/USAGE.md` - add a `--verify` mode section: what it does, the blessing
  workflow (run / copy / paste), no-baseline behavior, and exit codes.
- Touched layer docs (`docs/layers/*.md`): the loader doc for the new stored
  field; the presentation/orchestration doc for the verify block and compare.
- `docs/DECISIONS.md` - new dated addendum recording the `verify:` machine-checked
  baseline convention and that it supersedes the retired result-block convention.

## Files

- `src/tassall/contracts.py` - `Model.verify` field.
- `src/tassall/model_store/model_store.py` - hydrate `verify` (raw).
- `src/tassall/orchestrator.py` - `parse_verify_baseline`, `compare_baseline`,
  `run_verify`, verify block renderer beside `_print_summary_block`.
- `src/tassall/presentation/cli.py` - `--verify` flag + `main()` branch + exit
  code.
- `docs/MODEL-CONFIG.md`, `docs/USAGE.md`, `docs/layers/*.md`, `docs/DECISIONS.md`.
- Tests under the matching `tests/` paths.

## Deferred

- CI integration.
- `--bless` / capture tooling.
- Separate baseline file.
- Frozen / hermetic data snapshots.
- Multiple baselines per model (and the multi-line INI syntax that would need).
- Pinning the full permutation space.
