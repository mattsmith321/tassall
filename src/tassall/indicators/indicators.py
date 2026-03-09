from tassall.contracts import ModelConfig, PriceData, IndicatorData


class IndicatorLayer:
    """Computes indicators (LBP, drawdown, etc.) for all universes.

    Outputs: IndicatorData
    """

    def compute(self, prices: PriceData, config: ModelConfig) -> IndicatorData:
        raise NotImplementedError