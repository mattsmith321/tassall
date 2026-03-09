from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum

import pandas as pd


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
# Strategy Store Layer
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
    trading_frequency:  str = "ME"
    num_assets:         int = 1
    warmup_periods:     int = 0

    # Indicator parameters
    indicators:         list[str] = field(default_factory=list)
    lbp_lengths:        list[int] = field(default_factory=list)
    lbp_units:          list[str] = field(default_factory=list)
    lbp_weights:        list[int] = field(default_factory=list)
    lbp_weighting:      str = "PERF"

    # Simulation parameters
    start_date:         date = field(default_factory=date.today)
    end_date:           date = field(default_factory=date.today)
    start_balance:      float = 10000.0
    risk_free_ticker:   str = ""
    benchmark_ticker:   str = ""

    # Output parameters
    output_path:        str = ""
    timestamp_format:   str = "%Y%m%d_%H%M%S"
    data_source:        str = "yfinance"


# ---------------------------------------------------------------------------
# Indicator Layer
# ---------------------------------------------------------------------------

@dataclass
class IndicatorData:
    by_universe:       dict[str, pd.DataFrame]
    trading_frequency: str


# ---------------------------------------------------------------------------
# Signal Layer
# ---------------------------------------------------------------------------

@dataclass
class SignalData:
    by_universe:       dict[str, pd.DataFrame]
    decision_log:      pd.DataFrame
    trading_frequency: str


# ---------------------------------------------------------------------------
# Decision Layer
# ---------------------------------------------------------------------------

class DecisionReason(Enum):
    BEST_ASSET   = "best_asset"
    SUBSTITUTION = "substitution"
    AUDIBLE      = "audible"
    PUNT         = "punt"
    TIMEOUT      = "timeout"
    TURNOVER     = "turnover"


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