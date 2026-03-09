from tassall.contracts import ModelConfig, IndicatorData, SignalData


class SignalLayer:
    """Ranks assets and determines possession from indicators.

    Outputs: SignalData
    """

    def compute(self, indicators: IndicatorData, config: ModelConfig) -> SignalData:
        raise NotImplementedError