from __future__ import annotations

import logging
from pathlib import Path

from tassall.contracts import Model, PriceData
from tassall.market_data import build_registry, build_fetcher, MarketData
from tassall.model_store.model_store import ModelStore
from tassall.strategies import STRATEGY_REGISTRY

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Sub-monthly trading frequency aliases.
# If any source is monthly-native ("ME") and the model uses one of these
# trading frequencies, it is incompatible — there is no sub-monthly signal
# to act on from a monthly data series.
# Add aliases here as new pandas offset strings are encountered.
# ---------------------------------------------------------------------------
_SUB_MONTHLY_FREQUENCIES: frozenset[str] = frozenset({
    "D",     # calendar daily
    "B",     # business daily
    "W",     # weekly (generic)
    "W-MON", "W-TUE", "W-WED", "W-THU", "W-FRI",  # weekly anchored
    "QS",    # quarter-start (sub-monthly relative to a monthly source)
    "Q",     # quarter-end
})

# LBP unit strings that are sub-monthly.
_SUB_MONTHLY_LBP_UNITS: frozenset[str] = frozenset({"D", "B", "W"})


class FrequencyCompatibilityError(ValueError):
    """
    Raised when monthly-native source data is combined with a model
    configuration that requires sub-monthly resolution.

    Caught per-model in Orchestrator.run() — one model's incompatibility
    does not abort the batch run.
    """


class Orchestrator:
    def __init__(
        self,
        cache_dir: Path = Path("data/cache"),
        force_refresh: bool = False,
    ) -> None:
        self.model_store = ModelStore()

        # build_registry() picks up YF, FRED (if key set), and private sources (PV, etc.)
        self._registry = build_registry()
        fetcher = build_fetcher(
            registry=self._registry,
            cache_dir=cache_dir,
            force_refresh=force_refresh,
        )
        # Pass registry so MarketData can read native_frequency per source
        # and populate PriceData.source_frequencies.
        self.market_data = MarketData(fetcher=fetcher, registry=self._registry)

    def run(
        self,
        model_names: list[str],
        config_dir: Path | None = None,
    ) -> None:
        for model_name in model_names:
            try:
                config = self.model_store.load(model_name, config_dir=config_dir)

                strategy_class = STRATEGY_REGISTRY.get(config.strategy)
                if strategy_class is None:
                    raise ValueError(
                        f"Unknown strategy: '{config.strategy}'. "
                        f"Registered: {list(STRATEGY_REGISTRY.keys())}"
                    )

                prices = self.market_data.fetch(config)

                # Cross-layer compatibility check: runs immediately after fetch,
                # before any indicator computation, so mismatches fail fast
                # with a clear error rather than producing silently wrong results.
                Orchestrator.validate_frequency_compatibility(prices, config)

                # Downstream layers not yet wired — print confirmation for now
                print(f"[{model_name}] PriceData: {len(prices.tickers)} tickers, "
                      f"{prices.date_range[0]} → {prices.date_range[1]}, "
                      f"{len(prices.prices)} rows")

            except Exception as e:
                print(f"ERROR [{model_name}]: {e}")
                continue

    @staticmethod
    def validate_frequency_compatibility(prices: PriceData, model: Model) -> None:
        """
        Assert that source data frequencies are compatible with the model's
        trading frequency and indicator lookback units.

        Rule: if any ticker's source is monthly-native ("ME"), the model may
        only use monthly trading frequency ("ME") and monthly LBP units ("M").
        Sub-monthly trading or sub-monthly lookback units cannot be satisfied
        by a monthly data series and will produce silently incorrect results
        if not caught here.

        This check is intentionally conservative: a single monthly-native
        ticker in the model restricts the entire model. This is correct —
        the monthly ticker participates in ranking and possession logic, so
        its data frequency constrains the whole pipeline.

        Args:
            prices: PriceData returned by MarketData.fetch(), with
                    source_frequencies populated.
            model:  The fully hydrated Model for this run.

        Raises:
            FrequencyCompatibilityError: If any incompatibility is detected.
                The error message names the offending tickers and the
                incompatible setting so the user can fix the model config.
        """
        monthly_tickers = [
            ticker
            for ticker, freq in prices.source_frequencies.items()
            if freq == "ME"
        ]

        if not monthly_tickers:
            return  # all-daily data: no restrictions

        # Check trading frequency
        if model.trading_frequency in _SUB_MONTHLY_FREQUENCIES:
            raise FrequencyCompatibilityError(
                f"Model '{model.name}' uses trading_frequency='{model.trading_frequency}' "
                f"but the following tickers are from monthly-native sources and cannot "
                f"support sub-monthly trading: {sorted(monthly_tickers)}. "
                f"Set trading_frequency to 'ME' or switch to a daily data source."
            )

        # Check LBP units across all universes — collect all units in use
        from tassall.contracts import Universe
        all_lbp_units: set[str] = set()
        for universe in Universe:
            _, units, _, _ = model.lbp(universe)
            all_lbp_units.update(units)

        bad_units = all_lbp_units & _SUB_MONTHLY_LBP_UNITS
        if bad_units:
            raise FrequencyCompatibilityError(
                f"Model '{model.name}' uses LBP unit(s) {sorted(bad_units)} "
                f"which require sub-monthly data resolution, but the following "
                f"tickers are from monthly-native sources: {sorted(monthly_tickers)}. "
                f"Use only 'M' (monthly) LBP units with monthly-native sources."
            )