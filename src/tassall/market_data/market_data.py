from tassall.contracts import Model, PriceData


class MarketDataLayer:
    """Fetches, caches, and validates price data for all tickers in a model config.

    Outputs: PriceData
    """

    def fetch(self, model: Model) -> PriceData:
        raise NotImplementedError