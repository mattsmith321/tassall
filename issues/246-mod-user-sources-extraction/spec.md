# Extract PV/LZP adapters into the tassall_user_sources lab package (#246)

**Type:** mod - moves the user-source adapters out of the engine; renames the
seam vocabulary from "private" to "user"; engine drops `pv_dir`/`lzp_dir`
**Files:** engine: `src/tassall/market_data/__init__.py`,
`src/tassall/market_data/sources/private/` (deleted), `src/tassall/config.py`,
`src/tassall/contracts.py`, `src/tassall/orchestrator.py`,
`src/tassall/presentation/cli.py`, `tassall.toml`, tests, docs; lab (separate
repo, not in this PR): `pyproject.toml`, `src/tassall_user_sources/`,
`tests/`, `tassall.toml`, `CLAUDE.md`
**Prerequisite:** #70 (merged, PR #249). Sequenced before #251 and #252.
**Branch:** mod/user-sources-extraction  (this PR closes #246)
**Status:** GO v4 (approved for implementation; review #4 clean)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

The PV/LZP adapter code (`src/tassall/market_data/sources/private/`, 4 files,
~502 lines: `__init__.py`, `_excel.py`, `portfoliovisualizer_source.py`,
`lazyportfolioetf_source.py`) is proprietary-intent code tracked in the
public engine by oversight. It moves to the `tassall-lab` repo as a small
pip-installable package, `tassall_user_sources`, that self-registers through
the engine's existing optional-import seam. After this change:

- The engine ships no user-source adapter code and carries **zero
  configuration knowledge of PV/LZP**: `pv_dir`/`lzp_dir` leave `AppConfig`,
  `OrchestratorConfig`, `tassall.toml`, and every pass-through signature.
- The seam vocabulary renames from "private sources" to "user sources"
  (decided on the issue: "private" overstated the intent - git-excluded, not
  off-limits - and caused recurring agent-workflow friction).
- The plugin owns its entire runtime story via a key-driven convention
  (Design below): registration, data-dir resolution, env override. Caching
  needs nothing - the `Fetcher` already caches per registry key
  (`.tassall_cache/PV/`), engine-side, for any registered source.
- The `"PV"` and `"LZP"` registry keys remain stable external contracts,
  provided from outside. INI tokens (`PV|CASHX`, `LZP|TLT` tails) resolve
  unchanged wherever the package is installed.

## Scope

**In (engine repo, this PR):**
- Delete `src/tassall/market_data/sources/private/` (code moves to the lab).
- Retarget and rename the optional-import seam in
  `src/tassall/market_data/__init__.py`.
- Remove `pv_dir`/`lzp_dir` from `AppConfig`, `OrchestratorConfig`,
  `config.py` loading, `orchestrator.py`, `cli.py`, root `tassall.toml`.
- Move `tests/market_data/test_private_sources.py` to the lab; rewrite the
  seam tests in `tests/market_data/test_registry.py`; adjust any test
  touching the removed config fields.
- Docs: USAGE (config surface + new "Optional user sources" note), layer doc,
  DECISIONS addendum, guardrail refresh.

**Out (lab repo, done alongside but not in this PR):** the package itself,
its tests, the lab `tassall.toml`/`CLAUDE.md` updates.

**Out entirely:** entry-points/plugin-discovery machinery (deferred); any
change to registry keys or adapter behavior beyond the path-resolution
convention; git-history scrubbing (the code stays in tassall history; a
future public flip needs a fresh-history publish regardless, noted on #70);
`custom_data_dir` (#251); `private_dir` (#252).

## Design

### The key-driven convention (decided with the owner)

Each source class in the plugin declares its **registry key** once (class
attribute `KEY`, e.g. `"PV"`, `"LZP"`); the key is the fixed abbreviation
that drives everything:

| Concern | Resolution | Owner |
|---------|-----------|-------|
| Registration | `registry[KEY] = <Source>(...)` in `register_user_sources()` | plugin |
| Data dir default | `data/<KEY>` relative to CWD (the lab layout) | plugin |
| Data dir override | env var `TASSALL_<KEY>_DIR` | plugin |
| Cache dir | `.tassall_cache/<KEY>/` via the Fetcher's per-key cache | engine (already generic) |
| INI tokens | `<KEY>\|TICKER` through the registry as today | engine (already generic) |

A future user source picks a key and inherits the whole pattern with no
engine change. All resolution code lives in the plugin; the env vars are
read by the plugin, never by the engine.

### Engine seam (after)

`build_registry(custom_data_dir=None)` - the `pv_dir`/`lzp_dir` parameters
are gone. The optional-import block becomes:

```python
try:
    from tassall_user_sources import register_user_sources

    register_user_sources(registry)
    logger.debug("User sources registered.")
except ModuleNotFoundError as exc:
    if exc.name != "tassall_user_sources":
        raise
```

The narrow guard keeps real import errors inside an installed package loud
(unchanged behavior). Module docstrings and comments in
`market_data/__init__.py` switch from "private sources" to "user sources"
and describe the optional package by name.

### Engine config surface (after)

`AppConfig` (`contracts.py:76`) and `OrchestratorConfig` (`contracts.py:99`)
drop `pv_dir` and `lzp_dir`. `config.py` drops the two `_DEFAULTS` entries
(`data/custom/PV`, `data/custom/LZP`), the two `_KNOWN_KEYS` names, and the
two `_path_value` loads. `Orchestrator.__init__` drops the two parameters
and attributes; the one `build_registry(...)` call there and the
`build_registry` signature itself, plus the `OrchestratorConfig`
construction/consumption (incl. `from_config()`), drop the fields. `cli.py` drops the two field pass-throughs at the one
`_create_orchestrator()` call - the only CLI construction site. Root
`tassall.toml` drops the two `[paths]` lines. A stale `paths.pv_dir`/
`paths.lzp_dir` left in a user's `tassall.toml` is **warned and ignored**
(verified against current code: `load_app_config()` calls `_warn_unknown()`
then constructs `AppConfig` from known keys only, so dropping the names from
the known-keys set makes them ordinary unknown keys); the USAGE migration
line says exactly that, and a focused test pins it (Tests).

### Lab package (out-of-PR, alongside)

```
tassall-lab/
  pyproject.toml            # name tassall-user-sources, src layout;
                            # DECLARES NO DEPENDENCIES on purpose (below)
  src/tassall_user_sources/
    __init__.py             # register_user_sources(registry); KEY-driven
                            # path resolution (data/<KEY>, TASSALL_<KEY>_DIR)
    _excel.py               # moved verbatim
    portfoliovisualizer_source.py   # moved; gains KEY = "PV"
    lazyportfolioetf_source.py      # moved; gains KEY = "LZP"
  tests/                    # test_user_sources.py (moved adapter tests) +
                            # registration/path-resolution tests
```

Install: `pip install -e ../tassall-lab` once into the shared venv (joins the
engine's editable install). The lab's `tassall.toml` drops its `pv_dir`/
`lzp_dir` lines (the plugin's CWD defaults are exactly the lab layout). Lab
tests run with `pytest` from the lab root. The moved sources import engine
modules (`tassall.market_data.sources.base_source` etc.) - the engine is a
hard runtime dependency of the plugin, never the reverse.

**Dependency contract (decided):** the distribution deliberately declares
NO dependencies. The engine exists only as a local editable install, not on
any index, so declaring `tassall` would send a fresh `pip install -e` to
PyPI to resolve the name - where it could match an unrelated package.
Instead the engine-first install order is a documented prerequisite: a
comment in `pyproject.toml` states it, and the lab `CLAUDE.md` install step
reads "install the engine editable first, then this package". A venv holding
the package without the engine has no `tassall` CLI at all, so the mistake is
self-evident at first use - acceptable for a single-owner, never-distributed
package.

### Tests (engine side)

Post-move, engine CI has no `tassall_user_sources` installed, so **absence
is the suite's normal state**:

- `tests/market_data/test_registry.py` seam tests are rewritten: (a) the
  absence case is **hermetic**: it forces the named import to raise
  `ModuleNotFoundError(..., name="tassall_user_sources")` regardless of what
  is ambiently installed (import-machinery patch, mirroring the injected
  paths), then asserts `build_registry()` returns no `"PV"`/`"LZP"` keys and
  raises nothing - the test must stay green in the handed-back venv where
  the real package IS installed (real absence is proven by acceptance gate
  A, not by this unit test); (b) verify the
  installed path by injecting a fake `tassall_user_sources` module into
  `sys.modules` via `monkeypatch` whose `register_user_sources` is observed
  to receive and mutate the exact registry; (c) the narrow-guard test: the
  fake's `register_user_sources` raises
  `ModuleNotFoundError(..., name="some_inner_dependency")` and the exception
  propagates (the registration call sits inside the engine's `try` block; a
  planted module's import body never executes, so the raise must come from
  the call).
- `tests/market_data/test_private_sources.py` moves to the lab (renamed
  `test_user_sources.py`); no engine test imports the adapters afterward.
- Tests referencing `pv_dir`/`lzp_dir` fields (`test_config.py`,
  `test_orchestrator.py`, `tests/presentation/test_cli_sweep.py`) drop those
  expectations, and `test_config.py` gains a focused stale-key test: a
  `tassall.toml` still carrying `paths.pv_dir`/`paths.lzp_dir` loads fine,
  with the keys warned as unknown and ignored (pins the migration promise;
  verified against current code - `load_app_config()` runs `_warn_unknown()`
  then constructs `AppConfig` from known keys only).
- Everything that merely uses `PV|`/`LZP|` token strings against mocks
  (model store, riskfree, allocation, analytics, excel tests) is unaffected
  and must stay green unmodified - a canary that the string contracts held.

## Implementation

1. **Tier 1 - lab package (lab repo).** Create `pyproject.toml` +
   `src/tassall_user_sources/` with the moved code (verbatim move first,
   then the rename + KEY convention + path resolution), move/rename the
   adapter tests, install `-e` into the shared venv, lab `pytest` green,
   drop `pv_dir`/`lzp_dir` from the lab `tassall.toml`, update lab
   `CLAUDE.md`. Commit + push in the lab (Matt's go before push).
2. **Tier 2 - engine extraction (this branch).** Delete the private package,
   rewrite the seam, strip the config surface, rewrite/relocate tests, docs.
3. **Tier 3 - verification** (acceptance below), which requires exercising
   both the installed and the uninstalled state.

## Tests / Acceptance

Run as three ordered gates - the uninstalled checks complete before the
final reinstall, so there is exactly one uninstall/reinstall cycle:

**Gate A - engine standalone (package UNINSTALLED:** `pip uninstall
tassall-user-sources`, or verify never installed**):**
1. Full engine suite green and full CI gate set green.
2. **Runtime, absent:** from `tassall/`, `tassall TDM` runs - the #70
   example model: YF market sources plus the documented FRED inflation
   chain, so `FRED_API_KEY` must be set (its absence is a known unrelated
   failure, not a seam failure) - and `build_registry` logs no error; a
   deliberate `PV|CASHX` reference fails fast with the unregistered-source
   error (existing behavior).

**Transition (the one reinstall):** `pip install -e ../tassall-lab` - the
single reinstall of the cycle; the venv stays in this installed state from
here on.

**Gate B - plugin behavior (package now installed, from `tassall-lab/`):**
3. Lab suite green (`pytest` from the lab root).
4. **Runtime, installed:** `tassall MJS-Sixth-Sense-Best` (regression) plus
   one run that demonstrably fetches through the `PV` source and caches to
   `.tassall_cache/PV/` (exact model chosen at implementation from the lab
   catalog; verify the cache dir gets touched).
5. **Env override:** `TASSALL_PV_DIR` pointing at a temp copy is honored
   (covered by a lab unit test; a manual spot-check is optional).

**Gate C - handed-back state (validation only, no further install steps):**
6. In the same installed state Gate B ran in, the engine registry tests
   (preferably the full engine suite) run green **with the package
   installed** - proving the hermetic absence test holds in the real
   development environment - plus a lab smoke run. The shared research venv
   is handed back installed, never absent.

**Static checks (any time after Tier 2):**
7. Engine repo contains no `sources/private/` directory, and the **live
   product surface** is clean under two greps over `src/`, `tests/`, root
   `tassall.toml`, `CLAUDE.md`, `docs/USAGE.md`, `docs/AGENTS.md`,
   `docs/layers/`, and `utilities/README.md`: (a) no `pv_dir`/`lzp_dir`
   reference; (b) no stale vocabulary - `private source`, `private-source`,
   `sources/private`, `register_private_sources` (catches current prose
   like the CUSTOM registration comment). Explicitly excluded as
   intentionally historical: `issues/**` (permanent spec/hand-off
   artifacts, including this issue's own), `issues/legacy-specs/**`, and
   `docs/DECISIONS.md` (old entries plus this change's own narrative
   addendum).

## Constraints

- Xenon complexity gate: max-absolute B, CC <= 10 (engine and, informally,
  lab code - the moved code already passes).
- Registry keys `"PV"`/`"LZP"` and all INI token semantics unchanged.
- The engine must never import `tassall_user_sources` outside the single
  guarded seam.
- Layer boundaries untouched: this is all within Market Data's source layer.
- Prose in plain hyphens, no em-dashes.

## Docs

- `docs/USAGE.md`: remove `pv_dir`/`lzp_dir` from the `tassall.toml` surface
  and prose; add a short "Optional user sources" note near Environment
  Variables (what PV/LZP are, provided by a separately installed package,
  key-driven data dirs + `TASSALL_<KEY>_DIR`, absence just means the keys
  do not resolve).
- `docs/layers/market-data.md`: source-registration section updates to the
  user-sources seam and the key-driven convention.
- `docs/DECISIONS.md`: addendum for the extraction + rename (records the
  "private -> user" vocabulary decision and the key-driven convention;
  narratively supersedes the private-package language in the [2026-08-28]
  #70 entry - never edit that entry).
- `utilities/README.md:45`: the live phrase "local/private-source-only
  symbols" becomes "user-source-only symbols" (current prose, not
  historical).
- `CLAUDE.md`: the `trade_execution`/hard-rules text does not reference the
  private package; verify and touch only if a stale mention surfaces.
- Lab `CLAUDE.md`: install step + the package's home.

## Files

Engine (this PR):
- `src/tassall/market_data/sources/private/` - deleted (4 files)
- `src/tassall/market_data/__init__.py` - seam rewrite + vocabulary
- `src/tassall/contracts.py` - `AppConfig`, `OrchestratorConfig` field drops
- `src/tassall/config.py` - defaults/keys/loads drops
- `src/tassall/orchestrator.py` - params/attrs/pass-throughs drops
- `src/tassall/presentation/cli.py` - two field pass-throughs at the one
  `_create_orchestrator()` call
- `utilities/README.md` - live vocabulary line (45)
- `tassall.toml` - two `[paths]` lines
- `tests/market_data/test_registry.py` - seam tests rewritten
- `tests/market_data/test_private_sources.py` - deleted (moves to lab)
- `tests/test_config.py`, `tests/test_orchestrator.py`, CLI tests - field
  expectation drops
- `docs/USAGE.md`, `docs/layers/market-data.md`, `docs/DECISIONS.md`
- `issues/246-mod-user-sources-extraction/` (spec + hand-off)

Lab (alongside, not in PR): per Design.

## Deferred

- Entry-points/plugin-discovery contract - stays on the deferred list.
- `custom_data_dir` -> `data/` reshaping - #251 (sequenced after this).
- `private_dir` removal - #252 (sequenced after #251).
- Any additional user sources (scraped-data adapters) - the convention is
  ready for them; none are built here.
