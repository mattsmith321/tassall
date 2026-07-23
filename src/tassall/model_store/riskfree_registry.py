from __future__ import annotations

import configparser
from pathlib import Path

_DEFAULT_RISK_FREE_MAP = {
    "PV": "CASHX",
    "TIINGO": "BIL>FRED|DTB3",
    "YF": "BIL>FRED|DTB3",
}


class RiskFreeRegistryError(ValueError):
    """Raised when a configured risk-free mapping is invalid."""


class RiskFreeRegistry:
    """
    Resolve the logical RISKFREE token to a source-specific ticker token.

    Built-in mappings remain available when ``riskfree.ini`` is absent. A
    ``[RISK_FREE]`` section in the configured file overrides or extends those
    defaults. Map values are source-less ticker tokens and may include an
    inline backfill chain.
    """

    REGISTRY_PATH = Path("configs/riskfree.ini")

    def __init__(self, registry_path: Path | None = None) -> None:
        self._registry_path = (
            Path(registry_path) if registry_path is not None else self.REGISTRY_PATH
        )
        self._tokens = dict(_DEFAULT_RISK_FREE_MAP)
        self._load()

    def _load(self) -> None:
        if not self._registry_path.exists():
            return

        config = configparser.ConfigParser(interpolation=None)
        config.read(self._registry_path, encoding="utf-8")
        if "RISK_FREE" not in config:
            return

        for source, token in config["RISK_FREE"].items():
            normalized_source = source.strip().upper()
            normalized_token = token.strip()
            self._validate_mapping(normalized_source, normalized_token)
            self._tokens[normalized_source] = normalized_token

    @staticmethod
    def _validate_mapping(source: str, token: str) -> None:
        if not source:
            raise RiskFreeRegistryError("RISK_FREE source key must not be empty")
        if not token:
            raise RiskFreeRegistryError(
                f"RISK_FREE mapping for source '{source}' must not be empty"
            )

        components = token.split(">")
        primary = components[0].strip()
        if not primary:
            raise RiskFreeRegistryError(
                f"RISK_FREE mapping for source '{source}' has an empty primary ticker"
            )
        if "|" in primary:
            raise RiskFreeRegistryError(
                f"RISK_FREE mapping for source '{source}' must not prefix its "
                f"primary ticker with a source: {token!r}"
            )

        for index, component in enumerate(components):
            component = component.strip()
            if not component:
                if index == len(components) - 1:
                    continue
                raise RiskFreeRegistryError(
                    f"RISK_FREE mapping for source '{source}' contains an empty "
                    f"backfill component: {token!r}"
                )
            ticker_part = component.split("|", 1)[-1]
            ticker = ticker_part.split(":", 1)[0].strip().upper()
            if ticker == "RISKFREE":
                raise RiskFreeRegistryError(
                    f"RISK_FREE mapping for source '{source}' must not contain "
                    f"RISKFREE: {token!r}"
                )

    def lookup(self, source: str) -> str | None:
        """Return the mapped source-less ticker token, if configured."""
        return self._tokens.get(source.strip().upper())
