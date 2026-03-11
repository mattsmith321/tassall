from __future__ import annotations

from pathlib import Path

from tassall.market_data import build_registry, build_fetcher, MarketData
from tassall.model_store.model_store import ModelStore
from tassall.strategies import STRATEGY_REGISTRY


class Orchestrator:
    def __init__(
        self,
        cache_dir: Path = Path("data/cache"),
        force_refresh: bool = False,
    ) -> None:
        self.model_store = ModelStore()

        # build_registry() picks up YF, FRED (if key set), and private sources (PV, etc.)
        registry = build_registry()
        fetcher = build_fetcher(
            registry=registry,
            cache_dir=cache_dir,
            force_refresh=force_refresh,
        )
        self.market_data = MarketData(fetcher=fetcher)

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

                # Downstream layers not yet wired — print confirmation for now
                print(f"[{model_name}] PriceData: {len(prices.tickers)} tickers, "
                      f"{prices.date_range[0]} → {prices.date_range[1]}, "
                      f"{len(prices.prices)} rows")

            except Exception as e:
                print(f"ERROR [{model_name}]: {e}")
                continue