# fix: sync_assets.py mirrors ModelStore's divergent "YF" source fallback

**Type:** Bugfix (code hygiene / single-source-of-truth; no behavior change on
the happy path)
**Issue:** #107 (follow-up to #105 / #108)
**Status of this spec:** v2, revised after Codex spec review (2026-07-30).
**Files:**
`utilities/sync_assets.py`,
plus utility tests and docs (listed at the end).

---

## Problem

`utilities/sync_assets.py:87` hard-codes a `"YF"` source fallback whose comment
explicitly claims to mirror `ModelStore`:

```python
# Source fallback mirrors ModelStore's layered read: section value →
# file-local [DEFAULT] (via SectionProxy.get) → global defaults.ini →
# the "YF" code default.
fallback_source = raw_defaults.get("source", "YF")
```

`configs/defaults.ini` declares `source: Tiingo`, so on every real run
`raw_defaults.get("source", "YF")` returns `Tiingo` and the `"YF"` literal never
fires. It is a divergent dead fallback of exactly the class #108 removed from
`ModelStore._hydrate()`: harmless whenever the configured baseline supplies
`source`, but a latent trap that would silently contradict the config file if a
stripped or absent `defaults.ini` ever let it fire (it would pin unsourced
tickers to `YF`, which happens to be public, quietly changing which symbols the
utility inventories).

#108 deliberately scoped its fix to `ModelStore` hydration and deferred this
utility (see that spec's open question #5) to keep the blast radius contained.
This issue is the tracked follow-up so the single-source-of-truth intent holds
repo-wide.

### Why this is structurally its own change, not a reuse of #108's helper

`ModelStore` parses each file as `config.read([defaults, file])`
(`model_store.py:190`), so configparser layering makes the section → file-local
`[DEFAULT]` → global `defaults.ini` cascade automatic, and #108's
`_require_default` just calls `raw.get(key, "")` against that layered proxy.

`sync_assets.py` does **not** layer that way. It reads each model file with its
own parser and merges the global baseline by hand:

- `global_defaults` = `defaults.ini`'s `[DEFAULT]` section, or `{}` if the file
  is absent (`sync_assets.py:104-106`).
- `raw_defaults = {**global_defaults, **parser.defaults()}` merges the
  file-local `[DEFAULT]` over the global one (`sync_assets.py:80`).
- `raw_defaults` is itself the **first scanned mapping** (`sync_assets.py:81`),
  not merely supporting state, so any ticker field declared in a `[DEFAULT]`
  block (see the `defaults.ini` fields below) produces occurrences in its own
  right.
- Each subsequent mapping is a `configparser.SectionProxy`
  (`sync_assets.py:82`). `SectionProxy.get("source")` inherits the file-local
  `[DEFAULT]` but **not** `defaults.ini`.

So the source cascade here is: an explicit `SOURCE|TICKER` prefix on the token,
else the section value / file-local `[DEFAULT]` (both via `SectionProxy.get`),
else `fallback_source` (the merged `raw_defaults` baseline), else the dead
`"YF"` literal. `fallback_source` is not itself "the global tier": it is drawn
from `raw_defaults`, so it may carry a file-local or a global value. Its
*unique* contribution for a section is the global tier, because a section's
`SectionProxy` already exposes file-local inheritance and knows nothing about
the separately parsed global defaults. The fix removes the last tier; it cannot
literally reuse the `ModelStore` helper because the layering is manual.

### The utility already has latent None-tolerant plumbing

Because the `"YF"` literal guarantees `fallback_source` is always a non-empty
string, `default_source` (`sync_assets.py:90`) is never `None`, which makes two
paths **dead today**:

- `_parse_token`'s `default_source: str | None` parameter and its
  `source = default_source.upper() if default_source else None` branch
  (`sync_assets.py:43,52-54`) can never produce `source=None`.
- `TickerOccurrence.source: str | None` (`sync_assets.py:40`) is therefore
  always a `str` in practice.
- `ordinary_tickers`'s `if occurrence.source is None or ...` clause
  (`sync_assets.py:132`) never sees `None`.

That plumbing predates the `"YF"` literal and encodes a "treat an unsourced
ticker as possibly-public, include it" policy that has never actually run.
Removing the literal forces a decision about what "no source in any tier"
should mean, and we resolve it to fail-loud (D1), which makes that plumbing
formally dead and lets us delete it in the same pass rather than leave a second
layer of dead code behind.

---

## Design decisions

### D1 - `defaults.ini` is the single source of truth; an unresolved (missing or blank) source fails loud

Remove the `"YF"` literal. A ticker's source must resolve through the normal
cascade: its explicit `SOURCE|TICKER` prefix, its section value, its file-local
`[DEFAULT]`, or the configured global `defaults.ini` baseline. When a **bare**
(unprefixed) ticker resolves **no non-empty source** from any tier, the utility
raises `SyncAssetsError` instead of substituting a divergent literal.

"No non-empty source" is deliberate: a blank value (`source:` with nothing after
it, in a section or a `[DEFAULT]`) is treated as *unresolved*, exactly as #108's
`_require_default` does with its `.get(key, "").strip()` empty check. A blank
section source does **not** silently fall through to the global default; it is a
deliberate blank and fails, keeping the semantics identical to `ModelStore`.

This mirrors #108's fail-loud rule and the choice was confirmed with the
maintainer over the None-tolerant alternative (below). In practice it never
fires, because `configs/defaults.ini` always supplies `source: Tiingo`; it is a
guardrail against a stripped, absent, or blanked baseline, identical in spirit
to `ModelStore` failing loud on a missing required default.

Rejected alternative (None-tolerant): drop the literal and let an unresolved
source stay `None`, activating the dormant plumbing so `ordinary_tickers`
treats source-less tickers as public and includes them. This matches the
utility's original type signatures and is a conservative default for a
read-only inventory tool, but it diverges from #108's fail-loud posture, which
is the entire reason #107 exists. Rejected for consistency.

### D2 - Fail loud lazily, at the point a bare token needs a default source

The check fires only when a bare token actually consumes the resolved default
source and none is available, not eagerly per section. This matters because
`default_source` is computed for every mapping but used only by tokens without
an explicit `SOURCE|` prefix (`_parse_token`, `sync_assets.py:47-54`).

"Effective ticker tokens" for a mapping includes fields **inherited from a
file-local `[DEFAULT]`**, not just fields written literally in the section. A
section whose own `tickers:` are all explicitly prefixed can still inherit a
bare `benchmark_ticker` (or other ticker field) from its file's `[DEFAULT]`, so
it is not automatically "fully sourced." A section is safe from the fail-loud
path only when *every* effective token, inherited ones included, either carries
an explicit `SOURCE|` prefix or resolves a non-empty default source.

Concretely, replace the resolution at `sync_assets.py:87-90` with an
absence-aware form (truthiness on `""` would let a blank fall through, which D1
forbids):

```python
fallback_source = raw_defaults.get("source")

for values in mappings:
    raw_source = values.get("source")
    if raw_source is None:
        raw_source = fallback_source
    normalized = raw_source.strip().upper() if raw_source is not None else ""
    default_source = normalized or None
    ...
```

`default_source` is thus `str | None`, and `_parse_token`'s bare-token branch
raises when it is `None`. Resolving the check inside `_parse_token` keeps the
"is this token bare?" knowledge in the one place that already has it.

Rejected alternative (eager, per-mapping): raise as soon as a mapping resolves
no default source. Simpler, but it produces false positives on fully-sourced
sections whose default source is never consumed, a behavior change beyond the
issue's intent that could break real configs.

### D3 - The error message is token-scoped, matching the existing style

`_parse_token` already raises token-scoped `SyncAssetsError`s ("Ticker token
{token!r} has an empty source", "... has an empty ticker") without naming the
file or section. The new error follows that established shape rather than
threading `path` / section context into the function signature:

```python
raise SyncAssetsError(
    f"Ticker token {token!r} has no explicit source and no non-empty source "
    f"resolves from the section, file-local [DEFAULT], or defaults.ini"
)
```

(No trailing period, matching the sibling messages.) This is distinct from the
existing "empty source" error, which fires on a *malformed explicit prefix*
(`|SPY`, a `SOURCE|` with a blank source); the new error fires on a *bare* token
(`SPY`) whose resolved default is missing or blank.

### D4 - Delete the now-dead None-tolerant plumbing

Because D1 guarantees every returned `TickerOccurrence.source` is a non-empty
`str` (explicit tokens carry their own source; bare tokens either resolve one
or raise), the `None` output path is dead and is removed:

- `TickerOccurrence.source` is retyped `str | None` -> `str`.
- `_parse_token` keeps its `default_source: str | None` parameter, because
  `None` is now the meaningful "no default resolved" **input** signal that
  triggers the raise; its `else` branch becomes `source = default_source` (the
  value is already stripped and upper-cased by the caller, so re-upper-casing is
  redundant and would obscure where the non-empty invariant is established).
- `ordinary_tickers` drops the `occurrence.source is None or` clause, leaving
  `if occurrence.source in PUBLIC_SOURCES`.

---

## The change (`sync_assets.py`)

**1. `_scan_model_file` fallback + per-mapping resolution**
(`sync_assets.py:84-94`):

```python
# Source cascade: an explicit SOURCE| prefix on the token, else the
# section / file-local [DEFAULT] value, else the global defaults.ini
# baseline. A bare token that resolves no non-empty source in any tier
# fails loud in _parse_token rather than assuming a divergent literal.
fallback_source = raw_defaults.get("source")

for values in mappings:
    raw_source = values.get("source")
    if raw_source is None:
        raw_source = fallback_source
    normalized = raw_source.strip().upper() if raw_source is not None else ""
    default_source = normalized or None
    for field in TICKER_FIELDS:
        value = values.get(field, "").strip()
        for token in value.split():
            occurrences.append(_parse_token(token, default_source))
```

**2. `_parse_token` bare-token branch** (`sync_assets.py:52-54`):

```python
else:
    if default_source is None:
        raise SyncAssetsError(
            f"Ticker token {token!r} has no explicit source and no non-empty "
            f"source resolves from the section, file-local [DEFAULT], or "
            f"defaults.ini"
        )
    source = default_source
    ticker_part = primary
```

**3. `TickerOccurrence.source`** (`sync_assets.py:40`): `str | None` -> `str`;
update the docstring wording if it implies optionality.

**4. `ordinary_tickers`** (`sync_assets.py:132`): drop the `is None` clause.

No other change. Ticker parsing, backfill suppression, private-tree exclusion,
support-file exclusion, the inventory report, and `--write` are all untouched.

---

## Considerations / impact

- **No happy-path behavior change.** With `configs/defaults.ini` intact
  (`source: Tiingo`), every ticker resolves a source exactly as today and the
  inventory output is identical. This is deliberately low-risk.
- **`defaults.ini` `[DEFAULT]` ticker fields.** `defaults.ini` declares **three**
  ticker fields, two of them bare: `risk_free_ticker: RISKFREE` (bare),
  `benchmark_ticker: SPY` (bare), and `inflation_ticker: CUSTOM|CPI` (explicitly
  sourced). All three are in `TICKER_FIELDS`, so the `raw_defaults` mapping
  already contributes them as occurrences under the resolved `Tiingo` source.
  That is unchanged; the point is that the `raw_defaults` mapping does carry a
  source in the real repo, so it does not trip the new fail-loud path.
- **Fail-loud precedes filtering.** The raise happens in `_parse_token` during
  `collect_occurrences`, before `ordinary_tickers` filters cash placeholders and
  non-ordinary syntax. So a source-less bare `RISKFREE` fails loud even though it
  would later have been excluded as a placeholder. This is a deliberate
  consequence of D1 (a missing source is a config error regardless of whether the
  ticker would ultimately be inventoried), not an oversight.
- **`--write` path.** `write_missing_assets` runs on the tickers `run()`
  already collected, so it is unaffected by the source-resolution change.
- **`ticker` (singular) alias.** `TICKER_FIELDS` includes `ticker`
  (`sync_assets.py:12-23`), documented as an ASSET-only singular alias, but the
  scan does not gate it on `strategy: ASSET`; it is recognized in any scanned
  section. The parameterized fail-loud test below therefore covers it.

---

## Tests (`utilities/tests/test_sync_assets.py`)

The utility suite is separate: `python -m pytest utilities/tests -v`.

Audit result: **no existing test depends on the `"YF"` fallback being consumed
by a bare ticker.** Every ticker-bearing model section in the suite either uses
the `_config_tree` helper (which writes `source: Tiingo`,
`test_sync_assets.py:24-35`) or declares an explicit source. Three tests omit
`defaults.ini` (the CRLF, no-sections, and BOM `--write` tests), but their
ticker-bearing sections all declare `source: YF` explicitly; the `"YF"` literal
is computed while scanning their tickerless defaults mapping and never consumed
by a bare token. Removing the literal therefore breaks no current fixture.

**New fail-loud coverage:**
- **Bare ticker, no source anywhere, raises.** Parameterize over at least
  `tickers`, `benchmark_ticker`, and the singular `ticker` (so the ASSET alias
  is covered): a section declaring only that bare field, with an absent (or
  source-less) `defaults.ini` and no file-local/section source, raises
  `SyncAssetsError` with the "no explicit source and no non-empty source
  resolves" message.
- **Source-less `defaults.ini` with a bare `[DEFAULT]` ticker field raises while
  scanning `raw_defaults`.** A `defaults.ini` with `benchmark_ticker: SPY` but no
  `source` fails on the `raw_defaults` mapping itself.
- **Explicitly blank section source raises (does not fall through to global).** A
  `defaults.ini` with a valid `source`, plus a section with `source:` (blank) and
  a bare ticker, raises rather than silently borrowing the global source. This
  pins the D1 "no non-empty source" semantics.
- **Negative control (D2, lazy).** A section with no default source whose tokens
  are **all** explicitly prefixed (e.g. `tickers: YF|SPY PV|FOO`) and which
  inherits **no** bare ticker field does **not** raise; `SPY` is inventoried,
  `FOO` excluded. This proves the check is lazy, not eager per-section, with the
  inherited-token qualification from D2 respected in the fixture.
- Keep the existing empty-source-token test (`test_sync_assets.py:291`, `|SPY`)
  distinct: that is a malformed explicit prefix, a different error from a bare
  token with an unresolved default.

**Regression guard for the drift itself:** the missing-source tests above are the
real guard against reintroducing a divergent literal (a test asserting
inheritance from a *present* baseline source would pass against today's code
too, since the literal is dead when a source is present).

**Existing behavior still green:**
- `test_global_default_source_governs_unsourced_sections`
  (`test_sync_assets.py:260`) still passes: its `defaults.ini` supplies
  `source: PV`, so the bare `[NO-SOURCE]` section (which *omits* source rather
  than blanking it) resolves `PV` and `HIDDEN` stays excluded.
- The empty-source-token (`test_sync_assets.py:291`) and empty-ticker
  (`test_sync_assets.py:298`) error paths are unchanged.

---

## Verification

```powershell
python -m pytest utilities/tests -v

# Happy path unchanged: a normal dry run resolves sources from defaults.ini
python utilities/sync_assets.py

# Fail-loud smoke check is exercised in tests via a stand-in config_dir with a
# stripped/absent/blanked defaults.ini; not a production run.
```

---

## Hard constraints

- No change to `configs/defaults.ini`, model INIs, or `configs/assets.ini`
  content. This fix only removes a code literal and its now-dead plumbing.
- `PUBLIC_SOURCES`, `CASH_PLACEHOLDERS`, `ORDINARY_TICKER_RE`, backfill
  suppression, and the private-tree / support-file exclusions are unchanged.
- The `--write` inventory-update behavior and report format are unchanged.
- Out of scope: any widening of "what counts as ordinary"; the `ModelStore`
  change (already landed in #108); risk-free / backfill semantics.

---

## Files to modify

- `utilities/sync_assets.py` - remove the `"YF"` fallback and its comment; make
  the per-mapping resolution absence-aware (blank -> `None`); add the bare-token
  fail-loud raise in `_parse_token`; retype `TickerOccurrence.source` to `str`;
  drop the `is None` clause in `ordinary_tickers`.
- `utilities/tests/test_sync_assets.py` - add the parameterized fail-loud test,
  the source-less-`defaults.ini` bare-`[DEFAULT]`-field test, the explicit-blank
  section-source test, and the lazy negative-control test (per above).
- `docs/DECISIONS.md` - newest-first addendum recording that the single-source-of-
  truth / fail-loud-on-missing-default rule now extends to `sync_assets.py`. The
  #108 ModelStore entry explicitly noted the utility was still unchanged and
  tracked by #107, so this is an addendum, not an edit of that historical entry
  (no Status field, narrative supersession, per the ADR conventions).
- `utilities/README.md` - two edits: (1) the "What counts as ordinary" note
  (`README.md:41-42`) says a candidate must "occur with the public `YF`/`TIINGO`
  source after model defaults are resolved"; add one sentence that a bare ticker
  which resolves no source in any tier is now a hard error rather than a silent
  `YF` assumption. (2) Correct the generated-section example
  (`README.md:35-36`) from `tickers: AGG` to `ticker: AGG`, since
  `write_missing_assets` emits the singular `ticker:` field
  (`sync_assets.py:186`).

## Files to leave alone

- `configs/defaults.ini`, `configs/assets.ini`, and model INIs.
- `src/tassall/model_store/` (the mirror side already landed in #108).
- The prior sync_assets specs (`utilities/specs/2026-07-17-...`,
  `2026-07-18-...`); this spec supersedes only the source-fallback behavior, not
  their inventory-scope or report decisions, and they stay in place as
  historical documents (new dated specs live in `docs/specs/` per
  `docs/AGENTS.md:44`).

---

## Open questions for review

All resolved in v2:

1. **Fail-loud vs. None-tolerant (D1):** RESOLVED - fail loud, confirmed with
   the maintainer, for consistency with #108.
2. **Lazy vs. eager fail-loud (D2):** RESOLVED - lazy, with the
   inherited-token qualification (a fully-prefixed section can still inherit a
   bare `[DEFAULT]` ticker field).
3. **Blank vs. absent source (D1):** RESOLVED - a blank value is unresolved and
   fails loud, matching #108's `.strip()`-empty check; resolution uses an
   absence-aware form, not `or` truthiness.
4. **`_parse_token` `else` branch (D4):** RESOLVED - `source = default_source`;
   drop the redundant re-upper-case.
5. **Spec location:** RESOLVED - `docs/specs/` per `docs/AGENTS.md:44`; the older
   utility specs stay put as history.
6. **Docs surface:** RESOLVED - `docs/DECISIONS.md` addendum plus the
   `utilities/README.md` note (and the incidental `tickers:`/`ticker:` example
   correction).
