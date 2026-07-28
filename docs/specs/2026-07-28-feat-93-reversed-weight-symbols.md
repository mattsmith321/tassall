# Kickoff: Reversed LBP Weight Symbols (`-` prefix)

Issue: **#93**. Label: `feat`. Suggested branch: `feat/reversed-weight-symbols`.
**This PR closes #93.**

Read `docs/AGENTS.md` before touching any files. This is a small extension of
the #5 weight-symbol resolver (`src/tassall/model_store/lbp_weights.py`); it does
**not** add any new distribution family.

---

## What this adds

A leading `-` on any weight symbol reverses its resolved distribution, so the
long-tilted mirror of each named shape is available anywhere a symbol is:

| token | resolves to (ADM `[1,3,6]`) |
|-------|------------------------------|
| `EX`  | `[57,29,14]` (short-heavy, existing) |
| `-EX` | `[14,29,57]` (long-heavy) |
| `-LL` | `[17,33,50]` |
| `-KW` | `[11,22,67]` |
| `-EQ` | `[34,33,33]` (near-no-op; symmetric) |

Motivation: the #5 `EV(5)` sweep on ADM showed long/mid-tilted weightings are
competitive-to-better while short-concentrated ones (`KW`, `EX`) lag. Reversed
symbols let a long-tilted shape live in a model INI, a `--set`, or a direct
short-vs-long comparison sweep (`{EX,-EX}`), not only as a raw `EV` corner.

**The whole feature is a two-function change in the resolver.** Every surface
built by #5 - INI hydration (`_parse_lbp_weights`), `--set`
(`_coerce_weight_tokens`), `--sweep` symbol sets (`_weight_token_kind`), and
apply-time resolution (`orchestrator._rebuild_lbp_target`) - already routes
through `is_weight_symbol` / `resolve_weight_symbol`, so they inherit reversal
with no CLI or orchestrator change. The work is: teach those two functions, add a
clean `-EV(...)` rejection, and cover the surfaces with tests + docs.

---

## Semantics (decided in the #93 discussion)

- **`-SYM` = reverse the final resolved integer list.** Resolve `SYM` exactly as
  today, then `list(reversed(...))`. This is the literal "reverse order" meaning,
  is predictable for every symbol, and preserves sum-to-100 and length.
- **Reverse after distribution, not before.** Because the reverse is applied to
  the finished list, the "last slot absorbs the remainder" quirk moves with it
  (`EQ` `[33,33,34]` -> `[34,33,33]`). That is correct and intended - do not
  re-derive from a reversed raw vector.
- **`-KW` = KW magnitudes reversed** (`[11,22,67]`), which is intentionally NOT
  "weight proportional to length" (`[10,30,60]`). It is reverse-order KW.
- **Near-symmetric symbols (`EQ`, `LS`) reverse to near-identical vectors** -
  allowed for uniformity, not special-cased or deduplicated.
- **Case-insensitive, outer whitespace tolerated:** `-eq`, `-EX`, ` -KW ` all
  valid. **Internal whitespace after the `-` is not** (`- EX`, `-\tKW` are not
  symbols).
- **Only a single leading `-`.** `--EX`, a bare `-`, and `-ZZ` are not symbols.
  Because they are not symbols, they route exactly like any other non-symbol
  value at each surface (INI/`--set` -> integer-parse failure; `{...}` set ->
  "unknown weight symbol(s)"); they do **not** reach the resolver.
- **Reversal does not apply to `EV(x)`.** `EV` already enumerates the full
  simplex, so reversal is a no-op on the set. `-EV(...)` is a clean error.

Note the `< 1` guard in `_distribute_to_100` runs on the forward distribution
before reversal; reversing a valid list stays valid (same values, reordered), so
guard behaviour is unchanged.

---

## Implementation

### `src/tassall/model_store/lbp_weights.py`

Add one private helper and thread it through the two public functions. Keep both
at xenon rank B or better.

```python
def _parse_reverse_prefix(value: str) -> tuple[bool, str]:
    """Split an optional single leading '-'; return (reversed, base_upper)."""
    token = value.strip().upper()
    if token.startswith("-"):
        return True, token[1:]   # no inner strip: "- EX" must NOT be a symbol
    return False, token
```

Note the base is **not** re-stripped after removing the `-`, so internal
whitespace (`"- EX"`, `"-\tKW"`) is rejected - only the base symbol immediately
following the `-` is valid.

`is_weight_symbol`:

```python
def is_weight_symbol(value: str) -> bool:
    _reverse, base = _parse_reverse_prefix(value)
    return base in WEIGHT_SYMBOLS
```

`resolve_weight_symbol` (validation block unchanged; only the lookup/return
change):

```python
    reverse, base = _parse_reverse_prefix(value)
    builder = _RAW_BUILDERS.get(base)
    if builder is None:
        raise ValueError(f"unknown weight symbol {value!r}")

    weights = _distribute_to_100(builder(lengths, units))
    return list(reversed(weights)) if reverse else weights
```

That is the entire behavioural change. `WEIGHT_SYMBOLS` and the `_RAW_BUILDERS`
table are untouched; `EV_STEPS` / `enumerate_ev_weights` are untouched.

### `src/tassall/presentation/cli.py` - clean `-EV(...)` rejection only

In the weight-sweep parser (`_parse_weight_sweep`), a `-EV(25)` token currently
falls through to the numeric glob path and dies with a confusing "No glob tokens"
error. Match an optional `-` on the EV regex and reject it explicitly:

```python
    ev_match = re.fullmatch(r"(-?)EV\((\d+)\)", raw, flags=re.IGNORECASE)
    if ev_match is not None:
        if ev_match.group(1):
            raise ValueError("EV cannot be reversed")
        if param != "lbp_weights":
            raise ValueError("EV is supported only for lbp_weights")
        return [(_EV_MARKER, int(ev_match.group(2)))]
```

No other CLI change is needed - `_coerce_weight_tokens`, `_weight_token_kind`,
and `_build_sweep_spec` already handle `-`-prefixed values correctly because they
delegate to `is_weight_symbol` and treat weight-alias strings as bare overrides.
(`"-EX".upper()` is `"-EX"`, so symbol-set upper-casing is a no-op on the prefix.)

### Help text + docs

- `cli.py` `--sweep`/`--set` help and the format legend: note that any weight
  symbol may take a leading `-` to reverse it (e.g. `-EX`, `-KW`), and that `EV`
  cannot be reversed.
- `docs/USAGE.md` (INI/LBP section + the `--set`/`--sweep` weight-symbol notes):
  document the `-` prefix with the `-EX`/`-KW` examples and the "reverse order,
  not inverse formula" note for `-KW`.
- `docs/layers/model-store.md` (weight-symbol subsection): add the `-` reversal
  rule and that it applies to every surface via the resolver.
- `docs/layers/presentation.md` (weight-symbol / sweep-grammar section, around
  the existing weight-symbol + EV discussion): document the `-` prefix on weight
  aliases and the `-EV(...)` rejection - this layer's grammar/help changed, so
  its authoritative doc must be updated too.
- `docs/DECISIONS.md`: newest-first addendum - `-` reverses the resolved list
  (not re-derived), `-KW` is reverse-order not inverse-formula, EV cannot be
  reversed, closes #93.

---

## Worked examples

```ini
lbp_weights: -EX          # a long-tilted model, INI
```
```powershell
tassall adm --set lbp_weights=-KW
tassall adm --sweep "lbp_weights={EX,-EX,LL,-LL,KW,-KW}"   # short-vs-long pairs
tassall adm --sweep "lbp_weights=-EV(25)"                  # error: EV cannot be reversed
```

---

## Tests

Resolver (`tests/model_store/test_lbp_weights.py`):

- For each symbol and `n = 2..5`: `resolve_weight_symbol("-SYM", lengths, units)
  == list(reversed(resolve_weight_symbol("SYM", lengths, units)))`; result sums
  to 100 and has `len == n`.
- Pin `-KW([1,3,6], ["M"]*3) == [11,22,67]` and `-EX` at n=3 `== [14,29,57]`.
- `n = 1` reversal is a no-op (`-EQ` on one length `== [100]`).
- A reversed distribution still hits the `< 1` guard where the forward one does
  (`-EX` at `n = 8` raises `ValueError`).
- `is_weight_symbol` accepts `-EQ`, `-eq`, ` -KW `; rejects `--EQ`, `-`, `-ZZ`,
  `- EX` (internal whitespace), `EV(25)`, `-EV(25)`, `-5`, `-100`.

Hydration (`tests/model_store/test_model_store.py`):

- `lbp_weights: -EX` hydrates `default_lbp.weights` to the reversed vector; a
  per-universe `possession_lbp_weights: -KW` reverses against possession lengths.

CLI (`tests/presentation/test_cli_sweep.py`):

- `--set lbp_weights=-KW` -> bare `"-KW"`; `--set lbp_weights=-eq` accepted.
- `--sweep "lbp_weights={EX,-EX}"` -> 2 specs, labels `lbp_weights=EX` and
  `lbp_weights=-EX`.
- `--sweep "lbp_weights=-EV(25)"` -> error "EV cannot be reversed" (clean argparse
  error, and still rejected for a per-universe alias).
- Negative integers stay numeric, not swallowed as symbols (**parser-only
  assertion**): `--set lbp_weights=-5,105` coerces to the int list `[-5, 105]`
  (the numeric path, not a symbol), and a brace sweep `{-5,10}` classifies as
  integers, not symbols. Do **not** assert any later validation failure -
  `_validate_lbp` checks only cardinality and sum, so a negative list that
  happens to sum to 100 with matching length would pass. Adding non-negativity
  validation is out of scope (it would contradict "integer lists unchanged").
- Distinguish the two `-EV` error paths: bare `-EV(25)` -> "EV cannot be
  reversed"; a brace set `{-EV(25)}` -> "unknown weight symbol(s)" (the token is
  not a set member). Both are clean errors.

Orchestrator (`tests/test_orchestrator.py`):

- `_apply_overrides` with `{"lbp_weights": "-EX"}` resolves `default_lbp.weights`
  to the reversed vector; `{"lbp_weights": "-KW"}` reverses against the model's
  lengths/units; a reversed per-universe override
  (`{"possession_lbp_weights": "-EX"}`) reverses against possession lengths.
- Error path uses a **recognized** reversed symbol with **invalid resolver
  inputs** so it actually routes through the resolver: `{"lbp_weights": "-KW"}`
  against a zero/negative length (or unsupported unit) surfaces as a
  `ModelError` naming the alias. (Do **not** test `-ZZ` here: it is not a symbol,
  so `_resolve_lbp_override_symbol` never invokes the resolver and returns the
  group unchanged - `-ZZ` only produces a clean error at the CLI/hydration
  surfaces that parse it, not via a direct orchestrator override. This is why no
  orchestrator change is in scope.)

Full suite green; `python -m xenon --max-absolute B --max-modules B
--max-average A src/` passes.

---

## Out of scope

- Any new distribution family (this only mirrors existing symbols).
- Reversing `EV` (rejected, not enumerated).
- Changes to `WEIGHT_SYMBOLS`, `EV`, integer lists, or the sweep/`--set` grammar
  beyond accepting the `-` prefix and rejecting `-EV(...)`.

## Files

- **Modify:** `src/tassall/model_store/lbp_weights.py`,
  `src/tassall/presentation/cli.py` (the `-EV` rejection + help text),
  `tests/model_store/test_lbp_weights.py`, `tests/model_store/test_model_store.py`,
  `tests/presentation/test_cli_sweep.py`, `tests/test_orchestrator.py`,
  `docs/USAGE.md`, `docs/layers/model-store.md`, `docs/layers/presentation.md`,
  `docs/DECISIONS.md`
- **Leave alone:** `contracts.py`, `orchestrator.py` (no change needed - it
  already resolves symbols via the resolver), `model_store/model_store.py`
  (hydration already delegates to the resolver), `lbp_override_keys.py`,
  indicator/allocation/simulation layers.
