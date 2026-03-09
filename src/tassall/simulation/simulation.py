from tassall.contracts import ModelConfig, AllocationSeries, PriceData, BacktestResult


class SimulationLayer:
    """Applies weights to prices. Drops warmup rows here and only here.

    Outputs: BacktestResult
    """

    def run(self, allocation: AllocationSeries, prices: PriceData, config: ModelConfig) -> BacktestResult:
        raise NotImplementedError