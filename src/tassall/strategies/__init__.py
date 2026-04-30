from tassall.strategies.base_strategy import BaseStrategy
from tassall.strategies.dual_momentum import ExtendedDualMomentum
from tassall.strategies.buy_and_hold import BuyAndHoldAsset

STRATEGY_REGISTRY: dict[str, type[BaseStrategy]] = {
    "XDM":   ExtendedDualMomentum,
    "ASSET": BuyAndHoldAsset,
}

__all__ = ["BaseStrategy", "STRATEGY_REGISTRY"]
