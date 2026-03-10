from tassall.contracts import Model, SignalData, DecisionData


class DecisionLayer:
    """Confirms or overrides signal recommendations based on field conditions.

    Outputs: DecisionData
    """

    def compute(self, signals: SignalData, model: Model) -> DecisionData:
        raise NotImplementedError