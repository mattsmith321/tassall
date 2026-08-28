# TASSALL Utilities

Repository helpers that are intentionally separate from the TASSALL runtime
live here. They use the Python standard library unless their own documentation
says otherwise, and are not installed as part of the `tassall` package.

## Synchronize `assets.ini`

`sync_assets.py` scans model INI files below `configs/`, excluding
`configs/backfills.ini`, `configs/riskfree.ini`, and the target `assets.ini`.
It finds de-duplicated ordinary security symbols used as the primary ticker
in model ticker fields, then compares them with the sections in
`configs/assets.ini`. Inline backfill components are not inventoried.

The default is a read-only dry run:

```powershell
python utilities/sync_assets.py
```

Review the list, then explicitly update the file:

```powershell
python utilities/sync_assets.py --write
```

The report contains three compact, alphabetized inventories: tickers missing
from `assets.ini`, tickers found only in `assets.ini`, and tracked tickers that
are used by model configs. Each inventory is printed on one space-separated
line.

New sections are minimal and all asset sections are kept alphabetically sorted:

```ini
[AGG]
ticker: AGG
```

### What counts as ordinary

A candidate must use conventional ticker syntax and occur with the public
`YF`/`TIINGO` source after model defaults are resolved.
A bare ticker that resolves no non-empty source from any config tier is a hard
error rather than silently assuming `YF`.
The utility excludes local/user-source-only symbols, FRED series, cash
placeholders, index syntax such as `^NDX`, and futures syntax such as `GC=F`.
This intentionally conservative definition can be widened incrementally.

### Tests

Utility tests are separate from the core suite:

```powershell
python -m pytest utilities/tests -v
```

The accepted design is recorded in
`utilities/specs/2026-07-17-mod-sync-assets.md`.
