"""
model_store.py — ModelStore: loads Model objects from INI files.

Ticker tokens support per-ticker source routing (SOURCE| prefix), validity
date bounds (colon-separated), and backfill chains (> delimiter):

    [SOURCE|]TICKER[:VALID_FROM[:VALID_TO]][>BACKFILL_TOKEN]

Examples:
    VFINX                           — model-level default source
    PV|CASHX                        — PortfolioVisualizer source
    FRED|DTB3                       — FRED source
    VFINX:1988-01-01:               — valid_from only
    PV|CASHX::2005-12-31            — PV source, valid_to only
    YF|VFINX:1988-01-01:1999-12-31  — YF source, both bounds
    IJH>VIMSX>YF|^MID               — inline backfill chain (arbitrary depth)
    SPY>                            — explicit backfill suppression

SOURCE must be a registered source key (YF, TIINGO, FRED, PV, ...). When
no inline > is present, the BackfillRegistry in the configured support-file
root (``configs/backfills.ini`` by default) is consulted for a default chain.
See _parse_ticker() for full semantics and docs/layers/model-store.md for the
authoritative grammar reference.
"""

from __future__ import annotations

import configparser
import dataclasses
import re
from datetime import date
from pathlib import Path
from typing import Any

from tassall.contracts import (
    ALLOWED_MODEL_STATUSES,
    ALLOWED_TRADE_EXECUTION,
    LBP_WEIGHTING_PERF,
    LBP_WEIGHTING_RANK,
    POSSESSION_MODE_ABSOLUTE,
    POSSESSION_MODE_BREADTH,
    RESULT_WORKSHEET_NAMES,
    TRADE_EXECUTION_SIGNAL_CLOSE,
    LbpConfig,
    Model,
    PortfolioConfig,
    TaaConfig,
    TickerConfig,
)
from tassall.model_store.backfill_registry import BackfillRegistry
from tassall.model_store.lbp_weights import (
    WEIGHT_SYMBOLS,
    is_weight_symbol,
    resolve_weight_symbol,
)
from tassall.model_store.riskfree_registry import (
    RiskFreeRegistry,
    RiskFreeRegistryError,
)


class ModelError(Exception):
    """Raised when a model config cannot be loaded or parsed."""


class LbpSymbolError(ModelError):
    """Raised when an LBP weight symbol cannot be resolved."""

    def __init__(self, symbol: str) -> None:
        self.symbol = symbol
        super().__init__(f"LBP weight symbol '{symbol}' could not be resolved")


def validate_asset_cardinalities(
    model_name: str,
    num_assets: int,
    num_defensive_assets: int,
) -> None:
    """Require positive offensive and defensive selection widths."""
    for field_name, value in (
        ("num_assets", num_assets),
        ("num_defensive_assets", num_defensive_assets),
    ):
        if value < 1:
            raise ModelError(
                f"Model '{model_name}': {field_name} must be >= 1 (got {value})"
            )


def _repeated_ticker_names(configs: list[TickerConfig]) -> list[str]:
    first_spelling: dict[str, str] = {}
    repeated: set[str] = set()
    for config in configs:
        name = config.ticker.casefold()
        if name in first_spelling:
            repeated.add(name)
        else:
            first_spelling[name] = config.ticker
    return [spelling for name, spelling in first_spelling.items() if name in repeated]


def validate_distinct_role_tickers(model: Model) -> None:
    """Reject a ticker repeated within any one ticker-list role."""
    roles = (
        ("tickers", model.tickers),
        ("offensive_tickers", model.offensive_tickers),
        ("defensive_tickers", model.defensive_tickers),
        ("possession_tickers", model.possession_tickers),
    )
    violations = []
    for role, configs in roles:
        repeated = _repeated_ticker_names(configs)
        if repeated:
            violations.append(f"'{role}' repeats {', '.join(repeated)}")
    if violations:
        raise ModelError(
            f"Model '{model.name}': a ticker may appear only once in a list - "
            + "; ".join(violations)
        )


def validate_universe_role_disjointness(model: Model) -> None:
    """Reject reuse of a universe-file symbol in another model ticker role."""
    members = {
        config.ticker
        for configs in (model.tickers, model.offensive_tickers)
        for config in configs
        if config.membership is not None
    }
    if not members:
        return
    roles = (
        ("tickers", model.tickers),
        ("offensive_tickers", model.offensive_tickers),
        ("defensive_tickers", model.defensive_tickers),
        ("possession_tickers", model.possession_tickers),
        ("risk_free_ticker", [model.risk_free_ticker]),
        ("benchmark_ticker", [model.benchmark_ticker]),
        ("inflation_ticker", [model.inflation_ticker]),
    )
    for role, configs in roles:
        collision = next(
            (
                config.ticker
                for config in configs
                if config.membership is None and config.ticker in members
            ),
            None,
        )
        if collision is not None:
            raise ModelError(
                f"Model '{model.name}': universe_file ticker '{collision}' "
                f"also appears in role '{role}'"
            )


def validate_model_status(model_name: str, status: str) -> str:
    """Normalize and validate a Model status from INI or CLI overrides."""
    normalized = status.strip().lower()
    if normalized and normalized not in ALLOWED_MODEL_STATUSES:
        valid_values = ", ".join(sorted(ALLOWED_MODEL_STATUSES))
        raise ModelError(
            f"Model '{model_name}': 'status' must be empty or one of: "
            f"{valid_values}; got {normalized!r}"
        )
    return normalized


def validate_trade_execution(model_name: str, value: str) -> str:
    """Normalize and validate trade execution from INI or CLI overrides."""
    normalized = value.strip().lower()
    if normalized not in ALLOWED_TRADE_EXECUTION:
        valid_values = ", ".join(sorted(ALLOWED_TRADE_EXECUTION))
        raise ModelError(
            f"Model '{model_name}': 'trade_execution' must be one of: "
            f"{valid_values}; got {normalized!r}"
        )
    return normalized


def validate_portfolio_trade_execution(
    model_name: str,
    value: str,
    portfolio_config: PortfolioConfig | None,
) -> str:
    """Reject execution timing unsupported by the PORTFOLIO strategy."""
    if portfolio_config is not None and value != TRADE_EXECUTION_SIGNAL_CLOSE:
        raise ModelError(
            f"Model '{model_name}': PORTFOLIO requires trade_execution='signal_close'."
        )
    return value


def _finalize_open_run(model: Model, today: date) -> Model:
    """Return a Model whose open-run flag reflects its final requested end."""
    return dataclasses.replace(model, open_run=model.end_date >= today)


def _normalize_trading_frequency(value: str) -> str:
    """Normalize the ergonomic bare weekly alias to an explicit Friday grid."""
    return "W-FRI" if value == "W" else value


# INI files that are never part of the scanned model index — they are
# global support files (shared defaults and registries), not models.
_INDEX_SKIP_FILENAMES = frozenset({"defaults.ini", "backfills.ini", "riskfree.ini"})

# Mirrors xlsxwriter 3.2.9 Chart._process_names() formula dispatch. Keep this
# case-sensitive and deliberately not end-anchored.
_CHART_FORMULA_NAME = re.compile(r"^=?[^!]+!\$?[A-Z]+\$?\d+")

# Supported LBP lookback units. "M" is calendar months, "D" is trading days,
# and "W" is rebalance-anchored weeks.
# Validated at the parse gate (_validate_lbp); warmup derivation and the
# Indicator layer both assume membership.
_VALID_LBP_UNITS = frozenset({"M", "D", "W"})

_WEEKLY_TRADING_FREQUENCIES = frozenset({"W-MON", "W-TUE", "W-WED", "W-THU", "W-FRI"})

_TAA_STRATEGIES = ("XDM", "BAA")
# Calendar days of history a screened model needs before start_date. The
# decision that drives the first live period needs the closes of the two
# periods before it. When start_date is itself a period end, the earlier
# of those closes lies more than two periods back, so each floor spans
# three periods: 3 * 31 days, 3 * 8 days, and 10 days for daily cadences.
_PERIOD_LOSS_FLOORS = {
    "ME": 93,
    "D": 10,
    "B": 10,
    **dict.fromkeys(_WEEKLY_TRADING_FREQUENCIES, 24),
}


def validate_period_loss_threshold(model: Model) -> None:
    """Check screen eligibility on the resolved model at both input seams."""
    threshold = model.period_loss_threshold
    if threshold is None:
        return
    prefix = f"Model '{model.name}': period_loss_threshold"
    if type(threshold) is not int:
        raise ModelError(f"{prefix} must be a whole number (got {threshold!r})")
    if not 1 <= threshold <= 99:
        raise ModelError(
            f"{prefix} must be a whole number from 1 to 99 (got {threshold})"
        )
    if model.strategy not in _TAA_STRATEGIES or model.taa_config is None:
        raise ModelError(
            f"{prefix} applies only to TAA strategies; set it on the constituent sections"
        )
    if model.trading_frequency not in _PERIOD_LOSS_FLOORS:
        raise ModelError(
            f"{prefix} supports trading_frequency ME, W-MON..W-FRI, D or B (got {model.trading_frequency})"
        )


def period_loss_warmup_days(model: Model) -> int:
    """Compute the screened warmup from the final cadence and lookbacks."""
    assert model.taa_config is not None
    return max(
        lbp_warmup_days(model.taa_config), _PERIOD_LOSS_FLOORS[model.trading_frequency]
    )


def lbp_warmup_days(taa_config: TaaConfig) -> int:
    """Return the maximum unit-aware calendar-day LBP warmup span.

    Each term's reach is the calendar history Market Data must fetch before
    start_date for the term's first score to be computable. Conversions are
    deliberately generous upper bounds — surplus leading history is inert to
    results (Simulation truncates to start_date), while any under-fetch
    reintroduces #220's warmup starvation:

      - "M": (length + 1) * 31 days. 31 exceeds the ~30.44-day calendar
        month, so this always spans at least length + 1 month-ends. The +1
        covers pct_change needing N+1 points.
      - "D": (length + 1) * 2 days. At ~0.69 trading-day density, 2x
        calendar days yields ~1.38 * (length + 1) trading days — clears the
        length + 1 the indicator needs, with margin that grows with length
        and absorbs holiday clustering (verified against US market
        calendars 1980-2040).
      - "W": (length + 1) * 8 days. Weeks span 7 calendar days; the
        eighth day adds margin for a leading holiday week or short first
        bucket.

    The max across all four universe configs is stored. Unit membership is
    already enforced by _validate_lbp; the else-branch is a defensive
    backstop.
    """
    spans: list[int] = []
    for cfg in (
        taa_config.default_lbp,
        taa_config.possession_lbp,
        taa_config.offensive_lbp,
        taa_config.defensive_lbp,
    ):
        if cfg is None:
            continue
        for length, unit in zip(cfg.lengths, cfg.units, strict=True):
            if unit == "M":
                spans.append((length + 1) * 31)
            elif unit == "D":
                spans.append((length + 1) * 2)
            elif unit == "W":
                spans.append((length + 1) * 8)
            else:
                raise ModelError(f"Unsupported LBP unit {unit!r} for warmup")
    return max(spans, default=0)


_COMPOSITE_TRADING_FREQUENCIES = frozenset(
    {"D", "B", "W-MON", "W-TUE", "W-WED", "W-THU", "W-FRI", "ME"}
)

_COMPOSITE_FREQUENCY_RANK = {
    "D": 0,
    "B": 0,
    "W-MON": 1,
    "W-TUE": 1,
    "W-WED": 1,
    "W-THU": 1,
    "W-FRI": 1,
    "ME": 2,
}

# Default scan root when no explicit per-call config_dir is given. ModelStore
# instances may replace it through application-config injection.
_DEFAULT_CONFIG_DIR = Path("configs")


def _default_scan_files(config_dir: Path) -> list[Path]:
    """INI files in configured scan scope, with support files filtered out."""
    files: list[Path] = []
    if config_dir.exists():
        files.extend(sorted(config_dir.glob("*.ini")))
    return [f for f in files if f.name.lower() not in _INDEX_SKIP_FILENAMES]


def _include_status(status: str, with_excluded: bool) -> bool:
    """Return whether a normalized status belongs in this resolution result."""
    return with_excluded or status != "excluded"


class ModelStore:
    """
    Loads Model objects from INI files.

    Default file layout (roots are constructor-configurable):
        configs/defaults.ini          — shared [DEFAULT] section
        configs/<file>.ini            — committed standard models, one or
                                         more [SECTION]s per file

    Resolution grammar (see resolve()):
        VFINX                — bare section name, may be ambiguous across files
        assets.ini            — filename, expands to every section in that file
        assets.ini:VFINX      — explicit file:section, always unambiguous

    Usage:
        store = ModelStore()
        model = store.load("TDM")

        matches = store.resolve("assets.ini:VFINX")
        model = store.load_section(*matches[0])
    """

    def __init__(
        self,
        config_dir: Path = _DEFAULT_CONFIG_DIR,
        *,
        today: date | None = None,
    ) -> None:
        self._config_dir = Path(config_dir)
        self._today = today if today is not None else date.today()
        self._defaults_path = self._config_dir / "defaults.ini"
        self._backfill_registry = BackfillRegistry(self._config_dir / "backfills.ini")
        try:
            self._risk_free_registry = RiskFreeRegistry(
                self._config_dir / "riskfree.ini"
            )
        except RiskFreeRegistryError as exc:
            raise ModelError(str(exc)) from exc
        # Index cache keyed by config_dir (None = default scan scope).
        # Built lazily on first resolve() call for a given key and kept
        # for the lifetime of this ModelStore instance.
        self._index_cache: dict[Path | None, dict[str, list[tuple[Path, str]]]] = {}
        self._status_cache: dict[Path | None, dict[tuple[Path, str], str]] = {}

    def load(
        self,
        model_name: str,
        config_dir: Path | None = None,
        source_override: str | None = None,
    ) -> Model:
        """
        Load and return a fully hydrated Model for the given model name.

        Thin wrapper over resolve(): if exactly one match is found, loads it.
        Zero or multiple matches raise ModelError pointing at the explicit
        'file.ini' / 'file.ini:SECTION' forms. Callers that need to handle
        multiple matches themselves (e.g. the CLI) should call resolve() and
        load_section() directly instead.

        Raises ModelError on missing file, ambiguous name, missing required
        field, unknown strategy key, or any parse failure.
        """
        file_path, section_name = self._resolve_unique(
            model_name,
            config_dir,
            hint="Use 'file.ini:SECTION' to disambiguate.",
        )
        return self.load_section(
            file_path,
            section_name,
            source_override=source_override,
            config_dir=config_dir,
        )

    def _resolve_unique(
        self,
        target: str,
        config_dir: Path | None,
        *,
        hint: str,
    ) -> tuple[Path, str]:
        """Resolve a target to exactly one (file, section) or raise ModelError."""
        matches = self.resolve(target, config_dir=config_dir)
        if len(matches) > 1:
            locations = ", ".join(f"{fp.as_posix()}:{sec}" for fp, sec in matches)
            raise ModelError(
                f"Model '{target}' is ambiguous - found in multiple files: "
                f"{locations}. {hint}"
            )
        return matches[0]

    def resolve_reference(
        self,
        reference: str,
        config_dir: Path | None = None,
    ) -> tuple[Path, str]:
        """
        Resolve one MODEL constituent reference to its unique (file, section).

        The single resolution + ambiguity-check path for MODEL references:
        both hydration-time validation and Orchestrator execution go through
        here, so the error wording cannot drift between them.
        """
        return self._resolve_unique(
            reference,
            config_dir,
            hint="Use a unique section name for MODEL references.",
        )

    def load_section(
        self,
        file_path: Path,
        section_name: str,
        source_override: str | None = None,
        *,
        config_dir: Path | None = None,
        _validate_references: bool = True,
    ) -> Model:
        """
        Load and hydrate one specific section from one specific file.

        Parses file_path independently (with the configured defaults.ini as
        baseline) — no cross-file [DEFAULT] leakage.
        """
        config = configparser.ConfigParser(interpolation=None)
        config.read([self._defaults_path, file_path])

        if section_name not in config:
            raise ModelError(f"Section '[{section_name}]' not found in '{file_path}'")

        return self._hydrate(
            section_name,
            config[section_name],
            source_override=source_override,
            config_dir=config_dir,
            validate_references=_validate_references,
        )

    def raw_verify_values(
        self, targets: list[tuple[Path, str]]
    ) -> dict[tuple[Path, str], str]:
        """
        Read the trimmed, unparsed `verify` metadata for each
        (file_path, section_name) target without hydrating any model.

        Each file is parsed once (with the configured defaults.ini as baseline),
        so a target lacking a `verify:` line — or one that would fail full
        hydration for unrelated reasons — never triggers a Model build. Used by
        the CLI's `--verify` partition pass so an un-loadable model that is not
        being verified cannot abort the run, and verified models are hydrated
        only once (in run_batch).
        """
        sections_by_file: dict[Path, list[str]] = {}
        for file_path, section_name in targets:
            sections_by_file.setdefault(file_path, []).append(section_name)

        values: dict[tuple[Path, str], str] = {}
        for file_path, section_names in sections_by_file.items():
            config = configparser.ConfigParser(interpolation=None)
            config.read([self._defaults_path, file_path])
            for section_name in section_names:
                if section_name not in config:
                    raise ModelError(
                        f"Section '[{section_name}]' not found in '{file_path}'"
                    )
                values[(file_path, section_name)] = (
                    config[section_name].get("verify", "").strip()
                )
        return values

    # ------------------------------------------------------------------
    # Resolution — bare name / filename / file:section grammar
    # ------------------------------------------------------------------

    def resolve(
        self,
        target: str,
        config_dir: Path | None = None,
        with_excluded: bool = True,
    ) -> list[tuple[Path, str]]:
        """
        Resolve a target string to a list of (file_path, section_name) pairs.

        Grammar:
            VFINX             — bare section name; looked up (case-insensitive)
                                 across every scanned file. May return more
                                 than one match if the same name appears in
                                 more than one file — that is a supported case,
                                 not an error.
            assets.ini         — filename (detected by .ini suffix); resolves
                                 to every section in that file.
            assets.ini:VFINX   — explicit file:section; always resolves to
                                 exactly one match.

        config_dir, when given, recursively scopes the scan/search to that
        directory (same as the historical config_dir override) instead of the
        configured top-level config_dir scan.

        with_excluded defaults to True to preserve the complete legacy result
        for library callers. It is consulted only for filename expansion;
        bare-name and file:section targets are always returned.

        Raises ModelError if a bare name matches nothing, or if an explicit
        file or file:section reference cannot be found.
        """
        target = target.strip()
        lower = target.lower()

        # file:section — split on the ".ini:" delimiter (case-insensitive)
        # so this works even when file_part is a path containing colons
        # (e.g. a Windows drive letter).
        delim_idx = lower.find(".ini:")
        if delim_idx != -1:
            split_at = delim_idx + len(".ini")
            file_part = target[:split_at]
            section_part = target[split_at + 1 :].strip()
            if not section_part:
                raise ModelError(f"Target '{target}': empty section name after ':'")
            file_path = self._resolve_file_path(file_part, config_dir)
            section_name = self._lookup_section_in_file(file_path, section_part)
            return [(file_path, section_name)]

        # filename — expands to every section in the file
        if lower.endswith(".ini"):
            file_path = self._resolve_file_path(target, config_dir)
            return [
                (path, section)
                for path, section, status in self._sections_in_file(file_path)
                if _include_status(status, with_excluded)
            ]

        # bare name — look up in the scanned index
        index = self._get_index(config_dir)
        matches = index.get(lower, [])
        if not matches:
            scope = self._scope_text(config_dir)
            raise ModelError(
                f"Model '{target}': not found in {scope}. "
                f"Use 'file.ini' or 'file.ini:SECTION' to reference it explicitly."
            )
        return list(matches)

    def resolve_all(
        self,
        config_dir: Path | None = None,
        with_excluded: bool = True,
    ) -> list[tuple[Path, str]]:
        """
        Return every (file_path, section_name) pair in scan scope, sorted by
        file path then section name for deterministic ordering. Used by the
        CLI's --all flag. with_excluded defaults to True so library callers
        receive the complete legacy result unless they explicitly opt into
        filtering.
        """
        index = self._get_index(config_dir)
        all_matches = [pair for matches in index.values() for pair in matches]
        if not with_excluded:
            statuses = self._status_cache[config_dir]
            all_matches = [
                pair
                for pair in all_matches
                if _include_status(statuses[pair], with_excluded)
            ]
        return sorted(
            all_matches, key=lambda pair: (pair[0].as_posix(), pair[1].lower())
        )

    # ------------------------------------------------------------------
    # Index construction (bare-name resolution) and file lookup
    # (filename / file:section resolution)
    # ------------------------------------------------------------------

    def _get_index(self, config_dir: Path | None) -> dict[str, list[tuple[Path, str]]]:
        if config_dir not in self._index_cache:
            self._index_cache[config_dir] = self._build_index(config_dir)
        return self._index_cache[config_dir]

    def _build_index(
        self, config_dir: Path | None
    ) -> dict[str, list[tuple[Path, str]]]:
        if config_dir is None:
            scan_files = _default_scan_files(self._config_dir)
        elif config_dir.exists():
            scan_files = [
                p
                for p in sorted(config_dir.rglob("*.ini"))
                if p.name.lower() not in _INDEX_SKIP_FILENAMES
            ]
        else:
            scan_files = []

        index: dict[str, list[tuple[Path, str]]] = {}
        statuses: dict[tuple[Path, str], str] = {}
        for ini_path in scan_files:
            for path, section, status in self._sections_in_file(ini_path):
                index.setdefault(section.lower(), []).append((ini_path, section))
                statuses[(path, section)] = status
        self._status_cache[config_dir] = statuses
        return index

    def _sections_in_file(self, file_path: Path) -> list[tuple[Path, str, str]]:
        """
        Parse file_path independently with the configured defaults.ini as its
        baseline. Return (file_path, section_name, normalized_status) for every
        non-DEFAULT section, in file order.
        """
        config = configparser.ConfigParser(interpolation=None)
        config.read([self._defaults_path, file_path])
        return [
            (
                file_path,
                section,
                config[section].get("status", "").strip().lower(),
            )
            for section in config.sections()
        ]

    def _lookup_section_in_file(self, file_path: Path, section_part: str) -> str:
        target_lower = section_part.lower()
        for _, section, _ in self._sections_in_file(file_path):
            if section.lower() == target_lower:
                return section
        raise ModelError(f"Section '{section_part}' not found in '{file_path}'")

    def _resolve_file_path(self, file_part: str, config_dir: Path | None) -> Path:
        """
        Resolve a filename or path token (e.g. "assets.ini" or
        "configs/assets.ini") to a Path.

        A token containing a path separator (or that is absolute) is treated
        as an explicit path and checked directly. A bare filename is searched
        for case-insensitively under config_dir, or in the configured default
        top-level config_dir scan scope if config_dir is None.
        """
        candidate = Path(file_part)
        if candidate.is_absolute() or len(candidate.parts) > 1:
            if candidate.exists():
                return candidate
            raise ModelError(f"File '{file_part}' not found")

        if config_dir is not None:
            candidates = (
                sorted(config_dir.rglob("*.ini")) if config_dir.exists() else []
            )
        else:
            candidates = _default_scan_files(self._config_dir)
        target_lower = file_part.lower()
        for candidate_path in candidates:
            if candidate_path.name.lower() == target_lower:
                return candidate_path

        scope = self._scope_text(config_dir)
        raise ModelError(f"File '{file_part}' not found in {scope}")

    def _scope_text(self, config_dir: Path | None) -> str:
        """Return truthful user-facing text for the active lookup scope."""
        if config_dir is not None:
            return f"'{config_dir}'"
        return f"'{self._config_dir}'"

    # ------------------------------------------------------------------
    # Hydration
    # ------------------------------------------------------------------

    def _parse_strategy_specific(
        self,
        model_name: str,
        raw: configparser.SectionProxy,
        strategy: str,
        indicators: list[str],
        core: dict[str, Any],
    ) -> tuple[TaaConfig | None, PortfolioConfig | None, int]:
        """Parse strategy-specific config and derive its warmup day span."""
        if strategy == "ASSET":
            if len(core["tickers"]) != 1:
                raise ModelError(
                    f"Model '{model_name}': ASSET strategy requires "
                    f"exactly one ticker (got {len(core['tickers'])}) — "
                    f"use 'ticker: SYMBOL' or a single-entry 'tickers:'"
                )
            taa_config = None
            portfolio_config = None
            warmup_days = 0
        elif strategy == "PORTFOLIO":
            taa_config = None
            portfolio_config = self._parse_portfolio_config(
                model_name, raw, core["tickers"]
            )
            warmup_days = 0
        elif strategy in _TAA_STRATEGIES:
            if "LBP" not in indicators:
                raise ModelError(
                    f"Model '{model_name}': TAA strategy '{strategy}' "
                    f"requires 'indicators: LBP' — without it the "
                    f"Indicator layer produces empty frames that crash "
                    f"the Signal layer"
                )
            taa_config = self._parse_taa_config(model_name, raw)
            portfolio_config = None
            self._validate_weekly_unit_frequency(
                model_name,
                core["trading_frequency"],
                taa_config,
            )
            warmup_days = self._derive_warmup_days(taa_config)
        else:
            raise ModelError(
                f"Model '{model_name}': unknown strategy '{strategy}'. "
                f"Supported: ASSET, PORTFOLIO, XDM, BAA"
            )

        return taa_config, portfolio_config, warmup_days

    def _hydrate(
        self,
        model_name: str,
        raw: configparser.SectionProxy,
        source_override: str | None = None,
        *,
        config_dir: Path | None = None,
        validate_references: bool = True,
    ) -> Model:
        try:
            self._validate_model_name(model_name)
            description = self._require(raw, "description", model_name)
            strategy = self._require(raw, "strategy", model_name).upper()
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

            core = self._parse_core(model_name, raw, source)
            # Uppercased at parse time — indicator keys are stable contracts
            # and the Indicator layer matches them case-sensitively ("LBP").
            indicators = [i.upper() for i in self._parse_str_list(raw, "indicators")]

            # 'ticker' (singular) is an ASSET-only INI ergonomic alias for
            # the canonical 'tickers' list — the hydrated Model always
            # carries Model.tickers (the traded list for the B&H family).
            singular_ticker = raw.get("ticker", "").strip()
            if singular_ticker:
                if strategy != "ASSET":
                    raise ModelError(
                        f"Model '{model_name}': 'ticker' (singular) is only "
                        f"valid for ASSET strategy — use 'tickers' (plural)"
                    )
                if core["tickers"]:
                    raise ModelError(
                        f"Model '{model_name}': specify 'ticker' or 'tickers', not both"
                    )
                core["tickers"] = [self._parse_ticker(singular_ticker, source)]

            self._apply_universe_file(
                model_name, raw, strategy, source, core, config_dir
            )

            taa_config, portfolio_config, warmup_days = self._parse_strategy_specific(
                model_name,
                raw,
                strategy,
                indicators,
                core,
            )

            trade_execution = validate_portfolio_trade_execution(
                model_name,
                validate_trade_execution(
                    model_name,
                    raw.get("trade_execution", TRADE_EXECUTION_SIGNAL_CLOSE),
                ),
                portfolio_config,
            )

            model = _finalize_open_run(
                Model(
                    name=model_name,
                    description=description,
                    strategy=strategy,
                    link=raw.get("link") or None,
                    warmup_days=warmup_days,
                    trade_execution=trade_execution,
                    taa_config=taa_config,
                    portfolio_config=portfolio_config,
                    indicators=indicators,
                    **core,
                ),
                self._today,
            )
            return self._finish_hydration(
                model,
                config_dir,
                validate_references,
            )

        except ModelError:
            raise
        except Exception as exc:
            raise ModelError(
                f"Model '{model_name}': unexpected error during hydration — {exc}"
            ) from exc

    @staticmethod
    def _validate_model_name(model_name: str) -> None:
        """Reject section names Excel display surfaces cannot render safely."""
        if model_name != model_name.strip():
            raise ModelError(
                f"Model '{model_name}': model name must not have leading "
                "or trailing whitespace"
            )
        if model_name.startswith("="):
            raise ModelError(
                f"Model '{model_name}': model name must not start with '=' "
                "(Excel treats it as a formula)"
            )
        if model_name.startswith("{=") and model_name.endswith("}"):
            raise ModelError(
                f"Model '{model_name}': model name must not be wrapped as "
                "'{=...}' (Excel treats it as an array formula)"
            )
        if _CHART_FORMULA_NAME.match(model_name):
            raise ModelError(
                f"Model '{model_name}': model name must not look like a cell "
                "reference such as 'GEM!A1' (Excel charts treat it as a formula)"
            )

    def _parse_period_loss_threshold(
        self, raw: configparser.SectionProxy, model_name: str
    ) -> int | None:
        value = raw.get("period_loss_threshold", "").strip()
        return (
            self._parse_int_value(model_name, "period_loss_threshold", value)
            if value
            else None
        )

    def _parse_core(
        self, model_name: str, raw: configparser.SectionProxy, source: str
    ) -> dict[str, Any]:
        """Parse fields common to all strategies."""
        status = raw.get("status", "").strip().lower()
        num_assets = self._parse_int_value(
            model_name,
            "num_assets",
            self._require_default(raw, "num_assets", model_name),
        )
        num_defensive_assets = self._parse_int_value(
            model_name,
            "num_defensive_assets",
            raw.get("num_defensive_assets", "").strip() or "1",
        )
        validate_asset_cardinalities(
            model_name,
            num_assets,
            num_defensive_assets,
        )
        return dict(
            source=source,
            period_loss_threshold=self._parse_period_loss_threshold(raw, model_name),
            off_calendar_sources=self._parse_off_calendar_sources(raw, model_name),
            status=validate_model_status(model_name, status),
            notes=raw.get("notes", ""),
            title=raw.get("name", "").strip(),
            family=raw.get("family", "").strip(),
            verify=raw.get("verify", "").strip(),
            tickers=self._parse_ticker_list(raw, "tickers", source),
            offensive_tickers=self._parse_ticker_list(raw, "offensive_tickers", source),
            defensive_tickers=self._parse_ticker_list(raw, "defensive_tickers", source),
            possession_tickers=self._parse_ticker_list(
                raw, "possession_tickers", source
            ),
            trading_frequency=_normalize_trading_frequency(
                self._require_default(raw, "trading_frequency", model_name)
            ),
            num_assets=num_assets,
            num_defensive_assets=num_defensive_assets,
            start_date=self._parse_date(raw, "start_date", model_name),
            end_date=self._parse_date(raw, "end_date", model_name, default=self._today),
            start_balance=float(
                self._require_default(raw, "start_balance", model_name)
            ),
            risk_free_ticker=self._parse_ticker(
                self._require_default(raw, "risk_free_ticker", model_name), source
            ),
            benchmark_ticker=self._parse_ticker(
                self._require_default(raw, "benchmark_ticker", model_name), source
            ),
            inflation_ticker=self._parse_ticker(
                self._require_default(raw, "inflation_ticker", model_name), source
            ),
        )

    def _apply_universe_file(
        self,
        model_name: str,
        raw: configparser.SectionProxy,
        strategy: str,
        source: str,
        core: dict[str, Any],
        config_dir: Path | None = None,
    ) -> None:
        """Expand an optional universe file into the strategy-owned ticker role.

        Relative paths resolve against the per-call config_dir override when
        one scoped this load, falling back to the store's config root.
        """
        value = raw.get("universe_file", "").strip()
        if not value:
            return
        if strategy == "ASSET":
            raise ModelError(
                f"Model '{model_name}': 'universe_file' is not valid for ASSET"
            )
        owned_role = "tickers" if strategy == "PORTFOLIO" else "offensive_tickers"
        if core[owned_role]:
            raise ModelError(
                f"Model '{model_name}': specify '{owned_role}' or 'universe_file', not both"
            )
        if strategy == "PORTFOLIO" and raw.get("portfolio_weights", "").strip():
            raise ModelError(
                f"Model '{model_name}': 'portfolio_weights' cannot be used with "
                "'universe_file'"
            )
        from tassall.model_store.universe_file import load_universe_file

        path = Path(value)
        if not path.is_absolute():
            path = (config_dir or self._config_dir) / path
        windows_by_ticker = load_universe_file(path)
        core[owned_role] = [
            dataclasses.replace(
                self._parse_ticker(ticker, source),
                membership=windows,
            )
            for ticker, windows in windows_by_ticker.items()
        ]

    def _finish_hydration(
        self,
        model: Model,
        config_dir: Path | None,
        validate_references: bool,
    ) -> Model:
        """Apply shared reference validation after ordinary hydration."""
        validate_distinct_role_tickers(model)
        validate_universe_role_disjointness(model)
        validate_period_loss_threshold(model)
        if model.period_loss_threshold is not None:
            model = dataclasses.replace(
                model, warmup_days=period_loss_warmup_days(model)
            )
        if validate_references:
            self.validate_model_references(model, config_dir=config_dir)
        return model

    def _parse_lbp_config(
        self,
        raw: configparser.SectionProxy,
        model_name: str,
        prefix: str,
    ) -> LbpConfig | None:
        """
        Parse LBP config fields for a given prefix.
        Returns None if no lengths are found (field absent or empty).
        prefix: "" for model-level default, "possession_" / "offensive_" / "defensive_"
        """
        lengths = self._parse_int_list_optional(raw, f"{prefix}lbp_lengths", model_name)
        if lengths is None:
            return None

        fields = self._collect_universe_lbp_replacements(raw, model_name, prefix)
        context = "default" if not prefix else prefix.rstrip("_")
        return self._lbp_from_fields(
            fields,
            model_name,
            f"{prefix}lbp_weights",
            f"{context} LBP",
        )

    def _lbp_from_fields(
        self,
        fields: dict[str, Any],
        model_name: str,
        weights_key: str,
        context: str,
    ) -> LbpConfig:
        """
        Build a complete LbpConfig from collected fields, applying the standalone
        fallbacks (M units, equal weights, PERF weighting) for anything absent.

        Requires fields["lengths"]. A weight symbol in fields["weights"] is
        resolved against these lengths/units. Shared by the model-level default
        parse and the no-default per-universe parse so both build identically.
        """
        lengths = fields["lengths"]
        units = fields.get("units") or ["M"] * len(lengths)
        weights = fields.get("weights")
        if isinstance(weights, str):
            try:
                weights = resolve_weight_symbol(weights, lengths, units)
            except ValueError as exc:
                raise ModelError(
                    f"Model '{model_name}': '{weights_key}' symbol '{weights}': {exc}"
                )
        elif weights is None:
            equal = 100 // len(lengths)
            weights = [equal] * len(lengths)
            weights[-1] += 100 - sum(weights)

        weighting_key = weights_key.removesuffix("weights") + "weighting"
        weighting = self._normalize_and_validate_weighting(
            model_name,
            fields.get("weighting"),
            weighting_key,
        )
        self._validate_lbp(lengths, units, weights, model_name, context)
        return LbpConfig(
            lengths=lengths,
            units=units,
            weights=weights,
            weighting=weighting,
        )

    def _seed_and_validate_lbp(
        self,
        seed: LbpConfig,
        replacements: dict[str, Any],
        model_name: str,
        context: str,
        weighting_field_label: str = "lbp_weighting",
    ) -> LbpConfig:
        """Replace selected LBP fields on a seed, resolve symbols, and validate."""
        effective_lengths = replacements.get("lengths", seed.lengths)
        effective_units = replacements.get("units", seed.units)
        weights = replacements.get("weights")
        if isinstance(weights, str) and is_weight_symbol(weights):
            try:
                resolved_weights = resolve_weight_symbol(
                    weights,
                    effective_lengths,
                    effective_units,
                )
            except ValueError as exc:
                raise LbpSymbolError(weights) from exc
            replacements = {**replacements, "weights": resolved_weights}

        if "weighting" in replacements:
            replacements = {
                **replacements,
                "weighting": self._normalize_and_validate_weighting(
                    model_name,
                    replacements["weighting"],
                    weighting_field_label,
                ),
            }

        candidate = dataclasses.replace(seed, **replacements)
        self._validate_lbp(
            candidate.lengths,
            candidate.units,
            candidate.weights,
            model_name,
            context,
        )
        return candidate

    def _parse_lbp_weight_replacement(
        self,
        raw: configparser.SectionProxy,
        key: str,
        model_name: str,
    ) -> list[int] | str | None:
        """Parse one optional weight replacement without resolving symbols."""
        value = raw.get(key, "").strip()
        if not value:
            return None
        if is_weight_symbol(value):
            return value
        try:
            return [int(item) for item in value.split()]
        except ValueError:
            valid_symbols = ", ".join(sorted(WEIGHT_SYMBOLS))
            raise ModelError(
                f"Model '{model_name}': '{key}' is neither a known weight symbol "
                f"({valid_symbols}) nor an integer list: '{value}'"
            )

    def _collect_universe_lbp_replacements(
        self,
        raw: configparser.SectionProxy,
        model_name: str,
        prefix: str,
    ) -> dict[str, Any]:
        """Collect only non-empty effective per-universe LBP fields."""
        replacements: dict[str, Any] = {}
        lengths = self._parse_int_list_optional(
            raw,
            f"{prefix}lbp_lengths",
            model_name,
        )
        units = self._parse_str_list_optional(raw, f"{prefix}lbp_units")
        weights = self._parse_lbp_weight_replacement(
            raw,
            f"{prefix}lbp_weights",
            model_name,
        )
        weighting = raw.get(f"{prefix}lbp_weighting", "").strip()

        for field_name, value in (
            ("lengths", lengths),
            ("units", units),
            ("weights", weights),
        ):
            if value is not None:
                replacements[field_name] = value
        if weighting:
            replacements["weighting"] = weighting
        return replacements

    def _parse_universe_lbp(
        self,
        raw: configparser.SectionProxy,
        model_name: str,
        prefix: str,
        default_lbp: LbpConfig | None,
    ) -> LbpConfig | None:
        """Parse one per-universe LBP, seeding partial fields from the default."""
        lengths_key = f"{prefix}lbp_lengths"
        units_key = f"{prefix}lbp_units"
        weights_key = f"{prefix}lbp_weights"
        weighting_key = f"{prefix}lbp_weighting"
        replacements = self._collect_universe_lbp_replacements(
            raw,
            model_name,
            prefix,
        )

        if not replacements:
            return None

        universe = prefix.rstrip("_")
        if default_lbp is None:
            if "lengths" not in replacements:
                raise ModelError(
                    f"Model '{model_name}': {universe} LBP fields are present but "
                    f"'{lengths_key}' is missing or empty and no default LBP exists "
                    "to seed from"
                )
            return self._lbp_from_fields(
                replacements,
                model_name,
                weights_key,
                f"{universe} LBP",
            )

        try:
            return self._seed_and_validate_lbp(
                default_lbp,
                replacements,
                model_name,
                f"{universe} LBP",
                weighting_key,
            )
        except LbpSymbolError as exc:
            cause = exc.__cause__
            assert isinstance(cause, ValueError)
            raise ModelError(
                f"Model '{model_name}': '{weights_key}' symbol '{exc.symbol}': {cause}"
            ) from cause
        except ModelError as exc:
            raise ModelError(
                f"{exc}. LBP fields for this target: {lengths_key}, {units_key}, "
                f"{weights_key}, {weighting_key}."
            ) from exc

    def _validate_lbp_override_completeness(
        self,
        model_name: str,
        default_lbp: LbpConfig | None,
        possession_lbp: LbpConfig | None,
        offensive_lbp: LbpConfig | None,
        defensive_lbp: LbpConfig | None,
    ) -> None:
        """Require all universe overrides when no default LBP config exists."""
        if default_lbp is None and any(
            x is not None for x in (possession_lbp, offensive_lbp, defensive_lbp)
        ):
            missing = [
                u
                for u, cfg in [
                    ("possession", possession_lbp),
                    ("offensive", offensive_lbp),
                    ("defensive", defensive_lbp),
                ]
                if cfg is None
            ]
            if missing:
                raise ModelError(
                    f"Model '{model_name}': per-universe LBP overrides present but "
                    f"no default lbp_lengths and missing overrides for: {missing}. "
                    f"Either set default lbp_lengths or provide all three universe overrides."
                )

    def _validate_breadth_not_rank(
        self,
        model_name: str,
        possession_mode: str,
        possession_lbp: LbpConfig | None,
        default_lbp: LbpConfig | None,
    ) -> None:
        """Reject BREADTH possession with always-positive RANK scores."""
        # BREADTH counts possession scores > 0; RANK scores are always
        # positive rank numbers, so a BREADTH+RANK model would be silently
        # permanently offensive. Reject the combination at parse time.
        if possession_mode == "BREADTH":
            possession_weighting_cfg = possession_lbp or default_lbp
            if (
                possession_weighting_cfg is not None
                and possession_weighting_cfg.weighting == "RANK"
            ):
                raise ModelError(
                    f"Model '{model_name}': possession_mode BREADTH cannot be "
                    f"combined with RANK lbp_weighting for the possession "
                    f"universe — rank scores are always positive, so the "
                    f"breadth count (scores > 0) would always pass and the "
                    f"model would never go defensive"
                )

    def _normalize_and_validate_weighting(
        self,
        model_name: str,
        weighting: str | None,
        field_label: str = "lbp_weighting",
    ) -> str:
        """Normalize and validate one LBP weighting value."""
        normalized = (weighting or LBP_WEIGHTING_PERF).strip().upper()
        if normalized not in (LBP_WEIGHTING_PERF, LBP_WEIGHTING_RANK):
            raise ModelError(
                f"Model '{model_name}': '{field_label}' must be PERF or RANK, "
                f"got {normalized!r}"
            )
        return normalized

    def _normalize_and_validate_possession_fields(
        self,
        model_name: str,
        possession_mode: str,
        possession_breadth_threshold: int | str,
    ) -> tuple[str, int]:
        """Normalize and validate the scalar possession configuration fields."""
        normalized_mode = possession_mode.strip().upper()
        if normalized_mode not in (
            POSSESSION_MODE_ABSOLUTE,
            POSSESSION_MODE_BREADTH,
        ):
            raise ModelError(
                f"Model '{model_name}': 'possession_mode' must be ABSOLUTE or "
                f"BREADTH, got {normalized_mode!r}"
            )
        # Convert after the mode check so a section with both an invalid mode and
        # a non-integer threshold surfaces the mode error first (as it did before
        # this helper was extracted).
        threshold = int(possession_breadth_threshold)
        if threshold < 1:
            raise ModelError(
                f"Model '{model_name}': 'possession_breadth_threshold' must be "
                f">= 1, got {threshold}"
            )
        return normalized_mode, threshold

    def _parse_taa_config(
        self, model_name: str, raw: configparser.SectionProxy
    ) -> TaaConfig:
        possession_mode, threshold = self._normalize_and_validate_possession_fields(
            model_name,
            raw.get("possession_mode", POSSESSION_MODE_ABSOLUTE),
            raw.get("possession_breadth_threshold", 1),
        )

        default_lbp = self._parse_lbp_config(raw, model_name, prefix="")
        possession_lbp = self._parse_universe_lbp(
            raw,
            model_name,
            "possession_",
            default_lbp,
        )
        offensive_lbp = self._parse_universe_lbp(
            raw,
            model_name,
            "offensive_",
            default_lbp,
        )
        defensive_lbp = self._parse_universe_lbp(
            raw,
            model_name,
            "defensive_",
            default_lbp,
        )

        self._validate_lbp_override_completeness(
            model_name,
            default_lbp,
            possession_lbp,
            offensive_lbp,
            defensive_lbp,
        )

        self._validate_breadth_not_rank(
            model_name,
            possession_mode,
            possession_lbp,
            default_lbp,
        )

        return TaaConfig(
            possession_mode=possession_mode,
            possession_breadth_threshold=threshold,
            default_lbp=default_lbp,
            possession_lbp=possession_lbp,
            offensive_lbp=offensive_lbp,
            defensive_lbp=defensive_lbp,
        )

    def _parse_portfolio_config(
        self,
        model_name: str,
        raw: configparser.SectionProxy,
        tickers: list[TickerConfig],
    ) -> PortfolioConfig:
        membership_mode = any(ticker.membership is not None for ticker in tickers)
        weights = (
            []
            if membership_mode
            else self._parse_int_list(raw, "portfolio_weights", model_name)
        )
        rebalance_frequency = raw.get("rebalance_frequency", "YE").strip()

        portfolio_config = PortfolioConfig(
            weights=weights,
            rebalance_frequency=rebalance_frequency,
        )
        self.validate_portfolio_config(model_name, tickers, portfolio_config)
        return portfolio_config

    def validate_portfolio_config(
        self,
        model_name: str,
        tickers: list[TickerConfig],
        portfolio_config: PortfolioConfig,
    ) -> None:
        """Validate one hydrated or override-rebuilt PORTFOLIO config."""
        weights = portfolio_config.weights
        if any(ticker.membership is not None for ticker in tickers) and not weights:
            return
        if not weights:
            raise ModelError(
                f"Model '{model_name}': 'portfolio_weights' is required for PORTFOLIO strategy"
            )
        if any(type(weight) is not int for weight in weights):
            raise ModelError(
                f"Model '{model_name}': 'portfolio_weights' must contain integers"
            )
        if len(weights) != len(tickers):
            raise ModelError(
                f"Model '{model_name}': 'portfolio_weights' has {len(weights)} values "
                f"but 'tickers' has {len(tickers)} - counts must match"
            )
        if sum(weights) != 100:
            raise ModelError(
                f"Model '{model_name}': 'portfolio_weights' must sum to 100, "
                f"got {sum(weights)}"
            )

    def _derive_warmup_days(self, taa_config: TaaConfig) -> int:
        return lbp_warmup_days(taa_config)

    # ------------------------------------------------------------------
    # Field parsers
    # ------------------------------------------------------------------

    def _require(
        self,
        raw: configparser.SectionProxy,
        key: str,
        model_name: str,
    ) -> str:
        value = raw.get(key, "").strip()
        if not value:
            raise ModelError(
                f"Model '{model_name}': required field '{key}' is missing or empty"
            )
        return value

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

    @staticmethod
    def _parse_int_value(model_name: str, field_name: str, value: str) -> int:
        """Parse one integer field with model and field context on failure."""
        try:
            return int(value)
        except ValueError as exc:
            raise ModelError(
                f"Model '{model_name}': {field_name} must be an integer (got {value!r})"
            ) from exc

    def _parse_date(
        self,
        raw: configparser.SectionProxy,
        key: str,
        model_name: str,
        *,
        default: date | None = None,
    ) -> date:
        """Parse an ISO date, using an optional default only for a blank value."""
        raw_value = raw.get(key, "").strip()
        if not raw_value:
            if default is not None:
                return default
            raise ModelError(
                f"Model '{model_name}': required field '{key}' is missing or empty"
            )
        try:
            return date.fromisoformat(raw_value)
        except ValueError:
            raise ModelError(
                f"Model '{model_name}': '{key}' value '{raw_value}' "
                f"is not a valid date — expected YYYY-MM-DD"
            )

    def _parse_str_list(
        self,
        raw: configparser.SectionProxy,
        key: str,
    ) -> list[str]:
        value = raw.get(key, "").strip()
        if not value:
            return []
        return value.split()

    def _parse_str_list_optional(
        self,
        raw: configparser.SectionProxy,
        key: str,
    ) -> list[str] | None:
        value = raw.get(key, "").strip()
        if not value:
            return None
        return value.split()

    def _parse_off_calendar_sources(
        self,
        raw: configparser.SectionProxy,
        model_name: str,
    ) -> list[str]:
        """Parse and validate exact SOURCE|SYMBOL calendar exclusions."""
        tokens = self._parse_str_list_optional(raw, "off_calendar_sources") or []
        for token in tokens:
            if token.count("|") != 1:
                raise ModelError(
                    f"Model '{model_name}': 'off_calendar_sources' token {token!r} "
                    "must have exactly one SOURCE|SYMBOL separator"
                )
            source, symbol = token.split("|")
            if not source or not symbol:
                raise ModelError(
                    f"Model '{model_name}': 'off_calendar_sources' token {token!r} "
                    "must have non-empty SOURCE and SYMBOL values"
                )
        return tokens

    def _parse_int_list(
        self,
        raw: configparser.SectionProxy,
        key: str,
        model_name: str,
    ) -> list[int]:
        value = raw.get(key, "").strip()
        if not value:
            return []
        try:
            return [int(x) for x in value.split()]
        except ValueError:
            raise ModelError(
                f"Model '{model_name}': '{key}' contains non-integer value in '{value}'"
            )

    def _parse_int_list_optional(
        self,
        raw: configparser.SectionProxy,
        key: str,
        model_name: str,
    ) -> list[int] | None:
        value = raw.get(key, "").strip()
        if not value:
            return None
        try:
            return [int(x) for x in value.split()]
        except ValueError:
            raise ModelError(
                f"Model '{model_name}': '{key}' contains non-integer value in '{value}'"
            )

    def _parse_ticker_list(
        self,
        raw: configparser.SectionProxy,
        key: str,
        default_source: str,
    ) -> list[TickerConfig]:
        value = raw.get(key, "").strip()
        if not value:
            return []
        return [self._parse_ticker(token, default_source) for token in value.split()]

    def _parse_valid_dates(
        self,
        parts: list[str],
        token: str,
    ) -> tuple[date | None, date | None]:
        """Parse optional valid_from and valid_to bounds from a ticker token."""
        valid_from: date | None = None
        valid_to: date | None = None

        if len(parts) >= 2 and parts[1].strip():
            try:
                valid_from = date.fromisoformat(parts[1].strip())
            except ValueError:
                raise ModelError(
                    f"Ticker token '{token}': valid_from '{parts[1].strip()}' "
                    f"is not a valid date — expected YYYY-MM-DD"
                )

        if len(parts) >= 3 and parts[2].strip():
            try:
                valid_to = date.fromisoformat(parts[2].strip())
            except ValueError:
                raise ModelError(
                    f"Ticker token '{token}': valid_to '{parts[2].strip()}' "
                    f"is not a valid date — expected YYYY-MM-DD"
                )

        return valid_from, valid_to

    def _parse_ticker(
        self, token: str, default_source: str, _from_registry: bool = False
    ) -> TickerConfig:
        """
        Parse a ticker token into a TickerConfig with source and backfill resolved.

        Token grammar:
            [SOURCE|]TICKER[:VALID_FROM[:VALID_TO]][>BACKFILL_TOKEN]

        The > delimiter introduces an optional backfill chain. BACKFILL_TOKEN is
        itself a full token and is parsed recursively, supporting arbitrary depth:
            IJH>VIMSX>YF|^MID

        Backfill resolution priority:
          1. Inline >CHAIN  — use chain as written; registry bypassed.
          2. Inline > empty — explicit suppression; backfill=None; registry bypassed.
          3. No > present   — consult BackfillRegistry; parse tail if found.

        The > split is performed before | and : so that date bounds and source
        prefixes in backfill tokens are parsed correctly.
        """
        model_reference = self._parse_model_reference(token)
        if model_reference is not None:
            return model_reference

        rewritten = self._rewrite_riskfree_token(token, default_source)
        if rewritten is not None:
            return self._parse_ticker(
                rewritten,
                default_source,
                _from_registry=_from_registry,
            )

        # --- Step 1: Split backfill chain ---
        if ">" in token:
            head, tail = token.split(">", 1)
            tail = tail.strip()
            if tail:
                backfill = self._parse_ticker(tail, default_source, _from_registry=True)
            else:
                backfill = None  # explicit suppression: "SPY>" means no backfill
        else:
            head = token
            # Consult registry only when no inline > was present AND we are not
            # already parsing a registry-supplied tail (prevents infinite recursion
            # when a registry entry's tail contains a ticker that is itself registered,
            # e.g. BIL>FRED|DTB3>LZP|BIL where BIL appears in its own tail).
            if not _from_registry:
                primary_ticker = head.split("|")[-1].split(":")[0].strip().upper()
                registered_tail = self._backfill_registry.lookup(primary_ticker)
                if registered_tail:
                    backfill = self._parse_ticker(
                        registered_tail, default_source, _from_registry=True
                    )
                else:
                    backfill = None
            else:
                backfill = None

        # --- Step 2: Parse head token ---
        if "|" in head:
            source_part, ticker_part = head.split("|", 1)
            source = source_part.strip()
            if not source:
                raise ModelError(f"Ticker token '{token}': source prefix is empty")
        else:
            source = default_source
            ticker_part = head

        parts = ticker_part.split(":")
        ticker = parts[0].strip()
        if not ticker:
            raise ModelError(f"Ticker token '{token}': ticker symbol is empty")

        valid_from, valid_to = self._parse_valid_dates(parts, token)
        self._reject_model_backfill_segments(token, backfill)

        return TickerConfig(
            ticker=ticker,
            source=source,
            valid_from=valid_from,
            valid_to=valid_to,
            backfill=backfill,
        )

    @staticmethod
    def _reject_model_backfill_segments(
        token: str,
        backfill: TickerConfig | None,
    ) -> None:
        """Reject a MODEL pseudo-source segment anywhere in a backfill chain.

        A tail segment (e.g. 'SPY>MODEL|Core') evades the head-only
        _parse_model_reference guard and would only fail later at fetch time.
        """
        chain = backfill
        while chain is not None:
            if chain.source == "MODEL":
                raise ModelError(
                    f"Ticker token '{token}': MODEL references cannot appear "
                    "in backfill chains"
                )
            chain = chain.backfill

    @staticmethod
    def _parse_model_reference(token: str) -> TickerConfig | None:
        """Parse MODEL|Section before any backfill-registry consultation."""
        model_head = token.split(">", 1)[0]
        if "|" not in model_head:
            return None
        source_part, model_ticker_part = model_head.split("|", 1)
        if source_part.strip().upper() != "MODEL":
            return None
        if ">" in token:
            raise ModelError(
                f"Ticker token '{token}': MODEL references cannot use backfills"
            )
        if ":" in model_ticker_part:
            raise ModelError(
                f"Ticker token '{token}': MODEL references cannot use "
                "valid_from or valid_to bounds"
            )
        model_name = model_ticker_part.strip()
        if not model_name:
            raise ModelError(f"Ticker token '{token}': model section name is empty")
        return TickerConfig(ticker=model_name, source="MODEL")

    def _rewrite_riskfree_token(
        self,
        token: str,
        default_source: str,
    ) -> str | None:
        """Rewrite a RISKFREE head to its source-specific concrete token."""
        original_head, tail_separator, original_tail = token.partition(">")

        if "|" in original_head:
            source_part, ticker_part = original_head.split("|", 1)
            lookup_source = source_part.strip().upper()
            if not lookup_source:
                return None
        else:
            lookup_source = default_source.strip().upper()
            ticker_part = original_head

        ticker_and_bounds = ticker_part.split(":")
        if ticker_and_bounds[0].strip().upper() != "RISKFREE":
            return None

        mapped_token = self._risk_free_registry.lookup(lookup_source)
        if mapped_token is None:
            raise ModelError(
                "RISKFREE has no risk-free asset mapped for source "
                f"'{lookup_source}'. Add it to configs/riskfree.ini or pin "
                "risk_free_ticker to an explicit source|ticker."
            )

        mapped_head, mapped_tail_separator, mapped_tail = mapped_token.partition(">")
        mapped_ticker = mapped_head.split(":", 1)[0].strip()
        original_bounds = ":".join(ticker_and_bounds[1:])
        if len(ticker_and_bounds) > 1:
            rewritten_head = f"{lookup_source}|{mapped_ticker}:{original_bounds}"
        else:
            rewritten_head = f"{lookup_source}|{mapped_head.strip()}"

        if tail_separator:
            return f"{rewritten_head}>{original_tail}"
        if mapped_tail_separator:
            return f"{rewritten_head}>{mapped_tail}"
        return rewritten_head

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    def validate_model_references(
        self,
        model: Model,
        *,
        config_dir: Path | None = None,
    ) -> None:
        """Validate MODEL pseudo-source placement, resolution, and identity."""
        reference_fields = self._reference_fields(model)
        model_refs = [config for _, configs in reference_fields for config in configs]
        if not model_refs:
            return

        self._validate_reference_placement(model, reference_fields)

        if model.trade_execution != TRADE_EXECUTION_SIGNAL_CLOSE:
            raise ModelError(
                f"Model '{model.name}': MODEL references require "
                f"trade_execution '{TRADE_EXECUTION_SIGNAL_CLOSE}' "
                f"(got '{model.trade_execution}')"
            )

        self._validate_composite_frequency(model.name, model.trading_frequency)
        self._validate_reference_names(model, model_refs)

        for reference in model_refs:
            self._validate_one_reference(model, reference, config_dir)

    @staticmethod
    def _validate_reference_placement(
        model: Model,
        reference_fields: list[tuple[str, list[TickerConfig]]],
    ) -> None:
        """Enforce MODEL pseudo-source placement by model field."""
        invalid_fields = sorted(
            {
                field_name
                for field_name, configs in reference_fields
                if configs
                and field_name != "benchmark_ticker"
                and not (field_name == "tickers" and model.strategy == "PORTFOLIO")
            }
        )
        if not invalid_fields:
            return
        fields = ", ".join(invalid_fields)
        raise ModelError(
            f"Model '{model.name}': MODEL references are legal only in "
            "'tickers' on a PORTFOLIO model or 'benchmark_ticker' on any model "
            f"(offending field(s): {fields})"
        )

    def _validate_one_reference(
        self,
        model: Model,
        reference: TickerConfig,
        config_dir: Path | None,
    ) -> None:
        """Resolve one flat constituent and validate its cadence."""
        if reference.ticker.casefold() == model.name.casefold():
            raise ModelError(
                f"Model '{model.name}': cannot reference itself as "
                f"MODEL|{reference.ticker}"
            )
        constituent = self._load_unvalidated_reference(reference.ticker, config_dir)
        if self._all_model_configs(constituent):
            raise ModelError(
                f"Model '{model.name}': constituent '{reference.ticker}' contains "
                "a MODEL reference; nested blends are not supported"
            )
        self._validate_constituent_frequency(model, constituent)

    @staticmethod
    def _reference_fields(
        model: Model,
    ) -> list[tuple[str, list[TickerConfig]]]:
        """Return MODEL configs grouped by their Model field."""
        fields = [
            ("tickers", model.tickers),
            ("offensive_tickers", model.offensive_tickers),
            ("defensive_tickers", model.defensive_tickers),
            ("possession_tickers", model.possession_tickers),
            ("risk_free_ticker", [model.risk_free_ticker]),
            ("benchmark_ticker", [model.benchmark_ticker]),
            ("inflation_ticker", [model.inflation_ticker]),
        ]
        return [
            (field_name, [config for config in configs if config.source == "MODEL"])
            for field_name, configs in fields
        ]

    @classmethod
    def _all_model_configs(cls, model: Model) -> list[TickerConfig]:
        """Return every MODEL pseudo-source config on a hydrated model."""
        return [
            config for _, configs in cls._reference_fields(model) for config in configs
        ]

    def _load_unvalidated_reference(
        self,
        reference: str,
        config_dir: Path | None,
    ) -> Model:
        """Hydrate one reference without recursively validating its references."""
        file_path, section_name = self.resolve_reference(
            reference, config_dir=config_dir
        )
        return self.load_section(
            file_path,
            section_name,
            config_dir=config_dir,
            _validate_references=False,
        )

    def _validate_reference_names(
        self,
        model: Model,
        model_refs: list[TickerConfig],
    ) -> None:
        """Reject MODEL column names that collide or are unsafe in Excel."""
        ticker_names = [
            reference.ticker
            for reference in model.tickers
            if reference.source == "MODEL"
        ]
        self._validate_benchmark_reference_spelling(model, ticker_names)

        reserved = self._reserved_reference_names(model)
        for name in (reference.ticker for reference in model_refs):
            if name.casefold() in reserved:
                raise ModelError(
                    f"Model '{model.name}': MODEL reference '{name}' collides "
                    "with a reserved output name or real ticker"
                )
            if not self._is_safe_excel_name(name):
                raise ModelError(
                    f"Model '{model.name}': MODEL reference '{name}' is not a "
                    "safe Excel worksheet name"
                )

    @staticmethod
    def _validate_benchmark_reference_spelling(
        model: Model,
        ticker_names: list[str],
    ) -> None:
        """Require one spelling when a MODEL benchmark is also a constituent."""
        benchmark = model.benchmark_ticker
        if benchmark.source != "MODEL":
            return
        folded = benchmark.ticker.casefold()
        if any(
            name.casefold() == folded and name != benchmark.ticker
            for name in ticker_names
        ):
            raise ModelError(
                f"Model '{model.name}': MODEL benchmark '{benchmark.ticker}' "
                "matches a MODEL constituent with different spelling; use the "
                "exact same spelling in 'tickers' and 'benchmark_ticker'"
            )

    @staticmethod
    def _reserved_reference_names(model: Model) -> set[str]:
        real_groups = (
            model.tickers,
            model.possession_tickers,
            model.offensive_tickers,
            model.defensive_tickers,
            [model.risk_free_ticker, model.benchmark_ticker, model.inflation_ticker],
        )
        real_names = {
            config.ticker.casefold()
            for configs in real_groups
            for config in configs
            if config.source != "MODEL"
        }
        return {
            "model",
            "offensive",
            "defensive",
            *(name.casefold() for name in RESULT_WORKSHEET_NAMES),
            *real_names,
        }

    @staticmethod
    def _is_safe_excel_name(name: str) -> bool:
        return (
            len(name) <= 31
            and not any(character in name for character in "[]:*?/\\")
            and not name.startswith("'")
            and not name.endswith("'")
            # Excel reserves the sheet name "History" for VBA; xlsxwriter
            # rejects it at workbook-write time, after the full backtest.
            and name.casefold() != "history"
        )

    def _validate_constituent_frequency(
        self,
        composite: Model,
        constituent: Model,
    ) -> None:
        """Enforce the closed v1 composite cadence domain and ordering."""
        self._validate_composite_frequency(
            constituent.name,
            constituent.trading_frequency,
        )
        composite_frequency = _normalize_trading_frequency(composite.trading_frequency)
        constituent_frequency = _normalize_trading_frequency(
            constituent.trading_frequency
        )
        if (
            composite_frequency.startswith("W-")
            and constituent_frequency.startswith("W-")
            and composite_frequency != constituent_frequency
        ):
            raise ModelError(
                f"Model '{composite.name}': weekly frequency "
                f"'{composite_frequency}' does not align with constituent "
                f"'{constituent.name}' frequency '{constituent_frequency}'"
            )
        if (
            _COMPOSITE_FREQUENCY_RANK[composite_frequency]
            < _COMPOSITE_FREQUENCY_RANK[constituent_frequency]
        ):
            raise ModelError(
                f"Model '{composite.name}': trading_frequency "
                f"'{composite_frequency}' is finer than constituent "
                f"'{constituent.name}' frequency '{constituent_frequency}'"
            )

    @staticmethod
    def _validate_composite_frequency(model_name: str, frequency: str) -> None:
        normalized = _normalize_trading_frequency(frequency)
        if normalized not in _COMPOSITE_TRADING_FREQUENCIES:
            raise ModelError(
                f"Model '{model_name}': trading_frequency '{frequency}' is outside "
                f"the composite v1 domain {sorted(_COMPOSITE_TRADING_FREQUENCIES)}"
            )

    def _validate_lbp(
        self,
        lengths: list[int],
        units: list[str],
        weights: list[int],
        model_name: str,
        context: str,
    ) -> None:
        if not lengths:
            return

        if not (len(lengths) == len(units) == len(weights)):
            raise ModelError(
                f"Model '{model_name}': {context} lbp_lengths, lbp_units, and "
                f"lbp_weights must have the same number of entries "
                f"(got {len(lengths)}, {len(units)}, {len(weights)})"
            )

        weight_sum = sum(weights)
        if weight_sum != 100:
            raise ModelError(
                f"Model '{model_name}': {context} lbp_weights must sum to 100 "
                f"(got {weight_sum})"
            )

        bad_units = sorted(set(units) - _VALID_LBP_UNITS)
        if bad_units:
            raise ModelError(
                f"Model '{model_name}': {context} lbp_units must be one of "
                f"{sorted(_VALID_LBP_UNITS)} (got unsupported {bad_units})"
            )

    def _validate_weekly_unit_frequency(
        self,
        model_name: str,
        trading_frequency: str,
        taa_config: TaaConfig,
    ) -> None:
        """Require every weekly-unit LBP to inherit an explicit weekday grid."""
        if trading_frequency in _WEEKLY_TRADING_FREQUENCIES:
            return

        configs = (
            ("default", taa_config.default_lbp),
            ("possession", taa_config.possession_lbp),
            ("offensive", taa_config.offensive_lbp),
            ("defensive", taa_config.defensive_lbp),
        )
        for context, config in configs:
            if config is not None and "W" in config.units:
                raise ModelError(
                    f"Model '{model_name}': {context} LBP units {config.units} "
                    f"require a weekly trading_frequency, got "
                    f"{trading_frequency!r}. Use W-MON through W-FRI, or use "
                    "only D/M LBP units."
                )
