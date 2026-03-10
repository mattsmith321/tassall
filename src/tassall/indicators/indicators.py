from tassall.contracts import Model, PriceData, IndicatorData


class IndicatorLayer:
    """Computes indicators (LBP, drawdown, etc.) for all universes.

    Outputs: IndicatorData
    """

    def compute(self, prices: PriceData, model: Model) -> IndicatorData:
        raise NotImplementedError