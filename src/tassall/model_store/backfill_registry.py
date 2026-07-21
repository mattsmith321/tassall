from __future__ import annotations

import configparser
from pathlib import Path


class BackfillRegistry:
    """
    Loads the project-level backfill chain registry from the configured model
    support-file root (``configs/backfills.ini`` by default).

    The registry maps a primary ticker symbol to the tail of its default
    backfill chain — i.e. everything after the first > in the full chain token.

    Example entry in backfills.ini:
        SPY = SPY>VFINX
    lookup("SPY") returns "VFINX"  (the tail only — primary is already known)

    If backfills.ini does not exist, the registry is empty and all lookups
    return None. This is not an error — the file is optional.
    """

    REGISTRY_PATH = Path("configs/backfills.ini")

    def __init__(self, registry_path: Path | None = None) -> None:
        self._registry_path = (
            Path(registry_path)
            if registry_path is not None
            else self.REGISTRY_PATH
        )
        self._tails: dict[str, str] = {}
        self._load()

    def _load(self) -> None:
        if not self._registry_path.exists():
            return
        config = configparser.ConfigParser(interpolation=None)
        config.read(self._registry_path, encoding="utf-8")
        if "BACKFILLS" not in config:
            return
        for primary, chain_token in config["BACKFILLS"].items():
            primary = primary.upper().strip()
            chain_token = chain_token.strip()
            if ">" not in chain_token:
                continue
            _, tail = chain_token.split(">", 1)
            tail = tail.strip()
            if tail:
                self._tails[primary] = tail

    def lookup(self, ticker: str) -> str | None:
        """
        Return the backfill tail token for ticker, or None if not registered.

        Args:
            ticker: The canonical/primary ticker symbol (e.g. "SPY").

        Returns:
            The tail of the registered chain (e.g. "VFINX") or None.
        """
        return self._tails.get(ticker.upper())
