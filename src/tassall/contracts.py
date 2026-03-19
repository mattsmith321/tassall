"""
contracts.py — All typed dataclasses for TASSALL.

This is the single source of truth for layer contracts.
Every layer imports from tassall.contracts.
Do not define dataclasses inside layer packages.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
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

@dataclass
class BacktestResult:
    portfolio_value:  pd.Series         # date → float, starts at start_balance
    period_returns:   pd.Series         # date → float
    allocations:      AllocationSeries  # carried forward
    price_data:       PriceData         # carried forward for presentation
    signal_data:      SignalData        # carried forward for debug/presentation
    decision_data:    DecisionData      # carried forward for debug/presentation


# ---------------------------------------------------------------------------
# Analytics Layer
# ---------------------------------------------------------------------------

@dataclass
class MetricsResult:
    """
    Output of the Analytics layer. Produced by AnalyticsLayer.compute().

    All metrics are computed over the live period only (no warmup).
    Ratio metrics (Sharpe, Sortino, Calmar, UPI) are annualised.
    Volatility metrics (annualised_volatility) are annualised.
    All return metrics are decimal floats (0.10 = 10%).
    max_drawdown is a negative float (-0.35 = 35% drawdown).

    benchmark_metrics mirrors this structure. Fields that require a
    benchmark comparison (active_return, beta) are 0.0 on benchmark_metrics
    itself (no recursive benchmark-of-benchmark).
    """

    # Identity / provenance
    model_name:              str
    parameters:              dict          # plain dict snapshot — Presentation never sees Model

    # Core return metrics
    cagr:                    float
    total_return:            float         # compound: (end_val / start_balance) - 1
    simple_return:           float         # arithmetic: period_returns.sum()

    # Mean return metrics (Tier 1)
    arithmetic_mean_period:  float         # period_returns.mean()
    arithmetic_mean_annual:  float         # (1 + arithmetic_mean_period)^periods_per_year - 1

    # Risk-adjusted ratios
    sharpe:                  float
    sortino:                 float
    calmar_ratio:            float         # CAGR (36-period window) / abs(max_drawdown)
    ulcer_performance_index: float         # CAGR / ulcer_index
    treynor_ratio:           float         # mean_period_excess / beta * periods_per_year; 0.0 on benchmark_metrics

    # Volatility / dispersion (Tier 1)
    annualised_volatility:   float         # std(period_returns, ddof=1) * sqrt(periods_per_year)
    volatility_period:       float         # std(period_returns, ddof=1) -- per-period
    downside_deviation_period: float       # sqrt(mean(min(0, r)^2)), MAR=0 -- per-period
    max_drawdown:            float         # negative float, e.g. -0.35
    gain_loss_ratio:         float         # average_gain / average_loss

    # Drawdown detail
    ulcer_index:             float
    max_drawdown_start:      date
    max_drawdown_end:        date          # trough date
    max_drawdown_duration:   int           # periods from peak to recovery

    # Period statistics
    num_periods:             int
    positive_periods:        int
    negative_periods:        int
    win_rate:                float
    average_gain:            float
    average_loss:            float
    best_period_return:      float
    worst_period_return:     float
    best_period_date:        date
    worst_period_date:       date

    # Annual statistics
    best_year_return:        float
    worst_year_return:       float
    best_year:               int
    worst_year:              int
    geometric_mean_period:   float         # per-period geometric mean return
    geometric_mean_annual:   float         # annualised: (1 + gm_period)^periods_per_year - 1

    # Benchmark-relative metrics (Tier 2; 0.0 on benchmark_metrics itself)
    active_return:           float         # annualised geometric mean diff vs benchmark
    beta:                    float         # cov(portfolio, benchmark) / var(benchmark)
    alpha:                   float         # OLS intercept * periods_per_year (arithmetic)
    r_squared:               float         # OLS R^2
    market_correlation:      float         # Pearson corr(portfolio, benchmark_returns)
    tracking_error:          float         # std(active_returns, ddof=1) * sqrt(ppy)
    information_ratio:       float         # active_return / tracking_error

    # Recursive benchmark
    benchmark_metrics:       MetricsResult | None = None