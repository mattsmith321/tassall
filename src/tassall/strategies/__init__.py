from tassall.strategies.base_strategy import BaseStrategy
from tassall.strategies.dual_momentum import ExtendedDualMomentum

STRATEGY_REGISTRY: dict[str, type[BaseStrategy]] = {
    "XDM": ExtendedDualMomentum,
}

__all__ = ["BaseStrategy", "STRATEGY_REGISTRY"]