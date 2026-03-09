from tassall.contracts import BacktestResult, MetricsResult


class WebPresenter:
    """Renders backtest results to web UI. Zero computation. Placeholder.

    Receives: BacktestResult, MetricsResult
    Never receives: ModelConfig
    """

    def render(self, result: BacktestResult, metrics: MetricsResult) -> None:
        raise NotImplementedError