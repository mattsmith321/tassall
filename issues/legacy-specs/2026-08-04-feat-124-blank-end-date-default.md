# Kickoff: blank end_date defaults to today instead of erroring

Issue: **#124** (`feat`). Suggested branch: `feat/124-blank-end-date-default`.
This PR closes #124.

**Revision: v2 (post-Codex review).** GO for implementation. Folded in: D3 wording
corrected (fallback triggers on a missing *or* empty effective value; file-local
`[DEFAULT] end_date =` tier verified); "clean" qualified to the ME current-month-
data case with existing warnings preserved (#136/#137 carved out); D1 clock-
lifetime note; test cases split into missing-vs-explicit-blank plus a midnight-safe
real-clock assertion; docs fix targets `model-store.md:120-127`.

Read `docs/AGENTS.md` before touching any files.

---

## Problem

A blank/empty `end_date` (anywhere in the config chain) is treated as strictly
required and raises. `ModelStore._parse_date` (`model_store.py:930-947`) is shared
by both `start_date` and `end_date`:

```python
raw_value = raw.get(key, "").strip()
if not raw_value:
    raise ModelError(f"Model '{model_name}': required field '{key}' is missing or empty")
```

We want a blank `end_date` to fall back to today so a model can be left
open-ended and run "to now" without hand-editing the date each month.
`start_date` stays required.

## Why this is small (empirical grounding)

Test runs on 2026-08-04 (see #124) show the run engine already does the right
thing for the common case. With `end_date` set to a date whose current month has
a trading day (e.g. `2026-08-03`/`04`/`05`), the run:

- pulls the month-to-date bar into the result (Final Balance moves vs the prior
  month-end),
- reports the **requested date plainly, no asterisk**,
- emits no data-gap warning.

The `resample("ME").last()` pipeline (`indicators/lbp.py:206`, `simulation.py:161`)
collapses the partial current month into a month-end-labeled bar carrying the
latest value, and both the market-data trailing-coverage check
(`market_data.py:511`) and `_window_shortfalls` (`simulation.py:434`) compare
`(year, month)`, so they see the same calendar month and raise neither a DATA GAP
nor an asterisk. **Therefore no asterisk-suppression plumbing, no `Model` flag, and
no Simulation change are needed.** This feature is just the default value in
hydration.

Scope of "clean" (Codex qualification): this holds for the **verified ME,
current-month-has-data** case. It is deliberately *not* a claim that a defaulted
end is categorically warning-free. Existing warnings are preserved, not
suppressed: a genuinely stale universe ticker still raises its DATA GAP (correct);
`D`/`B` models compare exact dates (tolerating up to 4 days) so weekends/holidays/
pre-market or delayed sources can still warn; `W` models have an analogous
new-week boundary; and an ME source that only publishes completed months can sit a
month behind past the first weekend. The `#136` weekend/new-month edge is the ME
case of this family and is out of scope here.

Two adjacent semantics quirks the same runs surfaced are **out of scope** and
tracked separately:

- **#136** - trailing DATA GAP / end-shortfall false-flags a brand-new month
  before it has a trading day (weekend / early-month). A blank-defaulted run will
  hit this on weekends; accepted for now, fixed in #136.
- **#137** - CPI coverage escalates to STALE/NaN one trailing month too early for
  current-month runs.

Neither is touched here.

---

## Scope

**In scope:** blank `end_date` (blank through the whole resolution chain: model
section, file-local `[DEFAULT]`, and the configured `defaults.ini`) resolves to
today instead of raising. "Today" is injectable for deterministic tests.

**Out of scope (do not implement):**

- Any change to `start_date` handling. A blank `start_date` still raises
  (defaulting a start to today gives a zero-length or inverted window).
- Any change to the shortfall / DATA GAP / CPI-coverage logic (#136, #137).
- Any change to `contracts.py` dataclasses (no new `Model` field) or to the
  Indicator / Allocation / Simulation / Presentation layers.
- Editing `defaults.ini`. It currently pins `end_date: 2026-07-31` under
  `[DEFAULT]`, so the new fallback is **dormant** until a model (or `defaults.ini`)
  actually presents a blank `end_date`. Whether/when to blank the `defaults.ini`
  pin, or blank it per-model, is a separate config decision the owner makes later,
  not part of this PR. (A model section can override the `[DEFAULT]` pin with an
  explicit empty `end_date =` to opt itself into open-ended; see Tests.)

---

## Design decisions (owner-approved)

**D1 - the default is today, injected once at `ModelStore` construction.** Add a
keyword-only `today: date | None = None` to `ModelStore.__init__`, storing
`self._today = today if today is not None else date.today()`. Hydration reads
`self._today`, so model loading is deterministic under test (inject a fixed date)
and `date.today()` is never called deep inside `_parse_date`. The two production
construction sites (`orchestrator.py:103`, `cli.py:1301`) pass nothing new and get
`date.today()`.

The snapshot is intentionally scoped to the `ModelStore` lifetime so every model
in one batch shares a single consistent effective "today" (preferable to a
per-`load` clock that could split a midnight-crossing batch). The tradeoff: a
caller that deliberately retains a store across calendar days must reconstruct it
to advance open-ended model dates. Acceptable for the current per-invocation CLI
lifecycle. (The CLI's resolution store and the Orchestrator store snapshot
separately, but only the Orchestrator store hydrates models during a run, so there
is no split-date issue.)

**D2 - the fallback lives in `_parse_date`, keyed per field.** `_parse_date` gains
a keyword-only `default: date | None = None`. When the raw value is blank: return
`default` if one was supplied, else raise the existing "missing or empty"
`ModelError` (unchanged wording). `end_date` passes `default=self._today`;
`start_date` passes nothing, so it still raises. A non-blank but malformed value
still raises the existing "not a valid date" `ModelError` for both fields (the
default only covers *blank*, never *malformed*).

**D3 - the fallback triggers on a missing or empty effective value.**
`config.read([defaults_path, file_path])` (`model_store.py:191`) merges both
files' `[DEFAULT]` values, with the later model file's values replacing
same-named global defaults. A section-local option takes precedence over that
defaults mapping **even when its value is empty**. So an omitted section key
inherits a non-empty default (no fallback), while an explicit `end_date =`
(section-local, or a file-local `[DEFAULT] end_date =`) shadows the inherited
value, resolves to `""` via `raw.get("end_date", "").strip()`, and reaches the
today fallback. This is intended (explicit blank = open-ended). Verified against
the real `configs/defaults.ini` by Codex's spec review.

**D4 - "today" is literal `date.today()`, not "last trading day" or a month-end.**
The evidence shows a literal-today end runs cleanly and displays today's date,
which is exactly the desired incompleteness signal. Any "round to last completed
period" behavior belongs to the current-month-mode work, not here.

---

## Implementation

### `src/tassall/model_store/model_store.py`

1. **`__init__`**: add keyword-only `today: date | None = None`; set
   `self._today = today if today is not None else date.today()`. (`date` is
   already imported.)
2. **`_parse_date`**: add keyword-only `default: date | None = None`. On blank
   raw value, `return default` when it is not `None`, otherwise raise the existing
   `ModelError`. Leave the malformed-value branch unchanged. Update the docstring
   to note the optional default.
3. **The `end_date` hydration call** (`model_store.py:506`): pass
   `default=self._today`. Leave the `start_date` call (`:505`) unchanged.

No other production files change. `ModelStore()`'s new param is optional and
keyword-only, so all existing call sites are unaffected.

---

## Tests

**`tests/model_store/test_model_store.py`:**

- **Missing `end_date` across the chain defaults to injected today:**
  `ModelStore(config_dir=tmp, today=date(2026, 8, 4))` loading a model whose
  `end_date` is **omitted** from a `defaults.ini` that still supplies every other
  required field, and absent from the model section →
  `model.end_date == date(2026, 8, 4)`. Use the existing `_required_defaults_ini`
  / `_write_minimal_asset_model` helpers, omitting `end_date`.
- **File-local `[DEFAULT] end_date =` (empty) defaults to injected today:** the
  Scope promises this tier, so exercise it explicitly - a config whose `[DEFAULT]`
  sets `end_date =` empty → `model.end_date == injected today`.
- **Model section blanks an inherited `end_date` (D3, load-bearing):**
  `defaults.ini` pins `end_date: 2026-07-31`, the model section sets `end_date =`
  (empty) → `model.end_date == injected today`, proving the explicit section blank
  shadows the DEFAULT and reaches the fallback (not `2026-07-31`).
- **Blank `start_date` still raises (asymmetry):** a model/defaults with a blank
  `start_date` → `ModelError` matching `start_date` and "missing or empty", even
  with `today` injected.
- **Malformed `end_date` still raises:** `end_date: 08/04/2026` (wrong format) →
  the existing "not a valid date" `ModelError`, default not consulted.
- **Default omitted → `date.today()` (midnight-safe):** `ModelStore(config_dir=tmp)`
  (no `today`) loading a blank-`end_date` model, asserted without pinning a literal
  date so a midnight rollover during the test cannot flake it:
  ```python
  before = date.today()
  model = ModelStore(config_dir=tmp_path).load("MODEL")
  after = date.today()
  assert before <= model.end_date <= after
  ```

Confirm the existing `TestRequiredDefaults` parametrization (which covers
`_require_default` fields, not the date fields) and the malformed-`start_date`
test (`test_model_store.py:405`) still pass untouched.

**Real CLI verification** per `docs/AGENTS.md`: create a throwaway model INI with
a blank `end_date` (or blank it in a scratch config), run it, and confirm it
completes with **no error** and the run summary shows today's date as the End
Date. Run it on a day when the current month already has a trading day with data
(a weekday alone does not guarantee current-period data - the first day or two of
a month may not yet have a bar, which is the #136 edge). The CPI INFO/warning
(#137) may appear and is expected, not a failure. Capture the summary block.

Full suite green before and after: `python -m pytest tests/ -v`.

---

## Docs

- `docs/layers/model-store.md`: document that `end_date` is optional and defaults
  to the injectable "today" when blank through the whole chain, while `start_date`
  stays required; note the `ModelStore(today=...)` seam. **Also fix the existing
  hydration-pipeline wording (`model-store.md:120-127`):** line 123 ("each
  default-owned key must resolve to a non-empty value ... or hydration raises")
  and line 127 (`start_date` / `end_date` must parse) both need the `end_date`
  exception spelled out - a blank `end_date` now resolves to today rather than
  erroring, while `start_date` stays required. Describe existing coverage/CPI
  warnings
  as **preserved**, not implying a blank-defaulted date is warning-free (#136/#137
  still own those).
- `docs/USAGE.md`: note that a model may omit/blank `end_date` to run open-ended
  "to today", and that `defaults.ini` currently pins an explicit `end_date` (so
  blank it there or in the model section to use this).
- `docs/DECISIONS.md`: addendum (newest-first, no Status field): blank `end_date`
  defaults to today; injectable clock for determinism (D1); fallback in
  `_parse_date` keyed per field, `start_date` still required (D2); blank-after-
  chain semantics and explicit-section-blank override (D3); the no-plumbing
  finding from the empirical runs, with #136/#137 carved out.

---

## Hard constraints

- **No changes** to `contracts.py` dataclasses, or to the Indicator / Allocation /
  Simulation / Presentation layers. No change to the shortfall / DATA GAP / CPI
  logic (#136, #137 own those).
- `start_date` behavior is unchanged (still required). Only the `end_date`
  hydration call passes a default.
- `date.today()` must not be called inside `_parse_date`; it is captured once at
  `ModelStore` construction so hydration is testable.
- Naming: `snake_case` files/functions, `UPPER_CASE` constants. Content docs are
  lowercase kebab-case.
- **Style (owner preference, not repo-enforced):** avoid em-dashes in new prose,
  comments, and log strings; use plain hyphens. New text only.

## Files

- **Modify:** `src/tassall/model_store/model_store.py`,
  `tests/model_store/test_model_store.py`, `docs/layers/model-store.md`,
  `docs/USAGE.md`, `docs/DECISIONS.md`
- **Leave alone:** `configs/defaults.ini` (owner's separate config decision);
  `contracts.py`; everything under `indicators/`, `allocation/`, `simulation/`,
  `presentation/`; the `start_date` hydration path.
