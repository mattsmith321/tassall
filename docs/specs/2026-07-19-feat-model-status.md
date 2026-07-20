# Model Status Tracking — Feature Proposal

**Status:** Draft for review — not yet approved for implementation
**Author:** Matt Smith (with design discussion assist from Claude)
**Date:** 2026-07-19 (v2 simplified 2026-07-20; v3 folds in Codex review 2026-07-20)

---

## 1. Motivation

### 1.1 The triggering case: GSG and the Ivy Portfolio

GSG (iShares S&P GSCI Commodity-Indexed Trust) only has real, investable
history back to December 2006. Mebane Faber's original Ivy Portfolio research
(1972–2005) used the raw, non-investable GSCI index for the commodities
sleeve — not GSG, which didn't exist yet. PortfolioVisualizer's own Ivy
Portfolio reference reflects this same boundary.

An Ivy-style, GSG-based model is therefore only meaningfully comparable
within its real (short) history window. That is not a data problem to fix —
it is a **disposition** I want to record: *this model exists, it still runs,
but I've decided it's set aside for a reason, and I want that reason to
travel with it.*

### 1.2 The general problem

The same recurs for every model TASSALL will ever define: some are broken
(wrong instrument, bad backfill chain), some were superseded by a better
variant, some are research-only. The failure mode to avoid is quietly
excluding a model (commenting it out, deleting the INI, hand-filtering a
report) so that "deliberately set aside" becomes indistinguishable from
"forgotten." Every time I review a summary, the same re-litigation happens:
*why isn't this here? did I mean to drop it? where did I write that down?*

This mirrors a legacy PortfolioVisualizer naming convention
(`MJS - (Active) …`, `MJS - (Inactive) …`, `MJS - (Reference) …`) that
encoded the same distinction as a string prefix. The goal is to make that
information first-class and parsed, rather than a manual naming convention —
**and to surface it, with formatting, in the summary output I actually
review.**

### 1.3 What this feature is — and is NOT

This is a **model annotation / tagging feature**, not a run-selection
feature. Two descriptive fields ride along with a model and flow into the
summary output where I sort, filter, and read them. They do **not** change
what runs, what gets fetched, or any computation. Every model always runs,
including under `--all`; `status` is purely a label to help me sort and to
drive summary formatting.

---

## 2. Proposed Design

### 2.1 New `Model` fields

Add two optional fields to the `Model` dataclass (`contracts.py`) and to the
INI schema parsed by `ModelStore`:

| Field | Type | Required? | Default | Notes |
|---|---|---|---|---|
| `status` | `str` (constrained set) | No | `""` (empty) | Empty = *no disposition decision documented yet* — semantically distinct from every real value. |
| `notes` | `str` (freeform) | No | `""` (empty) | Human explanation of the disposition. No validation. |

`status` defaulting to **empty** (not `"active"`) is deliberate: an unset
status means "I haven't decided/documented anything about this model," which
is different from actively asserting it belongs in the main set.

### 2.2 Allowed `status` values — this round

| Value | Meaning | Summary formatting |
|---|---|---|
| *(empty)* | No disposition decision documented. | none |
| `excluded` | Deliberately set aside. The *reason* (broken instrument, bad backfill chain, superseded by a better variant, failed a threshold, etc.) goes in `notes` — it is **not** encoded in the status value. | `Status` cell → Excel **Bad** |
| `benchmark` | This model is a reference line (e.g. 60/40 Balanced, 100% Stocks) I want visually findable after sorting. A *role* tag, not a disposition. | Contiguous identity block **A:E** (Model→Variant) → Excel **Neutral** |

Only these two real values (plus empty) are in scope now. The vocabulary is
intentionally extensible: because an unrecognized non-empty `status` **fails
fast** at load (§2.4), adding future values (`active`, `deferred`,
`experimental`, …) later is fully backward-compatible and requires no
migration. They are explicitly **out of scope** for this round.

**Two deliberate design choices, recorded so they are not accidents:**

1. **`status` carries two axes.** `excluded` is a *disposition* (do I care
   about this / why did I shelve it); `benchmark` is a *role* (what this row
   is in the comparison). A model is one row with one mutually-exclusive
   tag, and in practice a benchmark is never also "excluded," so a single
   general-purpose field that drives summary formatting is the right shape
   for the actual goal (sort / filter / highlight).
2. **`status = benchmark` is unrelated to the existing `benchmark_ticker`
   field.** `Model.benchmark_ticker` is the per-model comparison line
   (VFINX/SPY) each backtest is measured against. `status = benchmark` tags
   an entire *model row* for highlighting in the summary. The shared word is
   intentional (benchmark is the term everyone knows) but the two concepts
   are independent and must not be conflated in code or docs.

### 2.3 Example INI usage

```ini
[IVY-GSG]
description: Faber Ivy Portfolio, real GSG history only
strategy: PORTFOLIO
status: excluded
notes: GSG real history only starts Dec 2006 — bounded, short window.
...

[IVY-PORTFOLIO-WITH-GSG]
description: Ivy Portfolio including the GSG commodities sleeve
strategy: PORTFOLIO
status: excluded
notes: Uses GSG, which starts 2006 — not comparable to full-history models.
...

[BALANCED-60-40]
description: 60/40 stocks/bonds reference portfolio
strategy: PORTFOLIO
status: benchmark
notes: Standard 60/40 reference line.
...
```

### 2.4 Validation rules (`ModelStore`)

- `status` is parsed as a common field (alongside `trading_frequency`,
  `num_assets`, etc.), normalized with the exact expression
  `raw.get("status", "").strip().lower()` — mirroring the existing
  `possession_mode` normalization pattern.
- **Empty is always valid** (the default) — fully backward compatible with
  every existing `configs/` and `configs/private/` INI file.
- A **non-empty** `status` must be one of the allowed values
  (`{"excluded", "benchmark"}` this round). An unrecognized value raises
  `ModelError` with a clear message listing the valid values — consistent
  with existing constrained-field handling (e.g. `possession_mode` must be
  `ABSOLUTE`/`BREADTH`; unknown `strategy` key).
- The allowed set is defined **once** as a module-level constant (single
  source of truth), imported wherever validation or formatting needs it.
- `notes` is freeform: no validation. Note that `configparser` **de-indents**
  multiline continuation values (leading whitespace on continuation lines is
  stripped and lines are joined with `\n`), so notes are stored *as
  configparser yields them*, not byte-for-byte as typed — the earlier "stored
  as written" phrasing was too strong.

**Validation must also cover the `--set` override path.** Adding `status` to
`Model` auto-exposes it to the CLI's generic `--set` mechanism
(`get_type_hints(Model)` coercion → `dataclasses.replace` in
`_apply_overrides`), which applies **no** constrained-value check. Without
action, `tassall FOO --set status=garbage` would bypass the fail-fast
guarantee. `_apply_overrides` (or the coercion path) must run the same
`status` validation as the INI load, so the guarantee holds on *both* paths.
This is the one place the feature adds validation outside `ModelStore`; keep
it calling the same shared validator/constant.

### 2.5 No effect on execution

`ModelStore` loads and validates every model regardless of `status`. The
Orchestrator runs every resolved model regardless of `status`. There is **no
`--status` CLI flag, no filtering, and no change to `--all` semantics**.
Filtering is something the user does *in Excel* on the emitted `Status`
column. This is the central simplification of this design.

### 2.6 Summary output changes

**Contract:** `RunSummaryRecord` (`contracts.py`) gains `status: str = ""`
and `notes: str = ""`. `_build_summary_record()` copies them from the run's
`Model`.

**Failure-path retention.** The `try` block in `run_batch` wraps the *entire*
pipeline (fetch / validate / strategy / analytics / presentation), not just
`ModelStore.load()`. So a model can hydrate successfully — carrying a real
`status`/`notes` — and then fail downstream. The failure record must
**retain `status`/`notes` whenever the model hydrated before the failure**,
and leave them empty only when `load()` itself failed (no `Model` exists
yet). Concretely: capture the loaded `config`'s `status`/`notes` into the
`except` branch when a config was obtained, else blank. This keeps a failed
benchmark/excluded row still tagged in the summary.

**Batch summary Excel** (`write_batch_summary` in `excel.py`, the
`--summary-excel` workbook — the primary surface):

- Insert `Status` into `_BATCH_SUMMARY_COLS` **between `Strategy` and
  `Data Source`** → column **C**. Resulting A–H:
  `A Model · B Strategy · C Status · D Data Source · E Variant ·
  F Start Date · G End Date · H Initial Balance`.
- Append `Notes` as the **last** column (after `UPI`). **No text wrapping**
  on the `Notes` cells. Write notes with **`write_string`** (not the generic
  `ws.write`), because XlsxWriter's default `strings_to_formulas=True` would
  otherwise treat a note beginning with `=` (or `+`/`-`/`@`) as a formula and
  corrupt the cell. Embedded `\n` (from configparser multiline values) is
  left as-is — with no-wrap it simply renders inline; no row-height handling.
- Populate both new keys in the per-row `values` dicts (success rows;
  failure rows follow the retention rule above).
- **Conditional formatting — real, live Excel CF rules keyed on the `Status`
  column**, so re-typing a status cell re-colors the sheet:
  - **`benchmark` → Excel Neutral fill**, applied across the **contiguous
    identity block** `Model`→`Variant` (`A:E`: `Model`, `Strategy`, `Status`,
    `Data Source`, `Variant`). Everything from Start Date rightward is
    excluded — the Start/End Date columns (`F:G`) so CF does not mask the red
    `exception_date` shortfall marker (a static format CF would override), and
    `Initial Balance` (`H`) so the highlight is one contiguous block rather
    than `A:E` plus a lone shaded `H` sitting across the `F:G` gap. A
    benchmark row stays plenty findable via the five shaded identity cells.
  - **`excluded` → Excel Bad fill**, applied to the **`Status` cell only**
    (its column).
  - Both rules use a formula keyed on the Status column, e.g.
    `=$<status_col>2="benchmark"` / `="excluded"`.
  - **Derive all ranges/column letters from
    `_BATCH_SUMMARY_COLS.index(...)`** (via the existing `_xl_col` helper) —
    do **not** hardcode `$C` / `A:H`. This matches how the existing 3-color
    scales already avoid positional coupling and keeps the rules correct if a
    column is ever moved.
  - Anchor row is the first data row (`hdr_row + 2` = Excel row 2); the range
    ends at the last data row. Keep the CF calls **inside the existing
    `if records:` guard** so an empty batch writes no CF over the table's
    padding row.
  - Reuse the palette's Excel style vocabulary (`_CLR_NEUTRAL_*`,
    `_CLR_BAD_*`); add two CF `format` objects (`cf_neutral`, `cf_bad`) in
    `_make_styles`.

  This automates the manual "highlight the benchmark rows with Neutral so I
  can find them after sorting" habit, and flags `excluded` rows on the tag
  itself.

- **Implementation gotcha:** the `set_column(...)` width calls at the end of
  `write_batch_summary` use **hardcoded positional indices** (Strategy/Data
  Source at 1–2, Variant at 3, dates at 4–5, …). Inserting `Status` at index
  2 shifts every column right of it — these width calls must be updated. The
  color-scale CF (`_BATCH_CF_DIRECTIONS`) is name-based via
  `_BATCH_SUMMARY_COLS.index(col_name)`, so it is insertion-safe; the new
  status CF rules must follow the same name-based approach.

**CLI summary block** (`_print_summary_block` + `_SUMMARY_HEADER` in
`orchestrator.py`):

- Insert `Status` into the header and into both the success and failure row
  format lines, **between `Strategy` and `Data Source`** (mirrors the Excel
  column order).
- **`Notes` is NOT shown in the CLI block** — the block is a comma-joined
  line per row, and freeform notes could contain commas and break column
  alignment. Notes are an Excel-only column.

**Per-run workbook** (`--generate-excel`): unchanged — `status`/`notes` do
not appear there.

---

## 3. Why the design is small

Setting `status` and `notes` on a model **is** both the quick fix (two lines
in an INI) and the permanent, structured, queryable record — there is no
separate "real registry" to build later. The engineering work is:

1. Two optional `Model` fields + parse/validate in `ModelStore`
   (mirrors existing constrained-field patterns like `num_assets`,
   `possession_mode`).
2. Two `RunSummaryRecord` fields + populate in `_build_summary_record`.
3. Two new summary columns (Excel + CLI) and two CF rules.

No new layers, no run-selection logic, no cross-layer data paths. Because
every model already runs and already produces a `RunSummaryRecord`, the new
fields are just additional columns on rows that already exist.

---

## 4. Resolved design decisions (previously open questions)

1. **Field name `status`** — kept (matches the PV mental model; the word is
   universally understood). Run-level outcome already lives on
   `RunSummaryRecord.failed`; if a richer run-outcome field is ever added it
   will use a different name (`outcome`/`result`), not `status`.
2. **Exclusion flavors** — collapsed into a single `excluded` value. The
   specific reason (broken / superseded / failed-threshold) goes in `notes`,
   not in the status vocabulary. A distinct status value is only warranted
   if it would be *filtered or colored differently*; today it would not.
3. **`notes` field** — included (freeform), Excel-only in the summary.
4. **`status_since`** — dropped (YAGNI). If a date matters, it goes in
   `notes`. git-blame is an unreliable substitute because INI reformatting
   rewrites blame lines, but this is not worth a dedicated field.
5. **Relationship to a future "Model Registry"** — implemented standalone
   now; it stands on its own and is cheap. **Action item:** the
   "Model registry and reproducible run management" roadmap item referenced
   in earlier drafts is **not currently in `docs/ARCHITECTURE.md`'s
   Deferred/Future list** — reconcile where (if anywhere) that larger effort
   is tracked, and add a forward-pointer so the future registry subsumes
   this rather than the reverse.

---

## 5. Non-goals / explicitly deferred

- **No run-selection or filtering by status** — every model always runs,
  `--all` is unchanged, no `--status` flag. Filtering is a user action in
  Excel.
- **No status values beyond `excluded` / `benchmark`** this round
  (`active`, `deferred`, `experimental`, retired/`inactive`, etc. are
  deferred; unknown values fail fast, so adding them later is
  backward-compatible).
- **No `status_since` / dated-history metadata.**
- **No UI/web-frontend treatment** — INI + CLI + Excel only.
- **No automatic status transitions** — status is always an explicit,
  human-made INI edit.
- **No per-run-workbook (`--generate-excel`) treatment.**

---

## 6. Acceptance criteria / test cases

Per `docs/AGENTS.md`, the implementing session must add test coverage. At
minimum:

**ModelStore parse/validate**
- `status` omitted → `Model.status == ""` (backward-compat: every existing
  INI still loads).
- `status: excluded` / `status: benchmark` → parsed, lowercased.
- `status: BENCHMARK` (mixed/upper case) → normalized to `"benchmark"`.
- `status: bogus` → `ModelError` naming the valid values.
- `notes` freeform (incl. multiline continuation) → carried onto the `Model`.

**CLI override path**
- `--set status=benchmark` → applied.
- `--set status=garbage` → rejected with the same error as INI load
  (guards the fail-fast guarantee on the override path).

**Summary record / output**
- Successful run → `status`/`notes` copied onto `RunSummaryRecord`.
- Post-hydration failure (fetch/sim error) → record **retains**
  `status`/`notes`.
- Pre-hydration failure (`load()` error) → record leaves them blank.
- CLI summary block shows `Status` between Strategy and Data Source; does
  **not** show `Notes`.

**Excel summary (`write_batch_summary`)**
- `Status` column at index 2; `Notes` column last; column widths correct
  after the insertion shift.
- `benchmark` row → Neutral CF on the contiguous block A:E only (**not** on
  Start/End Date F:G, and **not** on Initial Balance H); a benchmark row with
  a shortfall date still shows the red date.
- `excluded` row → Bad CF on the Status cell only.
- Notes beginning with `=` written as literal text (via `write_string`), not
  a formula.
- Empty batch (no records) → no CF applied, no crash (rules stay inside the
  `if records:` guard).
- Existing positional assertions in `tests/presentation/test_excel.py` (the
  batch-summary column-index/width tests) updated for the new layout.

## 7. Docs to update in the implementing session

- `docs/layers/model-store.md` — new `status` / `notes` INI keys, allowed
  values, validation behavior (both INI and `--set` paths).
- `src/tassall/contracts.py` docstrings — `Model.status` / `Model.notes` and
  the two new `RunSummaryRecord` fields.
- `docs/DECISIONS.md` — short addendum: `status` intentionally carries two
  axes (disposition + `benchmark` role); `status = benchmark` is unrelated
  to `benchmark_ticker`; status has no execution effect by design.
- `docs/layers/presentation.md` — the new columns and the two CF rules,
  **and** correct the current "18 mirrored columns" claim: the CLI and Excel
  summaries are now *intentionally* no longer identical — `Status` is added
  to both, but `Notes` is Excel-only, so the batch Excel has one more column
  than the CLI block. The mirror invariant is deliberately relaxed and must
  be reworded rather than left stale.
