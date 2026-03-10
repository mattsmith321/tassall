from tassall.contracts import Model, AllocationSeries, PriceData, BacktestResult


class SimulationLayer:
    """Applies weights to prices. Drops warmup rows here and only here.

    Outputs: BacktestResult
    """

    def run(self, allocation: AllocationSeries, prices: PriceData, config: Model) -> BacktestResult:
        raise NotImplementedError