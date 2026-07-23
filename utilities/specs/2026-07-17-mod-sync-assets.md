# Sync Assets Utility — Modification Spec

## Context

TASSALL model and support INI files reference security tickers in several
fields and in recursive backfill chains. `configs/assets.ini` is a
manually maintained collection of single-asset models and can fall behind the
tickers used elsewhere in `configs/`.

This utility is repository tooling, not part of the TASSALL runtime. Its code,
tests, specifications, and documentation therefore live under `utilities/`.

## Scope

### In scope

- Scan every model `*.ini` below `configs/`, including `configs/test/`, while
  excluding `configs/private/`, the target `assets.ini`, `backfills.ini`, and
  `riskfree.ini`.
- Read `tickers`, `possession_tickers`, `offensive_tickers`,
  `defensive_tickers`, `risk_free_ticker`, and `benchmark_ticker` values.
- Read the primary component of each configured ticker token; backfill tails
  are not separate asset inventory entries.
- Compare tickers by normalized bare symbol, case-insensitively.
- Limit candidates to ordinary securities:
  - the symbol matches `[A-Z][A-Z0-9.-]*`;
  - it is not a synthetic placeholder (`CASHX` or `RISKFREE`); and
  - it occurs with no source constraint (backfill registry) or with the public
    `YF`/`TIINGO` source after model defaults are resolved.
- Report missing asset sections without changing files by default.
- Add missing sections only with explicit `--write`.
- Keep all non-DEFAULT asset sections alphabetically ordered.
- Preserve the existing DEFAULT/header content and existing section bodies.
- Remain idempotent.

### Out of scope

- Reading `configs/private/`.
- Adding local/private-source-only symbols (`PV`, `LZP`, or other sources),
  FRED series, synthetic placeholders, indices such as `^NDX`, or futures symbols
  such as `GC=F`.
- Choosing or writing explicit source prefixes into new asset entries.
- Modifying TASSALL code under `src/` or its model-loading behavior.
- Installing another package or command-line tool.

## Behavior

The utility is invoked from the repository root:

```powershell
python utilities/sync_assets.py
python utilities/sync_assets.py --write
```

New entries have the minimal existing shape:

```ini
[TICKER]
tickers: TICKER
```

The dry run prints the scan scope, ordinary ticker count, existing asset count,
and alphabetized missing list. `--write` prints the number of entries written.
Malformed INI data or ticker tokens fail with a clear error and a nonzero exit
status; the target file is not partially updated.

## Test Coverage / Acceptance Criteria

- Scan includes standard, test, and defaults files.
- Scan excludes private files, the target assets file, `backfills.ini`, and
  `riskfree.ini`.
- All supported ticker fields are read; inline backfill components are not
  inventoried separately.
- Effective per-file/per-section source defaults are honored.
- Public ordinary symbols, including `CASH`, are included; local-only, FRED,
  `CASHX`/`RISKFREE`, index, and futures symbols are excluded.
- Existing comparison is case-insensitive and deduplicated.
- Dry run does not modify `assets.ini`.
- Write mode inserts minimal sections in alphabetical order while preserving
  header/default content and existing section bodies.
- A second write is a no-op.
- The focused utility tests and the full TASSALL test suite pass.
- A real dry run against the repository configs completes successfully.

## Explicitly Deferred

- Configurable source allow/deny lists.
- Source-aware asset identities or explicit source selection for generated
  entries.
- Inclusion of special/local tickers on a case-by-case basis.
- Packaging the utility as a console entry point.
