# AGENTS.md — Agent Orientation for TASSALL

Read this before touching any code or files in this repository. This file
covers the working process, build status, repo-level guardrails, and
testing conventions. Everything else is delegated:

| Topic | Document |
|-------|----------|
| End-to-end issue-lifecycle workflow (skill pipeline, Codex hand-offs, per-stage definition of done) | `docs/WORKFLOW.md` |
| What TASSALL is, layer stack, contracts, cross-layer invariants, orchestration | `docs/ARCHITECTURE.md` |
| Per-layer behavior, pipelines, layer decisions, layer-level deferred items | `docs/layers/<layer>.md` |
| Strategy families (TAA, buy-and-hold) and the registry | `docs/layers/strategies.md` |
| Architectural decision log with rationale | `docs/DECISIONS.md` |
| Running backtests (CLI targets, flags, sweeps, env vars) | `docs/USAGE.md` |
| Contract field definitions and semantics | docstrings in `src/tassall/contracts.py` |

`tassall.toml` at the repository root is the application-operation config
(paths, cache policy, default logging). It is not a model config;
`configs/*.ini` remains the separate model-definition surface. App config is
loaded once at the CLI edge and passed inward explicitly.

**The layer docs are authoritative for layer internals.** When a change
touches a layer's behavior, update its `docs/layers/*.md` in the same
session — those docs are the primary documentation, not an afterthought.

---

## Development Workflow

Features, modifications, and bugfixes are designed in Claude Code sessions in
this repo, then delegated to Codex for non-trivial spec review and
implementation. The authoritative end-to-end pipeline - the discrete skills per
stage, the Codex hand-off templates, the GitHub-issue-as-state-machine model, and
the definition of done per stage - lives in **`docs/WORKFLOW.md`**. Git and CI
commands are in `docs/CHEATSHEET.md`. The loop in brief:

1. **Design** in plan mode (read-only): talk the change through against the
   current docs and code, so specs need no "may have moved" hedging.
2. **Refine + route** the tracking issue (`/review-issue`): agree the plan and
   whether it needs a full spec + Codex review or can be fast-tracked.
3. **Spec** (`/write-spec` -> `/revise-spec`) on the full path: the spec at
   `issues/<num>-<label>-<slug>/spec.md` is the source of truth handed to Codex,
   and the folder's `hand-off.md` carries the requests and reviews between the
   agents.
4. **Implement** against the spec (Codex for non-trivial work, direct in-session
   for small changes).
5. **Verify + review** (`/review-implementation`): full suite green, a real CLI
   run for any runtime surface, `/code-review` on the branch diff.
6. **Close out** (`/close-issue`): update touched `docs/layers/*.md`; for an
   architectural change, append an entry to the current
   `docs/decisions/YYYY-MM.md` shard and add its line to `docs/DECISIONS.md`
   (never silently edit old entries); then commit -> PR (`Closes #N`) -> CI ->
   squash-merge -> sync. Push, PR, and merge are outward steps that wait for
   Matt's go.

Codex runs interactively in a separate terminal (`gpt-5.6-sol`, pinned in
`~/.codex/config.toml`) to spread usage across quotas; the hand-off is
file-based through the issue folder's `hand-off.md` (protocol in the root
`AGENTS.md`, which Codex auto-reads; templates in `docs/WORKFLOW.md`), so each
kick is a one-liner, not a copy-paste. Session
mechanics: `claude --continue` / `claude --resume` resume a prior session;
`/code-review` reviews the working diff before committing; typing `! <command>`
runs a shell command in-session.

---

## Type Vocabulary & Naming Conventions

One lowercase token vocabulary is used **identically** across issue labels,
branch prefixes, commit prefixes, and spec filenames — so a change speaks the
same word everywhere:

| Token | Meaning |
|-------|---------|
| `feat` | new capability |
| `mod` | change to existing behavior (not new, not a defect) |
| `fix` | correct a defect |
| `refactor` | restructure with behavior preserved |
| `docs` | documentation only |
| `chore` | deps, tooling, config — no behavior change |

This is Conventional Commits plus one local token, `mod`. Examples: branch
`feat/model-status`, commit `feat: add status tags`, label `feat`, issue folder
`issues/210-feat-model-status/`.

- **Issue folders:** `issues/<issue#>-<token>-<descriptor>/` - lowercase
  kebab-case, issue number first (so folders sort by issue), then the token,
  then a short descriptor slug. Each folder holds `spec.md` (the spec document)
  and `hand-off.md` (the append-only inter-agent log); rules in
  `docs/WORKFLOW.md` -> "The per-issue artifact folder". Folders are committed
  and kept permanently after close. The prior scheme - dated spec files
  `YYYY-MM-DD-<token>-<issue#>-<descriptor>.md`, now in
  `issues/legacy-specs/` (moved from `docs/specs/`, #248) - is content-frozen
  (through 2026-08); the folder scheme applies from #206 onward.
- **Doc filename casing:** content docs (`docs/layers/`,
  `issues/`, `utilities/specs/`) are lowercase **kebab-case**; UPPERCASE is
  reserved for
  root metadata files (`README`, `AGENTS`, `ARCHITECTURE`, `DECISIONS`,
  `USAGE`, `CHEATSHEET`, `LICENSE`). The separator marks the boundary: a
  **dash** means a doc/concept (`market-data.md`), an **underscore** means
  code (`market_data/`). Layer docs are named for the concept, not the
  module.
- **Decision-log entries** are headed `## [YYYY-MM-DD] Title` in
  `docs/decisions/YYYY-MM.md`. Shards and the `docs/DECISIONS.md` index are
  oldest first: append at the current shard's bottom and add the matching index
  line. Entry-specific citations point to the shard; general references point
  to the index.
- **Git flow:** branch per change → PR → merge → sync; small/low-stakes
  edits may go straight to `main`. Command reference: `docs/CHEATSHEET.md`.

---

## Build Status

In stack order (see `docs/ARCHITECTURE.md` → Layer Stack):

| Component | Status | Detail |
|-----------|--------|--------|
| Model Store | ✅ Complete (multi-section resolution, backfill registry) | `docs/layers/model-store.md` |
| Market Data | ✅ Complete | `docs/layers/market-data.md` |
| Strategies: XDM, BAA, ASSET, PORTFOLIO | ✅ Complete | `docs/layers/strategies.md` |
| Indicator | ✅ Complete (LBP; per-universe overrides active) | `docs/layers/indicators.md` |
| Signal | ✅ Complete (ABSOLUTE + BREADTH possession modes) | `docs/layers/signals.md` |
| Decision | ✅ Complete (period-loss substitution and membership fallback) | `docs/layers/decisions.md` |
| Allocation | ✅ Complete | `docs/layers/allocation.md` |
| Simulation | ✅ Complete — PV-verified | `docs/layers/simulation.md` |
| Analytics | ✅ Complete — PV-verified | `docs/layers/analytics.md` |
| Presentation | ✅ Complete (Excel workbooks, batch summary, static HTML and CLI. Hosted Web UI deferred) | `docs/layers/presentation.md` |

Deferred work is listed per layer in each layer doc and summarized in
`docs/ARCHITECTURE.md` → "Deferred / Future".

---

## Repo-Level Guardrails

Layer-internal rules (formulas, gate semantics, resolution grammar, ...)
live in the layer docs. These are the rules that apply everywhere:

- **`contracts.py`** — ALL typed dataclasses live in
  `src/tassall/contracts.py` and nowhere else; every layer imports from
  `tassall.contracts`. Never split it or scatter dataclasses into layer
  packages.
- **Layer boundaries** — no layer skips a contract or reaches across
  boundaries; `shift(1)` in Allocation only; warmup truncation in
  Simulation only; resampling owned by Indicator; Presentation does zero
  computation, with one named exception: the blend allocation calculator
  (#370) does arithmetic on figures the reader typed, using shares the
  engine published. Full invariant statements:
  `docs/ARCHITECTURE.md` → "Cross-Layer Invariants".
- **`validate_frequency_compatibility(prices, model)`** stays immediately
  after `market_data.fetch()` in the Orchestrator — do not move or remove
  it.
- **Registry keys are stable external contracts** — strategy keys
  (`"XDM"`, ...) and source keys (`"YF"`, `"FRED"`, `"PV"`, ...) are never
  renamed. Class names are internal.
- **`.tassall_cache/` and `output/`** — fully gitignored; never commit
  files from them. The one tracked copy of publish output is
  **`examples/site/`** (#373), a snapshot refreshed on purpose by the steps
  in `examples/README.md`, from the engine root only. **`data/`** is
  tracked: it holds CSV return-series files under `data/CSV/` (user-source
  data lives in workspaces).
- **Public-ready text (#375)** - write home-folder paths as `~` (Bash) or
  `$HOME` (PowerShell), never a machine's user folder. Keep personal drive
  paths, which model the owner trades and other personal details out of
  files, commit messages, issues and PRs. Do not commit third-party exports
  or add links to outside portfolio sites.
- **Naming (code)** — `snake_case` source files/functions, `PascalCase`
  dataclasses, `UPPER_CASE` constants/registry keys, no `camelCase` anywhere.
  Doc-filename casing is separate (see "Type Vocabulary & Naming"). Full
  conventions: `docs/ARCHITECTURE.md` → "Naming Conventions".

---

## Testing Conventions

- Shared fixtures live in `tests/conftest.py` — never duplicate setup in
  individual test files.
- `tests/fixtures.py` is the single source of truth for named test model
  constants (`TDM_TEST`, ...), pre-loaded at module level (intentional —
  catches INI parse errors at import time). Import as
  `from tests.fixtures import TDM_TEST`. Anonymous/minimal model helpers
  stay local to their test file — they do not belong here.
- `configs/test/` holds committed test-only model INIs, excluded from
  default ModelStore resolution. Naming: `{STRATEGY}-TEST.ini`. They are
  realistic model shapes but NOT real backtest configs: same tickers and
  source as the reference model they mirror, with a shorter closed date
  window to avoid data edge cases. A new strategy test config means a new
  file here AND a new constant in `tests/fixtures.py`.
- Use `np.allclose()` for Series/array floating-point comparison — not
  `pytest.approx`.
- Inject NaN by label (`df.loc["2016-06-01", "adj_close"] = nan`), not by
  position (`iloc`).
- When asserting ffill round-trips, find anchor dates with
  `monthly_prices.index.intersection(result.index)` — do NOT use
  `result.resample("ME").last()`.
- Golden values (PV verification) are hardcoded constants in
  `tests/analytics/test_analytics.py::TestPVVerification` — never change
  them without a deliberate re-baseline (see `docs/layers/analytics.md`).

---

## Lint & Format (ruff)

- ruff is the single lint-and-format tool; config lives in `[tool.ruff]` in
  `pyproject.toml` (`line-length = 88`, lint selects `E, F, I`, ignores
  `E501` because `ruff format` owns line width). See
  `docs/decisions/2026-07.md` →
  "Ruff as Linter and Formatter" for rationale.
- Before committing, run `ruff format .` then `ruff check .` — both must be
  clean across `src/`, `tests/`, and `utilities/` (no per-file exemptions).
  CI enforces both via `.github/workflows/lint.yml`.
- ruff's generic autofix is not always right for pandas: `== False` on a
  Series stays `.eq(False)` (not `not`/`~`), and dtype checks use
  `pd.api.types.is_bool_dtype` (not `is`). Fix by hand, don't blind-apply
  `--unsafe-fixes`.

---

## Type Checking (mypy)

- `src/` is strict-typed: mypy runs with `strict = true` (`[tool.mypy]` in
  `pyproject.toml`), gated by `.github/workflows/typecheck.yml`, with no
  per-module error overrides. New code must pass strict mypy.
- Run `mypy src/` before committing. For an `X | None` value that a
  strategy/flow invariant guarantees is non-None, narrow with
  `assert ... is not None` (see signals / strategies / analytics) rather
  than loosening the type.

---

## Dependencies & Lockfile

- Runtime deps are declared with `>=` floors in `pyproject.toml` and pinned
  in the committed root `requirements.txt` (compiled with
  `uv pip compile pyproject.toml --extra norgate -o requirements.txt`).
  See `docs/decisions/2026-07.md` → "Locked Dependencies via a Compiled
  requirements.txt".
- **After adding or changing a runtime dependency, regenerate the lock:**
  `uv pip compile pyproject.toml --extra norgate -o requirements.txt` — and
  commit it. The extra is included so the optional Norgate dependency is also
  pinned and audited; ordinary CI installs still omit it.
- CI installs against the lock (`pip install -c requirements.txt ...`;
  `pip-audit -r requirements.txt`), so a stale lock can turn CI red. The
  audit gate is blocking: a dependency with a known advisory fails the build.

---

## What To Do When Uncertain

1. Read `docs/ARCHITECTURE.md`, then the relevant `docs/layers/*.md`.
2. Check `docs/DECISIONS.md` for prior decisions on the topic.
3. Follow existing patterns in the codebase — consistency over cleverness.
4. If a decision genuinely needs revisiting, flag it explicitly rather
   than quietly doing something different.
