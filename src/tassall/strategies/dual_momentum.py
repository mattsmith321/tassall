from tassall.contracts import Model, IndicatorData, SignalData, DecisionData
from tassall.strategies.base_strategy import TAABaseStrategy


class ExtendedDualMomentum(TAABaseStrategy):
    """Extended Dual Momentum strategy (XDM).

    Implements relative and absolute momentum across offensive,
    defensive, and possession universes using the full TAA pipeline.
    Signal and Decision logic is delegated to the injected layers.
    """

    def compute_signals(
        self, indicators: IndicatorData, model: Model
    ) -> SignalData:
        return self.signal_layer.compute(indicators, model)

    def compute_decisions(
        self, signals: SignalData, model: Model
    ) -> DecisionData:
        return self.decision_layer.compute(signals, model)
