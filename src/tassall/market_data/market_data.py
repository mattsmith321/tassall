from tassall.contracts import ModelConfig, PriceData


class MarketDataLayer:
    """Fetches, caches, and validates price data for all tickers in a model config.

    Outputs: PriceData
    """

    def fetch(self, config: ModelConfig) -> PriceData:
        raise NotImplementedError