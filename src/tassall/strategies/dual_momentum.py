from tassall.contracts import Model, IndicatorData, SignalData, DecisionData
from tassall.strategies.base_strategy import BaseStrategy
from tassall.strategies import STRATEGY_REGISTRY


class ExtendedDualMomentum(BaseStrategy):
    """Extended Dual Momentum strategy (XDM).

    Implements relative and absolute momentum across offensive,
    defensive, and possession universes.
    """

    def compute_signals(
        self, indicators: IndicatorData, config: Model
    ) -> SignalData:
        raise NotImplementedError

    def compute_decisions(
        self, signals: SignalData, config: Model
    ) -> DecisionData:
        raise NotImplementedError


STRATEGY_REGISTRY["XDM"] = ExtendedDualMomentum