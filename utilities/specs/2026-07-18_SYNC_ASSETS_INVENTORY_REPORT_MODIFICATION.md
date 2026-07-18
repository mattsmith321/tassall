# Sync Assets Inventory Scope and Report — Modification Spec

## Context

The initial `sync_assets.py` utility inventoried every component of inline
backfill chains and every chain in `configs/backfills.ini`. That produced a
large set of downstream historical tickers that are useful for data retrieval
but are not intended to be tracked as standalone entries in `assets.ini`.

The original report also printed only missing tickers, one per line. Comparing
both sides of the inventory required manual inspection and caused unnecessary
scrolling.

This document records the changes discussed and implemented on 2026-07-18. It
supersedes only the backfill-inventory and report-format behavior in
`2026-07-17_SYNC_ASSETS_MODIFICATION.md`; all other decisions in that spec
remain active.

## Scope

### In scope

- Exclude `configs/backfills.ini` from the scan, alongside
  `configs/private/` and the target `assets.ini`.
- For inline chains such as `SPY>VFINX`, inventory only the configured primary
  ticker (`SPY`); ignore downstream backfill components.
- Continue inventorying every supported model ticker field and resolving its
  effective source.
- Report three alphabetized set comparisons:
  - **Missing from assets.ini** — used ordinary tickers minus asset sections;
  - **Only in assets.ini** — asset sections minus used ordinary tickers; and
  - **Tracked in assets.ini and used in model configs** — their intersection.
- Render each ticker set on one space-separated line; render an empty set as
  `(none)`.
- Use the same inventory report in dry-run and write modes, with write status
  appended in write mode.
- Update utility-local documentation and tests.

### Out of scope

- Removing or modifying backfill definitions used by core TASSALL.
- Inventorying any downstream backfill ticker unless it also appears as a
  primary ticker in a scanned model field.
- Changing ordinary-ticker or source qualification rules.
- Changing the opt-in `--write` safety boundary or generated section format.
- Modifying code or tests under `src/` or `tests/`.

## Test Coverage / Acceptance Criteria

- `configs/backfills.ini` contributes no inventory tickers.
- Inline backfill tails contribute no inventory tickers; their primary token
  still does.
- Missing, only-in-assets, and tracked-and-used sets use the correct set
  relationships and case-insensitive normalized tickers.
- All three lists are alphabetized and printed on one space-separated line.
- Empty lists print `(none)`.
- Dry-run remains read-only; write mode remains idempotent.
- The utility-local test suite and full TASSALL test suite pass.
- A real repository dry run produces the new compact report without modifying
  `assets.ini`.

## Explicitly Deferred

- Configurable inclusion of the backfill registry or inline chain tails.
- Additional report formats such as JSON, CSV, or files.
- Source-aware asset identities and automatic removal of only-in-assets
  sections.
