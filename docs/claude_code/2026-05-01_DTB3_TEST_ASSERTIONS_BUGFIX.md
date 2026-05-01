# Bugfix: Update Test Assertions for PV|CASH → FRED|DTB3 Risk-Free Ticker Change

## Background

The risk-free ticker default was changed from `PV|CASH` to `FRED|DTB3`. Three test
assertions still reference the old values and need to be updated. These are assertion
updates only — no logic changes anywhere.

---

## Fixes Required

### 1. `tests/test_contracts.py` — `test_model_defaults`

Change:
```python
assert model.risk_free_ticker.ticker == "CASH"
assert model.risk_free_ticker.source == "PV"
```
To:
```python
assert model.risk_free_ticker.ticker == "DTB3"
assert model.risk_free_ticker.source == "FRED"
```

---

### 2. `tests/model_store/test_model_store.py` — `TestTDMLoad.test_defaults_flow_through`

Change:
```python
assert model.risk_free_ticker.ticker == "CASH"
```
To:
```python
assert model.risk_free_ticker.ticker == "DTB3"
```

Leave the already-commented-out source assertion unchanged.

---

### 3. `tests/model_store/test_model_store.py` — `TestTDMTestLoad.test_pv_sources`

Change:
```python
assert TDM_TEST.risk_free_ticker.source == "PV"
```
To:
```python
assert TDM_TEST.risk_free_ticker.source == "FRED"  # RF uses explicit FRED source, not model-level PV default
```

**Why:** `TDM-TEST.ini` sets `source: PV` at the model level, which flows through to
all universe tickers. However, the RF ticker is now `FRED|DTB3` with an explicit source
prefix. The explicit `FRED` prefix takes precedence over the model-level `source: PV`
default — so `FRED` is the correct expected value here, not `PV`.

---

## Verification

After all edits, run:
```powershell
python -m pytest tests/test_contracts.py tests/model_store/test_model_store.py -x -q
```

Confirm the three previously failing tests now pass with no new failures introduced.
