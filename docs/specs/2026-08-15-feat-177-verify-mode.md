# Per-model `--verify` mode with a `verify:` INI baseline field (#177)

**Type:** feat - a per-model result baseline pinned in the INI plus a `--verify` run mode that re-checks it against live data.
**Files:** `src/tassall/contracts.py`, `src/tassall/model_store/model_store.py`, `src/tassall/orchestrator.py`, `src/tassall/presentation/cli.py`, `docs/MODEL-CONFIG.md`, `docs/USAGE.md`, `docs/layers/model-store.md`, `docs/layers/presentation.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, plus tests.
**Branch:** feat/verify-mode  (this PR closes #177)
**Status:** GO v4 (approved for implementation)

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
- Docs: `MODEL-CONFIG.md` field row, `USAGE.md` mode section, touched layer/arch
  docs, a `DECISIONS.md` addendum.

**Out (deferred / non-goals):**
- CI integration (manual trigger with live data only).
- A `--bless` / capture command.
- A separate baseline file (baseline lives in the INI).
- Frozen / hermetic data snapshots.
- Multiple baselines per model (single `verify:`; cross-source PV verification is
  handled by a separate `configs/pv.ini`, out of scope here).
- Pinning the full permutation space (the baseline set is curated: base models,
  `-Best`, a few representative variants).
- Any interaction with `--set` / `--sweep` / `--dry-run` beyond rejecting them
  (see Design).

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

Mapping to the emitter header in `orchestrator.py` (`_SUMMARY_HEADER`), verified
against the current code (Codex review #1, confirmation 9):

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
  loader stores it as a trimmed, unparsed raw string and **ignores it for a
  normal backtest** - a normal
  `tassall TDM` run is completely unaffected by the presence, absence, or
  malformedness of a `verify:` line (Codex review #1, confirmation 12).
- Parsing into a typed baseline happens **only in verify mode**, in the up-front
  parse/partition pass (see control flow). A typo in a pin therefore surfaces
  only when you `--verify`.

Parsing rules (all violations are hard errors, each naming the canonical
nine-field order):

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
`VerifyBaseline` (typed values parsed from the line) - no recomputation.

**Normalization rule (both sides through the shared formatter).** `VerifyBaseline`
holds typed values (dates, floats, a source string); the record holds bare floats
for the metrics and pre-formatted strings for the dates/source. To compare
coherently and prevent the comparator and emitter from drifting, **both** the
baseline and the record are reduced to the same nine canonical display strings
via a **single shared per-field formatter**, and equality is plain string
equality. That formatter is the one source of truth for the field formats and is
also used by `_print_summary_block`. This means accepted-but-non-canonical inputs
such as `1000.0`, `1e3`, or an over-precise ratio all normalize to the same
canonical string before comparison, so they compare equal to a matching run.

Per field:

- `initial`, `final`: `.0f` (whole dollars) applied to both the baseline float
  and the record float.
- `CAGR`, `MaxDD`, `Sortino`, `UPI`: `.4f` applied to both.
- `source`: assert-only, compared as strings. The record side is
  `record.data_source` (populated from the resolved `config.source` - Codex
  review #1, confirmation 12); the baseline side is the pinned `source` string.
  A different resolved source is a **fail**, never a silent re-fetch; the
  baseline source is never a fetch input.
- `start`, `end`: string equality. The baseline typed date renders as plain ISO
  (`date.isoformat()`); the record contributes its already-emitted date string,
  which may carry the asterisk shortfall decoration. Because pinned dates are
  always clean ISO, a run that emits a decorated date (a new model-level
  effective-window shortfall appeared) will not match and correctly fails (Codex
  review #1, confirmation 11: only model-level shortfalls decorate; ordinary
  per-asset coverage warnings do not).

No epsilon, no relative tolerance, no last-dollar slack. A moved dollar is a
deliberate re-bless, not a tolerated drift.

**Failed-run records are a FAIL.** `run_batch` catches every per-run exception
and returns a `RunSummaryRecord` with `failed=True` rather than raising. The
comparator must treat such a record as a verification **FAIL** that surfaces the
underlying `error_msg` (not nine misleading field diffs against empty failure
fields) and contributes to the non-zero exit.

### Override threading (reuse the existing `--set` seam)

The pinned `start` / `end` / `initial` reuse the existing override path with no
new mechanism (Codex review #1, confirmation 10). `--set start_date=`,
`--set end_date=`, and `--set start_balance=` already thread through
`RunSpec.overrides` -> `_apply_overrides`. Verify mode auto-generates those three
overrides per model from its baseline line.

- `start` -> `start_date` override
- `end` -> `end_date` override
- `initial` -> `start_balance` override

These typed post-load overrides replace the loaded INI `start_date` / `end_date`
/ `start_balance` values, and for `end_date` they also replace the ModelStore's
`date.today()` fallback used when the INI omits `end_date`. **There is no
app-config end date** - `AppConfig` (contracts.py) carries paths, cache, and
logging only; the store's `self._today` (`date.today()`) is the sole dynamic
end-date fallback, and the pinned end overrides it.

`source` is **not** injected as an override (it is assert-only). The model
resolves its own source from the config hierarchy as configured; the baseline
`source` is checked against what the run resolved.

### Flag interaction: `--verify` rejects `--set`, `--sweep`, and `--dry-run`

In verify mode the run parameters come solely from the baseline (the three
pinned fields) plus the config-hierarchy source. Nothing on the command line is
allowed to perturb them:

- `--verify` with `--set` -> hard CLI error. A user `--set source=` is consumed
  at load time and would change the source the run actually uses, defeating the
  source assert; a user `--set start_date=` etc. would collide with the pinned
  window. All `--set` is rejected, not merged.
- `--verify` with `--sweep` -> hard CLI error. A sweep produces many variants,
  which is meaningless against a single pinned baseline per model.
- `--verify` with `--dry-run` -> hard CLI error. The existing `--dry-run` path
  returns before the orchestrator is built and has no verify-mode meaning; rather
  than define a second control-flow path, the combination is rejected. (There is
  no need to preview a verify run - `verify:` lives on a curated handful of final
  models, not the whole permutation space.)
- Compatible flags: `--all`, `--with-excluded`, `--excel-results` /
  `--excel-dump` / `--excel-summary`, logging flags.

The rejection is an argparse-level usage error (clean message via
`parser.error`, exit code 2), checked before any model loads.

### Ownership and control flow

Provenance (explicitly-named vs expanded target) and note rendering are **owned
by the CLI**, which already distinguishes the target forms during resolution
(`_resolve_targets` / `_build_run_specs` know whether a section came from a bare
name / `file.ini:SECTION` explicit target, a whole-file `file.ini` expansion, or
`--all`). `RunSpec` is **not** given a provenance field. The verify flow in the
CLI:

1. Resolve targets (existing plumbing), retaining per-target provenance
   (explicit vs expanded).
2. Peek-load each target via the ModelStore to read its `Model.verify` field.
3. Up-front parse/partition pass:
   - **Malformed baseline on any targeted model** -> abort the entire verify run
     before executing any model, with a clean parser-style message naming the
     model and the parse problem; non-zero exit. (Fail-fast: a broken baseline
     means the verify set cannot be trusted; fix it first.)
   - **Has a valid baseline** -> parse it and build a pinned `RunSpec`
     (start_date / end_date / start_balance overrides).
   - **Named target without a baseline** -> a visible note ("no verify: line,
     nothing to check"), rendered by the CLI.
   - **Expanded target (from `--all` / whole-file) without a baseline** ->
     silent skip.
4. Call the orchestrator entry with the partitioned baseline-bearing specs plus
   their parsed baselines.

New thin orchestrator entry `Orchestrator.run_verify(...)`:

- Receives the already-built pinned `RunSpec`s paired with their parsed
  baselines. It does **not** need provenance (the CLI already handled notes).
- Runs the pinned specs via the unchanged `run_batch`.
- Compares each returned `RunSummaryRecord` (including `failed=True` records) to
  its baseline; returns a list of `VerifyResult` (per-model pass flag + per-field
  diffs / error).

The compare functions live in `orchestrator.py`, beside `_print_summary_block`
(the reporting seam that renders the summary) - **not** in Analytics, which
computes metrics and knows nothing about baselines (Codex review #1,
confirmation 13).

`main()`'s `--verify` branch calls the CLI verify flow, prints the compact
table, and sets the exit code. Exit `1` on any mismatch or failed run is a **new
exit-code path** - `main()` currently never sets a non-zero exit.

### Typed objects (dataclasses in contracts.py)

Per the repo guardrail that ALL dataclasses live in `src/tassall/contracts.py`,
two new dataclasses are defined there (not in `orchestrator.py`, which holds only
the parse/compare functions):

- `VerifyBaseline` - the nine parsed, typed baseline fields.
- `VerifyResult` - one model's verify outcome: model name, pass flag, the
  per-field diffs on mismatch (`field: expected -> actual`), and any retained
  failure error.

### Output (compact pass/fail, diff-on-mismatch)

In verify mode the normal Run Summary block is **replaced** by a Verify block.
The models still run normally, so `--excel-results` / `--excel-dump` /
`--excel-summary` continue to function if passed; only the console tail changes.

- One row per verified model: `PASS` or `FAIL`.
- On `FAIL`, the diverging fields are shown inline as `field: expected -> actual`
  (only the fields that differ). A failed run shows its retained error instead of
  field diffs.
- Footer tally: `N passed, M failed`, or `nothing to verify` when no targeted
  model had a baseline.
- Per-target "no verify: line" notes for explicitly-named targets that lacked one
  are printed alongside.

### Exit codes

- Any metric / source / date mismatch, or a failed run -> exit `1`.
- Malformed `verify:` line on a targeted model -> abort with clean message,
  non-zero exit.
- `--verify` with `--set`, `--sweep`, or `--dry-run` -> usage error, exit `2`
  (argparse).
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

1. **Contract** - add `Model.verify: str = ""`, plus `VerifyBaseline` and
   `VerifyResult` dataclasses, in `contracts.py`.
2. **Loader** - populate `verify` from `raw.get("verify", "").strip()` in
   `ModelStore` hydration, alongside `notes`. No parsing at load.
3. **Shared formatter** - extract the per-field summary formatting into one
   helper used by both `_print_summary_block` and the comparator.
4. **Verify baseline parse + compare** - self-contained functions beside
   `_print_summary_block` in `orchestrator.py`:
   `parse_verify_baseline(str) -> VerifyBaseline` and
   `compare_baseline(record, baseline) -> VerifyResult` (handles the
   `failed=True` record case). Keep each under the xenon budget.
5. **Orchestrator entry** - `run_verify(...)`: run the pinned specs via
   `run_batch`, compare, return `list[VerifyResult]`.
6. **CLI** - add `--verify` flag; reject `--set` / `--sweep` / `--dry-run` in
   verify mode; the
   verify flow (resolve + provenance + peek-load + partition + notes), call
   `run_verify`, render the compact table, set the exit code.
7. **Docs** - see Docs section.

## Tests

Per `docs/AGENTS.md` Testing Conventions. Cover:

**Parsing (verify-mode only):**
- A well-formed nine-field line parses to the expected `VerifyBaseline`.
- Whitespace after commas is tolerated.
- Wrong field count (8, 10, full-row paste) -> hard error naming the canonical
  order.
- Non-ISO / asterisk-decorated date -> hard error.
- Non-numeric `initial` / `final` / ratio field -> hard error.
- A malformed `verify:` line does **not** affect a normal (non-verify) load/run.

**Comparison:**
- Exact rounded match passes when the run reproduces the pinned rounded values.
- Normalization: non-canonical accepted inputs (`initial` given as `1000.0` or
  `1e3`, an over-precise ratio) normalize to the same canonical string and PASS
  against a matching run (both sides go through the shared formatter).
- A one-dollar final-balance difference -> FAIL (no slack).
- A 4th-dp ratio difference -> FAIL.
- `source` mismatch -> FAIL (assert-only; not re-fetched).
- Emitted asterisk-decorated date vs clean pinned date -> FAIL.
- A `failed=True` record -> FAIL that surfaces the error, not field diffs.
- Diff output lists only the diverging fields as `expected -> actual`.

**Round-trip (drift guard):**
- Render a real successful `_print_summary_block` row, take actual columns 5-13,
  parse that slice, and compare it against the same record -> PASS. This locks
  the emitter and the parser/comparator to the shared formatter so they cannot
  drift.

**Mode / control flow (CLI or orchestrator level):**
- Override threading: verify mode runs at the pinned start/end/initial; the
  pinned end overrides both an INI `end_date` and the `date.today()` fallback
  (INI omitting `end_date`).
- Provenance / notes across all target forms: explicitly-named model without a
  baseline -> visible note; model reached via `--all` / whole-file expansion
  without a baseline -> silent skip; explicitly-named `file.ini:SECTION`
  behaves as explicit.
- Mixed positional targets in one invocation (an explicit model plus a whole-file
  expansion) -> provenance is retained per resolved section, not inferred
  globally: the explicit model without a baseline still gets a visible note while
  the expanded no-baseline sections are silently skipped.
- Malformed baseline on a targeted model aborts the whole run before executing,
  with a clean message and non-zero exit (one bad target blocks the run).
- Failed run (fetch or execution failure) -> FAIL and exit 1.
- `--verify --set ...`, `--verify --sweep ...`, and `--verify --dry-run` ->
  usage error (exit 2), and each asserts no model was loaded (the rejection
  happens before any load, per the spec).
- Exit code: `0` when all pass, `0` with note when nothing to verify, `1` on any
  mismatch or failed run.

**Acceptance:** full suite green; a real `tassall <model> --verify` run against
live data shows a PASS for a correctly-blessed baseline and a FAIL (with diff and
non-zero exit) for a deliberately-wrong one.

## Constraints

- Full test suite green.
- The CI gate set passes locally before push (per `docs/AGENTS.md` /
  `ci-precheck`), including the **xenon complexity gate** (max-absolute B,
  cyclomatic complexity <= 10). The parse / compare / run_verify / CLI-verify
  functions must stay within budget - decompose (separate the provenance,
  partition, and failure cases) rather than growing one large function.
- Layer boundaries respected: the compare is reporting (orchestrator seam beside
  `_print_summary_block`), never Analytics. Pinned overrides use the existing
  `RunSpec.overrides` / `_apply_overrides` path - no new override mechanism.
- All new dataclasses (`VerifyBaseline`, `VerifyResult`) live in `contracts.py`;
  `orchestrator.py` holds only functions.
- `validate_frequency_compatibility` and the existing run flow are unchanged;
  verify mode routes through the unchanged `run_batch`.
- No em-dashes in prose, logs, or output (house style).

## Docs

- `docs/MODEL-CONFIG.md` - add the `verify` row to the metadata-field table,
  documenting the nine-field order, that it is ignored for a normal backtest, and
  that it is consumed only by `--verify`.
- `docs/USAGE.md` - add a `--verify` mode section: what it does, the blessing
  workflow (run / copy / paste), the `--set` / `--sweep` / `--dry-run`
  rejection, no-baseline behavior, and exit codes.
- `docs/layers/model-store.md` - the new stored `verify` field (raw, ignored for
  backtest).
- `docs/layers/presentation.md` - the `--verify` flag, the Verify block, and the
  shared summary formatter.
- `docs/ARCHITECTURE.md` - the orchestration/CLI sections: `run_verify` and the
  verify control flow (there is no `docs/layers/` orchestration doc).
- `docs/DECISIONS.md` - new dated addendum recording the `verify:` machine-checked
  baseline convention and that it supersedes the retired result-block convention.

## Files

- `src/tassall/contracts.py` - `Model.verify`, `VerifyBaseline`, `VerifyResult`.
- `src/tassall/model_store/model_store.py` - hydrate `verify` (raw).
- `src/tassall/orchestrator.py` - shared formatter, `parse_verify_baseline`,
  `compare_baseline`, `run_verify`, verify block renderer beside
  `_print_summary_block`.
- `src/tassall/presentation/cli.py` - `--verify` flag, `--set`/`--sweep`/
  `--dry-run` rejection, verify flow (provenance + partition + notes), exit code.
- `docs/MODEL-CONFIG.md`, `docs/USAGE.md`, `docs/layers/model-store.md`,
  `docs/layers/presentation.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`.
- Tests under the matching `tests/` paths.

## Deferred

- CI integration.
- `--bless` / capture tooling.
- Separate baseline file.
- Frozen / hermetic data snapshots.
- Multiple baselines per model (and the multi-line INI syntax that would need).
- Pinning the full permutation space.
- Any `--set` / `--sweep` / `--dry-run` merge or preview semantics beyond
  rejection.
