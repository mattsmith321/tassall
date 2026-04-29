"""
contracts.py — All typed dataclasses for TASSALL.

This is the single source of truth for layer contracts.
Every layer imports from tassall.contracts.
Do not define dataclasses inside layer packages.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum

import pandas as pd


# ---------------------------------------------------------------------------
# Shared enums
# ---------------------------------------------------------------------------

class Universe(Enum):
    """
    The three asset universes in a Dual Momentum strategy.

    Values are lowercase strings used as INI key prefixes for per-universe
    LBP overrides (e.g. "offensive_lbp_lengths").
    """
    POSSESSION = "possession"
    OFFENSIVE  = "offensive"
    DEFENSIVE  = "defensive"


class DecisionReason(Enum):
    """
    Reason codes produced by the Signal and Decision layers.

    Signal layer produces a recommended reason; Decision layer confirms
    or overrides it and records the final reason.
    """
    BEST_ASSET   = "best_asset"    # clean case, no fallback needed
    SUBSTITUTION = "substitution"  # asset DD threshold triggered, used 2nd asset
    AUDIBLE      = "audible"       # stayed with possession asset
    PUNT         = "punt"          # fell to defensive/offensive cross
    TIMEOUT      = "timeout"       # cash
    TURNOVER     = "turnover"      # defensive → offensive cross


# ---------------------------------------------------------------------------
# Market Data Layer
# ---------------------------------------------------------------------------

@dataclass
class TickerConfig:
    ticker:     str
    source:     str                   # source registry key, e.g. "YF", "PV", "FRED"
                                      # always resolved at parse time — never None downstream
    valid_from: date | None = None    # None = use full available history
    valid_to:   date | None = None    # None = use full available history
    backfill:   TickerConfig | None = None   # recursive backfill chain


@dataclass
class PriceData:
    prices:            pd.DataFrame        # date × ticker, daily adj_close
    returns:           pd.DataFrame        # date × ticker, daily period returns (pct_change of adj_close)
    availability:      pd.DataFrame        # date × ticker, bool mask
                                           # False = ticker not eligible this period
    date_range:        tuple[date, date]
    tickers:           list[str]
    source_frequencies: dict[str, str]     # ticker → native frequency of its source
                                           # "D" = daily, "ME" = monthly
                                           # populated by MarketData from source registry


# ---------------------------------------------------------------------------
# Model Store Layer
# ---------------------------------------------------------------------------

@dataclass
class Model:
    # Identity
    name:               str
    description:        str
    strategy:           str           # registry key e.g. "XDM" — resolves to a strategy class
    link:               str | None = None

    # Universe definitions
    possession_tickers: list[TickerConfig] = field(default_factory=list)
    offensive_tickers:  list[TickerConfig] = field(default_factory=list)
    defensive_tickers:  list[TickerConfig] = field(default_factory=list)

    # Execution parameters
    trading_frequency:  str = "ME"    # pandas offset alias
    num_assets:         int = 1
    warmup_periods:     int = 0       # derived from max indicator lookback

    # Indicator parameters
    indicators:         list[str] = field(default_factory=list)  # e.g. ["LBP", "DD"]

    # LBP — model-level defaults (apply to all universes unless overridden)
    lbp_lengths:        list[int] = field(default_factory=list)
    lbp_units:          list[str] = field(default_factory=list)
    lbp_weights:        list[int] = field(default_factory=list)
    lbp_weighting:      str = "PERF"

    # LBP — per-universe overrides (None = use model-level default)
    possession_lbp_lengths:   list[int] | None = None
    possession_lbp_units:     list[str] | None = None
    possession_lbp_weights:   list[int] | None = None
    possession_lbp_weighting: str | None = None

    offensive_lbp_lengths:    list[int] | None = None
    offensive_lbp_units:      list[str] | None = None
    offensive_lbp_weights:    list[int] | None = None
    offensive_lbp_weighting:  str | None = None

    defensive_lbp_lengths:    list[int] | None = None
    defensive_lbp_units:      list[str] | None = None
    defensive_lbp_weights:    list[int] | None = None
    defensive_lbp_weighting:  str | None = None

    # Decision parameters
    asset_drawdown_threshold: float = 0.0

    # Simulation parameters
    start_date:         date = field(default_factory=lambda: date(1998, 1, 1))
    end_date:           date = field(default_factory=lambda: date(2024, 12, 31))
    start_balance:      float = 10_000.0

    # risk_free_ticker and benchmark_ticker are always TickerConfig with source resolved.
    # Defaults point to PV:CASH and YF:VFINX — overridable in defaults.ini or model INI.
    risk_free_ticker:   TickerConfig = field(
        default_factory=lambda: TickerConfig(ticker="CASH", source="PV")
    )
    benchmark_ticker:   TickerConfig = field(
        default_factory=lambda: TickerConfig(ticker="VFINX", source="YF")
    )

    # source is the model-level default registry key used for all tickers
    # that do not carry an explicit SOURCE: prefix.
    source:        str = "YF"

    # Output parameters
    output_path:        str = "outputs/"
    timestamp_format:   str = "%Y%m%d_%H%M%S"

    def lbp(self, universe: Universe) -> tuple[list[int], list[str], list[int], str]:
        """
        Return the resolved LBP parameters for the given universe.

        Per-universe overrides take precedence over model-level defaults.
        Any override field that is None falls back to the model-level default.

        Returns:
            (lengths, units, weights, weighting)
        """
        u = universe.value  # "possession", "offensive", or "defensive"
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
    by_universe:       dict[str, pd.DataFrame]
    # Each DataFrame: date × (ticker, indicator_name) MultiIndex columns
    # Includes warmup window
    trading_frequency: str    # carried forward


# ---------------------------------------------------------------------------
# Signal Layer
# ---------------------------------------------------------------------------

@dataclass
class SignalData:
    by_universe:       dict[str, pd.DataFrame]
    # "possession" → DataFrame with column "next_possession"
    #                values: "offensive" | "defensive" | NaN (warmup / all-NaN row)
    # "offensive"  → DataFrame with columns "next_asset_1" .. "next_asset_N"
    #                values: ticker string | NaN (slot unfilled)
    # "defensive"  → DataFrame with columns "next_asset_1" .. "next_asset_N"
    #                values: ticker string | NaN (slot unfilled)
    # Scores are NOT carried here — they remain in IndicatorData (on BacktestResult)
    # and are joined at presentation time.
    # DecisionReason is entirely a Decision layer concern — not produced here.
    trading_frequency: str    # carried forward


# ---------------------------------------------------------------------------
# Decision Layer
# ---------------------------------------------------------------------------

@dataclass
class PeriodDecision:
    signal_reason:  DecisionReason    # what Signal recommended
    final_reason:   DecisionReason    # what Decision actually chose
    overridden:     bool              # did Decision override Signal?
    override_cause: str | None        # "model_dd_threshold", "asset_dd_threshold", etc.


@dataclass
class DecisionData:
    decisions:         pd.DataFrame   # date × {signal_reason, final_reason,
                                      #          overridden, override_cause}
                                      # one row per rebalance period
    final_assets:      pd.DataFrame   # date × slot (final_asset_1..N)
    final_possession:  pd.Series      # date → "offensive"|"defensive"|NaN
                                      # confirmed possession stance after any overrides
                                      # currently mirrors SignalData (pass-through)
    trading_frequency: str


# ---------------------------------------------------------------------------
# Allocation Layer
# ---------------------------------------------------------------------------

@dataclass
class AllocationSeries:
    weights:        pd.DataFrame   # date × ticker, sums to 1.0 per row
    possession:     pd.Series      # date → "offensive"|"defensive"|"cash"
    chosen_assets:  pd.DataFrame   # date × slot (up to num_assets)
    signal_period:  pd.Series      # date → date (audit trail: which signal drove this)


# ---------------------------------------------------------------------------
# Simulation Layer
# ---------------------------------------------------------------------------

# Column key constants for BacktestResult unified DataFrames.
# Benchmark key is always model.benchmark_ticker.ticker — no constant.
# Asset keys are bare ticker strings (e.g. "VFINX", "CASH").
COL_KEY_MODEL     = "model"
COL_KEY_OFFENSIVE = "offensive"
COL_KEY_DEFENSIVE = "defensive"


@dataclass
class BacktestResult:
    # Strategy — named fields, load-bearing, touched by every layer
    portfolio_value:      pd.Series           # date → float, model compounded value
    period_returns:       pd.Series           # date → float, model period returns

    # Carried-forward layer outputs (unchanged)
    allocations:          AllocationSeries
    price_data:           PriceData
    indicator_data:       IndicatorData         # carried forward for Presentation layer
                                                # (LBP scores used by Possession tab)
    signal_data:          SignalData
    decision_data:        DecisionData

    # Unified derived DataFrames (all default None — populated by SimulationLayer)
    # Column keys: COL_KEY_MODEL, COL_KEY_OFFENSIVE, COL_KEY_DEFENSIVE,
    #              bm_ticker string, per-asset ticker strings
    period_returns_df:    pd.DataFrame | None = None
    portfolio_values_df:  pd.DataFrame | None = None
    drawdown_df:          pd.DataFrame | None = None
    annual_returns_df:    pd.DataFrame | None = None


# ---------------------------------------------------------------------------
# Run Metadata
# ---------------------------------------------------------------------------

@dataclass
class RunContext:
    """
    Execution metadata for a single backtest run.

    Produced by the Orchestrator immediately before AnalyticsLayer.compute()
    and passed through to the Presentation layer alongside BacktestResult,
    MetricsResult, and Model.

    Fields
    ------
    run_id    : str
        Unique identifier for this run. Format: "{model_name}_{timestamp}"
        using model.timestamp_format. Used as the output filename stem.
    timestamp : datetime
        Wall-clock time at the start of this run (UTC). Stored as a
        datetime object; the Presentation layer formats it for display.
    """
    run_id:    str
    timestamp: datetime


# ---------------------------------------------------------------------------
# Analytics Layer
# ---------------------------------------------------------------------------

@dataclass
class AllocationStats:
    """
    Held-period selection statistics for a single asset or universe.

    All return fields are scoped exclusively to periods when the asset or
    universe was actually held — not buy-and-hold across the full backtest.

    Produced by AnalyticsLayer._compute_allocation_stats() and stored in
    MetricsResult.allocation_stats.

    Keys in allocation_stats
    ------------------------
    Assets   : bare ticker strings (e.g. "VFINX", "CASH")
    Universes: COL_KEY_OFFENSIVE / COL_KEY_DEFENSIVE

    Fields
    ------
    periods_held         : number of live periods this asset/universe was held
    pct_of_periods       : periods_held / total live periods (metrics.num_periods)
    average_gain         : mean of positive held-period returns (positive float)
    average_loss         : mean of negative held-period returns (negative float; 0.0 if none)
    geometric_mean_period: per-period geometric mean of held-period returns
    """
    periods_held:          int
    pct_of_periods:        float
    average_gain:          float   # positive
    average_loss:          float   # negative, or 0.0 if no losing periods
    geometric_mean_period: float


@dataclass
class MetricsResult:
    """
    Performance metrics for a single portfolio (strategy or benchmark).

    Produced by AnalyticsLayer.compute(). The Presentation layer receives
    this alongside BacktestResult, RunContext, and Model — it never reads
    Model fields through this object.

    benchmark_metrics carries a parallel MetricsResult for the benchmark
    portfolio. It is None on the benchmark MetricsResult itself (no
    recursive benchmark-of-benchmark).
    """
    model_name:                  str
    run_context:                 RunContext      # execution metadata — run_id, timestamp
    # Core returns
    cagr:                        float           # annualised geometric mean of period returns
    total_return:                float           # (end_balance / start_balance) - 1
    simple_return:               float           # arithmetic sum of period returns

    # Mean returns
    arithmetic_mean_period:      float           # mean(period_returns)
    arithmetic_mean_annual:      float           # (1 + arith_mean_period)^ppy - 1
    geometric_mean_period:       float           # prod(1+r)^(1/N) - 1
    geometric_mean_annual:       float           # (1 + gm_period)^ppy - 1

    # Risk-adjusted ratios
    sharpe:                      float           # annualised Sharpe ratio
    sortino:                     float           # annualised Sortino ratio (PV-matching)
    calmar_ratio:                float           # CAGR(36m) / abs(max_dd(36m))
    ulcer_performance_index:     float           # CAGR / ulcer_index
    treynor_ratio:               float           # (CAGR - rf) / beta, annualised %

    # Volatility / dispersion
    annualised_volatility:       float           # std(period_returns, ddof=1) * sqrt(ppy)
    volatility_period:           float           # std(period_returns, ddof=1)
    downside_deviation_period:   float           # sqrt(mean(min(0, r)^2))
    max_drawdown:                float           # negative float, e.g. -0.35
    gain_loss_ratio:             float           # avg_gain / avg_loss

    # Drawdown detail
    ulcer_index:                 float           # RMS of drawdown series
    max_drawdown_start:          date            # first period of the max drawdown decline
    max_drawdown_end:            date            # trough of max drawdown
    max_drawdown_duration:       int             # periods from peak to trough

    # Period statistics
    num_periods:                 int
    positive_periods:            int
    negative_periods:            int
    win_rate:                    float           # positive_periods / num_periods
    average_gain:                float           # mean of positive returns
    average_loss:                float           # mean of abs(negative returns)
    best_period_return:          float
    worst_period_return:         float
    best_period_date:            date
    worst_period_date:           date

    # Annual statistics
    best_year_return:            float
    worst_year_return:           float
    best_year:                   int
    worst_year:                  int

    # Benchmark-relative metrics
    active_return:               float           # annualised geometric excess return vs benchmark
    beta:                        float           # systematic risk vs benchmark
    alpha:                       float           # annualised Jensen's alpha
    r_squared:                   float           # fraction of variance explained by benchmark
    market_correlation:          float           # Pearson correlation with benchmark returns
    tracking_error:              float           # annualised std of active returns
    information_ratio:           float           # active_return / tracking_error

    # Per-universe and per-asset MetricsResult (computed by AnalyticsLayer)
    # Keys match BacktestResult DataFrame column keys.
    # benchmark_metrics remains a separate named field (established contract).
    universe_metrics:            dict[str, MetricsResult] | None = None
    asset_metrics:               dict[str, MetricsResult] | None = None

    # Held-period selection statistics — scoped to periods actually held.
    # Keys: bare ticker strings for assets, COL_KEY_OFFENSIVE/COL_KEY_DEFENSIVE for universes.
    # Ordered: possession tickers → offensive tickers → defensive tickers → universe keys.
    allocation_stats:            dict[str, AllocationStats] | None = None

    # Recursive benchmark (set by AnalyticsLayer.compute() after both MetricsResult are built)
    benchmark_metrics:           MetricsResult | None = None