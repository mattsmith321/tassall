# BAA_MISSING_INDICATORS_BUGFIX.md

**Type:** Bugfix
**Files:** `configs/reference/BAA-B-YF.ini`, `configs/reference/BAA-A-YF.ini`,
`configs/test/BAA-TEST.ini`

---

## Problem

Running `tassall BAA-B-YF` crashes with:

    TypeError: Index must be a MultiIndex

The possession universe DataFrame in `IndicatorData` is a flat empty
`pd.DataFrame()` rather than a MultiIndex-column DataFrame. `_extract_scores()`
then fails calling `.xs("lbp_score", axis=1, level="indicator")` on it.

---

## Root Cause

`IndicatorLayer.compute()` only appends LBP scores to `frames` when
`"LBP" in model.indicators`. If `model.indicators` is empty, `frames` is
empty, and `_build_multiindex_df([])` returns `pd.DataFrame()` — a flat
empty DataFrame with no MultiIndex columns.

The BAA reference INI files (`BAA-B-YF.ini`, `BAA-A-YF.ini`) and the test
fixture (`BAA-TEST.ini`) are missing the `indicators: LBP` field. The field
was present in `TDM.ini` and `TDM-TEST.ini` but was not included when the
BAA configs were written.

---

## Fix

Add `indicators: LBP` to all three BAA config files.

**`configs/reference/BAA-B-YF.ini`** — add after `strategy: BAA`:
```ini
indicators: LBP
```

**`configs/reference/BAA-A-YF.ini`** — add after `strategy: BAA`:
```ini
indicators: LBP
```

**`configs/test/BAA-TEST.ini`** — add after `strategy: BAA`:
```ini
indicators: LBP
```

No code changes required. Config files only.

---

## Prevention

Add to `AGENTS.md` under the Indicator Layer rules:

```
- All TAA strategy INI configs MUST include `indicators: LBP` — absence causes
  `IndicatorData.by_universe` to contain flat empty DataFrames, which crashes
  `_extract_scores()` in the Signal layer with `TypeError: Index must be a MultiIndex`
- B&H strategy configs (ASSET, PORTFOLIO) do NOT need `indicators` — they bypass
  the Indicator layer entirely
```

Also add to the `configs/reference/` section:

```
- TAA model INI files must include `indicators: LBP` (or other indicator keys
  when additional indicator types are added)
```

---

## Verification

```powershell
# 1. BAA-B-YF runs without error
tassall BAA-B-YF
# Expected: runs without error, CAGR plausible

# 2. BAA-A-YF runs without error
tassall BAA-A-YF
# Expected: runs without error

# 3. Full test suite still green
python -m pytest tests/ -v

# 4. TDM unchanged
tassall TDM
# Expected: same metrics as before
```

---

## Hard Constraints

- **No code changes** — config files only
- **Do not add `indicators` field to ASSET or PORTFOLIO configs** — B&H
  strategies bypass the Indicator layer; the field is irrelevant and misleading
  for those strategy types

## Files to Modify

- `configs/reference/BAA-B-YF.ini` — add `indicators: LBP`
- `configs/reference/BAA-A-YF.ini` — add `indicators: LBP`
- `configs/test/BAA-TEST.ini` — add `indicators: LBP`
- `AGENTS.md` — add prevention note to Indicator Layer rules
