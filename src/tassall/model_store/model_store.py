"""
model_store.py — ModelStore: loads Model objects from INI files.

Ticker parsing supports SOURCE:TICKER prefix syntax for per-ticker data
source routing. The prefix must match a key in the SOURCE_REGISTRY.

Examples:
    VFINX              — uses model-level source default
    PV:CASH            — uses PortfolioVisualizer source
    FRED:DTB3          — uses FRED source
    YF:VFINX           — explicitly uses YFinance (same as no prefix if default is YF)

Date constraints use additional colon-separated fields:
    VFINX:1988-01-01:            — valid_from only (no source prefix)
    PV:CASH::2005-12-31          — PV source, valid_to only
    YF:SPY:1994-01-01:           — YF source, valid_from only
    YF:VFINX:1988-01-01:1999-12-31 — YF source, both bounds

Full token grammar:
    [SOURCE:]TICKER[:VALID_FROM[:VALID_TO]]

Where SOURCE is any registered source key (YF, FRED, PV, ...).
Detection: if the first colon-delimited segment is NOT a valid date and
NOT the ticker itself with no prefix, it is treated as a source key.
In practice: if the first segment is 1-8 uppercase/digit chars and does
not look like a date (YYYY-MM-DD), it's a source prefix.
"""

from __future__ import annotations

import configparser
import re
from datetime import date
from pathlib import Path

from tassall.contracts import Model, TickerConfig, Universe
from tassall.model_store.backfill_registry import BackfillRegistry


# Pattern that matches a date string YYYY-MM-DD — used in ticker date parsing.
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ModelError(Exception):
    """Raised when a model config cannot be loaded or parsed."""


class ModelStore:
    """
    Loads Model objects from INI files.

    File layout:
        configs/defaults.ini          — shared [DEFAULT] section
        configs/reference/<n>.ini     — committed reference models
        configs/private/<n>.ini       — proprietary models (gitignored)

    Usage:
        store = ModelStore()
        model = store.load("TDM")
        model = store.load("TDM", config_dir=Path("configs/private"))
    """

    DEFAULTS_PATH = Path("configs/defaults.ini")

    def __init__(self) -> None:
        self._backfill_registry = BackfillRegistry()

    def load(
        self,
        model_name: str,
        config_dir: Path | None = None,
    ) -> Model:
        """
        Load and return a fully hydrated Model for the given model name.

        Searches config_dir for <model_name>.ini (case-insensitive filename).
        If config_dir is not specified, searches configs/reference/ then
        configs/private/ in that order.

        Raises ModelError on missing file, missing required field,
        unknown strategy key, or any parse failure.
        """
        ini_path = self._find_ini(model_name, config_dir)
        raw = self._read_ini(model_name, ini_path)
        return self._hydrate(model_name, raw)

    # ------------------------------------------------------------------
    # File resolution
    # ------------------------------------------------------------------

    def _find_ini(self, model_name: str, config_dir: Path | None) -> Path:
        filename = f"{model_name.lower()}.ini"

        if config_dir is not None:
            path = config_dir / filename
            if not path.exists():
                raise ModelError(
                    f"Model '{model_name}': file not found at '{path}'"
                )
            return path

        for candidate_dir in (Path("configs/reference"), Path("configs/private")):
            path = candidate_dir / filename
            if path.exists():
                return path

        raise ModelError(
            f"Model '{model_name}': '{filename}' not found in "
            f"configs/reference/ or configs/private/"
        )

    def _read_ini(self, model_name: str, ini_path: Path) -> configparser.SectionProxy:
        config = configparser.ConfigParser(interpolation=None)
        config.read([self.DEFAULTS_PATH, ini_path])

        if model_name not in config:
            raise ModelError(
                f"Model '{model_name}': section '[{model_name}]' not found in '{ini_path}'"
            )

        return config[model_name]

    # ------------------------------------------------------------------
    # Hydration
    # ------------------------------------------------------------------

    def _hydrate(self, model_name: str, raw: configparser.SectionProxy) -> Model:
        try:
            # Required fields
            description = self._require(raw, "description", model_name)
            strategy    = self._require(raw, "strategy", model_name)

            # source must be resolved before parsing any tickers
            source = raw.get("source", "YF").strip().upper()

            # LBP defaults — parse first so warmup_periods can be derived
            lbp_lengths   = self._parse_int_list(raw, "lbp_lengths", model_name)
            lbp_units     = self._parse_str_list(raw, "lbp_units")
            lbp_weights   = self._parse_int_list(raw, "lbp_weights", model_name)
            lbp_weighting = raw.get("lbp_weighting", "PERF").strip()

            self._validate_lbp(lbp_lengths, lbp_units, lbp_weights, model_name, "default")

            # Per-universe LBP overrides
            possession_lbp_lengths   = self._parse_int_list_optional(raw, "possession_lbp_lengths", model_name)
            possession_lbp_units     = self._parse_str_list_optional(raw, "possession_lbp_units")
            possession_lbp_weights   = self._parse_int_list_optional(raw, "possession_lbp_weights", model_name)
            possession_lbp_weighting = raw.get("possession_lbp_weighting") or None

            offensive_lbp_lengths    = self._parse_int_list_optional(raw, "offensive_lbp_lengths", model_name)
            offensive_lbp_units      = self._parse_str_list_optional(raw, "offensive_lbp_units")
            offensive_lbp_weights    = self._parse_int_list_optional(raw, "offensive_lbp_weights", model_name)
            offensive_lbp_weighting  = raw.get("offensive_lbp_weighting") or None

            defensive_lbp_lengths    = self._parse_int_list_optional(raw, "defensive_lbp_lengths", model_name)
            defensive_lbp_units      = self._parse_str_list_optional(raw, "defensive_lbp_units")
            defensive_lbp_weights    = self._parse_int_list_optional(raw, "defensive_lbp_weights", model_name)
            defensive_lbp_weighting  = raw.get("defensive_lbp_weighting") or None

            # Validate per-universe overrides that are present
            for universe in (Universe.POSSESSION, Universe.OFFENSIVE, Universe.DEFENSIVE):
                u = universe.value
                u_lengths = locals()[f"{u}_lbp_lengths"]
                u_units   = locals()[f"{u}_lbp_units"]
                u_weights = locals()[f"{u}_lbp_weights"]
                if any(x is not None for x in (u_lengths, u_units, u_weights)):
                    self._validate_lbp(
                        u_lengths or lbp_lengths,
                        u_units   or lbp_units,
                        u_weights or lbp_weights,
                        model_name,
                        f"{u} override",
                    )

            # Derive warmup_periods from max lbp_length
            warmup_periods = max(lbp_lengths) if lbp_lengths else 0

            # Parse tickers into named variables so Portfolio validation can reference counts
            offensive_tickers_parsed = self._parse_ticker_list(raw, "offensive_tickers", source)

            # Possession mode fields
            possession_mode = raw.get("possession_mode", "ABSOLUTE").strip().upper()
            if possession_mode not in ("ABSOLUTE", "BREADTH"):
                raise ModelError(
                    f"Model '{model_name}': 'possession_mode' must be 'ABSOLUTE' or "
                    f"'BREADTH', got {possession_mode!r}"
                )
            possession_breadth_threshold = int(
                raw.get("possession_breadth_threshold", 1)
            )
            if possession_breadth_threshold < 1:
                raise ModelError(
                    f"Model '{model_name}': 'possession_breadth_threshold' must be "
                    f">= 1, got {possession_breadth_threshold}"
                )

            # Portfolio-specific fields
            portfolio_weights   = self._parse_int_list(raw, "portfolio_weights", model_name)
            rebalance_frequency = raw.get("rebalance_frequency", "ME").strip()

            # Portfolio validation
            if strategy == "PORTFOLIO":
                if not portfolio_weights:
                    raise ModelError(
                        f"Model '{model_name}': 'portfolio_weights' is required for "
                        f"PORTFOLIO strategy"
                    )
                if len(portfolio_weights) != len(offensive_tickers_parsed):
                    raise ModelError(
                        f"Model '{model_name}': 'portfolio_weights' has "
                        f"{len(portfolio_weights)} values but 'offensive_tickers' has "
                        f"{len(offensive_tickers_parsed)} — counts must match"
                    )
                if sum(portfolio_weights) != 100:
                    raise ModelError(
                        f"Model '{model_name}': 'portfolio_weights' must sum to 100, "
                        f"got {sum(portfolio_weights)}"
                    )

            return Model(
                # Identity
                name=model_name,
                description=description,
                strategy=strategy,
                link=raw.get("link") or None,

                # Universe definitions — tickers resolved with model source as default
                possession_tickers=self._parse_ticker_list(raw, "possession_tickers", source),
                offensive_tickers=offensive_tickers_parsed,
                defensive_tickers=self._parse_ticker_list(raw, "defensive_tickers", source),

                # Execution parameters
                trading_frequency=raw.get("trading_frequency", "ME").strip(),
                num_assets=int(raw.get("num_assets", 1)),
                warmup_periods=warmup_periods,

                # Possession mode
                possession_mode=possession_mode,
                possession_breadth_threshold=possession_breadth_threshold,

                # Portfolio parameters
                portfolio_weights=portfolio_weights,
                rebalance_frequency=rebalance_frequency,

                # Indicator parameters
                indicators=self._parse_str_list(raw, "indicators"),
                lbp_lengths=lbp_lengths,
                lbp_units=lbp_units,
                lbp_weights=lbp_weights,
                lbp_weighting=lbp_weighting,

                # Per-universe LBP overrides
                possession_lbp_lengths=possession_lbp_lengths,
                possession_lbp_units=possession_lbp_units,
                possession_lbp_weights=possession_lbp_weights,
                possession_lbp_weighting=possession_lbp_weighting,

                offensive_lbp_lengths=offensive_lbp_lengths,
                offensive_lbp_units=offensive_lbp_units,
                offensive_lbp_weights=offensive_lbp_weights,
                offensive_lbp_weighting=offensive_lbp_weighting,

                defensive_lbp_lengths=defensive_lbp_lengths,
                defensive_lbp_units=defensive_lbp_units,
                defensive_lbp_weights=defensive_lbp_weights,
                defensive_lbp_weighting=defensive_lbp_weighting,

                # Decision parameters
                asset_drawdown_threshold=float(raw.get("asset_drawdown_threshold", 0.0)),

                # Simulation parameters
                start_date=self._parse_date(raw, "start_date", model_name),
                end_date=self._parse_date(raw, "end_date", model_name),
                start_balance=float(raw.get("start_balance", 10000.0)),
                risk_free_ticker=self._parse_ticker(
                    raw.get("risk_free_ticker", "PV:CASH").strip(), source
                ),
                benchmark_ticker=self._parse_ticker(
                    raw.get("benchmark_ticker", "YF:VFINX").strip(), source
                ),

                # Data / output parameters
                source=source,
                output_path=raw.get("output_path", "outputs/").strip(),
                timestamp_format=raw.get("timestamp_format", "%Y%m%d_%H%M%S").strip(),
            )

        except ModelError:
            raise
        except Exception as exc:
            raise ModelError(
                f"Model '{model_name}': unexpected error during hydration — {exc}"
            ) from exc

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

    def _parse_date(
        self,
        raw: configparser.SectionProxy,
        key: str,
        model_name: str,
    ) -> date:
        raw_value = raw.get(key, "").strip()
        if not raw_value:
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

    def _parse_ticker(
        self, 
        token: str, 
        default_source: str, 
        _from_registry: bool = False
    ) -> TickerConfig:
        """
        Parse a ticker token into a TickerConfig with source and backfill resolved.

        Token grammar:
            [SOURCE|]TICKER[:VALID_FROM[:VALID_TO]][>BACKFILL_TOKEN]

        The > delimiter introduces an optional backfill chain. BACKFILL_TOKEN is
        itself a full token and is parsed recursively, supporting arbitrary depth:
            SPY>VFINX>LZP|SPY

        Backfill resolution priority:
          1. Inline >CHAIN  — use chain as written; registry bypassed.
          2. Inline > empty — explicit suppression; backfill=None; registry bypassed.
          3. No > present   — consult BackfillRegistry; parse tail if found.

        The > split is performed before | and : so that date bounds and source
        prefixes in backfill tokens are parsed correctly.
        """
        # --- Step 1: Split backfill chain ---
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
                    backfill = self._parse_ticker(registered_tail, default_source, _from_registry=True)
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

        valid_from: date | None = None
        valid_to:   date | None = None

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

        return TickerConfig(
            ticker=ticker,
            source=source,
            valid_from=valid_from,
            valid_to=valid_to,
            backfill=backfill,
        )

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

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