# Application-Level Config File — Refactor Proposal

**Status:** Approved — implemented on `refactor/app-config`
**Author:** Matt Smith (with design discussion assist from Claude)
**Date:** 2026-07-21 (v2 folds in two Codex review passes — 2026-07-21)
**Issue:** #8 — App config for config values

---

## 1. Motivation

Every app-level operational value in TASSALL — output directory, cache
location, cache staleness threshold, the local-data roots for the PV/LZP
sources, and the model-config scan roots — is a **hardcoded Python default
argument** scattered across a handful of modules. There is no single place a
user can look at or change to answer "where does this app read and write?"

Current state (all paths are relative to the process CWD, which is assumed to
be the repo root):

| Value | Current default | Where it is hardcoded |
|---|---|---|
| Output dir | `outputs` → **`output`** (renamed, see note) | `orchestrator.py:75,110` · `excel.py:227,1901` |
| Cache dir | `data/cache` | `orchestrator.py:49` · `market_data/__init__.py:94` |
| Cache max age (hours) | `12` | `market_data/__init__.py:96` · `fetcher.py:37` (`DEFAULT_MAX_CACHE_AGE_HOURS`) |
| PV local data dir | `data/custom/PV` | `portfoliovisualizer_source.py:33` (`_DATA_DIR`, **no override today**) |
| LZP local data dir | `data/custom/LZP` | `lazyportfolioetf_source.py:44` (`_DATA_DIR`, **no override today**) |
| Model config dir | `configs` | `model_store.py:61` (`_DEFAULT_CONFIG_DIR`) |
| Model private dir | `configs/private` | `model_store.py:62` (`_DEFAULT_PRIVATE_DIR`) |
| Model defaults file | `configs/defaults.ini` | `model_store.py:100` (`DEFAULTS_PATH`) |
| Backfill registry | `configs/backfills.ini` | `backfill_registry.py:22` (`REGISTRY_PATH`) |

These are distinct from the **model configs** in `configs/*.ini`, which
describe *what to backtest* (a stable, well-established INI concern). This
issue is about *app operation*, not models — the two must not be conflated.

**Output-dir rename (folded into this change).** Part of the motivation for #8
was disliking the `outputs` directory name. This change therefore also renames
the default output directory **`outputs` → `output`**, updated in lockstep
across the hardcoded default (`config.py` `_DEFAULTS`, `orchestrator.py`,
`excel.py`), the committed `tassall.toml`, `.gitignore`, and docs. The rename
rides on the config work because the config layer is what makes the default
cleanly overridable going forward.

`tassall` is an **installed console script** (`[project.scripts]` in
`pyproject.toml` → `tassall.presentation.cli:main`), so it can be invoked from
any working directory. Two consequences: (1) all paths remain **CWD-relative**
as they are today, so `tassall.toml` and its paths are only honored when run
from the repo root — a **documented limitation** (§6), accepted for simplicity;
(2) the CLI builds its *own* `ModelStore` separate from the orchestrator's, so
Tier B must configure **both** sites (§2.5-B).

Two properties of the codebase shape the fix:
- **`configparser` is already the model-config dialect.** Reusing INI here
  would blur the very boundary this feature is meant to make explicit (app
  config vs model config).
- **A `TASSALL_` env prefix already exists** (`TASSALL_DEBUG`), and API keys
  (`TIINGO_API_KEY`, `FRED_API_KEY`) are already env-only. Secrets stay env;
  the new file is for non-secret operational paths/values.

## 2. Proposed Design

### 2.1 File: `tassall.toml` at the repo root, TOML format

A single committed file, `tassall.toml`, at the **repo root** (alongside
`README`/`pyproject.toml`, not inside `src/` — it is human-edited operational
config, not importable code). **Format is TOML, deliberately not INI:**

1. TOML is the Python-ecosystem standard for *tool/app* config; a different
   dialect than the model INIs makes the app-config vs model-config boundary
   self-evident.
2. Typed values — `max_age_hours = 12` is an `int`, not the string `"12"` that
   `configparser` hands back.
3. Read support is **stdlib `tomllib`** (Python 3.12, which `pyproject`
   requires) — no new dependency. `tomllib` is read-only, which is fine: the
   file is hand-edited, never machine-written.

The committed file **grows tier by tier** (§2.6): a key is only added once the
tier that honors it lands. Do not ship a key the code ignores. Full final form:

```toml
# tassall.toml — application operation config.
# NOT model configs — those live in configs/*.ini and describe what to backtest.
# Relative paths resolve against the process CWD (run tassall from the repo root).

[paths]
output_dir  = "output"
cache_dir   = "data/cache"
pv_dir      = "data/custom/PV"       # Tier C
lzp_dir     = "data/custom/LZP"      # Tier C
config_dir  = "configs"             # Tier B — holds models, defaults.ini, backfills.ini
private_dir = "configs/private"     # Tier B

[cache]
max_age_hours = 12

[logging]
default_level = "quiet"   # quiet | info | debug
```

### 2.2 `AppConfig` dataclass → `contracts.py`

Per the repo guardrail (**all dataclasses live in `contracts.py`**), the
typed config object lives there — no carve-out:

```python
@dataclass(frozen=True)
class AppConfig:
    output_dir: Path
    cache_dir: Path
    pv_dir: Path
    lzp_dir: Path
    config_dir: Path
    private_dir: Path
    cache_max_age_hours: int
    default_log_level: str      # "quiet" | "info" | "debug"
```

Frozen — config is read once and never mutated during a run.

### 2.3 Loader + discovery → new `src/tassall/config.py`

The loader is not a dataclass, so it lives in a new module (only `AppConfig`
goes in `contracts.py`):

```python
_DEFAULTS = AppConfig( ... )   # the loader FALLBACK — see rule 1 below

def load_app_config(path: Path | None = None) -> AppConfig:
    """Load tassall.toml, overlaying present keys onto _DEFAULTS. `path`
    defaults to Path("tassall.toml") in the CWD; an explicit path is accepted
    (used by tests). A missing file returns _DEFAULTS; a malformed file raises.
    Relative path values are kept CWD-relative (today's behavior)."""
```

Loader rules (each an acceptance criterion in §5):

1. **`_DEFAULTS` is the loader *fallback*, not a universal source of truth.**
   Defaults are unavoidably stated in three places — `_DEFAULTS`, the committed
   `tassall.toml`, and the surviving constructor default args (kept as
   safety nets). To pin file↔code agreement, the sync **test parses the
   committed `tassall.toml` directly with `tomllib` and asserts its exact
   section/key set and raw values** against the expected defaults — it does
   **not** run the overlay loader (which would mask a *deleted* key whose value
   equals the default, defeating the test's purpose). The expected key set
   grows with each commit (§2.6).
2. **Absent file is valid → `_DEFAULTS`.** No `tassall.toml` in the CWD ⇒ run
   behaves identically to today. (Tests/CI in temp dirs rely on this.)
3. **Present-but-broken file fails fast.** Malformed TOML, or a wrong
   table/value *type*, raises a **named `AppConfigError`** — which the CLI
   catches and renders via `parser.error()` (a clean message, not a raw
   traceback, honoring the "clear error" promise). Type checks are strict:
   `type(max_age_hours) is int` (Python treats `bool` as an `int`, so `true`
   must be rejected), path values must be non-empty/non-whitespace strings
   (reject `""` rather than silently turning it into `Path(".")`). Silently
   reading/writing operational paths from a broken file is worse than stopping.
   *Absence = intentional; corruption = error.*
4. **Unknown key/section → required warning, not silent ignore.** A typo like
   `ouput_dir` on an operational path must not pass unnoticed. Warn (do not
   fail — forward-compat with future keys).
5. **Correctly-typed but out-of-range → warn + fallback.** Negative/zero
   `max_age_hours`, or `default_level` outside `{quiet,info,debug}`, warn and
   use the default.
6. **Discovery: CWD only.** The loader looks for `tassall.toml` in the current
   directory (the repo root, where `tassall` is expected to run). Not found ⇒
   `_DEFAULTS`. Upward discovery and config-file-relative path resolution are
   **deferred** (§6) — chosen for simplicity; the trade-off is that running
   `tassall` from a subdirectory silently uses defaults.

### 2.4 Precedence

```
existing CLI flag  >  tassall.toml (CWD)  >  _DEFAULTS
```

- **No new `TASSALL_*` env var per path.** The file is the one override
  surface. (`TASSALL_DEBUG` and the API-key env vars are untouched.)
- CLI flags that already override a specific value keep winning for that run —
  `--config-dir` (per-run *scan scope*) overrides which dirs are searched;
  `--force-refresh` is unaffected. No `--app-config` flag in v1 (the loader's
  explicit-path param covers tests); adding one is deferred (§6).

### 2.5 Wiring, tiered by blast radius

`load_app_config()` is called **once, at the CLI edge** (`cli.py:main`).
Values flow **inward through the existing constructor arguments** — no layer
reaches out to a global config singleton. Surviving default args stay as
fallbacks. The tiers escalate in invasiveness and land as ordered commits (§2.6).

**Tier A — trivial (values already flow as args):**
`output_dir`, `cache_dir`, `cache_max_age_hours`.
- `cli.py` builds `AppConfig`, passes `cache_dir=cfg.cache_dir` into
  `Orchestrator(...)` and `output_dir=cfg.output_dir` into `run_batch(...)`.
- `Orchestrator.__init__` **explicitly forwards** `max_cache_age_hours` into
  `build_fetcher` (today it silently rides `build_fetcher`'s own `= 12`
  default; make it explicit so the config value is actually honored — this is
  a real gap, tested in §5).

**Tier B — model store + support files (the largest tier):**
`config_dir`, `private_dir`. Requires **six** coordinated changes:
1. `ModelStore.__init__(config_dir=..., private_dir=...)` — new params,
   defaulting to today's `_DEFAULT_CONFIG_DIR`/`_DEFAULT_PRIVATE_DIR`.
2. `_default_scan_files()` (`model_store.py:65`) becomes **instance/config-
   based** rather than reading the module constants, so the configured roots
   are actually scanned.
3. `DEFAULTS_PATH` derives from the configured root: `config_dir/"defaults.ini"`
   (not the hardcoded `configs/defaults.ini`).
4. **`BackfillRegistry`** (`backfill_registry.py:22`) — its
   `REGISTRY_PATH = Path("configs/backfills.ini")` is hardcoded. Parameterize
   it with a **`None` sentinel** so existing tests that patch the class
   attribute before a zero-arg construct
   (`tests/model_store/test_backfill_registry.py:25,45`) keep working — a bare
   `registry_path: Path = REGISTRY_PATH` default would bind at definition time
   and ignore those patches:
   ```python
   def __init__(self, registry_path: Path | None = None):
       self._registry_path = (
           Path(registry_path) if registry_path is not None else self.REGISTRY_PATH
       )
   ```
   `ModelStore` passes `config_dir/"backfills.ini"` explicitly. Otherwise a
   custom `config_dir` uses custom models/defaults but the *original* backfills
   — a silent split-brain.
5. **Both `ModelStore()` construction sites** get the configured roots:
   `orchestrator.py:52` **and** the separate store the CLI builds for target
   resolution at **`cli.py:589`** (missed in v1 — configuring only the
   orchestrator's store would leave normal target discovery / `--all` on the
   hardcoded dirs).
6. **User-facing scope text follows the configured roots** — the "not found"
   error strings at `model_store.py:209,298` and the docstrings at
   `model_store.py:174–176,280–281` hardcode `configs/`/`configs/private/`;
   update them to name the configured roots so an error message doesn't lie
   about where it looked.

*Per-call `--config-dir` semantics (unchanged, made explicit):* the CLI
`--config-dir` override scopes only the *scan/lookup* for that run; it does
**not** redirect support files (`defaults.ini`/`backfills.ini`) — which it also
does not do today. Support-file roots follow the `AppConfig` `config_dir`. A
test pins this.

**Tier C — private source constructors become parametric:**
`pv_dir`, `lzp_dir` (no override today; both read a module `_DATA_DIR`).
- Add `data_dir: Path = Path("data/custom/PV")` (resp. `.../LZP`) to
  `PortfolioVisualizerSource.__init__` / `LazyPortfolioETFSource.__init__`;
  replace `_DATA_DIR` reads with `self._data_dir` **including in error/log
  messages** (e.g. `lazyportfolioetf_source.py:168`).
- `register_private_sources(registry, pv_dir=None, lzp_dir=None)` forwards
  them (defaulting to today's constants when `None`).
- `build_registry(pv_dir=None, lzp_dir=None)` forwards to
  `register_private_sources`; `Orchestrator.__init__` passes `cfg.pv_dir` /
  `cfg.lzp_dir`.
- **See §7 (resolved)** — the private-source files are intentionally tracked;
  this tier corrects the stale "gitignored" docstrings and narrows the broad
  `except ImportError` as it wires the constructors.

**Tier D — logging default (`default_log_level`):**
- Extend the existing pure helper to
  `_resolve_log_level(debug_flag, info_flag, env, config_default="quiet")` —
  **defaulted param, so the existing 3-arg callers
  (`tests/presentation/test_cli_sweep.py:539`) keep working unchanged**.
- `config_default` is the **fallback used only when no flag is set** — it
  replaces the hardcoded WARNING default. Explicit flags always win:
  `--debug`/`TASSALL_DEBUG` (DEBUG) > `--info` (INFO) > *(no flag)*
  `config_default` (where `"quiet"` maps to WARNING).
- **Ordering caveat:** config loads before `basicConfig`, so any loader
  validation warnings (§2.3 rules 4–5) emit through Python's last-resort
  handler (stderr, WARNING+). Accepted and documented; warnings still appear.

### 2.6 Sequencing — one branch, three commits, one PR

Landing as a single `refactor/app-config` branch with three cleanly separated
commits in tier order (one PR), rather than three stacked PRs — lower ceremony
for a solo repo. The commit order is what matters, not the PR count:

1. **Commit 1** — `AppConfig` + `config.py` loader + **Tier A** + **Tier D**.
   Committed `tassall.toml` ships only the keys these honor (`output_dir`,
   `cache_dir`, `[cache].max_age_hours`, `[logging].default_level`).
2. **Commit 2** — **Tier B** (model store, `defaults.ini`, `backfills.ini`,
   both stores). Adds `config_dir`/`private_dir` to the file.
3. **Commit 3** — **Tier C** (private-source constructors + registry). Adds
   `pv_dir`/`lzp_dir` to the file.

**No TOML key is exposed before the commit that honors it** — the file grows
commit by commit.

## 3. Deliberate choices (resolved in design discussion)

1. **TOML over INI** — ecosystem standard, typed values, stdlib read, and the
   dialect boundary reinforces app-config vs model-config.
2. **Repo root, not `src/`** — human-edited operational config belongs beside
   `README`/`pyproject.toml`.
3. **One file, committed defaults, no local-override file.**
4. **`AppConfig` in `contracts.py`** — follows the "all dataclasses" guardrail
   verbatim.
5. **No per-path `TASSALL_*` env vars**; secrets stay env-only.
6. **Resolve at the edge, inject inward** — one `load_app_config()` at startup.
7. **CWD-only discovery (v2)** — simplest; run `tassall` from the repo root.
   Upward discovery / config-relative paths were considered (v2 draft) and
   **deferred** (§6). Trade-off accepted: running from a subdir uses defaults.
8. **Fail fast on a corrupt file, defaults on an absent one (v2)** — absence is
   an intentional state; corruption is an error on operational paths.

## 4. Out of scope

- **Env-var overrides for the new path values** (deliberately excluded).
- **API keys / secrets in the file** — env-only.
- **Writing `tassall.toml` programmatically** (`tassall init-config`,
  `tomli-w`, etc.) — hand-edited.
- **Reworking the model-config (`configs/*.ini`) system.**
- **CLI flags for output/cache dir** — the file is the surface. (`--config-dir`
  stays; `--app-config` is deferred, §6.)

## 5. Acceptance criteria

Loader and level-helper are pure functions over explicit inputs → unit-testable
with a temp `tassall.toml`; no caching or global state (so no order-dependence).

**Loader:**
1. **Absent file** → `load_app_config()` returns `_DEFAULTS`; a full run with no
   `tassall.toml` in the CWD behaves identically to today.
2. **Full file** → all eight fields read from a file that sets each to a
   non-default.
3. **Partial file** → present keys read; absent keys fall back to `_DEFAULTS`.
4. **Committed-file sync** → the test parses the committed `tassall.toml`
   **directly with `tomllib`** and asserts its exact section/key set + raw
   values (NOT via the overlay loader, which would miss a deleted-key drift).
5. **Malformed TOML / wrong types** → raises `AppConfigError` (fail fast);
   covers non-string path, empty/whitespace path string, `max_age_hours` given
   as `bool` (`true`) or non-int, and unparseable TOML; the CLI renders it via
   `parser.error()` (no raw traceback).
6. **Unknown key/section** → warning (not silent, not fatal).
7. **Out-of-range** (`max_age_hours <= 0`, bad `default_level`) → warn +
   fallback.
8. **Types** — `cache_max_age_hours` is `int`; path fields are `Path`.
9. **Discovery** → `load_app_config()` reads `tassall.toml` from the CWD; an
   explicit `path=` is honored (tests); paths stay CWD-relative.

**Wiring:**
10. **Tier A** — custom `output_dir`/`cache_dir` are read/written; a custom
    `cache_max_age_hours` actually reaches `Fetcher` (guards the explicit-
    forward gap).
11. **Tier B** — `ModelStore(config_dir=tmp, private_dir=tmp2)` scans those
    dirs; `defaults.ini` read from `config_dir/defaults.ini`; **`backfills.ini`
    read from `config_dir/backfills.ini`**; **both** the CLI store
    (`cli.py:589`) and the orchestrator store receive configured roots (a
    `--all` / target-resolution run honors them); per-call `--config-dir` still
    scopes scan only and wins for that lookup; **a failed lookup's scope message
    names the *configured* roots**, not the hardcoded `configs/`/`configs/private/`.
12. **Tier C** — `PortfolioVisualizerSource(data_dir=tmp)` /
    `LazyPortfolioETFSource(data_dir=tmp)` read from `tmp` **and emit
    error/log messages referencing `tmp`** (not the module constant);
    `build_registry` / `register_private_sources` forward the dirs; `None`
    preserves today's `data/custom/PV|LZP`.
13. **Tier D** — `config_default` is the fallback level used only when no flag
    is set (it replaces the hardcoded WARNING default); CLI flags always take
    precedence, including downward: config `"info"` + no flags →
    INFO; config `"debug"` + no flags → DEBUG; config `"debug"` + `--info` →
    INFO (CLI wins, even downward); `--debug` beats any config; `TASSALL_DEBUG`
    overrides everything. Existing 3-arg callers unaffected (defaulted param).
14. **Full suite green** — the existing test suite passes unchanged (surviving
    default args preserved as fallbacks). *(Exact count is not asserted — prior
    "~1005/1056" figures are stale.)*

**Test mechanics:** the pure loader/helper tests carry no order-dependence. A
CLI wiring test may mock constructors but must invoke `main()` from an
**isolated temp CWD**; do not assert logging levels via repeated `main()`
calls (root-logger order dependence — see the #6 spec's note).

## 6. Explicitly deferred

- **A `tassall init-config` generator** / programmatic writing.
- **Per-path env-var overrides.**
- **Upward config discovery** (ascend from CWD to find `tassall.toml`) **and
  config-file-relative path resolution**, plus an **`--app-config PATH`** flag.
  Considered in the v2 draft; deferred for simplicity (§2.3 rule 6). Revisit if
  running `tassall` from non-repo-root CWDs becomes a real workflow.

## 7. Resolved — private-source tracking status (was an open question)

The private-source files under `src/tassall/market_data/sources/private/` are
**git-tracked** (only `configs/private/`, `data/`, `output/` are ignored), yet
several docstrings/comments assert they are "gitignored / never committed" or
"absent on this machine" — a stale mental model. Verified locations:

- **"gitignored / never committed" claims:** `market_data/__init__.py:13,80`,
  `sources/private/__init__.py:6`, `portfoliovisualizer_source.py:15`,
  `lazyportfolioetf_source.py:25`, `docs/layers/market-data.md:43`.
- **"opportunistic / absent on machine" framing:**
  `market_data/__init__.py:48,86`, `docs/layers/market-data.md:133,136–137`.
- **Wrong PV path** (`data/custom/PortfolioVisualizer` vs the real
  `data/custom/PV`, constant at `portfoliovisualizer_source.py:33`): the wrong
  path is in **`portfoliovisualizer_source.py:9,43`** (the v2-draft claim that
  this was in `market-data.md:43` was incorrect — that line is a *gitignored*
  claim, not a path).
- **Correct, do NOT touch:** `portfoliovisualizer_source.py:32` and
  `lazyportfolioetf_source.py:42` refer to `data/custom/` being gitignored —
  which is TRUE (the *data* dir is ignored; only the *code* is not).
- **Historical spec** `docs/specs/2026-03-12-feat-indicators.md:80` repeats the
  old path + gitignored claim → add a brief supersession note pointing here;
  **do not rewrite history.**

**Resolved: tracking is intended; the docstrings are stale.** Git history
confirms it — `.gitignore` has only ever listed `configs/private/` (never the
source path), and these files have been continuously tracked since 2026-03-11
through multiple refactors (LZP added 2026-04-27). The *code* is generic
adapter logic meant to ship; only the *data* (`data/custom/`) and *models*
(`configs/private/`) are the gitignored private parts. Actions for Tier C:
- Correct the stale "gitignored/absent" docstrings + the PV path doc, per the
  verified locations above.
- Tier C proceeds as written (the wiring is committable).
- Reconsider the broad `except ImportError` at `market_data/__init__.py:81`:
  with the package always present, it can mask a real import defect — prefer a
  narrow `ModuleNotFoundError` check (small in-scope cleanup for the Tier C
  commit).

## 8. Docs to update (same session as each tier)

- `docs/USAGE.md` — `tassall.toml`, its keys, precedence, and the CWD-only
  limitation.
- `docs/ARCHITECTURE.md` — startup config-load at the CLI edge; `config.py`
  loader / `AppConfig` contract.
- `docs/layers/market-data.md` — `cache_dir`, `max_age_hours`, PV/LZP
  `data_dir` origin; **fix the stale `gitignored` (`:43`) and
  `opportunistic/absent` (`:133,136–137`) claims** (§7, Tier C).
- `docs/layers/model-store.md` — `config_dir`/`private_dir`, support-file
  (`defaults.ini`/`backfills.ini`) roots, and the configured-scope wording in
  the resolution docstrings.
- `docs/layers/presentation.md` — `output_dir` and `default_log_level` origin.
- Private-source docstrings + the wrong PV path (§7 verified locations, Tier C).
- `docs/specs/2026-03-12-feat-indicators.md:80` — brief supersession note only
  (old PV path + gitignored claim); do not rewrite the historical spec.
- `CLAUDE.md` / `docs/AGENTS.md` — `tassall.toml` as the app-config surface,
  distinct from `configs/*.ini`.
- `docs/DECISIONS.md` — addendum (new entry, newest-first; do not edit prior
  entries): introduce app-level config — `tassall.toml`, TOML, repo root,
  `AppConfig` in `contracts.py`, edge-load + inject-inward, CWD-only discovery
  (upward-walk deferred), fail-fast-on-corrupt, no per-path env vars.
