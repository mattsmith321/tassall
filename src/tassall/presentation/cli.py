from tassall.contracts import BacktestResult, MetricsResult


class CliPresenter:
    """Renders backtest results to the console. Zero computation.

    Receives: BacktestResult, MetricsResult
    Never receives: ModelConfig
    """

    def render(self, result: BacktestResult, metrics: MetricsResult) -> None:
        raise NotImplementedError