# TASSALL Utilities

Repository helpers that are intentionally separate from the TASSALL runtime
live here. They use the Python standard library unless their own documentation
says otherwise, and are not installed as part of the `tassall` package.

## Synchronize `assets.ini`

`sync_assets.py` scans INI files below `configs/`, excluding
`configs/private/` and the target `assets.ini`. It finds de-duplicated ordinary
security symbols used by model ticker fields and backfill chains, then reports
which symbols do not have sections in `configs/reference/assets.ini`.

The default is a read-only dry run:

```powershell
python utilities/sync_assets.py
```

Review the list, then explicitly update the file:

```powershell
python utilities/sync_assets.py --write
```

New sections are minimal and all asset sections are kept alphabetically sorted:

```ini
[AGG]
tickers: AGG
```

### What counts as ordinary

A candidate must use conventional ticker syntax and occur with either no source
constraint (as in the backfill registry) or the public `YF`/`TIINGO` source.
The utility excludes local/private-source-only symbols, FRED series, cash
placeholders, index syntax such as `^NDX`, and futures syntax such as `GC=F`.
This intentionally conservative definition can be widened incrementally.

### Tests

Utility tests are separate from the core suite:

```powershell
python -m pytest utilities/tests -v
```

The accepted design is recorded in
`utilities/specs/2026-07-17_SYNC_ASSETS_MODIFICATION.md`.
