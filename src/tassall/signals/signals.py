from tassall.contracts import Model, IndicatorData, SignalData


class SignalLayer:
    """Ranks assets and determines possession from indicators.

    Outputs: SignalData
    """

    def compute(self, indicators: IndicatorData, config: Model) -> SignalData:
        raise NotImplementedError