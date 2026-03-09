from tassall.contracts import ModelConfig
from tassall.market_data import MarketDataLayer
from tassall.strategy_store import StrategyStoreLayer
from tassall.indicators import IndicatorLayer
from tassall.signals import SignalLayer
from tassall.decisions import DecisionLayer
from tassall.allocation import AllocationLayer
from tassall.simulation import SimulationLayer
from tassall.analytics import AnalyticsLayer
from tassall.presentation import CliPresenter
from tassall.strategies import STRATEGY_REGISTRY


class Orchestrator:
    """Coordinates the full backtest pipeline. No I/O concerns.

    CLI and Web UI are thin wrappers around this class.
    """

    def __init__(self) -> None:
        self.strategy_store = StrategyStoreLayer()
        self.market_data    = MarketDataLayer()
        self.indicators     = IndicatorLayer()
        self.signals        = SignalLayer()
        self.decisions      = DecisionLayer()
        self.allocation     = AllocationLayer()
        self.simulation     = SimulationLayer()
        self.analytics      = AnalyticsLayer()
        self.presenter      = CliPresenter()

    def run(self, config_path: str, model_names: list[str]) -> None:
        for model_name in model_names:
            try:
                config = self.strategy_store.load(config_path, model_name)

                strategy_class = STRATEGY_REGISTRY.get(config.strategy)
                if strategy_class is None:
                    raise ValueError(
                        f"Unknown strategy: '{config.strategy}'. "
                        f"Registered: {list(STRATEGY_REGISTRY.keys())}"
                    )

                prices     = self.market_data.fetch(config)
                indicators = self.indicators.compute(prices, config)
                signals    = self.signals.compute(indicators, config)
                decisions  = self.decisions.compute(signals, config)
                allocation = self.allocation.compute(decisions, config)
                result     = self.simulation.run(allocation, prices, config)
                metrics    = self.analytics.compute(result, config)

                self.strategy_store.save_result(model_name, metrics)
                self.presenter.render(result, metrics)

            except Exception as e:
                print(f"ERROR [{model_name}]: {e}")
                continue