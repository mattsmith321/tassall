from tassall.contracts import ModelConfig, IndicatorData, SignalData, DecisionData
from tassall.strategies.base_strategy import BaseStrategy
from tassall.strategies import STRATEGY_REGISTRY


class ExtendedDualMomentum(BaseStrategy):
    """Extended Dual Momentum strategy (XDM).

    Implements relative and absolute momentum across offensive,
    defensive, and possession universes.
    """

    def compute_signals(
        self, indicators: IndicatorData, config: ModelConfig
    ) -> SignalData:
        raise NotImplementedError

    def compute_decisions(
        self, signals: SignalData, config: ModelConfig
    ) -> DecisionData:
        raise NotImplementedError


STRATEGY_REGISTRY["XDM"] = ExtendedDualMomentum