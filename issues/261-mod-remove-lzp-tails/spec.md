# Remove LZP chain tails from the engine backfill catalog (#261)

**Type:** mod - config-only removal of un-shipped-source references from the
engine catalog
**Files:** `configs/backfills.ini`, `configs/tdm.ini`, `configs/adm.ini`,
`configs/riskfree.ini`, `docs/layers/model-store.md`,
`tests/model_store/test_riskfree.py`
**Branch:** mod/remove-lzp-tails  (this PR closes #261)
**Status:** GO v3 (approved for implementation; review #3 clean GO)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

#246 extracted the PV/LZP adapters into the lab's `tassall_user_sources`
package; the engine has zero PV/LZP code or config-key knowledge. The
engine's `configs/backfills.ini` still carries 28 chains ending in `LZP|`
tail tokens. That is wrong in principle: engine configs must only name
sources the engine ships. This change removes every `LZP|` reference from
the engine catalog and fixes the stale prose that still presents PV/LZP as
available options.

Evidence of the inconsistency (motivating context, not the goal): on a
clean checkout, every bare-ticker config (all 45 `assets.ini` asset models,
all 21 `portfolios.ini` shelf portfolios, anything inheriting
`defaults.ini`'s bare `benchmark_ticker: SPY`) fails with
`Source 'LZP' is not registered` the moment its chain is fetched. The
shipped TDM/ADM sections are unaffected (every ticker carries trailing `>`,
which suppresses the registry chain). Dev machines mask the failure: the
shared venv has `tassall_user_sources` installed and the engine root holds
pre-inversion `.tassall_cache/LZP/` and `.tassall_cache/PV/` contents.

The lab's own `backfills.ini` is a separate catalog that deliberately
diverges and keeps its LZP tails. This change is engine-only.

## Scope

In scope:
- `configs/backfills.ini`: drop `LZP|` tail segments, delete entries that
  become no-ops, rewrite the stale header prose.
- Stale comment cleanup in `configs/tdm.ini`, `configs/adm.ini`,
  `configs/riskfree.ini`.
- `docs/layers/model-store.md`: one example chain shows an LZP tail.
- `tests/model_store/test_riskfree.py`: one committed-catalog integration
  test asserts BIL's LZP tail; its expectation updates to the truncated
  chain (review #1 finding).

Out of scope (decided at review, 2026-08-29):
- The lab catalog (unchanged, keeps LZP).
- `riskfree.ini`'s `PV = CASHX` mapping: load-bearing - engine tests
  resolve RISKFREE under `source_override="PV"` through it.
- The PV-source fixtures in `configs/test/` (`tdm-test.ini`,
  `assets-test.ini`, `portfolios-test.ini`): hydration-level test material;
  source strings are opaque until fetch and labless CI is green with them.
- `configs/assets.ini` line ~278 commented-out PV block (deliberately
  commented provenance) and `configs/portfolios.ini` `[PV-*]` section
  names (names, not sources).
- Any chain-pruning engine code (no mechanism exists and none was asked
  for). No changes under `src/`; test changes are limited to the one
  expectation update named in Tests.
- Start-date floors: unchanged everywhere. Truncated chains floor later
  for a few bare tickers (TIP via VIPSX ~2000, DBC via PCRIX ~2002, the
  deleted-entry tickers at their own inceptions ~2007); those become
  flagged-but-kept leading gaps, which is the standing house policy.
- `defaults.ini` is untouched: `off_calendar_sources: FRED|DTB3 YF|GC=F`
  names segments that survive truncation.

## Design

### 1. Chain edits in `configs/backfills.ini` `[BACKFILLS]`

Simple truncation, no chain rework: remove only the `LZP|<TICKER>` tail
segment (always the last segment). 21 chains truncate:

```
BIL  = BIL>FRED|DTB3
BND  = BND>VBMFX
DBC  = DBC>PCRIX
EEM  = EEM>VEIEX
EFA  = EFA>VTMGX
GLD  = GLD>YF|GC=F
HYG  = HYG>VWEHX
IEF  = IEF>VFITX
IJH  = IJH>VIMSX>YF|^MID
IJR  = IJR>NAESX
IJS  = IJS>VISVX
IWM  = IWM>YF|^RUT
QQQ  = QQQ>YF|^NDX
SCZ  = SCZ>VINEX
SHY  = SHY>VFISX
SPY  = SPY>VFINX
TIP  = TIP>VIPSX
TLT  = TLT>VUSTX
VEU  = VEU>VGTSX
VNQ  = VNQ>VGSIX
VTI  = VTI>VTSMX
```

Seven chains whose only tail is LZP would become self-referential no-ops
(`BNDX = BNDX>LZP|BNDX` -> `BNDX = BNDX`); the registry stores chain tails,
so a primary-only entry adds nothing. Delete these entries outright:

```
BNDX, CWB, EFV, EMB, LQD, PFF, VT
```

The remaining 17 entries (AOA, AOK, AOM, AOR, GSG, IWD, IWF, VXUS, XLB,
XLE, XLF, XLI, XLK, XLP, XLU, XLV, XLY) are LZP-free and unchanged. The
file ends with 38 entries. Preserve the existing alignment style (padded
`KEY  = VALUE`).

### 2. Header rewrite in `configs/backfills.ini`

The current header claims the file is generated from
`docs/AssetBackfills.xlsx` ("SOURCE OF TRUTH ... Do not hand-edit") and
carries an LZP caveat. Both are stale: the workbook moved to the lab in the
#70 inversion (`../tassall-lab/docs/AssetBackfills.xlsx`) and after this
change the engine catalog deliberately diverges from it. Replace the header
with prose stating:

- This is the engine's frozen example catalog; chains name only sources
  the engine ships (YF, FRED; TIINGO segments would also be legal but none
  are registered today).
- The maintainer's full research catalog (with deep monthly LZP history)
  lives in the lab repo and deliberately diverges; its
  `docs/AssetBackfills.xlsx` workbook is that catalog's source of truth,
  not this file's.
- Keep the existing Format and Rules blocks (inline `>` overrides the
  registry; trailing `>` suppresses it; grammar line) verbatim.
- Keep the index-ticker caveat (^NDX, ^MID, ^RUT, ^SPGSCI price-return
  only) verbatim; drop the LZP monthly-reconstruction caveat.

Plain hyphens only, no em-dashes, in all new prose.

### 3. Stale comment cleanup

`configs/tdm.ini` DEFAULT block, last comment line (the wrap point differs
between the two files; edit only the PV/LZP clause):

```
; the backfill chains plus the optional TIINGO/PV/LZP sources.
```
becomes
```
; the backfill chains (YF fund/index history) or the optional TIINGO source.
```

`configs/adm.ini` DEFAULT block, last comment line:

```
; needs the backfill chains plus the optional TIINGO/PV/LZP sources.
```
becomes
```
; needs the backfill chains (YF fund/index history) or the optional TIINGO
; source.
```
(or rewrap to keep it one line; keep the leading `; needs` intact).

`configs/riskfree.ini` header comment (lines 3-6) currently reads:

```
# BIL's full FRED|DTB3>LZP|BIL chain comes from backfills.ini.
# The YF mapping suppresses that chain (trailing >) so the default no-key
# setup stays YF-only; BIL history then floors at its 2007 inception.
```
becomes
```
# BIL's registered FRED|DTB3 chain comes from backfills.ini.
# The YF mapping suppresses that chain (trailing >) so the default no-key
# setup stays YF-only; BIL history then floors at its 2007 inception.
```

The `[RISK_FREE]` mappings themselves (`PV = CASHX`, `TIINGO = BIL`,
`YF = BIL>`) are unchanged.

### 4. Doc example

`docs/layers/model-store.md` line ~311: the bullet "Chains recurse to any
depth: `SPY>VFINX>LZP|SPY`." illustrates chain depth and source-prefixed
segments. Replace the example with `IJH>VIMSX>YF|^MID` - a real
post-change catalog chain that keeps both illustrative properties (three
segments, a source-prefixed segment). No
other engine doc changes: `docs/USAGE.md`'s PV/LZP passage correctly
describes them as optional user-source packages that fail fast when
unregistered (accurate post-#246 behavior), and `docs/DECISIONS.md` history
is never edited.

### 5. Behavior notes (expected, accepted)

- TDM/ADM results are byte-identical (their chains are suppressed).
- Bare-ticker shelf models change where LZP data previously backfilled
  deep history: chains now floor at their YF fund/index segment. On a
  machine with the lab package and warm caches this is a result change vs
  pre-change runs; on a clean checkout it is the difference between
  failing and running. Both are the intent of the change.
- Leading coverage gaps produced by the later floors are flagged-but-kept
  (standing policy; no strict-coverage mode).

## Tests

One test changes (review #1 finding):
`tests/model_store/test_riskfree.py::TestRiskFreeIntegration::test_committed_map_resolves_per_source`
constructs `ModelStore(config_dir=Path("configs"))` and asserts, through
the real committed catalog, that TIINGO's RISKFREE (bare BIL) carries the
chain `FRED|DTB3` then `LZP|BIL` (lines ~165-168). Update the TIINGO block
to assert the surviving truncated chain and the absence of a further tail:

```python
assert tiingo.backfill is not None
assert (tiingo.backfill.source, tiingo.backfill.ticker) == ("FRED", "DTB3")
assert tiingo.backfill.backfill is None
```

The YF (`BIL>` suppressed) and PV (`CASHX`) blocks in that test are
unaffected. All other LZP-mentioning tests use inline chain strings or
mocked registries and test source-agnostic chain mechanics (e.g.
`tests/model_store/test_model_store.py:614` parses an inline
`SPY>VFINX>LZP|SPY` token; `tests/market_data/test_registry.py` asserts
`"LZP" not in registry` on a labless install); they stay unchanged. If any
OTHER test turns out to assert a real-catalog chain shape, that is a
finding to raise, not silently patch.

Acceptance criteria:

1. Searching `configs/` for `lzp` (case-insensitive) finds nothing - with
   ripgrep, `rg -n -i lzp configs` where the no-match exit status counts
   as success. Additionally, none of the seven deleted keys (BNDX, CWB,
   EFV, EMB, LQD, PFF, VT) appears in `[BACKFILLS]`, and the section has
   exactly 38 entries (proof the seven were deleted, not left as
   primary-only no-ops).
2. Full suite green: `python -m pytest tests/`.
3. Real CLI runs from the engine root, after deleting the stale
   `.tassall_cache/LZP/` and `.tassall_cache/PV/` directories (pre-#70
   artifacts that mask failures; they must not be recreated by the runs):
   - `tassall TDM` and `tassall ADM` - run clean, results unchanged.
   - `tassall DS-Lazy` (bare VTI VNQ EFA EEM TIP SHY - six truncated
     chains) - runs clean; leading-gap flags for TIP are acceptable.
   - `tassall FA-Ultimate` (includes EFV, a deleted entry, plus IWD, an
     untouched chain) - runs clean.
   - Review-implementation addendum (2026-08-29): the two shelf runs
     above must pass `--set start_date=2008-01-01`. Bare 1998-window runs
     fail in Analytics on missing risk-free returns 1998-2007 - a
     pre-existing condition orthogonal to this change: `riskfree.ini`'s
     deliberate `YF = BIL>` suppression (#70) floors the default
     risk-free at BIL's 2007 inception regardless of the registry chain,
     and Analytics requires risk-free coverage for every portfolio
     period (leading-gap tolerance applies to assets only). The 2008
     start exercises every chain category this change touches. Whether
     to unsuppress the now-LZP-free `BIL>FRED|DTB3` default is a
     candidate follow-up issue, out of scope here.
   - `tassall HB-Permanent` (bare VTI TLT BIL GLD - exercises the
     FRED|DTB3 and YF|GC=F surviving segments) - runs clean.
   (Shelf sections are `status: excluded`; naming a section explicitly
   still runs it.)
4. After the runs, `.tassall_cache/` contains no `LZP/` or `PV/`
   directory (proof nothing consulted those sources).
5. Local CI gate set clean: `ruff format .`, `ruff check .`, `mypy src/`,
   `pytest`, `xenon --max-absolute B --max-modules B --max-average A src/`,
   `pip-audit -r requirements.txt` (config-only change, but the gate set
   runs regardless).

## Constraints

- Config and doc files plus the one test expectation named in Tests; no
  changes under `src/`. No production-code changes, so the xenon complexity
  gate is unaffected but still runs in the gate set.
- House prose style: plain hyphens, no em-dashes, in every new or edited
  comment line.
- Registry keys and the chain grammar are untouched; this edits catalog
  data only.

## Docs

- `docs/layers/model-store.md`: the example-chain edit above (in this
  change, not deferred to close).
- `docs/DECISIONS.md` at close (via /close-issue): short entry titled
  along the lines of "Engine backfill catalog names engine-shipped sources
  only (#261)", recording the principle, the truncate-vs-rework decision,
  the seven deleted entries, and narrative supersession of the earlier
  BIL risk-free carve-out entry (~line 1485) that discussed keeping LZP
  tails; never edit that old entry.
- No guardrail changes: `CLAUDE.md` hard rules do not mention backfill
  chain contents.

## Files

- `configs/backfills.ini` - 21 truncations, 7 deletions, header rewrite
- `configs/tdm.ini` - one comment line
- `configs/adm.ini` - one comment line
- `configs/riskfree.ini` - one comment line
- `docs/layers/model-store.md` - one example chain
- `tests/model_store/test_riskfree.py` - TIINGO committed-catalog chain
  expectation (review #1)

## Deferred

- Any chain-pruning or source-aware validation mechanism in engine code.
- Any floor/start-date adjustments to example models.
- Cleanup of `configs/test/` PV fixtures or `riskfree.ini` PV mapping
  (deliberate non-targets, see Scope).
- The engine-root `.tassall_cache/LZP/` and `.tassall_cache/PV/` deletion
  is a verification step, not a repo change (the cache is gitignored).
