from tassall.contracts import ModelConfig, DecisionData, AllocationSeries


class AllocationLayer:
    """Converts decisions to portfolio weights. Applies shift(1) here and only here.

    Outputs: AllocationSeries
    """

    def compute(self, decisions: DecisionData, config: ModelConfig) -> AllocationSeries:
        raise NotImplementedError