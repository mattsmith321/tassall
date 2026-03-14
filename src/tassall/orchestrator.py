from __future__ import annotations

import logging
from pathlib import Path

from tassall.contracts import Model, PriceData
from tassall.market_data import build_registry, build_fetcher, MarketData
from tassall.model_store.model_store import ModelStore
from tassall.strategies import STRATEGY_REGISTRY
from tassall.indicators.indicators import IndicatorLayer
from tassall.signals.signals import SignalLayer

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Sub-monthly trading frequency aliases.
# ---------------------------------------------------------------------------
_SUB_MONTHLY_FREQUENCIES: frozenset[str] = frozenset({
    "D", "B",
    "W", "W-MON", "W-TUE", "W-WED", "W-THU", "W-FRI",
    "QS", "Q",
})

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

        self._registry = build_registry()
        fetcher = build_fetcher(
            registry=self._registry,
            cache_dir=cache_dir,
            force_refresh=force_refresh,
        )
        self.market_data = MarketData(fetcher=fetcher, registry=self._registry)
        self.indicator_layer = IndicatorLayer()
        self.signal_layer = SignalLayer()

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

                Orchestrator.validate_frequency_compatibility(prices, config)

                indicators = self.indicator_layer.compute(prices, config)

                signals = self.signal_layer.compute(indicators, config)

                # Downstream layers not yet wired — print confirmation for now
                print(f"[{model_name}] PriceData:    {len(prices.tickers)} tickers, "
                      f"{prices.date_range[0]} → {prices.date_range[1]}, "
                      f"{len(prices.prices)} rows")
                for universe, df in indicators.by_universe.items():
                    n_valid = df.dropna().shape[0] if not df.empty else 0
                    print(f"[{model_name}] Indicators [{universe}]: "
                          f"{df.shape[1]} columns, {n_valid} non-warmup rows")
                poss_df = signals.by_universe["possession"]
                off_df  = signals.by_universe["offensive"]
                def_df  = signals.by_universe["defensive"]
                print(f"[{model_name}] Signals [possession]: "
                      f"offensive={( poss_df['next_possession'] == 'offensive').sum()}, "
                      f"defensive={(poss_df['next_possession'] == 'defensive').sum()} periods")
                print(f"[{model_name}] Signals [offensive]:  "
                      f"{off_df['next_asset_1'].dropna().nunique()} unique asset(s) selected")
                print(f"[{model_name}] Signals [defensive]:  "
                      f"{def_df['next_asset_1'].dropna().nunique()} unique asset(s) selected")

            except Exception as e:
                logger.exception(f"[{model_name}] failed")
                print(f"ERROR [{model_name}]: {e}")
                continue

    @staticmethod
    def validate_frequency_compatibility(prices: PriceData, model: Model) -> None:
        """
        Assert that source data frequencies are compatible with the model's
        trading frequency and indicator lookback units.

        Raises FrequencyCompatibilityError if any incompatibility is detected.
        """
        monthly_tickers = [
            ticker
            for ticker, freq in prices.source_frequencies.items()
            if freq == "ME"
        ]

        if not monthly_tickers:
            return

        if model.trading_frequency in _SUB_MONTHLY_FREQUENCIES:
            raise FrequencyCompatibilityError(
                f"Model '{model.name}' uses trading_frequency='{model.trading_frequency}' "
                f"but the following tickers are from monthly-native sources and cannot "
                f"support sub-monthly trading: {sorted(monthly_tickers)}. "
                f"Set trading_frequency to 'ME' or switch to a daily data source."
            )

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