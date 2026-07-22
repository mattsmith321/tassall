from tassall.strategies.base_strategy import BaseStrategy
from tassall.strategies.bold_asset_allocation import BoldAssetAllocation
from tassall.strategies.buy_and_hold import BuyAndHoldAsset, BuyAndHoldPortfolio
from tassall.strategies.dual_momentum import ExtendedDualMomentum

STRATEGY_REGISTRY: dict[str, type[BaseStrategy]] = {
    "XDM": ExtendedDualMomentum,
    "ASSET": BuyAndHoldAsset,
    "PORTFOLIO": BuyAndHoldPortfolio,
    "BAA": BoldAssetAllocation,
}

__all__ = ["BaseStrategy", "STRATEGY_REGISTRY"]
