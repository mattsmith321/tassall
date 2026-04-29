from abc import ABC, abstractmethod

from tassall.contracts import (
    Model,
    PriceData,
    BacktestResult,
    IndicatorData,
    SignalData,
    DecisionData,
)
from tassall.indicators.indicators import IndicatorLayer
from tassall.signals.signals import SignalLayer
from tassall.decisions.decisions import DecisionLayer
from tassall.allocation.allocation import AllocationLayer
from tassall.simulation.simulation import SimulationLayer


class BaseStrategy(ABC):
    """
    Abstract base class for all TASSALL strategies.

    A strategy defines the algorithm and owns its pipeline slice.
    The Orchestrator calls strategy.run() and receives a BacktestResult.

    Layer injection: subclasses declare which layers they need as constructor
    parameters. The Orchestrator passes all available layers; each strategy
    accepts only what it uses.

    Strategy vs Model: strategy = the algorithm (this class).
    Model = parameterized instance (INI config). Never conflate the two.
    """

    @abstractmethod
    def run(self, prices: PriceData, model: Model) -> BacktestResult:
        """
        Execute the full pipeline for this strategy and return a BacktestResult.

        Implementations call only the layers they need. The result must be a
        fully populated BacktestResult as defined in contracts.py — identical
        contract regardless of strategy family.
        """
        raise NotImplementedError


class TAABaseStrategy(BaseStrategy):
    """
    Base class for TAA strategies using the full pipeline:
    Indicator → Signal → Decision → Allocation → Simulation.

    Subclasses override compute_signals() and compute_decisions() to
    implement strategy-specific logic. The run() method wires them together.
    """

    def __init__(
        self,
        indicator_layer: IndicatorLayer,
        signal_layer: SignalLayer,
        decision_layer: DecisionLayer,
        allocation_layer: AllocationLayer,
        simulation_layer: SimulationLayer,
    ) -> None:
        self.indicator_layer  = indicator_layer
        self.signal_layer     = signal_layer
        self.decision_layer   = decision_layer
        self.allocation_layer = allocation_layer
        self.simulation_layer = simulation_layer

    def run(self, prices: PriceData, model: Model) -> BacktestResult:
        """Execute the full TAA pipeline."""
        indicators = self.indicator_layer.compute(prices, model)
        signals    = self.compute_signals(indicators, model)
        decisions  = self.compute_decisions(signals, model)
        allocation = self.allocation_layer.compute(decisions, model)
        return self.simulation_layer.run(
            allocation=allocation,
            prices=prices,
            indicators=indicators,
            signals=signals,
            decisions=decisions,
            model=model,
        )

    @abstractmethod
    def compute_signals(
        self, indicators: IndicatorData, model: Model
    ) -> SignalData:
        raise NotImplementedError

    @abstractmethod
    def compute_decisions(
        self, signals: SignalData, model: Model
    ) -> DecisionData:
        raise NotImplementedError
