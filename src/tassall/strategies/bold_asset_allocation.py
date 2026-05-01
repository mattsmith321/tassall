"""
bold_asset_allocation.py — Bold Asset Allocation (BAA) strategy.

BAA uses 13612W momentum scoring for all universes and BREADTH mode
possession (canary) checking. Both BAA-Balanced and BAA-Aggressive
use this strategy class — they differ only in their INI configs.

Registry key: "BAA"

Reference: Wouter Keller, "Bold Asset Allocation" (2022), SSRN.
"""
from __future__ import annotations

from tassall.contracts import DecisionData, IndicatorData, Model, SignalData
from tassall.strategies.base_strategy import TAABaseStrategy


class BoldAssetAllocation(TAABaseStrategy):
    """
    Bold Asset Allocation strategy (BAA).

    Identical pipeline to ExtendedDualMomentum — both delegate signal
    and decision computation to the injected layers. The behavioral
    difference between BAA and XDM is entirely in the INI config:
      - BAA uses 13612W scoring (possession_mode=BREADTH, threshold=1)
      - XDM uses 12M scoring (possession_mode=ABSOLUTE)

    Strategy vs Model: this class is the algorithm. BAA-Balanced and
    BAA-Aggressive are two Model configs pointing at this class.
    """

    def compute_signals(
        self, indicators: IndicatorData, model: Model
    ) -> SignalData:
        return self.signal_layer.compute(indicators, model)

    def compute_decisions(
        self, signals: SignalData, model: Model
    ) -> DecisionData:
        return self.decision_layer.compute(signals, model)
