from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum

import pandas as pd


# ---------------------------------------------------------------------------
# Universes
# ---------------------------------------------------------------------------

class Universe(str, Enum):
    """
    The three asset universes. Ordered: Possession → Offensive → Defensive.

    str mixin means Universe.OFFENSIVE == "offensive" and values work directly
    in getattr(), dict keys, and f-strings without calling .value.
    """
    POSSESSION = "possession"
    OFFENSIVE  = "offensive"
    DEFENSIVE  = "defensive"


# ---------------------------------------------------------------------------
# Market Data Layer
# ---------------------------------------------------------------------------

@dataclass
class TickerConfig:
    ticker:     str
    valid_from: date | None = None
    valid_to:   date | None = None
    backfill:   TickerConfig | None = None


@dataclass
class PriceData:
    prices:       pd.DataFrame
    returns:      pd.DataFrame
    availability: pd.DataFrame
    date_range:   tuple[date, date]
    tickers:      list[str]


# ---------------------------------------------------------------------------
# Model Store Layer
# ---------------------------------------------------------------------------

@dataclass
class ModelConfig:
    # Identity
    name:               str
    description:        str
    strategy:           str           # registry key e.g. "XDM"
    link:               str | None = None

    # Universe definitions
    possession_tickers: list[TickerConfig] = field(default_factory=list)
    offensive_tickers:  list[TickerConfig] = field(default_factory=list)
    defensive_tickers:  list[TickerConfig] = field(default_factory=list)

    # Execution parameters
    trading_frequency:  str   = "ME"
    num_assets:         int   = 1
    warmup_periods:     int   = 0

    # LBP defaults — apply to all universes unless overridden below
    indicators:         list[str] = field(default_factory=list)
    lbp_lengths:        list[int] = field(default_factory=list)
    lbp_units:          list[str] = field(default_factory=list)
    lbp_weights:        list[int] = field(default_factory=list)
    lbp_weighting:      str       = "PERF"

    # Per-universe LBP overrides — None means "use model default above"
    # Ordered: possession, offensive, defensive
    possession_lbp_lengths:   list[int] | None = None
    possession_lbp_units:     list[str] | None = None
    possession_lbp_weights:   list[int] | None = None
    possession_lbp_weighting: str | None       = None

    offensive_lbp_lengths:    list[int] | None = None
    offensive_lbp_units:      list[str] | None = None
    offensive_lbp_weights:    list[int] | None = None
    offensive_lbp_weighting:  str | None       = None

    defensive_lbp_lengths:    list[int] | None = None
    defensive_lbp_units:      list[str] | None = None
    defensive_lbp_weights:    list[int] | None = None
    defensive_lbp_weighting:  str | None       = None

    # Decision parameters
    asset_drawdown_threshold: float = 0.0   # 0.0 = disabled; e.g. -0.10 = 10% DD triggers override

    # Simulation parameters
    start_date:         date  = field(default_factory=date.today)
    end_date:           date  = field(default_factory=date.today)
    start_balance:      float = 10000.0
    risk_free_ticker:   str   = ""
    benchmark_ticker:   str   = ""

    # Output parameters
    output_path:        str = ""
    timestamp_format:   str = "%Y%m%d_%H%M%S"
    data_source:        str = "yfinance"

    def lbp(self, universe: Universe | str) -> tuple[list[int], list[str], list[int], str]:
        """
        Return the effective LBP config for the given universe.

        Per-universe overrides take precedence over model defaults.
        Any override field that is None falls back to the model-level default.

        Usage:
            lengths, units, weights, weighting = config.lbp(Universe.OFFENSIVE)
            lengths, units, weights, weighting = config.lbp("offensive")
        """
        u = universe.value if isinstance(universe, Universe) else universe
        lengths   = getattr(self, f"{u}_lbp_lengths")   or self.lbp_lengths
        units     = getattr(self, f"{u}_lbp_units")     or self.lbp_units
        weights   = getattr(self, f"{u}_lbp_weights")   or self.lbp_weights
        weighting = getattr(self, f"{u}_lbp_weighting") or self.lbp_weighting
        return lengths, units, weights, weighting


# ---------------------------------------------------------------------------
# Indicator Layer
# ---------------------------------------------------------------------------

@dataclass
class IndicatorData:
    by_universe:       dict[Universe, pd.DataFrame]
    trading_frequency: str


# ---------------------------------------------------------------------------
# Signal Layer
# ---------------------------------------------------------------------------

@dataclass
class SignalData:
    by_universe:       dict[Universe, pd.DataFrame]
    decision_log:      pd.DataFrame
    trading_frequency: str


# ---------------------------------------------------------------------------
# Decision Layer
# ---------------------------------------------------------------------------

class DecisionReason(Enum):
    BEST_ASSET   = "best_asset"    # clean case, no fallback needed
    SUBSTITUTION = "substitution"  # asset DD threshold triggered, used 2nd asset
    AUDIBLE      = "audible"       # stayed with possession asset
    PUNT         = "punt"          # fell to defensive/offensive cross
    TIMEOUT      = "timeout"       # cash
    TURNOVER     = "turnover"      # defensive → offensive cross


@dataclass
class PeriodDecision:
    signal_reason:  DecisionReason
    final_reason:   DecisionReason
    overridden:     bool
    override_cause: str | None = None


@dataclass
class DecisionData:
    decisions:         pd.DataFrame
    final_assets:      pd.DataFrame
    trading_frequency: str


# ---------------------------------------------------------------------------
# Allocation Layer
# ---------------------------------------------------------------------------

@dataclass
class AllocationSeries:
    weights:        pd.DataFrame
    possession:     pd.Series
    chosen_assets:  pd.DataFrame
    signal_period:  pd.Series


# ---------------------------------------------------------------------------
# Simulation Layer
# ---------------------------------------------------------------------------

@dataclass
class BacktestResult:
    portfolio_value: pd.Series
    period_returns:  pd.Series
    allocations:     AllocationSeries
    price_data:      PriceData
    signal_data:     SignalData
    decision_data:   DecisionData


# ---------------------------------------------------------------------------
# Analytics Layer
# ---------------------------------------------------------------------------

@dataclass
class MetricsResult:
    model_name:        str
    parameters:        dict
    cagr:              float = 0.0
    sharpe:            float = 0.0
    sortino:           float = 0.0
    max_drawdown:      float = 0.0
    benchmark_metrics: MetricsResult | None = None