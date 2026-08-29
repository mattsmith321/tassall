# Relocate timestamp_format from model config to app config and honor it (#260)

**Type:** mod - move an inert model-INI key to `tassall.toml` and wire it to the
Orchestrator's run-ID timestamps
**Files:** `src/tassall/config.py`, `src/tassall/contracts.py`,
`src/tassall/orchestrator.py`, `src/tassall/presentation/cli.py`,
`src/tassall/model_store/model_store.py`, `configs/defaults.ini`,
`tassall.toml`, `tests/test_config.py`, `tests/test_orchestrator.py`,
`tests/conftest.py`, `tests/model_store/test_model_store.py`,
`tests/model_store/test_riskfree.py`, `tests/market_data/test_market_data.py`,
`tests/presentation/test_cli_sweep.py`, `docs/layers/model-store.md`,
`docs/USAGE.md`, `docs/DECISIONS.md`
**Branch:** mod/timestamp-format-app-config  (this PR closes #260)
**Status:** GO v2 (approved for implementation; review #2 clean)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

`timestamp_format` today is a model-INI key (`configs/defaults.ini`) hydrated
into `Model.timestamp_format` and then read by nothing: the Orchestrator builds
every run ID with a hardcoded `"%Y%m%dT%H%M%S"`. The setting is operational
(how output artifacts are named), not model-descriptive (what to backtest), so
per the app-config split it belongs in root `tassall.toml`.

This change removes the model-level surface entirely and adds an honored
app-level `output.timestamp_format` setting, injected inward from the CLI to
the Orchestrator, which uses it at both of its timestamp sites. A fresh
install behaves byte-identically to today: the shipped default is the current
hardcoded `%Y%m%dT%H%M%S`, deliberately NOT the never-honored old INI value
`%Y%m%d_%H%M%S`.

## Scope

In scope:

- New `[output] timestamp_format` key in `tassall.toml`: loader, validation,
  `AppConfig` field, CLI injection, Orchestrator use at both timestamp sites
  (including the parallel-worker rebuild path).
- Removal of the model-level surface: `Model.timestamp_format`, its ModelStore
  hydration and required-default status, the `configs/defaults.ini` line, and
  every test/doc reference to the model-level key.
- Test and doc updates listed below.

Out of scope:

- Any further output-naming configurability (filename templates, run-ID
  templates, per-model overrides).
- The lab repo's `configs/defaults.ini` cleanup (one-line removal) - a
  separate commit in `../tassall-lab` at close time, not part of this PR.

## Design

### Owner-approved decisions

1. **Failure mode (decided 2026-08-29):** follows the existing app-config
   two-tier precedent. A non-string value fails fast with `AppConfigError`.
   A string that is a bad value logs a warning and falls back to the shipped
   default (same behavior as `cache.max_age_hours` for non-positive ints).
2. **Bad-value detection is best-effort (decided 2026-08-29):** a format
   string is a bad value when a probe render through `strftime`
   (a) raises `ValueError`, (b) produces an empty/whitespace-only result, or
   (c) produces a result containing a character that is illegal in Windows
   filenames (`< > : " / \ | ? *` or ASCII control characters). The run ID's
   whole job is to be a path component, so a format that cannot form one is
   rejected at load. Anything that renders to a non-empty, filename-safe
   string is accepted as-is (strftime passes unknown directives through on
   some platforms; that is fine).
3. **Shipped default is `%Y%m%dT%H%M%S`** - the current actual behavior.
4. **No per-model override.** The Model contract loses the field; ModelStore
   ignores unknown INI keys, so stale `timestamp_format:` lines in user
   configs are warned about by nothing and simply inert (verified: hydration
   reads only known keys; there is no unknown-key rejection in ModelStore).

### config.py (loader)

- `_DEFAULTS` gains `timestamp_format="%Y%m%dT%H%M%S"`.
- `_KNOWN_KEYS` gains `"output": frozenset({"timestamp_format"})` so
  `_warn_unknown` accepts the section.
- New module-level helper (keeps `load_app_config` within the xenon B gate):

  ```python
  _TIMESTAMP_PROBE = datetime(2001, 12, 31, 23, 59, 59)
  _FILENAME_ILLEGAL = set('<>:"/\\|?*') | {chr(c) for c in range(32)}

  def _timestamp_format(table: dict[str, Any], config_path: Path) -> str:
      value = table.get("timestamp_format", _DEFAULTS.timestamp_format)
      if type(value) is not str:
          raise AppConfigError(
              f"{config_path}: output.timestamp_format must be a string"
          )
      try:
          rendered = _TIMESTAMP_PROBE.strftime(value)
      except ValueError:
          rendered = ""
      if not rendered.strip() or any(c in _FILENAME_ILLEGAL for c in rendered):
          logger.warning(
              "%s: output.timestamp_format %r does not render to a usable "
              "filename component; using default %s",
              config_path,
              value,
              _DEFAULTS.timestamp_format,
          )
          return _DEFAULTS.timestamp_format
      return value
  ```

  The probe datetime is fixed (deterministic tests, digits-only default
  render). Collapsing the `ValueError` case into the empty-render warning
  path is intentional: both are "bad value, warn and default". Module gains
  a `from datetime import datetime` import.
- `load_app_config` reads `output = _table(data, "output", config_path)` and
  passes `timestamp_format=_timestamp_format(output, config_path)` into the
  returned `AppConfig`.

### contracts.py

- `AppConfig` gains `timestamp_format: str` (after `default_log_level`,
  before `batch_workers`; exact position free, but every construction site
  must be updated: `_DEFAULTS` in config.py and any test constructions).
- `OrchestratorConfig` gains `timestamp_format: str`. Required: parallel
  batch workers rebuild Orchestrators via `Orchestrator.from_config`, and
  per-run IDs are built inside `_run_one_spec`, which executes in workers.
  Without this field, parallel sweeps would silently regress to the default
  format while serial runs honored the configured one.
- `Model` loses `timestamp_format: str = "%Y%m%d_%H%M%S"` (contracts.py:500).

### orchestrator.py

- `Orchestrator.__init__` gains `timestamp_format: str = "%Y%m%dT%H%M%S"`,
  stored as `self._timestamp_format`. The parameter default keeps API
  callers and existing tests working unchanged.
- Both hardcoded sites switch to `self._timestamp_format`:
  - batch run ID, currently `orchestrator.py:265`
    (`batch_timestamp = datetime.now().strftime(...)`)
  - per-run IDs, currently `orchestrator.py:338` (in `_run_one_spec`)
- `_worker_config()` and `from_config()` carry the new field, mirroring the
  existing six fields.

Downstream output and Excel filenames inherit the format through the run ID;
no Presentation-layer change.

### cli.py

- `_create_orchestrator` passes `timestamp_format=app_config.timestamp_format`.

### Model-surface removal

- `model_store.py`: delete the
  `timestamp_format=self._require_default(raw, "timestamp_format", model_name)`
  line from `_parse_core` (currently model_store.py:703). `timestamp_format`
  thereby stops being a required default: a `defaults.ini` without it now
  hydrates fine.
- `configs/defaults.ini`: delete the `# Output parameters` comment and the
  `timestamp_format: %Y%m%d_%H%M%S` line (lines 33-34).
- `tassall.toml` (the repo's frozen example) gains:

  ```toml
  [output]
  timestamp_format = "%Y%m%dT%H%M%S"
  ```

## Implementation

Single tier; suggested commit order (squashed at close, so order is for
reviewability only):

1. Loader + contracts + Orchestrator + CLI wiring (the add).
2. Model-surface removal (contracts field, hydration line, defaults.ini,
   test fallout).
3. Docs.

## Tests

### tests/test_config.py (new cases)

- Absent `[output]` section: `timestamp_format` is `%Y%m%dT%H%M%S`.
- Explicit valid custom value (e.g. `"%Y%m%d_%H%M%S"`): honored verbatim.
- Non-string (`timestamp_format = 123`): raises `AppConfigError` naming
  `output.timestamp_format`.
- strftime `ValueError` path, made deterministic (review #1): do NOT rely on
  a trailing lone `"%"` - it raises on this Windows runtime but passes
  through as `"%"` on the glibc runtimes CI uses (`ubuntu-latest`), where it
  is then correctly *accepted* per design decision 2. Instead monkeypatch
  `tassall.config._TIMESTAMP_PROBE` with a stub object whose `strftime`
  raises `ValueError`, and assert warning + default.
- Empty string `""` and whitespace-rendering format (platform-independent
  value cases, kept separate from the exception case): warning logged,
  default used.
- Filename-illegal render (e.g. `"%H:%M"`): warning logged, default used.
- `[output]` with an unknown key still warns via `_warn_unknown`;
  `[output]` itself no longer warns as an unknown section.

### tests/test_orchestrator.py

- An Orchestrator constructed with a custom `timestamp_format` (pick one
  visibly distinct, e.g. `"%Y-%m-%d"` is illegal-free) produces a batch run
  ID and per-run IDs matching that format (adapt the `_RUN_ID_RE` machinery;
  the existing default-format assertions at test_orchestrator.py:2579 and
  :2622 stay valid because the default is unchanged).
- `_worker_config()` / `from_config()` round-trip preserves
  `timestamp_format` (extend the existing worker-config test if one exists;
  otherwise assert `from_config(orch._worker_config())._timestamp_format`
  equality).

### Model-removal fallout (updates, not new coverage)

- `tests/conftest.py:95`: drop the `timestamp_format=` kwarg.
- `tests/market_data/test_market_data.py:466, :510, :609, :1077`: drop the
  kwarg from `Model(...)` constructions.
- `tests/model_store/test_model_store.py`:
  - `:690` remove the `("timestamp_format", "%Y%m%d_%H%M%S")` row from the
    configured-defaults table.
  - `:994` remove `"timestamp_format"` from the required-defaults list.
  - `:1067` drop the line from the defaults fixture text.
  - `:1168-1201` the three-tier cascade test currently uses
    `timestamp_format` as its probe key. Re-key it to another default-owned
    string key (recommend `benchmark_ticker`) so the cascade mechanism keeps
    coverage; do not delete the test. Use valid, distinct ticker tokens at
    all three tiers and compare `.benchmark_ticker.ticker` (plus `.source`
    if source-qualified tokens are used), since the value hydrates as a
    parsed `TickerConfig`, not a raw string (review #1).
- `tests/model_store/test_riskfree.py:220` and
  `tests/presentation/test_cli_sweep.py:1631`: drop the `timestamp_format`
  line from inline defaults-fixture text.
- A hydration test asserting that a defaults file WITHOUT `timestamp_format`
  hydrates successfully (the inverse of the old required-default behavior)
  - simplest as part of the `:994` list-driven test shrinking.
- Stale-INI compatibility regression (review #1): one focused hydration test
  where a `timestamp_format: %Y%m%d_%H%M%S` line REMAINS present in the
  fixture INI (section-local or defaults), hydration succeeds, and the
  resulting `Model` has no `timestamp_format` field
  (`"timestamp_format" not in Model.__dataclass_fields__` or
  `not hasattr(model, "timestamp_format")`). This pins the owner-approved
  migration promise that stale user-config lines are inert.

### Acceptance criteria

- Full suite green.
- Real CLI run (runtime surface), commands that actually exercise both
  naming surfaces (review #1: plain `tassall TDM` writes no workbooks):
  1. `tassall TDM --excel-results --excel-summary --info` from the repo root
     with the shipped `tassall.toml`: the logged `run_id=` lines (batch and
     per-run) and the written per-run + summary workbook filenames all carry
     `YYYYMMDDTHHMMSS`, exactly as today. The CLI auto-opens the written
     workbooks (there is no suppress flag); close them, that behavior is
     out of scope.
  2. The same command with `[output] timestamp_format = "%Y%m%d_%H%M%S"` in
     `tassall.toml`: the logged run IDs and both workbook filenames carry
     the underscore format instead. Restore `tassall.toml` to the shipped
     `%Y%m%dT%H%M%S` before committing - the temporary value is a test
     input, not part of the change.
- `python -c "from tassall.contracts import Model; assert 'timestamp_format'
  not in Model.__dataclass_fields__"` passes (review #1: bare `Model()`
  raises `TypeError` on required fields, so the old attribute check could
  never run).

## Constraints

- xenon complexity gate: max-absolute B, cyclomatic complexity <= 10. The
  `_timestamp_format` helper exists to keep `load_app_config` under it.
- Full local CI gate set before done: ruff format, ruff check, mypy src/,
  pytest, xenon, pip-audit.
- Layer boundaries: the format flows CLI -> Orchestrator only. No other layer
  reads it; Presentation keeps doing zero computation (filenames inherit the
  run ID).
- `validate_frequency_compatibility` call sites untouched.

## Docs

- `docs/layers/model-store.md` step 3 (currently around :155-:162): remove
  `timestamp_format` from the core-fields list and the global-baseline
  enumeration, and drop the "output/timestamp settings" phrasing - Model
  Store no longer owns any output setting.
- `docs/USAGE.md` "Application Config - tassall.toml" section: document the
  `[output]` table and `timestamp_format` (default, strftime semantics, the
  warn-and-default behavior for unusable values). Wording note (review #1):
  describe validation as best-effort - "rejected unless it probe-renders to
  a usable filename component at load time" - and do not promise that
  locale-dependent directives (e.g. `%c`) are proven filename-safe for
  every future locale/date rendering.
- `docs/DECISIONS.md` addendum (newest-first, dated): `timestamp_format`
  relocated from model INI to `tassall.toml` `[output]` and now honored;
  narratively supersedes the `[2026-07-30]` "ModelStore shared defaults"
  entry's inclusion of `timestamp_format` in the required-defaults set (do
  not edit the old entry). Note the deliberate default choice
  (`%Y%m%dT%H%M%S`, the previously hardcoded value, not the never-honored
  INI value).

## Files

- `src/tassall/config.py` - defaults, known keys, `_timestamp_format`
  helper, loader wiring
- `src/tassall/contracts.py` - `AppConfig` + `OrchestratorConfig` gain the
  field; `Model` loses it
- `src/tassall/orchestrator.py` - constructor param, both timestamp sites,
  worker-config round-trip
- `src/tassall/presentation/cli.py` - `_create_orchestrator` pass-through
- `src/tassall/model_store/model_store.py` - remove hydration line
- `configs/defaults.ini` - remove the key and its comment header
- `tassall.toml` - add `[output]` section
- `tests/test_config.py`, `tests/test_orchestrator.py`, `tests/conftest.py`,
  `tests/model_store/test_model_store.py`,
  `tests/model_store/test_riskfree.py`,
  `tests/market_data/test_market_data.py`,
  `tests/presentation/test_cli_sweep.py` - per Tests section
- `docs/layers/model-store.md`, `docs/USAGE.md`, `docs/DECISIONS.md` - per
  Docs section

## Deferred

- Filename/run-ID templating beyond the timestamp component.
- Per-model timestamp overrides (deliberately rejected, not just deferred:
  the setting is operational, not model-descriptive).
- Lab repo cleanup (`../tassall-lab` `configs/defaults.ini` line removal,
  optional lab `tassall.toml` `[output]` preference) - handled as a lab
  commit at close time.
