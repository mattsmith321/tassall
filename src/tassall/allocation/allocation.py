from tassall.contracts import Model, DecisionData, AllocationSeries


class AllocationLayer:
    """Converts decisions to portfolio weights. Applies shift(1) here and only here.

    Outputs: AllocationSeries
    """

    def compute(self, decisions: DecisionData, model: Model) -> AllocationSeries:
        raise NotImplementedError