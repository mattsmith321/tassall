# Relocate Cache Dir to `.tassall_cache/` — Refactor Proposal

**Status:** Approved for implementation (Codex review folded in — 2026-07-27)
**Author:** Matt Smith (with design discussion assist from Claude)
**Date:** 2026-07-27
**Issue:** #71 — Relocate `data/cache/` to a top-level `.tassall_cache/`

---

## 1. Motivation

`data/cache/` conflates two unrelated concerns under one root: **ephemeral,
regenerable cache** and **input data**. As `data/` is repurposed — private
inputs relocating to a peer repo (#70), tracked custom inputs moving to
`custom_data/` (#12) — the cache no longer belongs there. Move it to a
top-level, dot-prefixed cache dir that reads as obviously ephemeral, matching
the `.pytest_cache` / `.mypy_cache` / `.ruff_cache` convention.

Target end-state — three roots, separated by what they *are*:

- `.tassall_cache/` — ephemeral, regenerable (**this issue**)
- `custom_data/` — tracked, committed custom inputs (#12)
- `data/` — private/proprietary inputs, relocating per #70

The cache dir is **already fully configurable** — the live path flows
`tassall.toml` → `load_app_config` → `AppConfig.cache_dir` → `cli.py:782` →
Orchestrator/Fetcher (introduced by the #8 app-config refactor,
`docs/specs/2026-07-21-refactor-app-config.md`). So the runtime change is a
single value; the rest is keeping hardcoded fallback defaults, `.gitignore`,
tests, and docs consistent with it. `CacheUtil.cache_path()`
(`market_data/cache.py:36`) is root-agnostic — it just appends
`{source}/{ticker}.csv` — so the per-source subfolders (`FRED/`, `LZP/`, `PV/`,
`TIINGO/`, `YF/`) move under `.tassall_cache/` unchanged, with no extra nesting.

## 2. Proposed Design

Move `data/cache/` → **`.tassall_cache/`** (top-level, dot-prefixed).

### 2.1 Configured default (the live path)

- `tassall.toml:7` — `cache_dir = "data/cache"` → `cache_dir = ".tassall_cache"`.
- `src/tassall/config.py:21` — `_DEFAULTS` `cache_dir=Path("data/cache")` →
  `Path(".tassall_cache")`.

### 2.2 Hardcoded fallback defaults

These are constructor/function defaults used when `AppConfig` is not threaded
through. Update them in lockstep so **no code path silently writes to
`data/cache`**:

- `src/tassall/orchestrator.py:82` — `cache_dir: Path = Path("data/cache")` →
  `Path(".tassall_cache")`.
- `src/tassall/market_data/__init__.py:115` — `cache_dir: Path | str =
  Path("data/cache")` → `Path(".tassall_cache")`; update the docstring at
  line 128 (`Defaults to "data/cache"`).

### 2.3 `.gitignore`

- **Add** `.tassall_cache/` — it is NOT under `data/`, so no existing pattern
  covers it.
- **Keep `data/` ignored.** It still holds private inputs (`data/custom/PV`,
  `data/custom/LZP`) until #70 relocates them. Dropping the blanket `data/`
  rule is **#70's job, not this issue's** — see §3.

### 2.4 Tests

- `tests/test_config.py:185` — the exact-dict assertion in
  `test_committed_toml_has_exact_app_config_defaults()` hardcodes
  `"cache_dir": "data/cache"`; change to `".tassall_cache"`. This is the only
  hard-coupled test; the `_DEFAULTS`-symbolic tests
  (`tests/test_config.py:64-65`) track the change automatically.
- `tests/market_data/test_cache.py:6,29` — comments illustrating the
  `data/cache/YF/` structure; update to `.tassall_cache/YF/` for accuracy
  (documentation-only, no assertion change).

### 2.5 Source docstrings

Illustrative-path docstrings in the market-data source that still name
`data/cache`; update for accuracy (documentation-only, no behavior change):

- `src/tassall/market_data/cache.py:5` — module docstring
  (`data/cache/{source}/{ticker}.csv`).
- `src/tassall/market_data/cache.py:43` — `cache_path()` docstring example.
- `src/tassall/market_data/fetcher.py:47` — docstring reference.

## 3. Coordination with #70 / #12 (the `data/` gitignore rule)

The three issues all touch how `data/` is treated, so the sequencing matters:

- **This issue leaves `data/` fully gitignored** and simply adds a sibling
  `.tassall_cache/` rule. Because `data/` stays fully ignored, the CLAUDE.md
  hard rule "`data/` and `output/` are fully gitignored — never commit their
  contents" **remains accurate and needs no edit here**. The broader `data/`
  rewording is #70's coordination point when private inputs actually leave
  `data/`.
- No collision with #12 (`custom_data/` is already its own root).

## 4. Out of scope

- **`output/` relocation.** `output/` has the same ephemeral smell, but it holds
  **user-facing deliverables** (regenerated Excel) that the user actively opens;
  hiding it behind a dot-prefix is user-hostile. Relocation is fully symmetric
  with cache (same files, wiring, gitignore) and can be a cheap follow-up if
  desired, but it is **deliberately deferred** — this issue is cache-only.
- Private-asset relocation (#70) and the SAVINGS `custom_data/` work (#12).
- Cache **source-key/subdirectory** structure is unchanged — only the root
  moves; the `{SOURCE_KEY}/{ticker}.csv` layout is preserved. No cache
  migration logic (see §7).

## 5. Acceptance criteria

1. A run writes its cache tree to `.tassall_cache/<SOURCE>/<ticker>.csv` at the
   repo root; no new `data/cache/` is created.
2. `cache_dir` is still overridable via `tassall.toml [paths].cache_dir` (the
   configurability is unchanged — only the default moved).
3. `.gitignore` ignores `.tassall_cache/`; `data/` remains ignored.
4. `python -m pytest tests/` is green (baseline ~1005 passing), including the
   updated `test_committed_toml_has_exact_app_config_defaults`.
5. `rg "data/cache"` over `src/`, `tests/`, `tassall.toml`, and live docs returns
   no live defaults — only intentional references inside **historical specs** and
   **superseded DECISIONS entries** (the old ~1207 / ~1326 entries, left intact
   per §6).

## 6. Docs to update (same session)

- `docs/DECISIONS.md` — add a **new dated entry (2026-07-27)** recording the
  cache relocation and rationale (separate ephemeral cache from data roots;
  coordinates with #70/#12). Per docs conventions (narrative supersession,
  newest-first, no Status field), **do not edit the old entries**; the new entry
  explicitly supersedes, in narrative:
  - the **root-path portion** of the short-registry-key cache-structure decision
    (~1207), which embeds the old `data/cache/` root — while **preserving** the
    `{SOURCE_KEY}` subdirectory layout that decision established; and
  - the older "data/ entirely gitignored — both cache and custom" decision
    (~1326-1332).
- `docs/USAGE.md:41-42` — update the `cache_dir = "data/cache"` example.
- `docs/layers/market-data.md:213` (and any nearby `data/cache/{SOURCE}`
  example) — update the illustrative path to `.tassall_cache/{SOURCE_KEY}/...`.
- Historical specs (`docs/specs/2026-07-21-refactor-app-config.md` and older)
  record state at authoring time and are **left as-is**; the DECISIONS entry
  carries the update forward.
- *(Optional, discoverability only — not required for correctness.)* Mention
  `.tassall_cache/` alongside `data/` / `output/` in the runtime-output
  guardrail in `CLAUDE.md` and `docs/AGENTS.md`. The existing "`data/` remains
  fully ignored" wording stays accurate regardless.

## 7. Migration note

Existing `data/cache/` is orphaned by this change — the next run re-fetches into
`.tassall_cache/` (cache is regenerable, so this is harmless: a one-time
re-fetch). Old `data/cache/` can be deleted manually. **No automatic
migration/deletion logic** is added.

## 8. Workflow

Issue-tracked change → branch → PR → merge (not a direct commit to main).
Branch/commit/PR conventional-commit prefix mirrors the issue label:
**`refactor:`** (e.g. `refactor/relocate-cache-dir`).

## 9. Verification

1. `python -m pytest tests/test_config.py -v` — confirm the exact-defaults test
   passes with the new value.
2. `python -m pytest tests/ -q` — full suite green.
3. `rg "data/cache"` — only historical-spec and superseded-DECISIONS references
   remain.
4. End-to-end: run a small backtest (e.g. `tassall <MODEL>`) from the repo root;
   confirm `.tassall_cache/<SOURCE>/<ticker>.csv` is created and no new
   `data/cache/` appears.
