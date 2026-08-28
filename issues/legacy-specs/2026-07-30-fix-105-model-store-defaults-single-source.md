# fix: model_store hard-coded defaults diverge from defaults.ini (fail loud on missing required key)

**Type:** Bugfix (code hygiene / single-source-of-truth; no runtime behavior change on the happy path)
**Issue:** #105
**Status of this spec:** v2, revised after Codex spec review (2026-07-30).
**Files:**
`src/tassall/model_store/model_store.py`,
plus docs and tests (listed at the end).

---

## Problem

`_hydrate()` / `_parse_core()` hard-code fallback literals for keys that
`configs/defaults.ini` already supplies as the `[DEFAULT]` baseline, and
several of the two copies have already drifted apart.

`load_section` parses each file as `config.read([self._defaults_path, file_path])`
(`model_store.py:190`), so the configured `defaults.ini` is the `[DEFAULT]`
baseline for every hydrated section. Resolution follows a three-tier cascade:
section value → file-local `[DEFAULT]` → configured global `defaults.ini`
(`docs/layers/model-store.md:120`). Whenever the configured baseline supplies
the key, the second argument to each `raw.get(key, <literal>)` is dead: the
key is always present, so the literal never fires. The literals only
materialize when a key is absent from all three tiers - i.e. removed from
`defaults.ini`, or a custom constructor-level `config_dir` whose `defaults.ini`
is incomplete or absent (a supported runtime configuration). When they fire
they can silently contradict the file.

The clearest offender (`model_store.py:507-509`):

```python
benchmark_ticker=self._parse_ticker(
    raw.get("benchmark_ticker", "YF|SPY").strip(), source
),
```

`defaults.ini` declares `benchmark_ticker: SPY` (bare, inherits the model's
resolved source). The code literal is `"YF|SPY"` (pins the source to `YF`).
They disagree. The literal is a divergent dead fallback: harmless whenever the
configured baseline supplies the key, but a latent trap that turns a stripped
or incomplete `defaults.ini` into a silently wrong source pin instead of a
clear error.

The full set of literals in `_parse_core` / `_hydrate` that `defaults.ini`
also supplies:

| Field | Code literal (`model_store.py`) | `defaults.ini` value | Drifted? |
|-------|--------------------------------|----------------------|----------|
| `source` | `"YF"` (L425) | `Tiingo` | **yes** |
| `trading_frequency` | `"ME"` (L499) | `ME` | no |
| `num_assets` | `1` (L500) | `1` | no |
| `start_balance` | `10000.0` (L503) | `1000` | **yes** |
| `risk_free_ticker` | `"RISKFREE"` (L505) | `RISKFREE` | no |
| `benchmark_ticker` | `"YF\|SPY"` (L508) | `SPY` | **yes** |
| `inflation_ticker` | `"CUSTOM\|CPI"` (L511) | `CUSTOM\|CPI` | no |
| `timestamp_format` | `"%Y%m%d_%H%M%S"` (L513) | `%Y%m%d_%H%M%S` | no |
| `start_date` / `end_date` | no literal (already `_parse_date`, fails loud) | present | n/a |

Three of the eight literals have already drifted. The pattern is a
second source of truth for the same default, hidden behind a `.get()`
fallback that only runs when the configured baseline omits the key.

This is the code-hygiene half of the investigation that surfaced it. The
`_ffill_foreign_rows` trailing-data / CASHX discrepancy is a **separate** issue
(issue B) and is explicitly out of scope here.

---

## Design decisions

### D1 - `defaults.ini` is the single source of truth (ModelStore-scoped); missing required keys fail loud

Remove every hard-coded literal for a `defaults.ini`-owned key. A model's
value for each such key must resolve through the normal cascade: its own
section, its file-local `[DEFAULT]`, or the configured global `defaults.ini`
baseline. If it resolves from none of those, hydration raises a clear
`ModelError` naming the key and pointing at the configured defaults file,
instead of silently substituting a literal that may disagree with the file.

This extends the pattern already used for `description` / `strategy`
(`_require`, `model_store.py:875`) and `start_date` / `end_date`
(`_parse_date`, `model_store.py:888`), both of which already fail loud on an
absent value. `start_date` / `end_date` are therefore already compliant and
need no change.

"Required" here means: the value must resolve from the section or the
baseline; there is no code-level literal as a third, divergent source. A model
INI may still override any of these keys in its own section - that is the
normal cascade and is unaffected.

### D2 - A sibling helper for defaults-owned keys, not a reuse of `_require`

`_require` raises `"required field '{key}' is missing or empty"`. That message
is correct for `description` / `strategy`, which are genuinely *model-section*
fields the author must write. The keys in this fix are different: they are
expected to come from the defaults baseline, so their failure mode is "your
`defaults.ini` baseline is stripped or incomplete," a different audience and a
different fix.

Add a sibling helper that raises a message naming the key, listing the three
valid tiers, and pointing at the **configured** defaults path
(`self._defaults_path`, not a hard-coded `configs/defaults.ini`, because a
constructor-level `config_dir` is supported). Leave `_require` untouched.
Proposed:

```python
def _require_default(
    self,
    raw: configparser.SectionProxy,
    key: str,
    model_name: str,
) -> str:
    value = raw.get(key, "").strip()
    if not value:
        raise ModelError(
            f"Model '{model_name}': required configuration value '{key}' is "
            f"missing or empty; define it in the model section, its file-local "
            f"[DEFAULT], or the configured defaults file "
            f"'{self._defaults_path}'."
        )
    return value
```

Notes on the message contract:
- Uses `self._defaults_path` so a custom `config_dir` is reported accurately.
- Says "missing or empty" (not just "missing") because `_require_default`
  intercepts an empty value too - see D4.
- Acknowledges all three cascade tiers.
- Does **not** claim to diagnose a syntactically malformed INI:
  `ConfigParser.read()` fails before `_hydrate()` runs in that case, so that
  is a different, earlier error.

The helper returns a stripped string, mirroring `_require`, so callers that
need a non-string (`num_assets`, `start_balance`) wrap it in the existing
`int(...)` / `float(...)` exactly as today.

Rejected alternative: adding a message-varying flag to `_require`. A second
small named helper reads more clearly at the call sites and keeps each
helper's message single-purpose.

### D3 - `benchmark_ticker` literal is deleted, not corrected

The immediate `benchmark_ticker` fix is a consequence of D1, not a separate
value change: the `"YF|SPY"` literal is *removed*. The value then resolves from
`defaults.ini`'s bare `SPY`, which inherits the model's resolved source
through `_parse_ticker(..., source)` exactly as the other bare reference
tickers do. Correcting the literal to `"SPY"` instead of deleting it would
reintroduce the same two-sources-of-truth drift risk, so we delete it.

### D4 - `source` folds into the same rule, guard preserved

`source` has a `--set source=` override path (`source_override`,
`model_store.py:423`) that takes precedence, and an empty-source guard
(`model_store.py:428-431`) with a source-specific message. Both are preserved.
Only the *default* lookup changes: when no override is supplied, resolve
`source` via the required-default rule so `Tiingo` (from `defaults.ini`) is the
sole default and the `"YF"` literal is gone.

```python
raw_source = (
    source_override
    if source_override is not None
    else self._require_default(raw, "source", model_name)
)
source = raw_source.strip().upper()
if not source:
    raise ModelError(
        f"Model '{model_name}': source must not be empty "
        "(check the INI 'source' field or a --set source= override)."
    )
```

Coverage of the empty-source guard changes, deliberately:

- **Empty override** (`--set source=` yields `source_override=""`, which is not
  `None`): bypasses `_require_default`, hits the existing source-specific guard.
  Message unchanged.
- **Missing or empty *default* source** (no override; INI/baseline source
  absent or blank): now intercepted by `_require_default`, which raises the
  new required-configuration message. This is an intentional message change
  for the empty-default case - previously it fell through to the source
  guard. The new message is at least as actionable (it names the tiers and the
  configured path), so we accept the change rather than special-casing `source`
  to preserve the old guard text.

Both failure modes keep a clear, source-relevant message; only the empty-INI /
empty-baseline case now routes through `_require_default` instead of the guard.

---

## The change (`model_store.py`)

**1. Add `_require_default`** next to `_require` (D2).

**2. `_hydrate` source lookup** (`model_store.py:422-426`) - replace the
`raw.get("source", "YF")` default branch with `_require_default(raw, "source",
model_name)` per D4. Leave `source_override` precedence, `.strip().upper()`,
and the empty-source guard exactly as-is.

**3. `_parse_core`** (`model_store.py:499-513`) - replace each
`raw.get(key, <literal>)` with the required-default lookup:

```python
trading_frequency=self._require_default(raw, "trading_frequency", model_name),
num_assets=int(self._require_default(raw, "num_assets", model_name)),
start_date=self._parse_date(raw, "start_date", model_name),      # unchanged
end_date=self._parse_date(raw, "end_date", model_name),          # unchanged
start_balance=float(self._require_default(raw, "start_balance", model_name)),
risk_free_ticker=self._parse_ticker(
    self._require_default(raw, "risk_free_ticker", model_name), source
),
benchmark_ticker=self._parse_ticker(
    self._require_default(raw, "benchmark_ticker", model_name), source
),
inflation_ticker=self._parse_ticker(
    self._require_default(raw, "inflation_ticker", model_name), source
),
timestamp_format=self._require_default(raw, "timestamp_format", model_name),
```

`_require_default` already strips, so the explicit `.strip()` on each former
`raw.get(...).strip()` is subsumed.

No other change. The cascade, `source` threading into `_parse_core`,
`_parse_ticker` prefix precedence, and `validate_frequency_compatibility` call
site are all untouched.

---

## Considerations / impact

- **No happy-path behavior change.** With `configs/defaults.ini` intact, every
  value resolves exactly as today, except `benchmark_ticker`'s dead-fallback
  correction, which never fires in practice. This is deliberately low-risk.
- **Numeric coercion errors unchanged.** `int(...)` / `float(...)` on a
  malformed value still raises inside `_hydrate`'s broad `except Exception`,
  which re-wraps it as a `ModelError`. That is pre-existing behavior and is
  **not** in scope to improve here.
- **Test fixtures.** Two spots hydrate against a *partial* or *absent*
  stand-in baseline via a constructor-level `config_dir` and will newly fail:
  1. `_CONFIGURED_DEFAULTS` (`tests/model_store/test_model_store.py:744`),
     consumed by **two** hydrating tests in `TestConfiguredModelRoots`
     (`test_default_scan_defaults_and_backfills_share_configured_roots`,
     `test_per_call_config_dir_changes_scan_only`; the third,
     `test_missing_lookup_names_configured_scope`, only resolves and does not
     hydrate). It omits `trading_frequency`, `num_assets`, `benchmark_ticker`,
     `inflation_ticker`, and `timestamp_format`. Add those five keys.
  2. `test_unpinned_tiingo_model_uses_source_conditional_default`
     (`tests/model_store/test_riskfree.py:200`) constructs
     `ModelStore(config_dir=tmp_path)` with **no** `defaults.ini` and hydrates a
     partial model, currently relying on seven literals (including the
     `RISKFREE` fallback that is the whole point of the test). Add a complete
     stand-in `defaults.ini` in that `tmp_path` while preserving the test's
     custom registry / backfill isolation, so the RISKFREE resolution it
     asserts still comes from a real baseline value rather than a code literal.

  Every other test that uses `make_model_store()` / `ModelStore()` (including
  the many tmp_path section-file tests) still layers in the real
  `configs/defaults.ini` as baseline, because `_defaults_path` is bound to the
  store's construction-time `config_dir` (`model_store.py:130`), not the
  per-call one - so those are unaffected.

---

## Tests

**New fail-loud behavior (`tests/model_store/test_model_store.py`):**
- For each newly required default key (`source`, `trading_frequency`,
  `num_assets`, `start_balance`, `risk_free_ticker`, `benchmark_ticker`,
  `inflation_ticker`, `timestamp_format`), hydrating a model whose section and
  `defaults.ini` baseline both omit the key raises `ModelError`, and the message
  names the key and reports the configured defaults path (e.g.
  `str(tmp_path / "defaults.ini")`, per the `self._defaults_path` contract in
  D2 - not a hard-coded `configs/defaults.ini`). (Parametrize over the key set;
  drive it via a `ModelStore(config_dir=<tmp>)` whose stand-in `defaults.ini`
  omits exactly the key under test.)
- **Regression guard for the drift itself:** the parametrized missing-key test
  above is the real guard against reintroducing a divergent literal. (A test
  that merely asserts inheritance from a *present* bare baseline value would
  pass against today's code too, because the literal is dead when the key is
  present, so it does not guard the defect. Bare `benchmark_ticker` source
  inheritance is in any case already covered under a PV override at
  `test_model_store.py:656`, so any additional inheritance assertion is
  optional and documents semantics only.)
- **Precedence proof (D4):** a non-empty `source_override` succeeds even when
  the baseline source is absent (override bypasses `_require_default`).
- The empty-source guard still fires for `--set source=` (`source_override=""`)
  with its source-specific message (existing test at
  `test_model_store.py:694` should continue to pass; add coverage if not
  already asserting the message). Separately, an empty *default* source (no
  override, blank baseline) now raises the `_require_default` message, not the
  guard - assert the new message for that case.

**Fixture updates:**
- Add `trading_frequency`, `num_assets`, `benchmark_ticker`, `inflation_ticker`,
  and `timestamp_format` to `_CONFIGURED_DEFAULTS` (`test_model_store.py:744`)
  so the two hydrating `TestConfiguredModelRoots` tests keep passing.
- Add a complete stand-in `defaults.ini` to
  `test_unpinned_tiingo_model_uses_source_conditional_default`
  (`test_riskfree.py:200`) so its RISKFREE assertion resolves from a baseline
  value, not a code literal.

**No regression:**
- The full suite passes: every `configs/*.ini` model and every test fixture
  hydrates unchanged (the real `defaults.ini` supplies all required keys).
- xenon stays <= rank B.

---

## Verification

```powershell
python -m pytest tests/ -v

# Happy path unchanged: a normal run still resolves defaults from defaults.ini
tassall TDM --excel-results

# benchmark_ticker inherits model source (was the divergent-literal case)
python -c "
from tassall.model_store.model_store import ModelStore
m = ModelStore().load('TDM')
print(m.benchmark_ticker.source, m.benchmark_ticker.ticker, m.source)
"
# Expected: benchmark source equals the model's resolved source, not a hard 'YF'

# Fail-loud smoke check: a defaults.ini missing a required key errors clearly
# (exercised in tests via a stand-in config_dir; not a production run)
```

---

## Hard constraints

- No new default keys and no changed default *value* in `configs/defaults.ini`.
  This fix only removes code literals; the file is the authority.
- `_require` (for `description` / `strategy`) is untouched; the new helper is
  separate.
- `source_override` precedence, `.strip().upper()` normalization site, and the
  empty-source guard are unchanged.
- `_parse_ticker` prefix precedence (explicit `SOURCE|` wins) is unchanged.
- `validate_frequency_compatibility` call site and ordering unchanged.
- Out of scope: the `_ffill_foreign_rows` trailing-data fix (issue B), the
  risk-free registry, source-resolution semantics, and the `sync_assets.py`
  mirrored `"YF"` fallback (deferred to #107).

---

## Files to modify

- `src/tassall/model_store/model_store.py` - add `_require_default`; convert the
  eight defaults-owned lookups in `_hydrate` / `_parse_core` to required
  lookups; delete the `"YF|SPY"` and other literals.
- `tests/model_store/test_model_store.py` - new fail-loud tests;
  `_CONFIGURED_DEFAULTS` gains the five missing keys.
- `tests/model_store/test_riskfree.py` - add a complete stand-in `defaults.ini`
  to `test_unpinned_tiingo_model_uses_source_conditional_default`.
- `docs/layers/model-store.md` - state that `defaults.ini` is the sole source of
  shared defaults and that required keys fail loud when missing or empty; correct the
  "Hydration Pipeline" step 3 (lines ~124-129), which currently documents the
  now-removed literals (`benchmark_ticker` default `YF|SPY`, `source` default
  `YF`, `start_balance` 10000).
- `docs/DECISIONS.md` - addendum recording the single-source-of-truth choice and
  the fail-loud-on-missing-default rule (newest-first, no Status field, narrative
  supersession per the ADR conventions).

## Files to leave alone

- `configs/defaults.ini` (no value or key changes).
- `configs/` model INIs.
- `utilities/sync_assets.py` - its mirrored `"YF"` fallback is the same drift
  class but deferred to follow-up #107; do not touch it in this change.
- Anything touching `_ffill_foreign_rows` / trailing-data behavior (issue B).

---

## Open questions for review

1. **Helper vs. flag (D2):** RESOLVED - new `_require_default` sibling, with the
   corrected path/wording contract (uses `self._defaults_path`, "missing or
   empty", names all three cascade tiers).
2. **`benchmark_ticker`: delete vs. correct (D3):** RESOLVED - delete the
   literal; value resolves from bare `SPY` and inherits the model source.
3. **Error message wording (D2):** RESOLVED - see the D2 message contract
   (configured path, "missing or empty", three tiers, no malformed-INI claim).
4. **Fixture strategy:** RESOLVED - extend `_CONFIGURED_DEFAULTS` in place, and
   add the missed complete baseline to the `test_riskfree.py` integration test.
5. **`sync_assets.py` mirrored `"YF"` fallback (`utilities/sync_assets.py:87`) -
   RESOLVED: deferred.** This utility keeps its own `raw_defaults.get("source",
   "YF")` fallback and comments that it "mirrors ModelStore," carrying the same
   `YF`-vs-`Tiingo` drift. It lives in a separate utility with its own
   `parser.defaults()` merge (not `ModelStore`'s layered `config.read`), so its
   fix is structurally distinct. Deferred to keep this fix scoped to
   `ModelStore` hydration; tracked as follow-up **#107**. This spec's
   single-source-of-truth claim is therefore scoped to `ModelStore` hydration.
