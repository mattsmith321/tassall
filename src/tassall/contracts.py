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
from typing import Any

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


POSSESSION_MODE_ABSOLUTE = "ABSOLUTE"
POSSESSION_MODE_BREADTH  = "BREADTH"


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
class CoverageGap:
    """
    Describes a data coverage gap for a single model-universe ticker within the
    simulation window [window_start, window_end].

    gap_type values:
      "leading"  — ticker's first non-NaN row is after window_start
      "trailing" — ticker's last non-NaN row is before window_end
      "internal" — a contiguous NaN run exists between the first and last
                   non-NaN rows; gap_start / gap_end / gap_days are populated.
                   Internal gaps of significant length raise DataCoverageError
                   before a CoverageGap is ever constructed — this type is
                   retained for future diagnostic use.

    data_start / data_end: actual first / last non-NaN dates within the
    simulation window (not the full history).
    window_start / window_end: model.start_date / model.end_date.
    """
    ticker:       str
    gap_type:     str             # "leading" | "trailing" | "internal"
    data_start:   date            # first non-NaN date within simulation window
    data_end:     date            # last non-NaN date within simulation window
    window_start: date            # model.start_date
    window_end:   date            # model.end_date
    gap_start:    date | None = None   # internal gaps only: first NaN date
    gap_end:      date | None = None   # internal gaps only: last NaN date
    gap_days:     int  = 0             # internal gaps only: calendar days in gap


@dataclass
class RunSpec:
    """
    Specifies a single model run for Orchestrator.run_batch().

    The CLI constructs one RunSpec per model name for normal runs, and one
    RunSpec per sweep combination for parameter sweeps. The Orchestrator loop
    processes each RunSpec independently — it never knows whether it is part
    of a sweep or a normal batch.

    Fields
    ------
    model_name : str
        INI model name to load from the ModelStore.
    overrides : dict[str, Any]
        Model field overrides applied after loading. Keys must be valid
        Model field names (validated by _apply_overrides). Empty dict = no
        overrides (normal run).
    variant : str
        Human-readable label for the sweep combination, e.g.
        "lbp_lengths=3" or "lbp_lengths=3;lbp_weights=2".
        Empty string for non-sweep runs.
    display_name : str
        Optional display override for the summary output's Model column.
        Set by the CLI when a bare model name resolved ambiguously across
        files, folding the source file into the name (e.g.
        "VFINX (assets.ini)"). Empty string = use the hydrated Model.name.
    """
    model_name:   str
    overrides:    dict[str, Any] = field(default_factory=dict)
    variant:      str = ""
    display_name: str = ""


@dataclass
class RunSummaryRecord:
    """
    One row in the end-of-batch summary block printed by _print_summary_block().

    Date fields are pre-formatted strings so asterisk decoration (coverage gap
    flag) can be applied before storage. All numeric fields are bare floats —
    formatting is deferred to the print function.

    For failed runs: failed=True, error_msg carries the exception string,
    all numeric fields are 0.0, strategy and data_source are empty strings
    (the model may have failed before either was resolvable).
    """
    model_name:    str
    variant:       str    # sweep-permutation label only; empty when not a sweep run
    start_date:    str    # "YYYY-MM-DD", may have leading "*" for leading gap
    end_date:      str    # "YYYY-MM-DD", may have trailing "*" for trailing gap
    start_balance: float
    end_balance:   float
    cagr:          float
    stdev:         float
    best_year:     float
    worst_year:    float
    max_drawdown:  float
    sharpe:        float
    sortino:       float
    market_corr:   float
    ulcer_index:   float
    upi:           float
    strategy:      str  = ""   # config.strategy — e.g. "ASSET", "PORTFOLIO", "XDM"
    data_source:   str  = ""   # config.source   — e.g. "YF", "PV", "TIINGO", "LZP"
    failed:        bool = False
    error_msg:     str  = ""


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
    coverage_gaps:     list["CoverageGap"] = field(default_factory=list)
                                           # leading/trailing gaps for model-universe tickers
                                           # empty = all tickers have full simulation window coverage
    source_tickers:    pd.DataFrame | None = None
                                           # date × canonical_ticker DataFrame; values = actual source
                                           # ticker per row. Same index and columns as prices.
                                           # None when no backfill chains contributed rows with a
                                           # different ticker symbol (the common case).


# ---------------------------------------------------------------------------
# Model Store Layer
# ---------------------------------------------------------------------------

@dataclass
class LbpConfig:
    """
    Configuration for one LBP (Lookback Period) indicator computation.

    lengths, units, weights must have the same length.
    weights must sum to 100.
    """
    lengths:   list[int]
    units:     list[str]    # "M" or "D" per entry
    weights:   list[int]    # must sum to 100
    weighting: str = "PERF"  # "PERF" or "RANK"


@dataclass
class TaaConfig:
    """
    Strategy-specific config for TAA strategies (XDM, BAA).

    Per-universe LBP configs override default_lbp; None falls back to default_lbp.
    At least default_lbp must be non-None for any indicator computation to work.
    """
    possession_mode:              str = "ABSOLUTE"  # "ABSOLUTE" | "BREADTH"
    possession_breadth_threshold: int = 1

    default_lbp:    LbpConfig | None = None
    possession_lbp: LbpConfig | None = None  # None → use default_lbp
    offensive_lbp:  LbpConfig | None = None  # None → use default_lbp
    defensive_lbp:  LbpConfig | None = None  # None → use default_lbp

    def lbp(self, universe: Universe) -> LbpConfig:
        """
        Return the resolved LbpConfig for the given universe.
        Per-universe config takes precedence over default_lbp.
        Raises ValueError if neither is set.
        """
        u = universe.value
        override = getattr(self, f"{u}_lbp")
        resolved = override or self.default_lbp
        if resolved is None:
            raise ValueError(
                f"TaaConfig: no LBP config for universe '{u}' and no default_lbp set"
            )
        return resolved


@dataclass
class PortfolioConfig:
    """
    Strategy-specific config for PORTFOLIO strategy.
    len(weights) must equal len(model.tickers); weights must sum to 100.
    """
    weights:             list[int]
    rebalance_frequency: str = "YE"


@dataclass
class Model:
    # Identity — all strategies
    name:        str
    description: str
    strategy:    str           # registry key e.g. "XDM" — resolves to a strategy class
    link:        str | None = None

    # Tickers — ASSET and PORTFOLIO use tickers; TAA uses the three universe lists
    tickers:            list[TickerConfig] = field(default_factory=list)
    offensive_tickers:  list[TickerConfig] = field(default_factory=list)
    defensive_tickers:  list[TickerConfig] = field(default_factory=list)
    possession_tickers: list[TickerConfig] = field(default_factory=list)

    # Execution — all strategies
    trading_frequency:  str   = "ME"
    num_assets:         int   = 1
    warmup_periods:     int   = 0     # derived from max indicator lookback
    start_date:         date  = field(default_factory=lambda: date(1998, 1, 1))
    end_date:           date  = field(default_factory=lambda: date(2026, 4, 30))
    start_balance:      float = 10_000.0
    source:             str   = "YF"
    output_path:        str   = "outputs/"
    timestamp_format:   str   = "%Y%m%d_%H%M%S"

    # Risk-free and benchmark — all strategies
    risk_free_ticker: TickerConfig = field(
        default_factory=lambda: TickerConfig(ticker="DTB3", source="FRED")
    )
    benchmark_ticker: TickerConfig = field(
        default_factory=lambda: TickerConfig(ticker="VFINX", source="YF")
    )

    # Indicator list — TAA strategies only; empty for ASSET/PORTFOLIO
    indicators: list[str] = field(default_factory=list)

    # Strategy-specific sub-configs — exactly one is non-None for TAA/PORTFOLIO;
    # both are None for ASSET
    taa_config:       TaaConfig       | None = None
    portfolio_config: PortfolioConfig | None = None

    def indicator_config(self, universe: Universe, indicator: str):
        """
        Return the typed indicator config for the given universe and indicator name.
        Returns None if taa_config is not set or indicator is unrecognised.
        Raises ValueError if taa_config exists but no config is set for the universe.
        """
        if self.taa_config is None:
            return None
        if indicator == "LBP":
            return self.taa_config.lbp(universe)
        return None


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