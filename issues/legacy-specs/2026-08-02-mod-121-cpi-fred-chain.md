# Kickoff: CPI as a live FRED-sourced backfill chain (SA over NSA), retiring generate_cpi.py

Issue: **#121**. Label: `mod`. Branch: `mod/121-cpi-fred-chain`. This PR should
close #121. Companion (independent): #122. Builds on #101.

**Design stance - CPI becomes a normal FRED-sourced ticker with a backfill
chain, not a bespoke committed artifact.** Retire the hand-maintained
`utilities/generate_cpi.py` + `custom_data/CPI.csv` (`CUSTOM|CPI`) and source CPI
live from FRED: **seasonally-adjusted `CPIAUCSL` (1947+) as primary, chained over
non-seasonally-adjusted `CPIAUCNS` (1913-1946) for deep history**. The 12-hour
default cache means a normal run makes at most a call or two per day; the FRED
tail self-updates as BLS publishes, so the monthly manual-refresh burden
disappears. CPI is consumed downstream as **period returns** (only ratios
survive the splice), so the SA/NSA scale gap is a non-issue and the *only* month
carrying mixed seasonal character is the single 1947 splice boundary, so every
window beginning after that boundary is pure SA. Real metrics move from NSA onto SA, improving
PortfolioVisualizer agreement.

> **Revision 4 - folds Codex spec-review #3 (NO-GO).** Two more CPI clusters added
> and the last hedges removed. **(h)** now covers `test_orchestrator.py:133`
> (`test_monthly_inflation_symbol_used_by_execution_still_raises`), where CPI is both
> the price column and a traded ticker: rename column, traded `TickerConfig`, and
> `match=` in lockstep to `CPIAUCSL`/`FRED`. **(j)** now covers all three
> `test_cli_sweep.py` tests (`:670`, `:770`, `:777`), all locked to **retain as-is**
> (grammar-only). The "Optional: refresh the literal" alternatives on the retained
> grammar tests (h:423, j) are **removed** so every disposition is a single locked
> outcome. Then an **exhaustive `grep` of `tests/`** closed the remaining edges
> without another review round: (a) now **excludes the #122 log-phrase substrings**
> `"one CPI month behind"` / `"2 CPI months behind"` from the rename; (e) covers the
> whole file (through `:1186`); (f) includes `:126`'s direct `read_csv("CPI.csv")`;
> (i) notes the `:136` `CUSTOM` frame and `:433`'s default-independent override
> assertion; and a closing note excludes field-name-only `"inflation_ticker"` keys.
> Every `tests/` occurrence is now accounted for in categories a-k.

> **Revision 3 - folds Codex spec-review #2 (NO-GO).** (1) **Three more
> inflation-token references** found and dispositioned as new category (k):
> `test_model_store.py:655` (`_REQUIRED_DEFAULT_VALUES`), `:859`
> (`_CONFIGURED_DEFAULTS`), `test_riskfree.py:214` - all self-contained parse-level
> INI fixtures (no fetch). Categories (h)/(i)/(j) **locked to definite dispositions**
> (grammar-only retains vs. rename vs. explicit file-backed `CUSTOM`), no more
> alternatives. (2) **DECISIONS Supersedes rescoped**: the missing-file nonfatal
> `FileNotFoundError` contract is **not** removed - it still applies to explicit
> file-backed `CUSTOM` inflation tickers; only the former *default* `CUSTOM|CPI`
> artifact is superseded, and the new default FRED CPI fails fast on empty. (3) Nit:
> the splice-point wording now matches the code (`overlap[0]` at `splice.py:89`, not
> literally `primary.index.min()`).

> **Revision 2 - folds Codex spec-review #1 (NO-GO).** (1) **Test inventory
> expanded and locked** to the full set Codex enumerated (`test_orchestrator.py`,
> `test_integration.py`, `test_model_store.py`, `test_contracts.py`,
> `test_excel.py`, `test_cli_sweep.py`), and the **missing-inflation disposition
> corrected**: `market_data.py:114` catches only `FileNotFoundError`, while
> `FredApiSource` raises `ValueError` on empty, so a FRED-empty response is
> **fail-fast (ValueError)**, not graceful degradation. The graceful-degradation
> test therefore stays on a **file-backed `CUSTOM`** ticker; `market_data.py`
> stays out of scope. (2) **Removed the risk-free precedent** - it is factually
> wrong: `RISKFREE` resolves to `BIL`, whose chain lives in `backfills.ini`
> (`BIL = BIL>FRED|DTB3>LZP|BIL`), so risk-free *does* use the asset registry.
> The inline justification is reframed on the two correct grounds. (3) **Docs
> supersession completed**: `docs/layers/model-store.md` added to the modify set,
> and the DECISIONS addendum gains an explicit **Supersedes** paragraph naming the
> `[2026-07-30]` "Inflation awareness" clauses it overturns, with em-dashes
> removed. Nits folded: source test asserts `COLUMN_ORDER`; the 1947 boundary
> return is asserted exactly; "post-1947" tightened to "after the splice boundary".

> **Rev 1 (Codex-reviewed).** First spec pass. Gap-prone areas flagged for
> scrutiny: the `FredApiSource` level-passthrough branch and its complexity budget,
> the per-ticker frequency contract and the no-snap splice at 1947, the full `CPI`
> to `CPIAUCSL` test-rename surface, and the retargeting of the `CUSTOM|CPI`
> market-data tests whose premise (a file-backed CPI) no longer exists.

---

## Objective

CPI is today the one series that does not behave like every other ticker. It is a
committed artifact produced by `utilities/generate_cpi.py`, which pulls FRED
`CPIAUCNS` (NSA), converts levels to monthly returns, and writes
`custom_data/CPI.csv`, consumed as `CUSTOM|CPI` via `defaults.ini`:
`inflation_ticker: CUSTOM|CPI`. Two costs follow:

1. **Manual monthly refresh.** Someone must re-run `generate_cpi.py` after each
   BLS release or CPI silently goes stale (an Aug-2026 run warned CPI stops at
   `2026-06-30`).
2. **Wrong basis vs the reference tool.** We are on NSA; PortfolioVisualizer uses
   seasonally-adjusted CPI, so real metrics systematically diverge from PV.

Fix both by making CPI a first-class FRED chain. FRED covers CPIAUCSL from 1947
and CPIAUCNS from 1913, both live, so the chain supplies the whole backtest
window and auto-updates its tail on cache expiry. The change is contained to the
market-data source layer plus a one-line config change and the mechanical fallout
of renaming the consumed column.

Note (unchanged by this work): going live-FRED does **not** remove the ~2-week BLS
publication lag - on Aug 2, FRED also only has CPI through June. That lag is
#122's concern; this issue removes the manual refresh and the NSA basis.

---

## Scope

### In scope
- `FredApiSource`: add a **level-passthrough** branch serving `CPIAUCSL` and
  `CPIAUCNS` (raw published index straight through as `adj_close`, month-end,
  forward-filled, gap-free; **no** discount conversion), and a per-ticker
  `frequency_for` returning `"ME"` for those two while `DTB3` stays `"D"`.
- `defaults.ini`: `inflation_ticker` → the inline chain `FRED|CPIAUCSL>FRED|CPIAUCNS`.
- `contracts.py`: the `Model.inflation_ticker` **default value** → the same FRED
  chain (no schema change; the field already exists).
- Delete `utilities/generate_cpi.py` and `custom_data/CPI.csv`.
- Rename the consumed inflation column/ticker `CPI` → `CPIAUCSL` across tests and
  fixtures; retarget the `CUSTOM|CPI` market-data tests and the `custom_source`
  frequency assertion off the deleted CSV.
- Docs: `fredapi_source.py` module docstring, `docs/layers/market-data.md`,
  `docs/layers/model-store.md` (baseline listing), and a `docs/DECISIONS.md` addendum.

### Out of scope / deferred
- The publication-lag handling and per-model warning spam (**#122**, independent).
  This spec does not touch `analytics.py` logic; it only renames the column
  `analytics` consumes.
- Any change to `splice.py`, the fetcher's snap logic, `CustomSource`, the backfill
  registry, `AssetBackfills.xlsx`, or `configs/backfills.ini`. **No registry entry
  is added for CPI** - see §3 and Rejected.
- Determinism of historical real metrics. SA revises its seasonal factors annually;
  the owner accepts subtly shifting live data (issue, "Notes").
- Any presentation / orchestrator change.

---

## Design

### 0. Principle - a normal chain, sourced entirely from FRED

The inflation series stops being special. `inflation_ticker` resolves through the
standard `_parse_ticker` grammar to a primary `FRED|CPIAUCSL` with a
`FRED|CPIAUCNS` backfill; the fetcher fetches both from FRED, `splice.py`
ratio-adjusts at the 1947 overlap, and the result is a single continuous level
series named for the primary ticker, `CPIAUCSL`. Analytics reads that column
exactly as it read `CPI` before (`resample("ME").last().pct_change(1)`), so **no
analytics logic changes** - only the column name it is handed.

**SA over NSA, and why the mixed splice is acceptable (reverses #121's original
"single methodology" lock, owner-approved).** CPIAUCSL (SA) only reaches 1947;
CPIAUCNS (NSA) reaches 1913. Chaining SA over NSA gives the deepest history while
keeping every window that begins after the splice boundary (i.e. essentially every
window anyone backtests) **pure SA**. Because CPI is consumed as period returns,
the pre-1947 tail contributes NSA month-over-month returns (which carry seasonality
SA smooths), and the *only* boundary where the two methodologies meet is the single
Dec-1946 to Jan-1947 return (a window whose first computed return is Jan-1947
consumes that one mixed month). This is strictly more coverage than a
pure-SA-from-1947 floor, with the mixed character quarantined to rarely-used deep
history.

### 1. `FredApiSource` - level-passthrough branch for CPI series

`_fetch_raw` currently hard-restricts to `DTB3` and raises `NotImplementedError`
for anything else. Replace the guard with a **dispatch**, keeping fail-fast for
unknown series:

```python
_MONTHLY_SERIES = frozenset({"CPIAUCSL", "CPIAUCNS"})

def _fetch_raw(self, ticker: str) -> pd.DataFrame:
    if ticker == "DTB3":
        return self._fetch_dtb3_index(ticker)      # existing conversion, extracted
    if ticker in _MONTHLY_SERIES:
        return self._fetch_cpi_level(ticker)        # new: raw level passthrough
    raise NotImplementedError(
        f"FredApiSource supports DTB3, CPIAUCSL, CPIAUCNS. "
        f"Add an explicit conversion for {ticker!r} before use."
    )
```

`_fetch_dtb3_index` is the current body verbatim (extracted to keep `_fetch_raw`
flat and each block ≤ B under xenon).

`_fetch_cpi_level` - a **published price index**, not a rate, so it needs no
discount/HPR conversion. Pass the level through as `adj_close`, month-end labeled
and gap-free (mirroring what the retired `generate_cpi.py` did with
`resample("ME").last().ffill()`, so the column is identical in shape to today's
CUSTOM series):

```python
def _fetch_cpi_level(self, ticker: str) -> pd.DataFrame:
    """Fetch a FRED CPI index (level) and return a month-end adj_close DataFrame.
    CPI is a published index, so the level IS the price series - no rate
    conversion. Forward-fill FRED gaps (missing/'.' months, or the sparse early
    CPIAUCNS history) so the monthly index is gap-free."""
    series = self._client.get_series(ticker, observation_start=_FRED_START)
    if series is None or series.empty:
        raise ValueError(f"FRED returned no data for series '{ticker}'")
    level = series.resample("ME").last().ffill().dropna()
    df = pd.DataFrame(index=level.index)
    df["ticker"] = ticker
    df["open"] = float("nan")
    df["high"] = float("nan")
    df["low"] = float("nan")
    df["close"] = level.to_numpy()
    df["volume"] = 0
    df["adj_close"] = level.to_numpy()
    return df
```

The existing `_normalize` override (index name, `to_datetime`, `tz_localize(None)`,
`sort_index`) already produces the canonical schema for this DataFrame; no change.

**Per-ticker frequency.** The base `frequency_for` returns the class
`source_frequency` (`"D"`, correct for DTB3). Override it so CPI reports monthly
without changing the class attribute (keeps
`test_base_source.py::test_fred_source_frequency_is_daily` green - that asserts the
class attr, which stays `"D"`):

```python
def frequency_for(self, ticker: str) -> str:
    return "ME" if ticker in _MONTHLY_SERIES else self.source_frequency
```

Complexity: dispatch + two helpers + one-line `frequency_for`; every block ≤ B.

### 2. Frequency contract and the splice at 1947 (no code change here - the invariant)

The fetcher (`fetcher.py:90-96`) reads both frequencies via `frequency_for` and
only snaps when `backfill_frequency == "ME" and primary_frequency != "ME"`. With
`CPIAUCSL` (primary) and `CPIAUCNS` (backfill) both reporting `"ME"`, the
condition is false → **no snap** → `splice(primary, backfill_df)` runs directly.

Both series are month-end labeled (from `_fetch_cpi_level`'s `resample("ME")`), so
their indices intersect from `1947-01-31` onward. `splice.py` takes
`splice_point = overlap[0]` (`splice.py:89`, the first overlapping month), which for
this chain is `1947-01-31` (= `primary.index.min()`, since the SA primary starts
within the NSA backfill's range), computes
`ratio = CPIAUCSL(splice_point) / CPIAUCNS(splice_point)`, scales the CPIAUCNS tail
by that constant, and prepends only the strictly-earlier `1913..1946` months. The
constant scale is invisible downstream because analytics takes `pct_change`. The
resulting column is `CPIAUCSL`, with `observation_bounds["CPIAUCSL"]` spanning
`~1913-01-31` .. the latest published month-end.

Early CPIAUCNS history (pre-~1921 CPI was reported less than monthly) forward-fills
to a gap-free monthly index - the same treatment the retired util applied (source
of the old leading `0.0` returns in `CPI.csv`).

### 3. Config wiring - inline chain in `defaults.ini` (documented exception)

```ini
# inflation_ticker is a reference series for real-return math, not a tradeable
# universe asset, so its chain lives inline here rather than in configs/backfills.ini
# (the asset-scoped registry). The registry stores only a chain tail and takes the
# primary source from the consuming token, so FRED|CPIAUCSL must be spelled here
# regardless. Do NOT move this into backfills.ini.
# FRED|CPIAUCSL (seasonally adjusted, 1947+) primary; FRED|CPIAUCNS (NSA, 1913+) backfill.
inflation_ticker: FRED|CPIAUCSL>FRED|CPIAUCNS
```

This parses via the existing `>` grammar (`model_store.py:_parse_ticker`,
`if ">" in token`) to `primary = FRED|CPIAUCSL`, `backfill = FRED|CPIAUCNS`. The
`source: Tiingo` default (`defaults.ini:9`) is unaffected; each segment carries its
own `FRED|` prefix.

**Why inline, not a registry entry (locked with owner).** Two grounds. **(1) The
registry cannot carry the primary source.** The loader stores only the chain tail
(`backfill_registry.py`: `_, tail = chain_token.split(">", 1)`) and the primary
source is always taken from the consuming token (`model_store.py:_parse_ticker`),
so `FRED|` must be spelled in `defaults.ini` regardless; a registry entry could
only ever hold the `>FRED|CPIAUCNS` tail, splitting one logical chain across two
files. **(2) CPI is a reference series, not a tradeable asset.** It has a fixed
FRED head and a reference-only tail for real-return math, none of the
inception-date / LZP daily-vs-monthly / universe-membership character the asset
registry (`backfills.ini` / `AssetBackfills.xlsx`) exists to document. Inline keeps
the whole chain visible in one place with no workbook dependency.

**Not a risk-free analogy.** An earlier draft justified this by analogy to the
risk-free rate; that analogy is wrong and is dropped. `RISKFREE` is a
*source-conditional* token that resolves to a real asset (`riskfree.ini`:
`TIINGO = BIL`), whose chain *does* live in the asset registry
(`BIL = BIL>FRED|DTB3>LZP|BIL`). CPI is unlike that: a fixed FRED head, no
source-conditional resolution, so it is inline on its own merits, not by precedent.

### 4. `contracts.py` - default value (no schema change)

The `Model.inflation_ticker` field default (`contracts.py:396-397`) is currently
`TickerConfig(ticker="CPI", source="CUSTOM")`. Change the default value to match
the new chain so a `Model` built without a config resolves identically:

```python
inflation_ticker: TickerConfig = field(
    default_factory=lambda: TickerConfig(
        ticker="CPIAUCSL",
        source="FRED",
        backfill=TickerConfig(ticker="CPIAUCNS", source="FRED"),
    )
)
```

This is a value change to an existing field; the single-file-contract rule and the
`TickerConfig` schema are untouched.

### 5. Delete the bespoke artifacts

- `utilities/generate_cpi.py` - no inbound references anywhere (`grep -r generate_cpi`
  is clean), safe to delete outright.
- `custom_data/CPI.csv` - delete. `CustomSource` stays (still serves `CASH`, `CD`,
  `CHECKING`, `SAVINGS`); only its CPI file goes.

### 6. Rename the consumed column `CPI` → `CPIAUCSL` (mechanical)

The consumed price column is named by the primary ticker, so it becomes
`CPIAUCSL`. Every test reference to the inflation column/ticker literal `"CPI"` (and
the `CUSTOM|CPI` `TickerConfig`s) updates to the new value. See "Committed-test
impact" for the enumerated surface and disposition rules.

### 7. Docs (same session)

- `src/tassall/market_data/sources/fredapi_source.py` module docstring - it
  currently says "Currently supports one series: DTB3" and "Only DTB3 is
  supported." Rewrite to document DTB3 (rate → return-index conversion) **and** the
  CPI level series (`CPIAUCSL`/`CPIAUCNS`, month-end level passthrough, no
  conversion, monthly `frequency_for`), and update the "Adding New FRED Series"
  guidance to reflect the dispatch.
- `docs/layers/market-data.md` - CUSTOM no longer hosts CPI; FRED serves the CPI
  chain (`CPIAUCSL` primary over `CPIAUCNS`); note the inline `inflation_ticker`
  exception and that a FRED key + network is required for real metrics (already
  effectively required by the DTB3 risk-free rate).
- `docs/layers/model-store.md` - the global-baseline listing (line ~134) documents
  `inflation_ticker: CUSTOM|CPI`; update it to `FRED|CPIAUCSL>FRED|CPIAUCNS`. Layer
  docs are authoritative, so this must move in the same session.
- `docs/DECISIONS.md` - addendum (draft below), newest-first at the top, with the
  **Supersedes** paragraph naming the `[2026-07-30]` "Inflation awareness" clauses.

---

## Files

### Create
- `docs/specs/2026-08-02-mod-121-cpi-fred-chain.md` - this spec.
- `tests/market_data/test_fredapi_source.py` - CPI level-passthrough + per-ticker
  frequency unit tests (mock `_client.get_series`); DTB3 regression + unknown-ticker
  `NotImplementedError`.

### Modify
- `src/tassall/market_data/sources/fredapi_source.py` - `_MONTHLY_SERIES`; dispatch
  in `_fetch_raw`; extract `_fetch_dtb3_index`; add `_fetch_cpi_level`; override
  `frequency_for`; docstring.
- `configs/defaults.ini` - `inflation_ticker` inline chain + explanatory comment.
- `src/tassall/contracts.py` - `Model.inflation_ticker` default value (value only).
- `docs/layers/market-data.md`, `docs/layers/model-store.md`, `docs/DECISIONS.md` -
  as §7.
- Tests - the `CPI` → `CPIAUCSL` rename + retargets (Committed-test impact).

### Delete
- `utilities/generate_cpi.py`
- `custom_data/CPI.csv`

### Leave unchanged
- `src/tassall/market_data/splice.py`, `fetcher.py`, `custom_source.py`,
  `market_data.py`; `src/tassall/model_store/*` (registry, parser); `analytics.py`;
  `configs/backfills.ini`, `docs/AssetBackfills.xlsx`; all presentation/orchestrator.

---

## Tests / Acceptance

### `tests/market_data/test_fredapi_source.py` (new; mock `_client.get_series`)
- **CPIAUCSL level passthrough:** a synthetic monthly level series (e.g. values
  around 300-320) returns `adj_close` **equal to the input level** (month-end,
  after `resample("ME").last().ffill()`), proving **no** discount/HPR conversion is
  applied. `close == adj_close`; `open/high/low` NaN; `volume == 0`; `ticker` column
  set. Assert `list(result.columns) == FredApiSource.COLUMN_ORDER` (the `_normalize`
  override only standardizes the index; the helper must build the canonical schema
  in order itself).
- **CPIAUCNS identical path:** same behavior for the NSA series.
- **Gap fill:** a series with a missing/`NaN` month yields a gap-free monthly index
  with the prior level carried.
- **Empty response is fail-fast:** `get_series` returning an empty/`None` series
  raises `ValueError` (not a silent empty frame) - this is the deliberate
  non-degrading contract for a live CPI outage, distinct from the file-backed
  `FileNotFoundError` path `market_data.py` catches.
- **Frequency:** `frequency_for("CPIAUCSL") == "ME"`, `frequency_for("CPIAUCNS") == "ME"`,
  `frequency_for("DTB3") == "D"`.
- **DTB3 regression:** DTB3 still returns the converted cumulative index (existing
  behavior intact through the extracted helper).
- **Unknown series:** `_fetch_raw("GDP")` raises `NotImplementedError`.
- Existing `test_base_source.py::test_fred_source_frequency_is_daily` and
  `::test_fred_source_name` remain green (class attrs unchanged).

### Market-data integration (mock FRED returning two overlapping level series)
- Fetching the resolved inflation chain (`FRED|CPIAUCSL>FRED|CPIAUCNS`) yields a
  single column named **`CPIAUCSL`** spanning from the NSA backfill start into the SA
  primary; `observation_bounds` is keyed `CPIAUCSL`.
- **Splice continuity at 1947 (exact):** the ratio is anchored at Jan-1947
  (`primary.index.min()`), so the chained Dec-1946 to Jan-1947 return equals
  `CPIAUCNS(Jan-1947) / CPIAUCNS(Dec-1946) - 1` (the NSA reading, scale-invariant),
  not a jump introduced by the SA/NSA level gap. Assert that boundary return
  explicitly against the NSA fixture.
- **No snap:** with both segments monthly, the fetcher does not call
  `snap_month_end_to_business_day` (both frequencies `"ME"`).

### Config / contract
- `defaults.ini` parses `inflation_ticker` to `TickerConfig(ticker="CPIAUCSL",
  source="FRED", backfill=TickerConfig(ticker="CPIAUCNS", source="FRED"))`.
- The `contracts.py` default resolves to the same `TickerConfig`.

### Analytics (rename only, value-preserving)
- The existing monthly real-metrics analytics tests pass unchanged after renaming
  the fixture column/ticker `CPI` → `CPIAUCSL` (the function is generic over the
  ticker string; values do not move).

### Full suite
- `python -m pytest -q` green.

---

## Committed-test impact (enumerate, flag; do not silently rewrite - Codex verifies exact lines)

The consumed column changes `CPI` → `CPIAUCSL`, and CPI stops being a file-backed
`CUSTOM` series. Disposition rules by category:

- **(a) Analytics unit fixtures using `"CPI"` as the inflation column/ticker label**
  (`tests/analytics/test_analytics.py` ~ lines 151-152, 158-159, 1367, 1378, 1473-1560,
  1702, 1830-1841): **rename** the literal `"CPI"` → `"CPIAUCSL"` (column key,
  `tickers=`, `source_frequencies=`, `observation_bounds=`, and the string passed to
  `_compute_monthly_inflation` / `_log_inflation_coverage`). Value-preserving; no
  assertion values move. **DO NOT rename the log-message substrings** `"one CPI month
  behind"` / `"2 CPI months behind"` in the `caplog` assertions (lines ~1499, 1512,
  1869, 1887): those are literal #122 log phrases (the ticker is a separate `%s`), and
  the word "CPI" there is generic, not the column label. Leave them verbatim. The
  docstring at `:150` ("minimal CPI PriceData") is cosmetic; optional.
- **(b) Shared Model fixture** (`tests/conftest.py:89`): `inflation_ticker` →
  `TickerConfig(ticker="CPIAUCSL", source="FRED",
  backfill=TickerConfig(ticker="CPIAUCNS", source="FRED"))`.
- **(c) Contract default assertion** (`tests/test_contracts.py:37`): it asserts
  `model.inflation_ticker == TickerConfig(ticker="CPI", source="CUSTOM")`. Update the
  expected value to
  `TickerConfig(ticker="CPIAUCSL", source="FRED", backfill=TickerConfig(ticker="CPIAUCNS", source="FRED"))`.
  (Definite, not conditional.)
- **(d) Resolved-default assertion** (`tests/model_store/test_model_store.py:126`):
  asserts `TDM_TEST.inflation_ticker == TickerConfig(ticker="CPI", source="CUSTOM")`
  (resolved through the INI cascade). Update to the FRED chain (same value as (c)).
- **(e) Market-data tests constructing `CUSTOM|CPI` / a monthly `"CPI"` column**
  (`tests/market_data/test_market_data.py` - **all** `"CPI"` / `CUSTOM|CPI` references
  in the file, ~ lines 54-55, 68, 152, 989-1031, 1073-1121, 1139-1159, 1182-1186):
  these exercise generic monthly-series and missing-inflation behavior with a
  *file-backed* CPI, a premise this change removes. Retarget:
  - Tests exercising **generic monthly / backfill / observation-bounds** behavior:
    rebuild them on the FRED CPI chain (or a neutral still-`CUSTOM` monthly ticker
    such as `SAVINGS`) so they no longer imply a file-backed CPI.
  - The **missing-inflation `FileNotFoundError`** test (`:1116-1121`, `match="CPI"`):
    CPI is no longer file-backed, so this premise is gone. **Retarget to a
    still-file-backed `CUSTOM` ticker** (e.g. a missing `CASH`) to preserve the
    `market_data.py` graceful-degradation contract. **Do NOT** reframe it as
    "FRED returns empty": `market_data.py:114` catches only `FileNotFoundError`,
    while `FredApiSource` raises `ValueError` on empty (fail-fast, covered by the new
    source test), so a FRED-empty reframing would silently break the
    inflation-absent-is-nonfatal contract and would require pulling `market_data.py`
    into scope, which this spec explicitly does not do.
- **(f) `test_custom_source.py:126-130`** (reads the committed `CPI.csv` directly via
  `pd.read_csv(data_dir / "CPI.csv")` at `:126`, fetches `"CPI"`, asserts
  `frequency_for("CPI") == "ME"`): the CSV is deleted, so **all three lines** retarget
  to the committed monthly `SAVINGS.csv` (already the file's committed-artifact
  exemplar per its module docstring), or drop if an equivalent SAVINGS assertion
  already exists.
- **(g) Excel presentation display** (`tests/presentation/test_excel.py:835`,
  `test_inflation_ticker_row_present`): `_make_model()` inherits the new default, so
  the displayed value changes. `_fmt_ticker` renders the **primary only** (no
  backfill tail), so update the expectation
  `data_rows["Inflation Ticker"] == "CUSTOM|CPI"` → `== "FRED|CPIAUCSL"`. **Confirm**
  `_fmt_ticker`'s tail-omission behavior when implementing; **no `excel.py` source
  change** - the expected string changes, not the formatter.
- **(h) Orchestrator tests** (`tests/test_orchestrator.py`) - locked dispositions:
  - **`~:129`** (`test_monthly_inflation_does_not_restrict_submonthly_model`) builds a
    price matrix `make_price_data({"SPY": "D", "CPI": "ME"})` and calls
    `validate_frequency_compatibility`, which keys the inflation exemption off
    `model.inflation_ticker.ticker`. **Rename the matrix column `"CPI"` → `"CPIAUCSL"`**
    so it matches the new default ticker; value-preserving.
  - **`~:133`** (`test_monthly_inflation_symbol_used_by_execution_still_raises`) builds
    `make_price_data({"SPY": "D", "CPI": "ME"})`, sets `tickers=[TickerConfig(ticker=
    "CPI", source="CUSTOM")]`, and asserts `FrequencyCompatibilityError` with
    `match="CPI"`. Its point is that the inflation symbol, when it is *also* a traded
    ticker, is no longer exempt and still raises - so the traded symbol must equal the
    inflation ticker. **Rename all three in lockstep to the new default:** matrix
    column `"CPI"` → `"CPIAUCSL"`, traded `TickerConfig(ticker="CPIAUCSL",
    source="FRED")`, and `match="CPIAUCSL"`. (No fetch; `validate_frequency_compatibility`
    works on the price matrix + model configs.)
  - **`~:1425`** (source-routing) uses a synthetic registry `{YF, PV, CUSTOM}` whose
    `CUSTOM` source raises `FileNotFoundError("CPI fixture omitted")` to exercise the
    missing-inflation graceful-degradation path. There is **no `FRED` source** in this
    registry, so **set the model's `inflation_ticker` explicitly to a file-backed
    `CUSTOM` ticker** and keep the `FileNotFoundError` degradation (do NOT inherit the
    new FRED default here) - consistent with (e).
  - **`~:423`** (`test_inflation_ticker_override_resolved`) calls
    `_parse_set_arg("inflation_ticker=CUSTOM|CPI")` (`:427`) and asserts
    `result.inflation_ticker == TickerConfig(ticker="CPI", source="CUSTOM")` (`:433`).
    **Retain as-is** (locked, no change): the override input and the asserted output
    are internally consistent and **independent of the default**, so the assertion
    stays correct; the test exercises explicit-override parsing, not the CPI default.
- **(i) Integration tests** (`tests/test_integration.py`) - locked: the fixtures
  (`~:131` `monthly_frames` with a `"CPI"` frame; `~:136` a `CUSTOM` frequency-source
  registered with `{"CPI": ...}`; `~:189-190` `_make_foreign_tail_market_data` raising
  `FileNotFoundError` for `config.ticker == "CPI"`) use a MagicMock fetcher keyed by
  ticker string, with **no `FRED` source**. **Set the model's `inflation_ticker`
  explicitly to a file-backed `CUSTOM` monthly ticker** (not the inherited FRED
  default). The `:136` `CUSTOM` source already supplies the CPI frame, so keeping the
  explicit ticker as `CUSTOM|CPI` (or renaming the frame + ticker together) is fine;
  **update the `:189` guard's ticker string to match**, preserving the
  `FileNotFoundError`-nonfatal path per (e). Do not attempt to route CPIAUCSL through
  the synthetic frequency registry.
- **(j) CLI sweep** (`tests/presentation/test_cli_sweep.py`, three tests) - locked,
  **all retained as-is** (grammar-only; the CPI tokens are incidental parse examples,
  not the production default):
  - **`:670`** (`test_inflation_ticker_explicit_source_returns_str`): `_coerce_value(
    "inflation_ticker", "CUSTOM|CPI")` asserts a source-qualified token stays a `str`.
  - **`:770`** (`test_inflation_ticker_preserves_explicit_sources`): `_expand_sweeps`
    over `{CUSTOM|CPI,CUSTOM|ALT_CPI}` asserts brace-set expansion preserves explicit
    sources.
  - **`:777`** (`test_bare_single_ticker_is_rejected`): `_parse_sweep_arg(
    "inflation_ticker=CPI")` asserts a bare single ticker is rejected (brace-set
    required).
- **(k) Parse-level default-INI fixtures** (no fetch): `test_model_store.py:655`
  (`_REQUIRED_DEFAULT_VALUES`), `test_model_store.py:859` (`_CONFIGURED_DEFAULTS`),
  `test_riskfree.py:214` each embed `inflation_ticker: CUSTOM|CPI` in a self-built INI
  cascade parsed but never fetched. **Update the literal to
  `FRED|CPIAUCSL>FRED|CPIAUCNS`** to keep the fixtures representative of the new
  baseline, and update any co-located assertion of the parsed inflation `TickerConfig`
  to the FRED chain (parse-only; no data file needed). If a fixture is deliberately a
  *non-baseline* config (e.g. `:859` already uses `source: FRED` / `risk_free_ticker:
  FRED|DTB3`), the same literal update applies - it stays a valid parseable token.

**Not touched (verified by an exhaustive grep of `tests/` for `\bCPI\b`,
`CUSTOM|CPI`, `inflation_ticker`, `CPIAUCSL`, `CPIAUCNS`):** field-name-only
references, where `"inflation_ticker"` is a config *key* not a value (e.g.
`test_model_store.py:790`, `test_cli_sweep.py` sweep keys), are unaffected - the
field name is unchanged. Do not touch nominal `TestPVVerification` or any golden not
tied to the inflation column. Production `presentation/` and `orchestrator/`
**source** files are unchanged; only their **test expectations** move (categories
g-k). Categories a-k above account for every `tests/` occurrence found by that grep.

---

## DECISIONS.md addendum (draft; newest-first, at the TOP)

`## [2026-08-02] CPI as a live FRED chain (SA over NSA), retiring the CUSTOM artifact`

Record: CPI is now sourced live from FRED as a normal backfill chain,
**`FRED|CPIAUCSL` (seasonally adjusted, 1947+) primary over `FRED|CPIAUCNS` (NSA,
1913-1946) backfill**, replacing the bespoke `utilities/generate_cpi.py` +
`custom_data/CPI.csv` (`CUSTOM|CPI`), both deleted. Rationale: the committed
artifact required a manual monthly refresh after each BLS release (or CPI silently
went stale) and sat on the NSA basis while PortfolioVisualizer uses SA, so real
metrics diverged from the reference tool by construction. Sourcing from FRED
removes the refresh burden (the tail self-updates on the 12-hour cache expiry) and
moves real metrics onto SA, improving PV agreement. **Reverses this issue's
original "single methodology, no NSA/SA splice" lock (owner-approved):** SA reaches
only 1947, so chaining SA over NSA is what buys 1913-1946 deep history; because CPI
is consumed as period returns, every window beginning after the splice boundary is
pure SA and the only month carrying mixed seasonal character is the single 1947
boundary, an acceptable, quarantined cost for the extra coverage. `FredApiSource`
gains a level-passthrough branch (published index to `adj_close` directly, no rate
conversion) for `CPIAUCSL`/`CPIAUCNS`, monthly `frequency_for`; a live FRED outage
(empty response) is fail-fast (`ValueError`), distinct from the old file-backed
`FileNotFoundError` degradation. **Rejected:** a `backfills.ini` /
`AssetBackfills.xlsx` registry entry (CPI is a reference series with a fixed FRED
head, not a tradeable universe asset, and the registry cannot carry a primary
source anyway, so the chain lives **inline** in `defaults.ini`); keeping
`generate_cpi.py` as an SA floor generator (FRED serves it live, no committed floor
needed); preserving the `CPI` column label via a FRED alias (honest rename to
`CPIAUCSL`). Contained to the market-data source layer + `defaults.ini` + a
`contracts.py` default value; no schema, analytics-logic, presentation, or registry
change. Independent of #122.

**Supersedes:** the `[2026-07-30]` "Inflation awareness is reference context, not a
mode" decision, **only as it concerns the former default `CUSTOM|CPI` artifact** -
specifically the clauses that the default `inflation_ticker` is `CUSTOM|CPI`, and
that CPI is "baked into committed `custom_data/CPI.csv` rather than fetched live"
needing "no mandatory FRED key." Those are overturned for the default: it is now
`FRED|CPIAUCSL>FRED|CPIAUCNS`, fetched live, requiring a FRED key + network (already
true for the DTB3 risk-free rate), and a live FRED outage (empty response) is
fail-fast (`ValueError`). **The "inflation-only missing file is nonfatal" contract is
NOT removed:** it still applies to any *explicit file-backed `CUSTOM` inflation
ticker* a model configures - `market_data.py`'s `FileNotFoundError` degradation path
is unchanged and out of scope. Only the default series changed sourcing. **What else
remains intact:** every model still carries a concrete `inflation_ticker` fetched
through the ordinary single-ticker path into `PriceData`; CPI still does not use the
`RISKFREE` token, enter Simulation, or transform nominal results; Analytics still
Fisher-deflates to Real End Balance / Real CAGR and precomputes calendar-year
inflation; inflation remains exempt from execution-frequency compatibility; and
coverage still derives from genuine native `observation_bounds`.

---

## Verification (Windows / PowerShell) - full CI gate set

```powershell
.venv\Scripts\Activate.ps1
python -m ruff format --check .
python -m ruff check .
python -m mypy src/
python -m xenon --max-absolute B --max-modules B --max-average A src/
python -m pytest -q
# CPI now pulls live from FRED (SA), self-updating on cache expiry:
tassall tdm.ini --force-refresh   # cold pull; Run Summary real metrics present, on SA CPI
tassall tdm.ini                    # warm (cached) run; no manual CPI step anywhere
```

Requires `FRED_API_KEY` in the environment (already required for the DTB3
risk-free rate).

---

## Rejected / not done

- **A `backfills.ini` / workbook registry entry for CPI** - CPI is a reference
  series with a fixed FRED head, not a universe asset; the asset registry cannot
  carry the primary source (it stores only the tail); inline in `defaults.ini` keeps
  the chain in one visible place with no workbook dependency. (This is *not*
  justified by a risk-free analogy: `RISKFREE` resolves to `BIL`, whose chain does
  live in `backfills.ini`.)
- **Extending the backfill registry to honor a head-token source prefix** (so bare
  `inflation_ticker: CPIAUCSL` could route to FRED) - a change to a stable contract
  for a one-ticker benefit; the primary source stays at the consuming token.
- **Pure SA from 1947 (single methodology)** - loses 1913-1946; SA-over-NSA gives
  deeper history with the mixed character confined to one boundary month.
- **Keeping `generate_cpi.py` as an occasional SA floor generator** - FRED serves
  CPIAUCSL live; no committed floor is needed once FRED is the source.
- **Preserving the `"CPI"` column label via a FRED alias** - an honest rename to
  `CPIAUCSL` (the actual series) is clearer than a synthetic alias.
- **Determinism guard against SA seasonal-factor revisions** (a `:VALID_FROM` freeze
  on the FRED segment) - owner accepts subtly shifting live data.

---

## Definition of Done

- [ ] `FredApiSource` serves `CPIAUCSL`/`CPIAUCNS` as month-end level passthrough
      (no rate conversion), `frequency_for` returns `"ME"` for both and `"D"` for
      DTB3; DTB3 conversion intact; unknown series still `NotImplementedError`; every
      block ≤ B under xenon.
- [ ] `defaults.ini` `inflation_ticker: FRED|CPIAUCSL>FRED|CPIAUCNS` with the
      inline-exception comment; parses to the SA-primary / NSA-backfill chain.
- [ ] `contracts.py` `Model.inflation_ticker` default value updated to the FRED
      chain; **no schema change**.
- [ ] `utilities/generate_cpi.py` and `custom_data/CPI.csv` deleted; `CustomSource`
      and its other files (`CASH`/`CD`/`CHECKING`/`SAVINGS`) unaffected.
- [ ] Consumed column renamed `CPI` → `CPIAUCSL` across the full test inventory
      (categories a-k: analytics fixtures, `conftest`, `test_contracts:37`,
      `test_model_store:126`, market-data, `custom_source`, `test_excel:835`,
      `test_orchestrator`, `test_integration`, `test_cli_sweep`); the
      missing-inflation test retargeted to a **file-backed `CUSTOM`** ticker (NOT
      FRED-empty); nominal `TestPVVerification` untouched; no `presentation/` /
      `orchestrator/` **source** edits.
- [ ] New `test_fredapi_source.py` covers level passthrough (incl. `COLUMN_ORDER`),
      gap fill, **empty→`ValueError` fail-fast**, per-ticker frequency, DTB3
      regression, unknown-series error; integration test proves the `CPIAUCSL` column
      spans 1913+ with the **exact** 1947 boundary return and no snap.
- [ ] `fredapi_source.py` docstring, `docs/layers/market-data.md`,
      `docs/layers/model-store.md`, and the `docs/DECISIONS.md` addendum (top,
      newest-first, **with the `[2026-07-30]` Supersedes paragraph**, no em-dashes)
      updated same session.
- [ ] Full gate set green: ruff format/check, mypy, xenon, pytest; a `--force-refresh`
      run pulls CPI live from FRED with real metrics present on the SA basis.
