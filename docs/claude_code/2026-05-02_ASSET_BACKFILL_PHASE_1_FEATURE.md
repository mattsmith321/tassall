# Kickoff: Backfill Chain — Phase 1+2
## Inline `>` Syntax + BackfillRegistry

---

## Objective

Wire up the backfill chain capability that already exists in `Fetcher` and `splice.py`
but has never been reachable from a real model config. After this phase, a model INI
can declare `SPY>VFINX` and the pipeline will automatically fetch both tickers,
ratio-splice them, and present a single continuous price series to all downstream layers.

---

## Background

`TickerConfig.backfill` already exists in `contracts.py` and `Fetcher.fetch()` already
traverses it recursively. `splice.py` already handles ratio-adjusted splicing. However,
`ModelStore._parse_ticker()` never populates `backfill` — it always returns `None`.
This phase adds the INI syntax and registry that make backfill chains reachable for
the first time in a real run.

---

## Files To Create

### `src/tassall/model_store/backfill_registry.py` (new)

A standalone class that loads `configs/backfills.ini` once and answers lookup queries.
Keep it simple — no caching beyond what `__init__` does, no singleton pattern.

```python
class BackfillRegistry:
    """
    Loads the project-level backfill chain registry from configs/backfills.ini.

    The registry maps a primary ticker symbol to the tail of its default
    backfill chain — i.e. everything after the first > in the full chain token.

    Example entry in backfills.ini:
        SPY = SPY>VFINX
    lookup("SPY") returns "VFINX"  (the tail only — primary is already known)

    If backfills.ini does not exist, the registry is empty and all lookups
    return None. This is not an error — the file is optional.
    """

    REGISTRY_PATH = Path("configs/backfills.ini")

    def __init__(self) -> None:
        self._tails: dict[str, str] = {}
        self._load()

    def _load(self) -> None:
        if not self.REGISTRY_PATH.exists():
            return
        config = configparser.ConfigParser(interpolation=None)
        config.read(self.REGISTRY_PATH)
        if "BACKFILLS" not in config:
            return
        for primary, chain_token in config["BACKFILLS"].items():
            primary = primary.upper().strip()
            chain_token = chain_token.strip()
            if ">" not in chain_token:
                # Malformed entry — no chain separator. Log warning, skip.
                continue
            _, tail = chain_token.split(">", 1)
            tail = tail.strip()
            if tail:
                self._tails[primary] = tail

    def lookup(self, ticker: str) -> str | None:
        """
        Return the backfill tail token for ticker, or None if not registered.

        Args:
            ticker: The canonical/primary ticker symbol (e.g. "SPY").

        Returns:
            The tail of the registered chain (e.g. "VFINX") or None.
        """
        return self._tails.get(ticker.upper())
```

### `configs/backfills.ini` (new)

```ini
# backfills.ini — Project-level default backfill chains.
#
# Format:  PRIMARY = FULL_CHAIN_TOKEN
#   PRIMARY          — the canonical/primary ticker (case-insensitive)
#   FULL_CHAIN_TOKEN — the complete chain in inline > syntax, starting with PRIMARY
#
# Rules:
#   - Inline > syntax in a model INI always overrides the registry.
#   - Use PRIMARY> (empty tail) in a model INI to suppress a registered backfill.
#   - Chains are parsed with the same grammar as inline model config tokens:
#       [SOURCE|]TICKER[:VALID_FROM[:VALID_TO]][>...]
#
# Index ticker caveats (^NDX, ^MID, ^RUT, ^SPGSCI):
#   These are price-return series only — they do not include dividends.
#   Acceptable for relative momentum ranking; understates absolute returns.
#
# BIL / ^IRX:
#   ^IRX is an annualised yield (%), not a price series. Using it as a
#   backfill requires a yield-to-return transform that is not yet implemented.
#   BIL backfill is therefore omitted until that transform is available.

[BACKFILLS]

; US Equity
SPY  = SPY>VFINX
QQQ  = QQQ>^NDX
IJR  = IJR>NAESX
IJH  = IJH>VIMSX:1998-01-01>^MID
IWM  = IWM>^RUT
VTI  = VTI>VTSMX

; Fixed Income
TLT  = TLT>VUSTX
IEF  = IEF>VFITX
SHY  = SHY>VFISX
; BIL = BIL>^IRX   ← deferred: ^IRX is a yield series, not a price series
AGG  = AGG>VBMFX
BND  = BND>VBMFX
TIP  = TIP>VIPSX:2000-01-01>PRTNX:1997-01-01>VFITX
HYG  = HYG>VWEHX

; International
EFA  = EFA>VGTSX:1996-01-01>PRTIX
EEM  = EEM>VEIEX:1994-01-01>FEMKX

; Real Assets
VNQ  = VNQ>VGSIX:1996-01-01>FRESX
GLD  = GLD>GC=F:2000-01-01>FRED|GOLDAMGBD228NLBM
DBC  = DBC>PCRIX:2002-01-01>^SPGSCI
```

---

## Files To Modify

### `src/tassall/model_store/model_store.py`

**1. Import `BackfillRegistry` at the top of the file.**

**2. Add `__init__` to `ModelStore`:**

```python
def __init__(self) -> None:
    self._backfill_registry = BackfillRegistry()
```

Note: `ModelStore` currently has no `__init__`. All existing call sites use
`ModelStore()` with no arguments — adding `__init__` with no required parameters
is fully backward compatible. Do not break existing tests.

**3. Modify `_parse_ticker()` — full replacement:**

Priority order for backfill resolution:
1. Inline `>CHAIN` — use the chain as written; registry is bypassed entirely.
2. Inline `>` with empty tail — explicit suppression; `backfill = None`; registry bypassed.
3. No `>` present — consult registry; if hit, parse tail recursively; if miss, `backfill = None`.

```python
def _parse_ticker(self, token: str, default_source: str) -> TickerConfig:
    """
    Parse a ticker token into a TickerConfig with source and backfill resolved.

    Token grammar:
        [SOURCE|]TICKER[:VALID_FROM[:VALID_TO]][>BACKFILL_TOKEN]

    The > delimiter introduces an optional backfill chain. BACKFILL_TOKEN is
    itself a full token and is parsed recursively, supporting arbitrary depth:
        SPY>VFINX>LZP|SPY

    Backfill resolution priority:
      1. Inline >CHAIN  — use chain as written; registry bypassed.
      2. Inline > empty — explicit suppression; backfill=None; registry bypassed.
      3. No > present   — consult BackfillRegistry; parse tail if found.

    The > split is performed before | and : so that date bounds and source
    prefixes in backfill tokens are parsed correctly.
    """
    # --- Step 1: Split backfill chain ---
    if ">" in token:
        head, tail = token.split(">", 1)
        tail = tail.strip()
        if tail:
            backfill = self._parse_ticker(tail, default_source)  # recursive
        else:
            backfill = None  # explicit suppression: "SPY>" means no backfill
    else:
        head = token
        # Consult registry only when no inline > was present
        primary_ticker = head.split("|")[-1].split(":")[0].strip().upper()
        registered_tail = self._backfill_registry.lookup(primary_ticker)
        if registered_tail:
            backfill = self._parse_ticker(registered_tail, default_source)
        else:
            backfill = None

    # --- Step 2: Parse head token (existing logic, unchanged) ---
    if "|" in head:
        source_part, ticker_part = head.split("|", 1)
        source = source_part.strip()
        if not source:
            raise ModelError(f"Ticker token '{token}': source prefix is empty")
    else:
        source = default_source
        ticker_part = head

    parts = ticker_part.split(":")
    ticker = parts[0].strip()
    if not ticker:
        raise ModelError(f"Ticker token '{token}': ticker symbol is empty")

    valid_from: date | None = None
    valid_to:   date | None = None

    if len(parts) >= 2 and parts[1].strip():
        try:
            valid_from = date.fromisoformat(parts[1].strip())
        except ValueError:
            raise ModelError(
                f"Ticker token '{token}': valid_from '{parts[1].strip()}' "
                f"is not a valid date — expected YYYY-MM-DD"
            )

    if len(parts) >= 3 and parts[2].strip():
        try:
            valid_to = date.fromisoformat(parts[2].strip())
        except ValueError:
            raise ModelError(
                f"Ticker token '{token}': valid_to '{parts[2].strip()}' "
                f"is not a valid date — expected YYYY-MM-DD"
            )

    return TickerConfig(
        ticker=ticker,
        source=source,
        valid_from=valid_from,
        valid_to=valid_to,
        backfill=backfill,
    )
```

**Note on `primary_ticker` extraction (registry lookup path):**
`head.split("|")[-1].split(":")[0]` strips the source prefix (if any) and
the date fields (if any) from the head token to isolate the bare ticker symbol
for the registry lookup. Examples:
- `"SPY"` → `"SPY"`
- `"YF|SPY"` → `"SPY"`
- `"SPY:1993-01-01"` → `"SPY"`
- `"YF|SPY:1993-01-01"` → `"SPY"`

---

## Tests To Write

### `tests/model_store/test_backfill_registry.py` (new)

```
TestBackfillRegistry
  test_lookup_returns_tail_for_known_ticker
      BackfillRegistry with a real or temp backfills.ini containing "SPY = SPY>VFINX"
      registry.lookup("SPY") == "VFINX"

  test_lookup_is_case_insensitive
      lookup("spy") == lookup("SPY") == "VFINX"

  test_lookup_returns_none_for_unknown_ticker
      lookup("UNKNOWNXYZ") is None

  test_lookup_returns_none_when_file_missing
      Instantiate BackfillRegistry with a patched REGISTRY_PATH pointing to a
      non-existent file. lookup("SPY") is None — no error raised.

  test_multi_hop_tail_preserved
      Entry: "TIP = TIP>VIPSX:2000-01-01>PRTNX:1997-01-01>VFITX"
      lookup("TIP") == "VIPSX:2000-01-01>PRTNX:1997-01-01>VFITX"
      (The full tail is returned, not just the first hop.)

  test_malformed_entry_skipped
      Entry with no > separator is silently skipped; no exception raised.

  test_commented_out_entry_not_loaded
      The BIL entry is commented out; lookup("BIL") is None.
```

### `tests/model_store/test_model_store.py` — additions to existing file

```
TestParseTickerBackfill (new test class)

  test_inline_chain_two_hops
      Token: "SPY>VFINX"
      tc.ticker == "SPY", tc.backfill.ticker == "VFINX", tc.backfill.backfill is None

  test_inline_chain_three_hops
      Token: "SPY>VFINX>LZP|SPY"
      tc.ticker == "SPY"
      tc.backfill.ticker == "VFINX"
      tc.backfill.backfill.ticker == "SPY"
      tc.backfill.backfill.source == "LZP"

  test_inline_empty_tail_suppresses_backfill
      Token: "SPY>"
      tc.ticker == "SPY", tc.backfill is None
      Even if SPY is in the registry, backfill is None.

  test_inline_chain_with_date_bounds
      Token: "SPY:1993-01-01>VFINX:1988-01-01"
      tc.ticker == "SPY", tc.valid_from == date(1993, 1, 1)
      tc.backfill.ticker == "VFINX", tc.backfill.valid_from == date(1988, 1, 1)

  test_inline_chain_with_source_prefix
      Token: "YF|SPY>PV|VFINX"
      tc.source == "YF", tc.ticker == "SPY"
      tc.backfill.source == "PV", tc.backfill.ticker == "VFINX"

  test_registry_applied_when_no_inline_chain
      Mock BackfillRegistry.lookup("SPY") to return "VFINX".
      Token: "SPY" (no >)
      tc.ticker == "SPY", tc.backfill.ticker == "VFINX"

  test_registry_bypassed_when_inline_chain_present
      Mock BackfillRegistry.lookup to return "SOMETHING_ELSE".
      Token: "SPY>VFINX"
      tc.backfill.ticker == "VFINX"  (inline wins, not "SOMETHING_ELSE")

  test_registry_bypassed_when_empty_tail
      Mock BackfillRegistry.lookup("SPY") to return "VFINX".
      Token: "SPY>"
      tc.backfill is None  (explicit suppression wins over registry)

  test_no_backfill_when_not_in_registry
      BackfillRegistry with empty/no file.
      Token: "UNKNOWNXYZ"
      tc.backfill is None

  test_default_source_propagates_to_backfill
      Token: "SPY>VFINX", default_source="YF"
      tc.source == "YF", tc.backfill.source == "YF"
      (default_source flows through recursive parse)
```

### End-to-end smoke test

Add one integration test that constructs a minimal `TickerConfig` with a backfill
chain and calls `ModelStore._parse_ticker()` (or loads a test INI that uses `>`
syntax) to confirm the full chain is wired correctly. This does NOT need to actually
fetch data — it just verifies the `TickerConfig` tree is correct.

---

## What Does NOT Change

- `contracts.py` — `TickerConfig.backfill` already exists; no changes needed
- `fetcher.py` — already handles recursive `backfill` traversal; no changes needed
- `splice.py` — already handles ratio-adjusted splicing; no changes needed
- `market_data.py` — no changes needed in this phase
- All existing tests — must pass without modification
- All existing INI configs — no `>` present means registry is consulted;
  for any ticker not in `backfills.ini` the result is `backfill=None` (same as today)

---

## Definition of Done

- [ ] `backfill_registry.py` created and all `TestBackfillRegistry` tests pass
- [ ] `ModelStore._parse_ticker()` updated and all `TestParseTickerBackfill` tests pass
- [ ] All existing `model_store` tests still pass unchanged
- [ ] All existing tests across the full suite still pass (`python -m pytest`)
- [ ] `configs/backfills.ini` created with the full chain list above
- [ ] A model INI using `SPY>VFINX` can be loaded by `ModelStore` without error
  and produces a `TickerConfig` tree with `ticker="SPY"`, `backfill.ticker="VFINX"`

---

## Windows PowerShell Test Commands

```powershell
# Run model_store tests only
python -m pytest tests/model_store/ -v

# Run full suite
python -m pytest

# Run with logging to see backfill chain traversal
python -m pytest tests/model_store/ -v -s --log-cli-level=DEBUG
```

---

## Commit Message (suggested)

```
feat: backfill chain syntax and registry (Phase 1+2)

- Add > inline syntax to ModelStore._parse_ticker() for backfill chains
- Add BackfillRegistry loading configs/backfills.ini for default chains
- Priority: inline > chain > inline > suppression > registry > None
- Add configs/backfills.ini with 18 canonical ETF backfill chains
- BIL/^IRX deferred (yield-to-return transform not yet implemented)
- No changes to TickerConfig, Fetcher, splice, or any downstream layer
```
