from tassall.strategies.base_strategy import BaseStrategy

STRATEGY_REGISTRY: dict[str, type[BaseStrategy]] = {}

__all__ = ["BaseStrategy", "STRATEGY_REGISTRY"]