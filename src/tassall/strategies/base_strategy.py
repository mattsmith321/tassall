from abc import ABC, abstractmethod

from tassall.contracts import (
    ModelConfig,
    IndicatorData,
    SignalData,
    DecisionData,
)


class BaseStrategy(ABC):
    """Abstract base class for all TASSALL strategies.

    A strategy defines the algorithm: how indicators are interpreted,
    how assets are ranked, and how possession is determined.

    A model is a parameterized instance of a strategy — defined in config,
    not here. Strategy is the class; model is the constructor arguments.
    """

    @abstractmethod
    def compute_signals(
        self, indicators: IndicatorData, config: ModelConfig
    ) -> SignalData:
        raise NotImplementedError

    @abstractmethod
    def compute_decisions(
        self, signals: SignalData, config: ModelConfig
    ) -> DecisionData:
        raise NotImplementedError