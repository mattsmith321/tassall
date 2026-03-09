from tassall.contracts import ModelConfig, SignalData, DecisionData


class DecisionLayer:
    """Confirms or overrides signal recommendations based on field conditions.

    Outputs: DecisionData
    """

    def compute(self, signals: SignalData, config: ModelConfig) -> DecisionData:
        raise NotImplementedError