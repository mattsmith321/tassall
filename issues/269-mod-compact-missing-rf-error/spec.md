# Compact the missing-risk-free-periods error message (#269)

**Type:** mod - reshape a noisy Analytics error message; no behavior change
**Files:** `src/tassall/analytics/analytics.py`, `tests/analytics/test_analytics.py`, `docs/layers/analytics.md`, `docs/DECISIONS.md`
**Branch:** mod/compact-missing-rf-error  (this PR closes #269)
**Status:** GO v1 (approved for implementation; review #1 clean)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

The Analytics missing-risk-free guard in `AnalyticsLayer.compute()`
(`src/tassall/analytics/analytics.py:166-172`) raises

```python
rf_returns = result.rf_period_returns.reindex(result.portfolio_value.index)
if rf_returns.isna().any():
    missing = [value.date() for value in rf_returns.index[rf_returns.isna()]]
    raise ValueError(
        f"Risk-free execution returns contain missing periods: {missing}"
    )
```

where `missing` interpolates as the full Python list repr of
`datetime.date` objects. For a 1998-2007 gap that is 113
`datetime.date(...)` entries, and the wall prints twice per run: once as
the orchestrator ERROR line and again in the Run Summary row, whose
status field carries the exception text (observed live 2026-08-29,
`tassall ds-lazy`). The actual signal is just a count and a date range.

This change compacts the exception message to count + first/last date
and moves the full list to a DEBUG log line emitted immediately before
the raise, following the house precedent set by the #65 "LZP sheet list
off the error message" decision in `docs/DECISIONS.md` (2026-07-22
"Quieter default logging for expected data gaps"). The guard's behavior
(raising on any NaN) is unchanged; companion #268 separately addresses
whether this trigger fires for the shelf models at all.

## Scope

In scope:
- The exception message text of the risk-free guard.
- A new `logger.debug(...)` line carrying the full missing-date list.
- Matching updates to the existing guard test.
- Doc sync: `docs/layers/analytics.md` step 2 wording, plus a
  `docs/DECISIONS.md` addendum extending the #65 precedent.

Out of scope:
- The guard's raise-on-NaN behavior (#268 owns whether it fires for the
  shelf models).
- Run Summary rendering (its status field carries the exception text, so
  it becomes compact automatically; no code touch there).
- Any other error message in Analytics or elsewhere.

## Design

Owner-approved decisions (2026-08-29):

1. **Compact exception message** - keep the existing prefix (greppable
   continuity; the existing test matches on `"missing periods"`) and
   append count + first/last missing date:

   ```
   Risk-free execution returns contain missing periods: 113 periods, 1998-01-30 to 2007-06-29
   ```

   Concretely:

   ```python
   raise ValueError(
       f"Risk-free execution returns contain missing periods: "
       f"{len(missing)} periods, {missing[0]} to {missing[-1]}"
   )
   ```

   `missing` is built from a pandas index selection, so it is already in
   ascending order; `missing[0]` / `missing[-1]` are the first and last
   missing dates. `datetime.date` interpolates as ISO `YYYY-MM-DD`.

2. **No singular/plural handling** - a lone gap reads `1 periods, X to
   X`; clunky but harmless. Keep it dumb.

3. **No contiguity detection** - count + first/last is honest enough for
   a non-contiguous gap; the full list is at DEBUG. (Same simplicity
   call the #65 precedent made.)

4. **Full list at DEBUG, self-describing, before the raise** - house
   rule: log records must be self-describing (single-model runs and log
   files have no `[x/y]` header), so include the model name:

   ```python
   logger.debug("Missing risk-free periods for %s: %s", model.name, missing)
   ```

   emitted immediately before the `raise`, mirroring how #65 logged the
   LZP sheet list at DEBUG in the source before raising.

5. **No Run Summary change** - the Run Summary status field and the
   orchestrator ERROR line both carry the exception text verbatim, so
   both sinks become compact automatically once the message is.

No `docs/DECISIONS.md` entry is superseded; the addendum extends the
existing 2026-07-22 "Quieter default logging" family with this third
instance of the trim-the-exception / DEBUG-the-detail pattern.

## Implementation

Single commit; no tiers.

1. Edit the guard in `AnalyticsLayer.compute()` per Design 1 and 4.
2. Update the guard test per Tests below.
3. Sync `docs/layers/analytics.md` and append the `docs/DECISIONS.md`
   addendum (newest-first placement, date 2026-08-29, no Status field,
   plain hyphens - see `docs/AGENTS.md` and memory conventions; do not
   edit the old #65 entry).

## Tests

Extend the existing guard test `test_rf_nan_raises`
(`tests/analytics/test_analytics.py:3609-3620`) rather than adding
parallel tests:

- Set **two non-adjacent** periods to NaN (e.g. `idx[2]` and `idx[-1]`)
  so the count and the first/last extraction are both exercised.
- Assert the compact format via `pytest.raises(ValueError, match=...)`
  with a regex covering the count and the `YYYY-MM-DD to YYYY-MM-DD`
  tail (e.g. `r"missing periods: 2 periods, 2000-03-31 to 2000-12-31"`,
  adjusted to the fixture's actual month-end dates; remember
  `pytest.raises` `match` is `re.search`, so escape nothing that needs
  escaping or use `re.escape`).
- Assert the message does **not** contain `datetime.date` (the old list
  repr).
- Assert via `caplog.at_level(logging.DEBUG, logger="tassall.analytics")`
  that the full-list DEBUG record was emitted and names both missing
  dates and the model name.

Acceptance criteria:
- Full suite green (`python -m pytest tests/`).
- A real CLI run that trips the guard shows the compact one-line ERROR
  and Run Summary status (Codex may synthesize this via a temporary
  local reproduction if no shelf model still trips it; a unit-level
  demonstration in the hand-off entry is acceptable if a CLI trigger is
  no longer reachable - note which was done).

## Constraints

- Local CI gate set clean: ruff format, ruff check, mypy src/, pytest,
  xenon (max-absolute B, cyclomatic complexity <= 10), pip-audit.
- No em-dashes in prose, code, or log strings; plain hyphens.
- Layer boundaries untouched: this is message hygiene inside Analytics.
- The exception type stays `ValueError` and the `"missing periods"`
  phrase stays in the message (external greppability, test continuity).

## Docs

- `docs/layers/analytics.md` step 2 ("Any NaN after alignment raises
  `ValueError`."): extend to note the compact count + first/last message
  with the full date list logged at DEBUG.
- `docs/DECISIONS.md`: addendum under a new 2026-08-29 entry extending
  the 2026-07-22 "Quieter default logging for expected data gaps"
  precedent (trim exception string, DEBUG the detail); reference #269.

## Files

- `src/tassall/analytics/analytics.py` - guard message + DEBUG line
- `tests/analytics/test_analytics.py` - extend `test_rf_nan_raises`
- `docs/layers/analytics.md` - step 2 wording
- `docs/DECISIONS.md` - addendum

## Deferred

- #268 - unsuppress risk-free for the shelf models (removes this
  trigger for them); separate issue, separate branch.
- Any general audit of other long exception messages; file separately
  if one shows up.
