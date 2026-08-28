# Kickoff: SAVINGS Cash-Like Asset (FDIC national savings rate)

Issue: #12 (first slice — SAVINGS only). CHECKING, CD, `CASH`=0%, `MMKT`, and
the source-agnostic risk-free indirection are **deferred** to a separate issue.
Related tracked issues: **#70** (private-asset relocation), **#71** (cache
relocation) — both independent of this work.

Label: `feat`. Suggested branch: `feat/savings-asset`.

**Revision 4 — simplified.** Revs 1-3 chased a live-FRED backfill chain
(`FRED|SNDR > CUSTOM|SAVINGS`) that dragged in a splice-overlap guard, a FRED APY
branch, and per-ticker FRED frequency work. Per owner direction, that was
over-built for a cash line that pays ~0%. **This revision drops live FRED
entirely**: SAVINGS is one committed static CSV of monthly returns, read by a
generic loader. No FRED runtime, no backfill chain, no splice, no overlap guard.
Refresh is a manual re-run of a one-time generator.

---

## Objective

Add a buy-and-hold `SAVINGS` model charting the growth of $1 parked in a
national-average bank savings account, to demonstrate the **opportunity cost** of
holding cash versus BIL / a real HYSA / 60-40 / Dual Momentum. The FDIC
national-average savings rate has paid almost nothing while T-bills paid several
percent; that gap is the lesson. Precision does not matter here.

---

## Design

One static, committed CSV of monthly returns, read by a generic custom-data
loader that cumulative-products returns into an `adj_close` index — exactly how
the PV/LZP sources already work, but CSV-format and tracked in the repo.

```ini
# configs/assets.ini
[SAVINGS]
strategy: ASSET
description: National-average bank savings account. Post-2009 from FDIC (SAVNRNJ
  then SNDR); pre-2009 is an editorial reconstruction, not authoritative FDIC data.
ticker: CUSTOM|SAVINGS
```

`CUSTOM|SAVINGS` → `custom_data/SAVINGS.csv`. No backfill chain, no `FRED`
runtime dependency for the model. The full history (editorial pre-2009 +
`SAVNRNJ` + `SNDR`-to-date) is baked into the CSV **as monthly returns** by a
one-time generator; refresh = re-run it.

### Why this is the right size

The entire prior blocker set — splice non-overlap, canonical month-end
normalization, per-ticker FRED frequency, the runtime overlap guard, the bridge
factor — existed *only* because SNDR was fetched live and stitched. Baking one
continuous series removes all of it: there is no join, so there is nothing to
mis-anchor.

---

## Files to create

### 1. `src/tassall/market_data/sources/custom_source.py`
`CustomSource(BaseSource)`, registry key **`CUSTOM`** — a tracked, first-class
loader for our own committed return series (non-proprietary). Closest template:
`sources/private/portfoliovisualizer_source.py` (monthly, adj_close-only, no
OHLCV, cumprod-of-returns).

- `api_key_required = False`
- `COLUMN_ORDER = ["ticker", "adj_close"]`
- Constructor: `def __init__(self, api_key=None, data_dir=Path("custom_data"))`.
- `_fetch_raw(ticker)`:
  1. Read `{data_dir}/{ticker}.csv` (header `date,return`; `return` = per-period
     simple return, decimal). Missing file → `FileNotFoundError` with a clear
     message (mirror the PV source text).
  2. Parse `date` → `DatetimeIndex` named `date`; coerce `return` numeric; sort
     ascending; reject duplicate dates and non-finite/NaN values.
  3. `adj_close = (1 + df["return"]).cumprod()` (starts at `1 + return[0]`,
     matching the PV/LZP convention).
  4. Return the DataFrame (`ticker` added by `_normalize`).
- **Frequency (monthly or daily):** infer from the median spacing of the date
  index — ~28-31 days → `"ME"`, ~1-3 days → `"D"`. Expose it via a
  `frequency_for(ticker)` override (see BaseSource change). SAVINGS is monthly →
  `"ME"`. Whether a CSV is monthly or daily is thus a property of the file, not a
  config knob.
- **Cache note:** CUSTOM files pass through the normal disk/session cache,
  identical to PV/LZP — hand-edits appear after cache expiry (12h) or
  `--force-refresh`. Document in the docstring.

### 2. `custom_data/SAVINGS.csv` (tracked, committed)
The static source of truth. `custom_data/` is a new tracked top-level root (never
gitignored), so SAVINGS runs on a clean checkout. Header `date,return`, monthly.
Generated once (see generator below). Data vintage: FRED pull 2026-07-22.

### 3. Tests (see below).

---

## Files to modify

### `src/tassall/market_data/sources/base_source.py`
Add a default hook: `def frequency_for(self, ticker: str) -> str: return self.source_frequency`.
Backward-compatible for every existing source. `CustomSource` overrides it to
return its inferred per-file frequency.

### `src/tassall/market_data/market_data.py`
`_build_source_frequencies`: call `source.frequency_for(ticker)` instead of
reading `source.source_frequency`, so CUSTOM's per-file frequency reaches
`PriceData.source_frequencies` (and thus the Orchestrator compat guard).

### `src/tassall/market_data/__init__.py`
Register `CUSTOM` in `build_registry()` with a new `custom_data_dir: Path | None`
param. **Handle `None`** — mirror the conditional construction in
`sources/private/__init__.py` (or give a concrete `Path("custom_data")` default);
never pass `None` into `Path(data_dir)`.

### App-config plumbing for `custom_data_dir` (mirror `pv_dir`/`lzp_dir`)
- `contracts.py` — add `custom_data_dir: Path` to `AppConfig`.
- `config.py` — default `custom_data_dir=Path("custom_data")`; add to the
  `[paths]` allow-list and `_path_value(...)` loading.
- `orchestrator.py` — thread `custom_data_dir` into `build_registry`.
- `presentation/cli.py` — pass `custom_data_dir=app_config.custom_data_dir`.
- `tassall.toml` — add `custom_data_dir = "custom_data"` under `[paths]`.

### `configs/assets.ini`
Add the `[SAVINGS]` section above (description discloses the editorial pre-2009
tail).

### Docs (same-session sync, per CLAUDE.md)
- `docs/layers/market_data.md` — document the `CUSTOM` source, the returns-CSV
  format, per-file frequency inference, and the `frequency_for` hook.
- `docs/DECISIONS.md` — addendum: `custom_data/` as a tracked root for our own
  return series; why SAVINGS is a baked static series rather than a live FRED
  chain (avoids a splice with no overlap for a series where freshness is
  irrelevant).

---

## Not needed (explicitly dropped from earlier revisions)

- No `rate_transform.py` at runtime (the APY→return math lives in the one-time
  generator only).
- No FRED `SNDR`/`SAVNRNJ` APY branch, no per-ticker FRED frequency.
- No `backfills.ini` entry, no `splice.py` change, no overlap guard, no bridge.

---

## The static data: generator + provenance

Pre-2009 is an **editorial reconstruction** — openly non-authoritative "big
swags". The hard anchor: **Regulation Q capped passbook savings at ~5.25% through
1986**, so a 1980 saver earned ~5.25% while T-bills paid ~12%.

Editorial annual APY anchors (national-average passbook savings %), landing on
`SAVNRNJ`'s 0.22% at 2009-05:

| Anchor | APY % | Basis |
|--------|-------|-------|
| 1970 | 4.50 | Reg Q ceiling (pre-1973) |
| 1973 | 5.00 | Reg Q raised to 5% |
| 1976-1986 | 5.25 | Reg Q ceiling; dereg completes 1986 |
| 1990 | 5.00 | post-dereg high-rate era |
| 1993 | 3.50 | early-90s cuts |
| 1995-2000 | 3.00 | mid/late-90s |
| 2001 | 2.00 | dot-com cuts |
| 2003 | 1.00 | trough |
| 2005 | 1.50 | mid-2000s (some sources cite ~4.7%, but that is MMDA, not passbook) |
| 2007 | 2.50 | pre-GFC |
| 2008 | 1.50 | GFC collapse |
| 2009-04 | 0.35 | into the SAVNRNJ handoff |

**One-time generator (provenance; run once, commit the CSV). Produces monthly
RETURNS, not rates:**

```python
import os
import pandas as pd
from fredapi import Fred

anchors = {  # month-end -> APY %
    "1970-01-31": 4.50, "1973-06-30": 5.00, "1976-06-30": 5.25,
    "1986-06-30": 5.25, "1990-06-30": 5.00, "1993-06-30": 3.50,
    "1995-06-30": 3.00, "2000-06-30": 3.00, "2001-06-30": 2.00,
    "2003-06-30": 1.00, "2005-06-30": 1.50, "2007-06-30": 2.50,
    "2008-06-30": 1.50, "2009-04-30": 0.35,
}
a = pd.Series(anchors.values(), index=pd.to_datetime(list(anchors))).sort_index()
midx = pd.date_range("1970-01-31", "2009-04-30", freq="ME")
editorial = (a.reindex(a.index.union(midx)).interpolate("time")
             .reindex(midx).ffill().bfill())

f = Fred(api_key=os.environ["FRED_API_KEY"])
savnrnj = f.get_series("SAVNRNJ").resample("ME").mean()["2009-05-31":"2021-03-31"]
sndr    = f.get_series("SNDR").resample("ME").mean()["2021-04-30":]

# One continuous monthly APY series 1970 -> today; no splice, no overlap needed.
apy = pd.concat([editorial, savnrnj, sndr])
apy = apy[~apy.index.duplicated()].sort_index()

# APY% -> monthly simple return, then write date,return
monthly_return = (1 + apy/100.0) ** (1/12) - 1
(monthly_return.round(8).rename("return").rename_axis("date")
 .to_csv("custom_data/SAVINGS.csv"))
```

Numbers are directional and overrulable. Optionally commit the generator to
`utilities/` for provenance; the committed CSV is the source of truth either way.

---

## Documented, accepted limitation

- **Trailing months:** the CSV ends at the last generated month; the model's
  `end_date` beyond that produces a trailing `CoverageGap` (already flagged by
  `_check_coverage`). Refresh the CSV to extend. Acceptable for a cash line.

---

## Tests to write

- `tests/market_data/test_custom_source.py` — temp `date,return` CSV → correct
  cumprod `adj_close` (first value `1 + return[0]`); missing file →
  `FileNotFoundError`; duplicate dates and non-finite/NaN rows raise; a monthly
  CSV → `frequency_for == "ME"`, a daily CSV → `"D"` (cadence inference); 0%
  returns → flat index.
- `tests/market_data/` — `BaseSource.frequency_for` default returns
  `source_frequency` for a plain adapter; a MarketData-level test that
  `_build_source_frequencies` picks up CUSTOM's inferred `"ME"` via `frequency_for`.
- Config/registry plumbing — `custom_data_dir` default + TOML override through
  `AppConfig`, `config.py` loading, CLI, Orchestrator, and `build_registry`
  (analogous to `tests/test_config.py:23`, `tests/test_orchestrator.py:213`,
  `tests/market_data/test_registry.py:25`); `CUSTOM` registered with default and
  configured dirs; `None`-safe construction. Update the exact root-`tassall.toml`
  assertion and the `AppConfig` path-type test to include `custom_data_dir`.
- Model load — `[SAVINGS]` yields a `TickerConfig(ticker="SAVINGS", source="CUSTOM")`.
- Committed-artifact — `custom_data/SAVINGS.csv` exists and loads (no network).

---

## Definition of Done

- [ ] `CustomSource` created, registered as `CUSTOM`, returns→cumprod loader with
      per-file frequency inference; `custom_data_dir` plumbed through AppConfig /
      config.py / orchestrator / cli.py / tassall.toml, `None`-safe.
- [ ] `BaseSource.frequency_for` hook; `MarketData._build_source_frequencies`
      uses it.
- [ ] `configs/assets.ini` gains `[SAVINGS]`.
- [ ] `custom_data/SAVINGS.csv` generated and **committed**.
- [ ] `tassall SAVINGS --generate-excel` produces a continuous savings curve from
      1970 (no discontinuities).
- [ ] Layer doc + DECISIONS addendum updated same session.
- [ ] Full suite green: `python -m pytest`.

---

## Verification (Windows / PowerShell)

```powershell
.venv\Scripts\Activate.ps1
python -m pytest tests/market_data/ -v
python -m pytest
tassall SAVINGS --generate-excel   # eyeball the curve vs a BIL / 60-40 run
```

---

## Out of scope (deferred)

- `CHECKING` (constant 0% via a `custom_data/CHECKING.csv`) and `CD`/`CDS` —
  reuse this exact loader.
- `CASH` = literal 0% line; `MMKT`; source-agnostic risk-free indirection.
- Private-asset relocation (#70); cache relocation (#71).
