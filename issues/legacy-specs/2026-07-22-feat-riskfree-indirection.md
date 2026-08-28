# Kickoff: Source-Agnostic Risk-Free Indirection (RISKFREE), + CASH=0%

> **SUPERSEDED 2026-07-26:** TIINGO/YF now map to bare `BIL` so `RISKFREE`
> inherits BIL's full `BackfillRegistry` chain. See `docs/DECISIONS.md`.

Issue: **#73, Cluster B** (Cluster A — CHECKING, CD — already shipped in #72/#74).
Label: `feat`. Suggested branch: `feat/riskfree-indirection`. This PR should
close #73.

Covers issue items 3 (source-agnostic risk-free indirection), 4 (the synthetic
risk-free token, renamed from the issue's `MMKT` to `RISKFREE`), and 5 (`CASH` =
literal 0%). They are interdependent and land as one PR.

> **Revision 2** — folds Codex spec-review #1 (NO-GO). Material changes: PV maps to
> `CASHX` via a local PV-data file rename (PV's series is actually named `CASH`, not
> `CASHX`); risk-free map values are full chain tokens so Tiingo/YF resolve to
> `BIL>FRED|DTB3` (avoids a new gitignored-LZP dependency); map keys are UPPERCASE
> (hydration upper-cases the source); error message drops the unavailable model
> name; a dedicated `riskfree_registry.py` module is added; inline-`>` grammar on
> RISKFREE is preserved; the full committed-config migration inventory is enumerated;
> the `source: FRED` test-support default is pinned.
>
> **Revision 3** — folds Codex spec-review #2 (NO-GO). The PV series rename breaks
> `CASH` used as a *held defensive asset* too, not just risk-free pins: `ADM-CASH`,
> `TDM-PV`, and `TDM-CASH-GOLD` reference `PV|CASH` in `defensive_tickers` and are
> now migrated (faithful `PV|CASH → PV|CASHX`). Registry validation now rejects
> `RISKFREE` appearing anywhere in a map value (not only when the whole value is
> `RISKFREE`) and rejects a source-prefixed map head (double-prefix). Stray marker
> removed.

---

## Context (corrected premise)

The issue text says "Today `CASH` is the PV `CASHX` money-market proxy used as the
risk-free ticker." **That migration already happened** (2026-05-01,
`docs/specs/2026-05-01-feat-fred-dtb3-rf.md`): the default risk-free is now
`FRED|DTB3` in both `contracts.py` and `configs/defaults.ini`. There is no live
`[CASH]` model or committed `CASH` data file; `[CASHX]` is commented out in
`configs/assets.ini`.

**PV's risk-free series is named `CASH`, not `CASHX`.** A prior owner decision moved
PV's money-market export to the bare name `CASH` (local file `data/custom/PV/CASH.xlsx`,
cached `PV/CASH.csv`); there is no `CASHX` file. The analytics golden comment
(`tests/analytics/test_analytics.py:264`) corroborates this ("PV:CASH monthly
returns"). This spec **renames that PV series back to `CASHX`** (see Migration) so
the bare name `CASH` is fully freed for the new 0% asset with no bare-ticker
collision.

The name `CASH` is "reserved" today by:
1. `utilities/sync_assets.py` — `CASH_PLACEHOLDERS = frozenset({"CASH", "CASHX"})`.
2. Committed configs pinning `risk_free_ticker: CASH` under PV: `configs/tdm.ini`
   (`TDM-PV`), `configs/adm.ini` (`ADM-PV`), `configs/test/VFINX-TEST.ini`.
3. Pervasive use as a synthetic risk-free ticker built directly as
   `TickerConfig(ticker="CASH", source="PV")` across `tests/` (allocation, analytics,
   indicators, lbp, simulation, orchestrator, cli-sweep, ...). These bypass INI
   parsing and are functionally unaffected (see Migration §4).

### The real requirement (why a backfill chain does NOT solve it)

The risk-free *intent* maps to a **different underlying asset per data source**:

| Data source | Risk-free asset it actually carries |
|-------------|-------------------------------------|
| PV          | `CASHX` (PV's own money-market series, after the rename) |
| Tiingo      | no CASHX → use `BIL` (a real 1–3mo T-bill ETF) |
| YF          | `BIL` |

A backfill chain (`configs/backfills.ini`) is **source-independent** — it maps one
primary ticker to a fixed chain — so it cannot express "CASHX under PV but BIL under
Tiingo." The goal is that a model references **one logical token** and never needs a
`-PV` variant or a hand-swapped risk-free asset when its data source changes. This is
a *source-conditional alias*, resolved at model-parse time.

---

## Scope

### In scope
1. A reserved logical token **`RISKFREE`**, resolved source-conditionally in the
   Model Store to a concrete ticker (with optional backfill chain).
2. A **risk-free resolution registry** (`RiskFreeRegistry`) — a built-in default
   source→token map, optionally overridden by `configs/riskfree.ini`.
3. Flip the **INI default** `risk_free_ticker` to `RISKFREE`.
4. Free the `CASH` name; add **`CASH` = literal 0%** as a CUSTOM asset
   (`custom_data/CASH.csv`), keeping `CHECKING` alongside it.
5. Update `utilities/sync_assets.py` placeholder handling and scan skip-set.
6. Migrate committed configs / fixtures per the Migration inventory.
7. Docs sync: `docs/layers/model-store.md`, `docs/layers/market-data.md`,
   `docs/DECISIONS.md`, and `utilities/specs/2026-07-17-mod-sync-assets.md`.

### Out of scope / deferred
- Renaming internal code vocabulary (`rf_ticker`, `risk_free_ticker`,
  `_show_risk_free_tab`, ...) — `RISKFREE` is only a config-surface token.
- Any change to the backfill mechanism itself.
- New data sources or risk-free assets beyond the PV/Tiingo/YF map.
- Private-asset relocation (#70), cache relocation (#71).

---

## Design

### 1. The `RISKFREE` token and its resolution

`RISKFREE` is a **reserved ticker symbol** that never names a real asset. It is
resolved inside `ModelStore._parse_ticker`
(`src/tassall/model_store/model_store.py:761`) as a **pre-substitution, immediately
before Step 1 (the `>` split at line ~782)**, so the resolved token flows through the
rest of the parser unchanged — including the backfill-registry lookup on the
*resolved* ticker.

Given a token whose bare ticker symbol is `RISKFREE` (case-insensitive):
- **Lookup source** = the token's explicit source prefix if present
  (`PV|RISKFREE` → look up `PV`), else the model's `default_source`. The source
  arriving here is already UPPERCASE (hydration upper-cases it at
  `model_store.py:379`); registry keys are UPPERCASE (`PV`, `TIINGO`, `YF`). Match
  case-insensitively to be safe.
- Look up that source in `RiskFreeRegistry` → a **map value** that is itself a full
  ticker token *without a leading source prefix* (e.g. `CASHX`, or a chain
  `BIL>FRED|DTB3`).
- **Preserve** any `valid_from`/`valid_to` bounds and any inline `>`-tail from the
  original RISKFREE token, and reattach them to the rewritten token.
- Build the replacement token `{lookup_source}|{map_value}` (+ preserved bounds/tail)
  and re-parse it as a normal top-level token (`_from_registry` unchanged — RISKFREE
  is only expected at top level). Because the parser splits `>` before `|`, a map
  value like `BIL>FRED|DTB3` yields `TIINGO|BIL>FRED|DTB3` → head `TIINGO|BIL`, tail
  `FRED|DTB3`. Correct.
- If the source is **not** in the registry → raise `ModelError` (no model name — the
  parser has no model context), e.g.:
  `RISKFREE has no risk-free asset mapped for source '<SOURCE>'. Add it to `
  `configs/riskfree.ini or pin risk_free_ticker to an explicit source|ticker.`

Grammar notes (preserve existing behavior; test each):
- `RISKFREE>` (empty tail) → resolve, then suppress the resolved ticker's registered
  backfill (meaningful — the existing empty-tail suppression rule applies to the
  rewritten token).
- `RISKFREE>FRED|DTB3` → resolve, then override backfill with the given chain.
- `PV|RISKFREE` → explicit prefix chooses the map source → `PV|CASHX`.
- `RISKFREE:2005-01-01` → bounds preserved onto the resolved ticker.
- Reject a map value that contains `RISKFREE` **anywhere** (not just when the whole
  value equals it) — e.g. `BIL>RISKFREE` would recurse indefinitely — with a clear
  `ModelError`.
- Reject a map value with a **leading source prefix** (e.g. `YF|BIL>FRED|DTB3`): map
  values are source-less because the `[RISK_FREE]` key already supplies the source;
  prepending it would double-prefix. Validate at registry-load or resolve time.

Resolution is uniform in `_parse_ticker`, so `RISKFREE` technically works in any
ticker field; its intended use is `risk_free_ticker`. Document that.

### 2. `RiskFreeRegistry`

New module `src/tassall/model_store/riskfree_registry.py`, mirroring
`BackfillRegistry`. A **built-in default map** plus an **optional file override**:

```python
_DEFAULT_RISK_FREE_MAP = {
    "PV": "CASHX",
    "TIINGO": "BIL>FRED|DTB3",
    "YF": "BIL>FRED|DTB3",
}
```

- Built-in map means resolution works in config dirs (e.g. `configs/test/`) that ship
  no `riskfree.ini` — deliberate, to minimize fixture churn.
- Optional `configs/riskfree.ini` overrides/extends it, loaded from
  `{config_dir}/riskfree.ini` exactly as `BackfillRegistry` loads
  `{config_dir}/backfills.ini` (constructed alongside it at `model_store.py:113`):

```ini
# configs/riskfree.ini — logical RISKFREE token -> concrete risk-free asset per source.
# Format:  SOURCE = TOKEN
#   SOURCE — a data-source registry key (UPPERCASE: PV, TIINGO, YF, ...)
#   TOKEN  — a ticker token WITHOUT a leading source prefix; may carry a > backfill
#            chain, parsed with the same grammar as model-config tokens.
[RISK_FREE]
PV     = CASHX
TIINGO = BIL>FRED|DTB3
YF     = BIL>FRED|DTB3
```

- The `TIINGO`/`YF` values use `BIL>FRED|DTB3` rather than BIL's registry chain
  (`BIL>FRED|DTB3>LZP|BIL`) **on purpose**: the LZP tail is gitignored, so relying on
  it would give every default model a clean-checkout dependency on LZP data. Capping
  the risk-free tail at `FRED|DTB3` keeps the exact FRED dependency models already
  have today and needs no LZP. (Pre-1972 risk-free is irrelevant for 1998-start
  models.)
  **SUPERSEDED 2026-07-26:** This rationale no longer describes current behavior.
  See `docs/DECISIONS.md`.
- Add `riskfree.ini` to `_INDEX_SKIP_FILENAMES` (`model_store.py:62`) so it is never
  scanned as a model file (gates both scan paths, `:77` and `:258`).

### 3. Default flip

- `configs/defaults.ini`: `risk_free_ticker: FRED|DTB3` → `risk_free_ticker: RISKFREE`.
- `model_store.py`: the `raw.get("risk_free_ticker", "FRED|DTB3")` literal fallback
  (`:452`) → `"RISKFREE"` for consistency (rarely fires — configparser DEFAULT
  inheritance supplies it).
- `contracts.py`: the `Model.risk_free_ticker` dataclass `default_factory` (`:377`)
  **stays** `TickerConfig(ticker="DTB3", source="FRED")`. It is a static default for
  programmatically-built Models and cannot be source-conditional (no source context
  at construction). Intentional asymmetry: **INI default = RISKFREE (source-adaptive);
  dataclass default = concrete FRED|DTB3.** `tests/test_contracts.py:33` should keep
  asserting `FRED|DTB3`.

With `configs/defaults.ini` `source: Tiingo`, the *effective* default risk-free for a
plain model becomes `Tiingo|BIL` chaining to `FRED|DTB3`. **This shifts every unpinned
reference model's risk-free from DTB3 to BIL(+DTB3).** No test breaks from this
(analytics goldens are static constants fed directly into `MetricsResult`, not
pipeline-resolved; the only breakage is default-value assertions — see Migration), but
live backtest results move slightly. Accepted by the owner.

### 4. `CASH` = literal 0%

Exactly the shipped CHECKING pattern:
- `custom_data/CASH.csv` — header `date,return`, all-zero monthly returns over the same
  span as `custom_data/CHECKING.csv` (1970-01-31 → current last month); flat index at
  1.0.
- `configs/assets.ini` — add `[CASH]`: `ticker: CUSTOM|CASH` (strategy `ASSET`
  inherited), with a description distinguishing it from CHECKING, e.g. "Literal 0% cash
  line (money under the mattress) — the honest floor showing the opportunity cost of
  holding cash." Keep `[CHECKING]`.
- Both plot as identical flat lines; they differ only in label/narrative. Owner
  confirmed keep both — both are losing options for holding money.
- No new plumbing — reuses `CustomSource` / `custom_data_dir` already shipped.

### 5. `utilities/sync_assets.py`

`CASH` is now a real asset, not a placeholder. Update:
- `CASH_PLACEHOLDERS = frozenset({"CASHX", "RISKFREE"})` — drop `CASH`, add the new
  synthetic token `RISKFREE`, keep `CASHX` (`sync_assets.py:24`, consumed at `:126`).
- Exclude `riskfree.ini` from the config scan alongside `backfills.ini`
  (`sync_assets.py:108`), so the inherited `RISKFREE` default is never scraped as an
  asset (the placeholder set is a second guard, but skip the file too for parity).
- Update the prose in `utilities/specs/2026-07-17-mod-sync-assets.md:25` (still defines
  both `CASH` and `CASHX` as placeholders).
- Update `utilities/tests/test_sync_assets.py:184-191` (`CASH`/`CASHX` placeholder
  assertions) to the new set.

---

## Migration (enumerated — resolve explicitly, do not guess)

### Owner-performed local data step (not committed; `data/` is gitignored)
Rename PV's money-market series `CASH` → `CASHX`: `data/custom/PV/CASH.xlsx` →
`CASHX.xlsx`, and remove the stale cached `PV/CASH.csv` (or `--force-refresh`). After
this, `PV|CASHX` fetches; `PV|CASH` no longer exists. **The implementation must not
proceed to verification until this rename is done locally**, or PV-source runs will
fail on a missing `CASHX`.

### Committed configs pinning `CASH` as the risk-free ticker (migrate the pin)
- `configs/tdm.ini` — `TDM-PV` `risk_free_ticker: CASH` (`:34`) → `RISKFREE`
  (resolves to `PV|CASHX` under its PV source).
- `configs/adm.ini` — `ADM-PV` `risk_free_ticker: CASH` (`:40`) → `RISKFREE`.
- `configs/test/VFINX-TEST.ini` — `risk_free_ticker: CASH` (`:14`, `source: PV`) →
  `RISKFREE`.

### Committed configs holding `CASH` as a defensive asset (faithful series rename)
These reference the PV cash **series as a held asset**, not the risk-free position, so
they migrate to the renamed series `PV|CASHX` (behavior-preserving — same underlying
data, new name), NOT to the new 0% `CUSTOM|CASH`:
- `configs/adm.ini` — `ADM-CASH` `defensive_tickers: VUSTX PV|CASH` (`:21`) →
  `VUSTX PV|CASHX`.
- `configs/tdm.ini` — `TDM-PV` `defensive_tickers: VBMFX CASH` (`:32`, bare under
  `source: PV`) → `VBMFX CASHX`.
- `configs/tdm.ini` — `TDM-CASH-GOLD` `defensive_tickers: VBMFX LZP|GLD PV|CASH`
  (`:44`) → `VBMFX LZP|GLD PV|CASHX`.

> Optional follow-up (NOT in this PR): these `-CASH`/`-PV` defensive holdings and the
> `-PV` variants exist because of source-swapping — the exact pain #73 targets. They
> could later use `RISKFREE` in `defensive_tickers` to become source-agnostic (holding
> the risk-free asset defensively is standard Dual Momentum). Deferred to keep this
> PR's blast radius controlled; flag for owner decision.

### Portfolio component `CASH` under Tiingo (owner-corrected; latent bug)
`configs/portfolios.ini` `[HB-Permanent]` held bare `CASH` in `tickers` under the
default Tiingo source (`:62`). This is the Permanent Portfolio's 25% cash sleeve
(intended: short-term T-bills), but `Tiingo|CASH` **silently resolved to Pathward
Financial, Inc. (CASH), a real equity** — the sleeve was 25% bank stock, not cash.
Corrected to `BIL` directly (owner edited `portfolios.ini`). This is a held
allocation, not the risk-free position, so it uses `BIL` (not `RISKFREE`). A concrete
illustration of the ambiguous-bare-name hazard this cleanup removes; worth a line in
the DECISIONS addendum.

### Committed configs that change via the default flip (verify, no edit needed)
All resolve through the built-in map; none has a default source outside {PV, TIINGO,
YF}, so none raises:
- `configs/adm.ini` — `ADM`, `ADM-CASH` → `BIL(+DTB3)`; `ADM-ETF` already pins BIL.
- `configs/tdm.ini` — `TDM`, `TDM-CASH`, `TDM-CASH-GOLD` → `BIL(+DTB3)`; `TDM-ETF`
  pins BIL; the two LZP models pin BIL (safe).
- `configs/baa.ini`, `configs/portfolios.ini`, `configs/assets.ini` — all inherit
  Tiingo → `BIL(+DTB3)`.
- `configs/test/ADM-Test.ini`, `BAA-TEST.ini`, `PORTFOLIO-TEST.ini` — DTB3 → `BIL`.
- `configs/test/TDM-TEST.ini` — `source: PV`, unpinned → `PV|CASHX`.

### Test assertions to update (flag, do not silently rewrite goldens)
- `tests/model_store/test_model_store.py:122` — old-default (`FRED|DTB3`) assertion for
  `TDM-TEST` → new resolved value.
- `tests/model_store/test_model_store.py:644` — `_CONFIGURED_DEFAULTS` sets
  `source: FRED` with no pin; under the flip that resolves `FRED|RISKFREE` → unmapped
  → `ModelError` (breaks tests at `:682`, `:704`). Add `risk_free_ticker: FRED|DTB3`
  to `_CONFIGURED_DEFAULTS` (FRED is deliberately unmapped).
- Any other assertion on the old `FRED|DTB3` default surfaced by the run.

### Direct `TickerConfig(ticker="CASH", source="PV")` fixtures (leave, with one exception)
These construct the config in code and bypass INI resolution, so they are mechanically
safe and should **not** be mass-renamed. Exception:
`tests/presentation/test_cli_sweep.py:410` represents a config-surface risk-free
override and should use `RISKFREE` for semantic accuracy.

### Cosmetic (avoid staleness; not behavioral)
- `src/tassall/presentation/excel.py:630` and `docs/DECISIONS.md:513` use `CASH` as a
  risk-free example — reword to avoid implying `CASH` is still the risk-free name.
- `tests/analytics/test_analytics.py:264` comment says "PV:CASH" — update to
  "PV:CASHX" (constants are static; comment only).

---

## Files

### Create
- `src/tassall/model_store/riskfree_registry.py` — `RiskFreeRegistry` (built-in map +
  optional `configs/riskfree.ini`).
- `custom_data/CASH.csv` — all-zero monthly returns (CHECKING clone).
- `configs/riskfree.ini` — `[RISK_FREE]` source→token override table.
- `tests/model_store/test_riskfree.py` — resolution + registry coverage.

### Modify
- `src/tassall/model_store/model_store.py` — RISKFREE pre-substitution in
  `_parse_ticker`; construct `RiskFreeRegistry` in `__init__`; `riskfree.ini` →
  `_INDEX_SKIP_FILENAMES`; `risk_free_ticker` literal fallback → `"RISKFREE"`.
- `configs/defaults.ini` — `risk_free_ticker: RISKFREE`.
- `configs/assets.ini` — add `[CASH]` (`ticker: CUSTOM|CASH`).
- `configs/tdm.ini`, `configs/adm.ini`, `configs/test/VFINX-TEST.ini` — migrate the
  `CASH` risk-free pins to `RISKFREE`, and the `PV|CASH` **defensive holdings**
  (`ADM-CASH`, `TDM-PV`, `TDM-CASH-GOLD`) to `PV|CASHX`.
- `utilities/sync_assets.py` — placeholder set + `riskfree.ini` scan skip.
- Test assertions/fixtures per Migration.
- `docs/layers/model-store.md`, `docs/layers/market-data.md`, `docs/DECISIONS.md`,
  `utilities/specs/2026-07-17-mod-sync-assets.md`.

### Leave unchanged
- `contracts.py` `Model.risk_free_ticker` dataclass default (stays `FRED|DTB3`).
- Internal risk-free code vocabulary across layers; `excel.py` `_show_risk_free_tab`
  logic (RISKFREE never reaches it).

---

## Test Coverage / Acceptance

- **Resolution:** `RISKFREE` under `PV` → `CASHX`/`PV`; under `TIINGO` → `BIL`/`TIINGO`
  with backfill `FRED|DTB3`; under `YF` → `BIL`/`YF` with backfill `FRED|DTB3`.
- **Backfill from map value:** the `TIINGO|BIL>FRED|DTB3` rewrite yields
  `TickerConfig(ticker="BIL", source="TIINGO", backfill=TickerConfig("DTB3","FRED"))`
  and does **not** pick up LZP.
- **Explicit prefix (casing):** `PV|RISKFREE` → `PV|CASHX`; case-insensitive source.
- **Inline tail grammar:** `RISKFREE>` suppresses the resolved backfill;
  `RISKFREE>FRED|DTB3` overrides it.
- **Date bounds preserved:** `RISKFREE:2005-01-01` carries `valid_from` onto the
  resolved ticker.
- **Unmapped source:** `RISKFREE` under `FRED` → `ModelError` with the actionable
  message.
- **Registry file override:** a `configs/riskfree.ini` (or temp-dir) `[RISK_FREE]`
  entry overrides the built-in default; absent file → built-in default resolves.
- **Self-alias / malformed target:** `PV = RISKFREE`, `TIINGO = BIL>RISKFREE`
  (RISKFREE anywhere in the value), a source-prefixed head `YF = YF|BIL`, or an empty
  value → `ModelError`.
- **Index skip (both scan paths):** `riskfree.ini` is never returned as a model by
  `resolve_all()` nor a per-call `config_dir` scan.
- **Default flip:** an unpinned model with `source: Tiingo` resolves to `BIL(+DTB3)`.
- **Orchestrator override:** `--set risk_free_ticker=RISKFREE` (or sweep) resolves via
  `_parse_ticker` (`orchestrator.py:526`).
- **CASH asset:** `[CASH]` loads as `TickerConfig(ticker="CASH", source="CUSTOM")`;
  `custom_data/CASH.csv` yields a flat index at 1.0 (0% returns).
- **sync_assets:** `CASH` eligible; `RISKFREE`/`CASHX` excluded
  (`utilities/tests/test_sync_assets.py`).
- Full suite green: `python -m pytest`.

---

## Docs — DECISIONS.md addendum (draft)

`## [2026-07-22] Source-conditional risk-free indirection (RISKFREE)`

Record: why a source-conditional alias rather than a backfill chain (chains are
source-independent; the risk-free asset differs per source — CASHX/BIL); the built-in
default map + optional `configs/riskfree.ini` override; map values as chain tokens and
why Tiingo/YF cap at `BIL>FRED|DTB3` (avoid a gitignored-LZP default dependency); the
`MMKT → RISKFREE` naming choice (DM compares against the *risk-free rate*, not a
money-market fund; `RF` rejected for colliding with a real ticker); the INI default
flip to `RISKFREE` (dataclass default stays concrete `FRED|DTB3`) and the resulting
DTB3→BIL results shift; the PV series rename `CASH → CASHX`; and `CASH` repurposed to a
literal 0% CUSTOM asset kept alongside CHECKING. Note the latent bug this surfaced:
bare `CASH` under Tiingo silently bound to Pathward Financial (CASH) equity in
`HB-Permanent`, corrected to `BIL` — motivation for reserving/validating ambiguous
names. Supersede the 2026-05-01 DTB3 entry narratively — do not edit it.

---

## Verification (Windows / PowerShell)

```powershell
.venv\Scripts\Activate.ps1
# (owner) rename PV data CASH -> CASHX and clear its cache first
python -m pytest tests/model_store/ -v
python -m pytest
tassall CASH --generate-excel        # flat 0% line
tassall TDM --generate-excel         # resolves RISKFREE -> Tiingo|BIL(+DTB3)
tassall TDM-PV --generate-excel      # resolves RISKFREE -> PV|CASHX (post-rename)
```

---

## Definition of Done

- [ ] `RISKFREE` resolves source-conditionally in `_parse_ticker` (bounds + inline
      tail preserved); resolved ticker keeps its backfill; unmapped source →
      `ModelError`; self-alias/malformed → `ModelError`.
- [ ] `RiskFreeRegistry`: built-in default map + optional `configs/riskfree.ini`;
      `riskfree.ini` skipped from model indexing (both scan paths).
- [ ] `configs/defaults.ini` default flipped to `RISKFREE`; `_CONFIGURED_DEFAULTS`
      test support pinned to `FRED|DTB3`.
- [ ] `[CASH]` + `custom_data/CASH.csv` added (flat 0%); `[CHECKING]` retained.
- [ ] Committed `CASH` risk-free pins (`TDM-PV`, `ADM-PV`, `VFINX-TEST`) migrated to
      `RISKFREE`; `PV|CASH` defensive holdings (`ADM-CASH`, `TDM-PV`, `TDM-CASH-GOLD`)
      migrated to `PV|CASHX`; PV data renamed `CASH → CASHX` locally.
- [ ] `utilities/sync_assets.py` placeholder set + scan skip updated; its spec prose
      and tests updated.
- [ ] Old-default test assertions updated; `cli_sweep` override uses `RISKFREE`.
- [ ] `docs/layers/model-store.md`, `docs/layers/market-data.md`, a `docs/DECISIONS.md`
      addendum, and the sync-assets spec updated same session.
- [ ] Full suite green.
