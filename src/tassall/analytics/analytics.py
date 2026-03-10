from tassall.contracts import Model, BacktestResult, MetricsResult


class AnalyticsLayer:
    """Computes performance metrics from backtest results.

    Outputs: MetricsResult
    """

    def compute(self, result: BacktestResult, model: Model) -> MetricsResult:
        raise NotImplementedError