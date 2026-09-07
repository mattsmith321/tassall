# Norgate Data (ND) market data source (#308)

**Type:** feat - add a first-class engine source backed by the Norgate Data
Updater (NDU) local database via the `norgatedata` package
**Files:** `src/tassall/market_data/sources/norgate_source.py` (new),
`src/tassall/market_data/__init__.py`, `pyproject.toml`, `requirements.txt`
(regenerated), `tests/market_data/test_norgate_source.py` (new), plus docs
(see Docs)
**Branch:** feat/norgate-source  (this PR closes #308)
**Status:** GO v3 (code-review findings folded 2026-09-07; fix round pending)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

Add a Norgate Data source to `SOURCE_REGISTRY` under the stable key `ND`, so
model INIs can address Norgate's survivorship-bias-free history (delisted
securities, `$`-prefixed indices, data back to 1990 on the maintainer's
subscription) as `ND|TICKER`. Norgate is a legitimate commercial product any
subscriber could use, so unlike the personal PV scraper it lives engine-side.

Price data only. Point-in-time index constituents are a separate follow-up
(an exporter feeding the #297 membership-file mechanism), out of scope here.

## Scope

In scope:
- New `NorgateDataSource` in `src/tassall/market_data/sources/norgate_source.py`.
- Conditional registration of `ND` in `build_registry()`.
- `norgatedata` as an optional dependency in `pyproject.toml`.
- Tests (all mocked; CI has no NDU) and doc updates.

Out of scope:
- Point-in-time constituents / membership-file export (follow-up issue).
- Any adjustment-mode configurability knob.
- Any Fetcher/cache special-casing.
- Any change to the lab's `tassall_user_sources` package.

## Design

All decisions below are owner-approved (refined on #308, 2026-09-07).

### Registry key and placement

- Key: `ND` ("Norgate Data"; NDU names the updater tool, not the data).
  Registry keys are stable external contracts - this is a one-shot choice.
- Engine-side source, registered by `build_registry()` in
  `src/tassall/market_data/__init__.py`, following the existing pattern.

### Dependency handling and registration gating

- `norgatedata` is an **optional dependency**: a new
  `[project.optional-dependencies]` group `norgate = ["norgatedata>=1.0.77"]`
  in `pyproject.toml`. The `>=1.0.77` floor is the version verified live on
  the maintainer's machine (2026-09-07); it also guards against older
  releases whose `price_timeseries` documented a `format` keyword instead of
  the current `timeseriesformat`. The package only *functions* on Windows
  with the NDU app, so it must NOT join the base `dependencies` list - but
  the wheel is pure Python (`py3-none-any`), so it installs and locks on any
  platform. (mypy: `ignore_missing_imports = true` already covers stub-less
  packages; no per-module override needed.)
- **Lock participation (owner-approved 2026-09-07):** the extra joins the
  compiled lock so pip-audit covers it. The lock-regeneration command
  becomes `uv pip compile pyproject.toml --extra norgate -o requirements.txt`;
  regenerate and commit `requirements.txt` (this adds pinned `norgatedata`
  and its dependency `logbook`). Update the documented command in
  `docs/AGENTS.md` -> "Dependencies & Lockfile" and the comment repeating it
  in `.github/workflows/audit.yml`. CI installs only `.[dev]`, so CI still
  runs without `norgatedata`; the tests-mock-everything property is
  unaffected.
- **Plumbing prerequisite (verified 2026-09-07):** on the run machine,
  install the extra (`python -m pip install -e ".[norgate]"`) and have the
  NDU app installed and running. Verified end-to-end on the maintainer's
  machine: `norgatedata` 1.0.77 imports and `norgatedata.status()` returns
  `True`.
- **Presence-gated registration, side-effect-free (revised 2026-09-07,
  code-review round).** Importing `norgatedata` is NOT passive: its module
  body probes the NDU API, calls `requests.get` to pypi.python.org with no
  timeout (up to hourly) for a version check, and pushes logbook stdout
  handlers. So neither `build_registry()` nor `NorgateDataSource.__init__`
  may import it. Instead:
  - `build_registry()` gates on presence without importing:
    `importlib.util.find_spec("norgatedata") is not None` -> construct and
    register; else log the friendly warning:

    ```python
    if importlib.util.find_spec("norgatedata") is not None:
        registry["ND"] = NorgateDataSource()
    else:
        logger.warning(
            "norgatedata not installed - Norgate Data (ND) source unavailable. "
            "Install with 'python -m pip install norgatedata' (requires a "
            "Norgate Data subscription and the NDU app, norgatedata.com)."
        )
    ```

  - `NorgateDataSource` defers the actual `import norgatedata` to first use
    (a small cached accessor, e.g. `self._norgatedata()` memoizing the
    module), so the package's import-time side effects are paid only by runs
    that actually fetch an ND ticker. An import failure at fetch time stays
    loud (no guard there).
  - This supersedes the v2 constructor-import + `ModuleNotFoundError` guard
    design: that guard imported the package eagerly for every run on any
    machine with the extra installed, contradicting "registers without
    probing NDU". No env-var gate, and **no NDU probe or package import at
    registration** (a machine without Norgate behaves exactly as today; a
    machine with it pays nothing until an ND fetch).
- The top-of-module docstring lists of `src/tassall/market_data/__init__.py`
  ("Built-in sources") gain an ND line in both the module docstring and the
  `build_registry` docstring.

### Fetch call (verified against norgatedata docs, 2026-09-07)

`_fetch_raw(ticker)` in order:

1. **NDU liveness check:** `if not norgatedata.status(): raise RuntimeError(
   "NorgateDataSource: the Norgate Data Updater (NDU) is not running. "
   "Start NDU and retry.")`. Checked per fetch (cheap local call; stays
   correct if NDU dies mid-run). `RuntimeError` = infrastructure problem.
2. **Fetch:**

   ```python
   df = norgatedata.price_timeseries(
       ticker,
       stock_price_adjustment_setting=norgatedata.StockPriceAdjustmentType.TOTALRETURN,
       padding_setting=norgatedata.PaddingType.NONE,
       interval="D",
       timeseriesformat="pandas-dataframe",
   )
   ```

   - No `start_date`/`end_date`: full available history, like Tiingo's wide
     window; MarketData windows to model dates and full-history fetches keep
     the disk cache reusable across models.
   - `PaddingType.NONE`: calendar alignment is the Market Data layer's job
     (`trading_calendar` is built from native rows); padded rows would be
     fabricated quotes.
   - TOTALRETURN so ND `adj_close` matches YF semantics and ND/YF tickers are
     comparable in one model. Hardcoded; no knob until a model needs one.
   - **Failure wrapping (revised 2026-09-07, code-review round):** the call
     is wrapped to convert `norgatedata`'s hostile internal failure modes
     into the designed surfaces:
     - On an unknown symbol NDU returns 404 and the package raises a bare,
       message-less `ValueError` internally, so catch `ValueError` and
       re-raise as `ValueError(f"Norgate returned no data for ticker
       '{ticker}'")` (chained with `from exc`). Without this the designed
       message is nearly dead code and a multi-ticker model cannot tell
       which ticker failed.
     - If NDU dies between the `status()` gate and the call (or mid-batch),
       the package exhausts its internal retries and calls `sys.exit()`
       instead of raising, killing the process uncatchably. Catch
       `SystemExit` and re-raise as the same "NDU is not running" style
       `RuntimeError` (chained), so a sweep worker surfaces an
       infrastructure error instead of vanishing.
3. **No-data check:** if the result is `None` or empty, raise the same
   `ValueError(f"Norgate returned no data for ticker '{ticker}'")` (the
   Tiingo no-data shape; this covers the empty-success path, while the wrap
   above covers the 404 path). `ValueError` = bad ticker; distinguishable
   from the `RuntimeError` infrastructure case.
4. **Optional-column fill:** Norgate returns `Volume`, `Turnover`,
   `Unadjusted Close`, `Dividend` only for some instrument types (stocks get
   all; indices like `$SPX` may lack some). `BaseSource._normalize` raises on
   missing `COLUMN_ORDER` columns, so `_fetch_raw` must add any missing
   optional column (`Volume`, `Unadjusted Close`, `Dividend`) as all-NaN
   before returning. Without this, every index symbol fails - and index
   symbols are half the point of the subscription.
5. **adj_close duplication:** in TOTALRETURN mode the returned `Close` IS the
   total-return close, so `_fetch_raw` assigns it to a new `adj_close` column
   (a raw-column rename cannot feed one raw column into two canonical slots).

### Class shape

```python
class NorgateDataSource(BaseSource):
    api_key_required = False
    # source_frequency stays the "D" default (daily-native).

    COLUMN_MAPPINGS = {
        "Open": "open",
        "High": "high",
        "Low": "low",
        "Close": "close",
        "Volume": "volume",
        "Unadjusted Close": "unadjusted_close",
        "Dividend": "dividend",
    }
    COLUMN_ORDER = [
        "ticker", "open", "high", "low", "close", "volume",
        "adj_close", "unadjusted_close", "dividend",
    ]
```

- `close` and `adj_close` carry the same total-return series (faithful: in TR
  mode they are the same value; keeps the OHLC block internally consistent).
  Nothing downstream trades on `close` - MarketData builds the price matrix
  from `adj_close` only - so `close` is dump transparency.
- `unadjusted_close` and `dividend` are retained under honest names for
  `--excel-dump` transparency (the Tiingo `dividend`/`split` move). Norgate's
  `Turnover` is dropped (not in `COLUMN_ORDER`).
- Class name `NorgateDataSource` -> auto `source_name` "NorgateData".
- Index handling (tz-naive normalization, sort) is `BaseSource._normalize`'s
  job; `_fetch_raw` returns the frame with its `Date` index as delivered.

### Symbols: verbatim pass-through

Norgate symbols (plain tickers, delisted symbols, `$`-prefixed indices like
`$SPX`) pass from the INI token to the API call untranslated. Verified while
speccing: the token grammar `[SOURCE|]TICKER[:FROM[:TO]][>BACKFILL]` splits
only on `>`, `|`, `:` (`model_store.py:_parse_ticker`), so `ND|$SPX` parses
cleanly (precedent: `YF|^MID`), and the cache path
`cache_dir / "ND" / "$SPX.csv"` (`cache.py:cache_path`) is a legal filename
on Windows and POSIX. Tests must still lock both in (see Tests) - no parser
or cache changes are expected.

## Implementation

Single tier; suggested sequence:

1. `pyproject.toml`: add the `norgate` optional-dependency group
   (`norgatedata>=1.0.77`), then regenerate the lock with
   `uv pip compile pyproject.toml --extra norgate -o requirements.txt` and
   commit both.
2. `norgate_source.py`: the class per Design.
3. `__init__.py`: import, guarded registration, docstring updates.
4. Tests.
5. Docs (see Docs), including the lock-command updates in `docs/AGENTS.md`
   and the `.github/workflows/audit.yml` comment.

## Tests

New `tests/market_data/test_norgate_source.py`. CI and most dev machines have
no `norgatedata`, so **all tests mock the module** (e.g. inject a stub
`norgatedata` into `sys.modules` via a fixture; follow the house mocking
conventions in `docs/AGENTS.md` -> Testing Conventions). Cases:

1. **Registration absent:** `build_registry()` without `norgatedata`
   present -> no `ND` key, warning logged, no raise, and no import attempted.
   Mechanism (revised for find_spec gating): patch the registry module's
   `find_spec` seam (or `importlib.util.find_spec` via monkeypatch) to
   return `None` for `"norgatedata"`.
2. **Registration is side-effect-free:** with `norgatedata` present
   (`find_spec` returning a truthy spec), `build_registry()` registers `ND`
   WITHOUT importing the package. Mechanism: assert construction happens
   with no `"norgatedata"` entry appearing in `sys.modules` (or plant a
   sentinel module whose attribute access fails and assert nothing touched
   it). This is the regression test for the code-review finding - the old
   constructor-import design fails it.
3. **Registration present + lazy fetch import:** with a stub module planted
   in `sys.modules` -> `ND` in registry, instance is `NorgateDataSource`,
   `frequency_for()` returns `"D"`, and the first `fetch()` resolves the
   stub via the lazy accessor.
4. **Column mapping (stock):** stub `price_timeseries` returns a frame with
   Date index and Open/High/Low/Close/Volume/Turnover/Unadjusted
   Close/Dividend -> `fetch()` yields `COLUMN_ORDER` exactly;
   `close == adj_close` (same TR series); `unadjusted_close`/`dividend`
   preserved; `Turnover` gone.
5. **Optional-column fill (index):** stub returns only
   Date/Open/High/Low/Close (the `$SPX` shape) -> `fetch()` succeeds;
   `volume`/`unadjusted_close`/`dividend` all-NaN.
6. **NDU not running:** stub `status()` -> `False` => `RuntimeError` with the
   "NDU is not running" message; `price_timeseries` not called.
7. **No data:** `status()` True, `price_timeseries` returns `None` (and,
   separately, an empty frame) => `ValueError` naming the ticker.
8. **Fetch call contract:** stub asserts it was called with TOTALRETURN,
   `PaddingType.NONE`, `interval="D"`, `timeseriesformat="pandas-dataframe"`,
   and no `start_date`/`end_date`.
10. **404 bare ValueError wrap (code-review round):** stub
    `price_timeseries` raises a message-less `ValueError()` (the package's
    real 404 behavior) => `fetch()` raises `ValueError` naming the ticker,
    chained from the original.
11. **SystemExit conversion (code-review round):** stub `price_timeseries`
    raises `SystemExit` (the package's real retry-exhaustion behavior when
    NDU dies mid-run) => `fetch()` raises `RuntimeError` with the NDU
    infrastructure message, chained; the process is not killed.
9. **`$` symbol pass-through:** `ND|$SPX` parses via ModelStore to
   `TickerConfig(source="ND", ticker="$SPX")`; `CacheUtil.cache_path` (in
   `cache.py`; note `CacheKey` in `fetcher.py` is just a tuple alias) with
   ticker `$SPX` produces a usable path (round-trip save/load a small frame).

Acceptance criteria:

- Full suite green (`python -m pytest tests/`).
- All eleven cases above pass without `norgatedata` installed.
- Runtime surface: a real CLI run on the maintainer's machine with NDU
  running, using a scratch model INI (not committed; e.g. an ASSET model on
  `ND|SPY`), fetching successfully end-to-end. NDU is confirmed operational
  on this machine (2026-09-07: `norgatedata.status()` is True), so this run
  is expected in the implementation report.

## Constraints

- Layer boundaries: the source knows nothing of caching, backfill, windowing,
  or resampling (`base_source.py` header). No Fetcher/cache special-casing.
- Registry keys are stable external contracts: the key is `ND`, exactly.
- CI gate set: ruff format, ruff check, mypy src/ (strict), pytest, xenon
  (max-absolute B, cyclomatic complexity <= 10), pip-audit.
- `norgatedata` must not enter base `dependencies`; nothing outside the
  guarded registration and the source module may import it.
- No em-dashes in prose/log strings (plain hyphens).

## Docs

- `docs/layers/market_data.md`: add ND to the source roster (key, product,
  optional-dependency gating, TR adjustment mapping, NDU liveness failure).
- `docs/MODEL-CONFIG.md`: add ND wherever sources are enumerated for the
  `SOURCE|` prefix; grep other docs (`USAGE.md`, `README.md`) for
  YF/TIINGO/FRED/CSV enumerations and extend any that claim completeness.
- `docs/AGENTS.md` -> "Dependencies & Lockfile": lock-regeneration command
  gains `--extra norgate`; same for the comment in
  `.github/workflows/audit.yml`.
- **Fix round (2026-09-07):** true up the docs already committed on this
  branch: the ND paragraph in `docs/layers/market-data.md` must describe
  presence-gated registration (no package import at registration; the import
  and its side effects happen on first ND fetch) and the new failure
  conversions; the branch's decision entry in `docs/decisions/2026-09.md`
  (#308) must say presence-gated/lazy-import instead of "import-gated"
  (amending it is fine - it is unmerged branch content, not a published log
  entry).
- Decision-log entry in `docs/decisions/2026-09.md` + index line in
  `docs/DECISIONS.md`: ND key contract, engine-side placement (vs lab
  user-source), TOTALRETURN-only basis, import-gated optional dependency
  that participates in the lock/audit.

## Files

- `src/tassall/market_data/sources/norgate_source.py` (new)
- `src/tassall/market_data/__init__.py`
- `pyproject.toml`
- `requirements.txt` (regenerated with `--extra norgate`)
- `tests/market_data/test_norgate_source.py` (new)
- `docs/layers/market_data.md`, `docs/MODEL-CONFIG.md`, `docs/AGENTS.md`,
  `.github/workflows/audit.yml` (comment only),
  `docs/decisions/2026-09.md`, `docs/DECISIONS.md`
  (+ any doc found by the enumeration grep)

## Deferred

- Point-in-time index constituents exporter feeding #297 membership files
  (separate follow-up issue, filed when a real universe is ready to wire).
- Adjustment-mode configurability (revisit only when a model needs a
  non-TR basis).
- Weekly/monthly `interval` fetching (engine resamples daily data itself).
- Futures/continuous-contract symbol forms (`&FDAX9` etc.) - untested,
  unsupported for now; plain equities, ETFs, delisted stocks, and
  `$`-indices are the supported surface.
