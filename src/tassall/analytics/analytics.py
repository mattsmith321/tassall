from tassall.contracts import ModelConfig, BacktestResult, MetricsResult


class AnalyticsLayer:
    """Computes performance metrics from backtest results.

    Outputs: MetricsResult
    """

    def compute(self, result: BacktestResult, config: ModelConfig) -> MetricsResult:
        raise NotImplementedError