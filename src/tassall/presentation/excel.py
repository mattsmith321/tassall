from tassall.contracts import BacktestResult, MetricsResult


class ExcelPresenter:
    """Renders backtest results to Excel. Zero computation.

    Receives: BacktestResult, MetricsResult
    Never receives: Model
    """

    def render(self, result: BacktestResult, metrics: MetricsResult) -> None:
        raise NotImplementedError