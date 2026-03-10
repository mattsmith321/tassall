from __future__ import annotations

import configparser
from datetime import date
from pathlib import Path

from tassall.contracts import ModelConfig, TickerConfig, Universe


class ModelStoreError(Exception):
    """Raised when a model config cannot be loaded or parsed."""


class ModelStoreLayer:
    """
    Loads ModelConfig objects from INI files.

    File layout:
        configs/defaults.ini          — shared [DEFAULT] section
        configs/reference/<name>.ini  — committed reference models
        configs/private/<name>.ini    — proprietary models (gitignored)

    Usage:
        store = ModelStoreLayer()
        config = store.load("TDM")
        config = store.load("TDM", config_dir=Path("configs/private"))
    """

    DEFAULTS_PATH = Path("configs/defaults.ini")

    def load(
        self,
        model_name: str,
        config_dir: Path | None = None,
    ) -> ModelConfig:
        """
        Load and return a fully hydrated ModelConfig for the given model name.

        Searches config_dir for <model_name>.ini (case-insensitive filename).
        If config_dir is not specified, searches configs/reference/ then
        configs/private/ in that order.

        Raises ModelStoreError on missing file, missing required field,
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
                raise ModelStoreError(
                    f"Model '{model_name}': file not found at '{path}'"
                )
            return path

        # Search reference then private
        for candidate_dir in (Path("configs/reference"), Path("configs/private")):
            path = candidate_dir / filename
            if path.exists():
                return path

        raise ModelStoreError(
            f"Model '{model_name}': '{filename}' not found in "
            f"configs/reference/ or configs/private/"
        )

    def _read_ini(self, model_name: str, ini_path: Path) -> configparser.SectionProxy:
        config = configparser.ConfigParser(interpolation=None)
        config.read([self.DEFAULTS_PATH, ini_path])

        if model_name not in config:
            raise ModelStoreError(
                f"Model '{model_name}': section '[{model_name}]' not found in '{ini_path}'"
            )

        return config[model_name]

    # ------------------------------------------------------------------
    # Hydration
    # ------------------------------------------------------------------

    def _hydrate(self, model_name: str, raw: configparser.SectionProxy) -> ModelConfig:
        try:
            # Required fields — no defaults in ModelConfig
            description = self._require(raw, "description", model_name)
            strategy    = self._require(raw, "strategy", model_name)

            # LBP defaults — parse first so warmup_periods can be derived
            lbp_lengths  = self._parse_int_list(raw, "lbp_lengths", model_name)
            lbp_units    = self._parse_str_list(raw, "lbp_units")
            lbp_weights  = self._parse_int_list(raw, "lbp_weights", model_name)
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

            # Validate any per-universe overrides that are present
            for universe in (Universe.POSSESSION, Universe.OFFENSIVE, Universe.DEFENSIVE):
                u = universe.value
                u_lengths  = locals()[f"{u}_lbp_lengths"]
                u_units    = locals()[f"{u}_lbp_units"]
                u_weights  = locals()[f"{u}_lbp_weights"]
                if any(x is not None for x in (u_lengths, u_units, u_weights)):
                    self._validate_lbp(
                        u_lengths or lbp_lengths,
                        u_units   or lbp_units,
                        u_weights or lbp_weights,
                        model_name,
                        f"{u} override",
                    )

            # Derive warmup_periods from max lbp_length — not read from config
            warmup_periods = max(lbp_lengths) if lbp_lengths else 0

            return ModelConfig(
                # Identity
                name=model_name,
                description=description,
                strategy=strategy,
                link=raw.get("link") or None,

                # Universe definitions
                possession_tickers=self._parse_ticker_list(raw, "possession_tickers"),
                offensive_tickers=self._parse_ticker_list(raw, "offensive_tickers"),
                defensive_tickers=self._parse_ticker_list(raw, "defensive_tickers"),

                # Execution parameters
                trading_frequency=raw.get("trading_frequency", "ME").strip(),
                num_assets=int(raw.get("num_assets", 1)),
                warmup_periods=warmup_periods,

                # LBP defaults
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
                risk_free_ticker=raw.get("risk_free_ticker", "").strip(),
                benchmark_ticker=raw.get("benchmark_ticker", "").strip(),

                # Output parameters
                output_path=raw.get("output_path", "").strip(),
                timestamp_format=raw.get("timestamp_format", "%Y%m%d_%H%M%S").strip(),
                data_source=raw.get("data_source", "yfinance").strip(),
            )

        except ModelStoreError:
            raise
        except Exception as exc:
            raise ModelStoreError(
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
            raise ModelStoreError(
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
            raise ModelStoreError(
                f"Model '{model_name}': required field '{key}' is missing or empty"
            )
        try:
            return date.fromisoformat(raw_value)
        except ValueError:
            raise ModelStoreError(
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
            raise ModelStoreError(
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
            raise ModelStoreError(
                f"Model '{model_name}': '{key}' contains non-integer value in '{value}'"
            )

    def _parse_ticker_list(
        self,
        raw: configparser.SectionProxy,
        key: str,
    ) -> list[TickerConfig]:
        value = raw.get(key, "").strip()
        if not value:
            return []
        return [self._parse_ticker(token) for token in value.split()]

    def _parse_ticker(self, token: str) -> TickerConfig:
        """
        Parse a ticker token into a TickerConfig.

        Supported formats:
            VFINX                        — no date constraints
            VFINX:1988-01-01:            — valid_from only
            VFINX::2005-12-31            — valid_to only
            VFINX:1988-01-01:2005-12-31  — both
        """
        parts = token.split(":")
        ticker = parts[0].strip()

        valid_from = None
        valid_to   = None

        if len(parts) >= 2 and parts[1].strip():
            try:
                valid_from = date.fromisoformat(parts[1].strip())
            except ValueError:
                raise ModelStoreError(
                    f"Ticker '{token}': valid_from '{parts[1].strip()}' "
                    f"is not a valid date — expected YYYY-MM-DD"
                )

        if len(parts) >= 3 and parts[2].strip():
            try:
                valid_to = date.fromisoformat(parts[2].strip())
            except ValueError:
                raise ModelStoreError(
                    f"Ticker '{token}': valid_to '{parts[2].strip()}' "
                    f"is not a valid date — expected YYYY-MM-DD"
                )

        return TickerConfig(ticker=ticker, valid_from=valid_from, valid_to=valid_to)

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
            return  # nothing to validate

        if not (len(lengths) == len(units) == len(weights)):
            raise ModelStoreError(
                f"Model '{model_name}': {context} lbp_lengths, lbp_units, and "
                f"lbp_weights must have the same number of entries "
                f"(got {len(lengths)}, {len(units)}, {len(weights)})"
            )

        weight_sum = sum(weights)
        if weight_sum != 100:
            raise ModelStoreError(
                f"Model '{model_name}': {context} lbp_weights must sum to 100 "
                f"(got {weight_sum})"
            )