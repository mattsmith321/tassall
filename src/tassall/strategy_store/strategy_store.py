from tassall.contracts import ModelConfig, MetricsResult


class StrategyStoreLayer:
    """Loads model configs from INI files and saves backtest results.

    Outputs: ModelConfig
    """

    def load(self, config_path: str, model_name: str) -> ModelConfig:
        raise NotImplementedError

    def save_result(self, model_name: str, metrics: MetricsResult) -> None:
        raise NotImplementedError