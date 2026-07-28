# AGENTS.md — Agent Orientation for TASSALL

Read this before touching any code or files in this repository. This file
covers the working process, build status, repo-level guardrails, and
testing conventions. Everything else is delegated:

| Topic | Document |
|-------|----------|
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

Features, modifications, and bugfixes are designed and executed inside
Claude Code sessions in this repo. Design used to happen in Claude chat,
which could not see the code — the spec docs it produced carried staleness
hedges and occasionally wrong hypotheses. Designing in-repo removes that
entire class of drift. The loop:

1. **Design** — start a session in plan mode (Shift+Tab in the CLI, or
   `claude --permission-mode plan`) and talk the change through. Plan mode
   is read-only: the agent explores the docs and current code while
   designing, but cannot modify anything. Specs no longer need "verify
   against current code — may have moved" hedging; verify while designing
   instead.
2. **Approve** — the design lands as a plan; Matt approves it to exit plan
   mode and begin execution in the same session, with the full design
   discussion still in context.
3. **Record** — before implementing, draft the dated spec doc into
   `docs/specs/` from the approved plan:
   - Name: `YYYY-MM-DD-<token>-<issue#>-<descriptor>.md` — lowercase
     kebab-case, token from the vocabulary below (see "Type Vocabulary &
     Naming"); `<issue#>` is the tracking GH issue number so specs map
     one-to-one to issues (omit the segment only for a spec with no issue).
   - Structure: Context; Scope (in scope / out of scope); Decision
     supersession notes when a DECISIONS.md entry is amended; Test
     Coverage / acceptance criteria; Explicitly Deferred items.
   - The doc records what was *decided*, standalone — a follow-up session
     or fresh agent must be able to execute or audit it without this
     session's context.
   - This spec is the **source of truth** handed to Codex for review and
     implementation (steps 4–5).
4. **Spec review (Codex)** — Claude **proactively** hands Matt a paste-ready,
   read-only review prompt for the spec; Matt runs it in his interactive Codex
   terminal (`gpt-5.6-sol`) and pastes the findings back; Claude folds them
   into a v2 (bumping the spec header note). A **2nd review is conditional** —
   run it only when review #1 produced material changes, to verify the fold
   landed; skip it when #1 came back clean. Matt never has to ask for these
   prompts.
5. **Implement (Codex handoff)** — once the spec is GO, Claude **proactively**
   hands Matt a paste-ready implementation prompt (repo access assumed; the
   spec is the source of truth; obey these guardrails; commit/tier sequencing;
   testing conventions; verification bar; report-back; "do not push/PR unless
   asked"). Matt runs Codex, which writes the code, and pastes the result back.
6. **Verify + review** — back in Claude Code, independently confirm the change:
   the full test suite must pass, changes with a runtime surface get end-to-end
   verification with a real CLI run (not just unit tests), and `/code-review`
   runs on the branch diff. Apply/flag findings; do any tidy-ups.
7. **Close out** — update the touched `docs/layers/*.md`, append a
   DECISIONS.md addendum for architectural changes (never silently edit
   old entries), refresh any guardrail here the change touched, then commit →
   PR (`Closes #N`) → CI → squash-merge → sync. Push/PR is the outward step —
   wait for Matt's go. Flag open design questions explicitly rather than
   guessing.

**Codex delegation (why steps 4–5 leave the repo).** Spec review and
implementation are handed to OpenAI Codex — running interactively in a separate
terminal on `gpt-5.6-sol` (pinned in `~/.codex/config.toml`) — to spread usage
across quotas (Codex bills Matt's ChatGPT account, not Anthropic). The handoff
is **manual copy-paste**: Claude produces the prompt, Matt pastes it into Codex,
and pastes the result back. **Claude produces every handoff prompt proactively
— Matt should never have to request one.** Reviews are read-only; the
implementation handoff is the only one that writes code. For small or
low-stakes changes Claude may implement directly in-session and skip the Codex
round (steps 4–5) — the delegation is for non-trivial work worth the review.

Session mechanics worth knowing: `claude --continue` / `claude --resume`
pick up a prior session with its context; `/code-review` reviews the
working diff before committing; typing `! <command>` runs a shell command
in-session with output landing in the conversation.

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
`feat/model-status`, commit `feat: add status tags`, label `feat`, spec
`2026-07-19-feat-model-status.md`.

- **Spec filenames:** `YYYY-MM-DD-<token>-<issue#>-<descriptor>.md` —
  lowercase kebab-case, token as a prefix right after the sortable date (so it
  leads the way it does on branches and commits), followed by the tracking GH
  issue number so each spec maps one-to-one to its issue
  (`2026-07-28-refactor-87-rename-excel-flags.md`). Drop the `<issue#>` segment
  only for a spec that has no tracking issue. Specs dated before this
  convention (2026-07-28) predate the issue-number segment and are left as-is.
- **Doc filename casing:** content docs (`docs/layers/`, `docs/specs/`,
  `utilities/specs/`) are lowercase **kebab-case**; UPPERCASE is reserved for
  root metadata files (`README`, `AGENTS`, `ARCHITECTURE`, `DECISIONS`,
  `USAGE`, `CHEATSHEET`, `LICENSE`). The separator marks the boundary: a
  **dash** means a doc/concept (`market-data.md`), an **underscore** means
  code (`market_data/`). Layer docs are named for the concept, not the
  module.
- **DECISIONS.md entries** are headed `## [YYYY-MM-DD] Title`, newest first.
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
| Decision | ✅ Complete as pass-through (override logic deferred) | `docs/layers/decisions.md` |
| Allocation | ✅ Complete | `docs/layers/allocation.md` |
| Simulation | ✅ Complete — PV-verified | `docs/layers/simulation.md` |
| Analytics | ✅ Complete — PV-verified | `docs/layers/analytics.md` |
| Presentation | ✅ Complete (Excel workbooks + batch summary + CLI; Web UI deferred) | `docs/layers/presentation.md` |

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
  computation. Full invariant statements:
  `docs/ARCHITECTURE.md` → "Cross-Layer Invariants".
- **`validate_frequency_compatibility(prices, model)`** stays immediately
  after `market_data.fetch()` in the Orchestrator — do not move or remove
  it.
- **Registry keys are stable external contracts** — strategy keys
  (`"XDM"`, ...) and source keys (`"YF"`, `"FRED"`, `"PV"`, ...) are never
  renamed. Class names are internal.
- **`configs/private/`** — gitignored, proprietary. Never read it in
  committed code, never reference specific private model names in
  committed code or docs, never add/commit/push anything from it.
- **`.tassall_cache/`, `data/`, and `output/`** — fully gitignored; never
  commit files from them.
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
  `E501` because `ruff format` owns line width). See `docs/DECISIONS.md` →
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
  in the committed root `requirements.txt` (compiled with `uv pip compile`).
  See `docs/DECISIONS.md` → "Locked Dependencies via a Compiled
  requirements.txt".
- **After adding or changing a runtime dependency, regenerate the lock:**
  `uv pip compile pyproject.toml -o requirements.txt` — and commit it.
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
