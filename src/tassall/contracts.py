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
from pathlib import Path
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
    OFFENSIVE = "offensive"
    DEFENSIVE = "defensive"


POSSESSION_MODE_ABSOLUTE = "ABSOLUTE"
POSSESSION_MODE_BREADTH = "BREADTH"
PERIOD_RETURN_COL = "period_return"
LBP_WEIGHTING_PERF = "PERF"
LBP_WEIGHTING_RANK = "RANK"

TRADE_EXECUTION_SIGNAL_CLOSE = "signal_close"
TRADE_EXECUTION_NEXT_CLOSE = "next_close"
ALLOWED_TRADE_EXECUTION = frozenset(
    {TRADE_EXECUTION_SIGNAL_CLOSE, TRADE_EXECUTION_NEXT_CLOSE}
)

EXECUTION_MAX_NATIVE_GAP_DAYS = 10
EXECUTION_MIN_NATIVE_OBS = 2

ALLOWED_MODEL_STATUSES = frozenset({"excluded", "benchmark"})


class DecisionReason(Enum):
    """
    Reason codes produced by the Signal and Decision layers.

    Signal layer produces a recommended reason; Decision layer confirms
    or overrides it and records the final reason.
    """

    BEST_ASSET = "best_asset"  # clean case, no fallback needed
    SUBSTITUTION = "substitution"  # eligibility screen selected a lower-ranked asset
    AUDIBLE = "audible"  # stayed with possession asset
    PUNT = "punt"  # fell to defensive/offensive cross
    TIMEOUT = "timeout"  # cash
    TURNOVER = "turnover"  # defensive → offensive cross


# ---------------------------------------------------------------------------
# Application Configuration
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PublishConfig:
    """Run-root settings for the static site."""

    destination: Path | None = None
    set_overrides: tuple[str, ...] = ()
    pages_dir: Path | None = None
    trading: tuple[str, ...] = ()


@dataclass(frozen=True)
class AppConfig:
    """
    Immutable application-level operational configuration.

    Loaded once by the CLI from ``tassall.toml`` and injected inward through
    constructor arguments. These values describe where TASSALL reads and
    writes; model behavior remains defined by ``configs/*.ini``.

    Relative paths retain their CWD-relative meaning.
    """

    output_dir: Path
    cache_dir: Path
    data_dir: Path
    config_dir: Path
    cache_max_age_hours: int
    default_log_level: str
    timestamp_format: str
    batch_workers: int | None
    publish: PublishConfig


@dataclass(frozen=True)
class OrchestratorConfig:
    """Picklable static construction inputs for a worker Orchestrator."""

    cache_dir: Path
    force_refresh: bool
    max_cache_age_hours: int
    config_dir: Path
    data_dir: Path
    today: date
    timestamp_format: str


# ---------------------------------------------------------------------------
# Market Data Layer
# ---------------------------------------------------------------------------


@dataclass
class TickerConfig:
    """
    One resolved ticker reference, parsed from an INI ticker token by
    ModelStore._parse_ticker() (token grammar: docs/layers/model-store.md).

    Produced by: Model Store, at parse time — never constructed downstream.
    Consumed by: Market Data (the Fetcher routes via registry[source]).

    valid_from/valid_to bound the availability mask (asset inception /
    replacement windows). backfill is a recursive chain the Fetcher
    traverses and splices into one continuous, ratio-adjusted series.
    membership is produced only by Model Store universe-file expansion; it is
    a sorted tuple of non-overlapping inclusive validity windows and is never
    parsed from the ticker-token grammar.
    """

    ticker: str
    source: str  # source registry key, e.g. "YF", "PV", "FRED"
    # always resolved at parse time — never None downstream
    valid_from: date | None = None  # None = use full available history
    valid_to: date | None = None  # None = use full available history
    backfill: TickerConfig | None = None  # recursive backfill chain
    membership: tuple[tuple[date, date | None], ...] | None = None


@dataclass
class CoverageGap:
    """
    Describes one data coverage gap for a model-universe ticker within an
    effective simulation segment. Membership tickers may have multiple records.

    gap_type values:
      "partial"  - ticker is unavailable on the last canonical trading row
                   while ranked peers are available there. Its data bounds
                   stay inside [window_start, window_end]; with no available
                   row in that slice, both bounds fall back to window_start.
      "leading"  - retained for compatibility; Market Data no longer produces
                   leading gaps. Leading-edge selectability is reported through
                   BacktestResult.leading_asset_shortfalls.
      "trailing" — ticker's last non-NaN row is before window_end
      "internal" — a contiguous NaN run exists between the first and last
                   non-NaN rows; gap_start / gap_end / gap_days are populated.
                   Internal gaps of significant length raise DataCoverageError
                   before a CoverageGap is ever constructed — this type is
                   retained for future diagnostic use.

    data_start / data_end: actual first / last non-NaN dates within the
    simulation window (not the full history).
    window_start: model.start_date, or the canonical membership-segment start.
    window_end: the trailing horizon used for comparison - model.end_date for
    closed runs (or a closed membership segment) and the cross-ticker data
    frontier for open-run lag records.
    A no-valid-rows record retains model.end_date because it has no frontier
    comparison.
    membership_explained: true only for a trailing record on a closed
    membership segment with at least one valid row. It is false for
    membership-free tickers, open-ended segments, no-valid-row records,
    partial records, and internal records.
    """

    ticker: str
    gap_type: str  # "leading" | "trailing" | "partial" | "internal"
    data_start: date  # first non-NaN date within simulation window
    data_end: date  # last non-NaN date within simulation window
    window_start: date  # model.start_date
    window_end: date  # closed/no-valid: model.end_date; open lag: data frontier
    gap_start: date | None = None  # internal gaps only: first NaN date
    gap_end: date | None = None  # internal gaps only: last NaN date
    gap_days: int = 0  # internal gaps only: calendar days in gap
    membership_explained: bool = False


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
    target_model : str
        Model Store target. The CLI supplies file.ini:SECTION. Direct callers
        can supply a bare section key.
    overrides : dict[str, Any]
        Model field, flat LBP projection, or scalar TAA possession projection
        overrides for this run. ``source`` is the one override consumed at
        ModelStore load time because it controls ticker resolution; all remaining
        overrides are applied after loading and validated by _apply_overrides.
        Empty dict = no overrides.
    variant : str
        The text that says which values this run of a sweep used, e.g.
        "lbp_lengths=3" or "lbp_lengths=3;lbp_weights=100".
        Empty string for non-sweep runs.
    key : str
        Optional key for the run. The CLI adds the file when a section key
        occurs more than once in the resolved batch, ignoring case. Publish
        sets a key on every spec. An empty string uses the hydrated Model.key,
        or target_model if loading fails.
    """

    target_model: str
    overrides: dict[str, Any] = field(default_factory=dict)
    variant: str = ""
    key: str = ""


@dataclass(frozen=True)
class VerifyBaseline:
    """Typed nine-field verification baseline parsed from model metadata."""

    start_date: date
    end_date: date
    start_balance: float
    end_balance: float
    cagr: float
    max_drawdown: float
    sortino: float
    upi: float
    data_source: str


@dataclass
class VerifyResult:
    """One model's verification outcome and any mismatch details."""

    key: str  # copied from the run summary record
    passed: bool
    diffs: list[str] = field(default_factory=list)
    error_msg: str = ""


@dataclass(frozen=True)
class SiteRequest:
    """Picklable per-batch inputs for rendering report pages."""

    build_dir: Path
    run_label: str
    published: tuple[tuple[str, str, str], ...]  # file path, section key, run key
    navigation: tuple[tuple[str, str], ...]
    models_href: str


@dataclass(frozen=True)
class Constituent:
    """One MODEL-sourced part of a fixed-weight portfolio."""

    reference: str
    weight: int
    published_key: str = ""  # key of the published report, if any


@dataclass
class RunSummaryRecord:
    """
    One row in the end-of-batch summary block printed by _print_summary_block().

    Date fields are pre-formatted strings so asterisk decoration (effective-
    window shortfall flag) can be applied before storage. All numeric fields
    are bare floats — formatting is deferred to the print function.

    Asterisk semantics: a decorated date is the EFFECTIVE simulated bound
    (from BacktestResult), shown because it fell short of the requested
    model window. An undecorated date is the requested config date.

    status is the model's normalized disposition/role tag; notes is its
    freeform explanation. score is the batch-scoped composite rank populated
    by the Orchestrator from Analytics; None means failed or unrankable. It is
    valid only for the specific batch population used to compute it, so changing
    or filtering batch membership requires recomputation. For failed runs:
    failed=True, error_msg carries the exception string, required numeric fields
    are 0.0, and defaulted real fields remain NaN. A failed record keeps
    the hydrated model's status, notes and display family. These fields
    default to empty when loading fails before a Model is available.
    key comes from the spec when set, otherwise from the hydrated Model.key
    or the load target if hydration failed. name holds the model label, or
    the key when loading failed.
    """

    key: str
    variant: str  # sweep-permutation label only; empty when not a sweep run
    start_date: (
        str  # "YYYY-MM-DD"; "*YYYY-MM-DD" = effective start, later than requested
    )
    end_date: str  # "YYYY-MM-DD"; "YYYY-MM-DD*" = effective end, earlier than requested
    start_balance: float
    end_balance: float
    cagr: float
    stdev: float
    best_year: float
    worst_year: float
    max_drawdown: float
    sharpe: float
    sortino: float
    market_corr: float
    ulcer_index: float
    upi: float
    score: float | None = None
    trade_count: int | None = None
    annualized_turnover: float | None = None
    real_end_balance: float = float("nan")
    real_cagr: float = float("nan")
    strategy: str = ""  # config.strategy — e.g. "ASSET", "PORTFOLIO", "XDM"
    status: str = ""  # "excluded" | "benchmark" | "" (undocumented)
    data_source: str = ""  # config.source   — e.g. "YF", "PV", "TIINGO", "LZP"
    notes: str = ""  # freeform model annotation; Excel summary only
    failed: bool = False
    error_msg: str = ""
    name: str = ""
    constituents: tuple[Constituent, ...] = ()
    report_file: str = ""
    family: str = ""  # model display family for the static models page

    def __post_init__(self) -> None:
        """Fill the name from the key when none was given."""
        if not self.name:
            self.name = self.key


@dataclass
class PriceData:
    """
    Market data for one model run — the Market Data layer's output contract.

    Produced by: MarketData.fetch()
    Consumed by: Indicator (prices + availability), Simulation (prices),
                 Analytics (rf derivation), Orchestrator (source_frequencies
                 compatibility check), Presentation (source_tickers,
                 coverage_gaps), Analytics (observation_bounds).

    Covers the full warmup window through end_date — warmup truncation
    happens once, in the Simulation layer.

    availability is captured BEFORE the general ffill (NaN = genuinely no
    data that day), then valid_from/valid_to bounds are applied; prices are
    ffilled afterward and returns are pct_change of the ffilled prices.
    observation_bounds captures genuine native first/last observations before
    those fills and after valid_from/valid_to filtering.

    Composite runs may also contain synthetic MODEL columns from PORTFOLIO
    constituents or a MODEL-backed benchmark on any strategy. Their sparse
    equity-curve observations use the same pre-fill availability and
    observation-bound semantics. source_frequencies reports "ME" for monthly
    referenced models and the legacy compatibility bucket "D" otherwise; it is
    not a literal native-frequency claim for weekly synthetic series.

    trading_calendar is the Market Data-owned canonical trading index. It is
    sorted, unique, and a subset of prices.index. Market Data emits the clean
    calendar whenever one is determinable; only non-daily models without a safe
    calendar definer receive the full price index as a fallback.

    For next-close execution, execution_prices is a separate frame extending
    through the fixed execution horizon. native_observations contains each
    ticker's non-NaN, validity-bounded native prices through that horizon.
    terminal_observations contains the first genuine date after Model.end_date,
    sourced from full fetched history; None proves that no such date exists.
    These execution surfaces never extend prices or its signal calendar. For
    signal-close execution they remain empty.
    """

    prices: pd.DataFrame  # date × ticker, daily adj_close
    returns: (
        pd.DataFrame
    )  # date × ticker, daily period returns (pct_change of adj_close)
    availability: pd.DataFrame  # date × ticker, bool mask
    # False = ticker not eligible this period
    date_range: tuple[date, date]
    tickers: list[str]
    source_frequencies: dict[str, str]  # ticker → native frequency of its source
    # "D" = daily, "ME" = monthly
    # populated by MarketData from source registry
    trading_calendar: pd.DatetimeIndex = field(
        default_factory=lambda: pd.DatetimeIndex([])
    )
    # Canonical dates used to count daily-unit LBP windows. MarketData always
    # populates this; the empty default preserves direct contract construction.
    observation_bounds: dict[str, tuple[pd.Timestamp, pd.Timestamp]] = field(
        default_factory=dict
    )
    # first/last genuine non-NaN native observation per ticker; absent means
    # no observations survived windowing and valid_from/valid_to filtering
    coverage_gaps: list["CoverageGap"] = field(default_factory=list)
    # trailing price-coverage gaps for model-universe tickers; leading-edge
    # selectability lives on BacktestResult.leading_asset_shortfalls
    source_tickers: pd.DataFrame | None = None
    # date × canonical_ticker DataFrame; values = actual source
    # ticker per row. Same index and columns as prices.
    # None when no backfill chains contributed rows with a
    # different ticker symbol (the common case).

    # next_close-only surfaces. The signal frame above always ends at
    # Model.end_date; these fields never feed Indicator or reporting labels.
    execution_prices: pd.DataFrame | None = None
    native_observations: dict[str, pd.Series] = field(default_factory=dict)
    terminal_observations: dict[str, pd.Timestamp | None] = field(default_factory=dict)
    # First genuine observation after Model.end_date from full fetched history;
    # None is the explicit exhaustion marker.

    def __post_init__(self) -> None:
        """Default direct constructions to the benign full price index."""
        if self.trading_calendar.empty and not self.prices.empty:
            self.trading_calendar = pd.DatetimeIndex(self.prices.index)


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

    lengths: list[int]
    units: list[str]  # "M", "D", or "W" per entry
    weights: list[int]  # must sum to 100
    weighting: str = "PERF"  # "PERF" or "RANK"


@dataclass
class TaaConfig:
    """
    Strategy-specific config for TAA strategies (XDM, BAA).

    Per-universe LBP configs override default_lbp; None falls back to default_lbp.
    At least default_lbp must be non-None for any indicator computation to work.
    """

    possession_mode: str = "ABSOLUTE"  # "ABSOLUTE" | "BREADTH"
    possession_breadth_threshold: int = 1

    default_lbp: LbpConfig | None = None
    possession_lbp: LbpConfig | None = None  # None → use default_lbp
    offensive_lbp: LbpConfig | None = None  # None → use default_lbp
    defensive_lbp: LbpConfig | None = None  # None → use default_lbp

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

    weights: list[int]
    rebalance_frequency: str = "YE"


@dataclass
class Model:
    """
    A fully hydrated model configuration — a parameterized instance of a
    strategy (strategy is the class; Model is the constructor arguments).

    Produced by: ModelStore (hydrated from INI). Read-only everywhere else.
    A blank name takes the key at construction, so a copy with a new key
    retains the filled name unless the caller also supplies a name.

    strategy holds a STRATEGY_REGISTRY key ("XDM", "ASSET", "PORTFOLIO",
    "BAA") — never a class name. status is a normalized optional model
    annotation constrained by ALLOWED_MODEL_STATUSES; empty means no
    disposition decision has been documented. notes is freeform context for
    that annotation and has no execution effect. verify is trimmed, unparsed
    metadata consumed only by the CLI's explicit verification mode.

    open_run is resolved metadata, not an INI setting. It is true when the
    final requested end_date reaches the captured reference today or later.
    Model Store and Orchestrator resolution own the value; downstream layers
    consume it without reading the wall clock.

    warmup_days is the derived calendar-day span of price history required
    before start_date to warm up all indicators. It is internal, computed by
    Model Store from the LBP configuration and optional period-loss screen.
    Users cannot override the derived span.

    Ticker fields: `tickers` is the traded list for ASSET/PORTFOLIO
    strategies; the three universe lists drive TAA strategies. Both groups
    feed Market Data fetching and Simulation's per-asset column universe.
    Risk-free, benchmark, and inflation are reference tickers; inflation is a
    concrete ordinary TickerConfig, not RISKFREE indirection.
    A PORTFOLIO ticker with source "MODEL" names a flat model constituent. A
    benchmark with source "MODEL" names a flat benchmark model on any strategy.
    Model Store validates and Orchestrator resolves both before Market Data.

    Exactly one of taa_config / portfolio_config is non-None for TAA /
    PORTFOLIO models respectively; both are None for ASSET.
    """

    # Identity — all strategies
    key: str  # the INI section key
    description: str
    strategy: str  # registry key e.g. "XDM" — resolves to a strategy class
    link: str | None = None
    status: str = ""  # "excluded" | "benchmark" | "" (undocumented)
    notes: str = ""  # freeform annotation; no validation
    verify: str = ""  # trimmed raw verification metadata; no backtest effect

    # Tickers — ASSET and PORTFOLIO use tickers; TAA uses the three universe lists
    tickers: list[TickerConfig] = field(default_factory=list)
    offensive_tickers: list[TickerConfig] = field(default_factory=list)
    defensive_tickers: list[TickerConfig] = field(default_factory=list)
    possession_tickers: list[TickerConfig] = field(default_factory=list)

    # Execution — all strategies
    trading_frequency: str = "ME"
    trade_execution: str = TRADE_EXECUTION_SIGNAL_CLOSE
    num_assets: int = 1
    num_defensive_assets: int = 1
    period_loss_threshold: int | None = None
    warmup_days: int = 0  # LBP history and, when screened, two period closes
    start_date: date = field(default_factory=lambda: date(1998, 1, 1))
    end_date: date = field(default_factory=lambda: date(2026, 4, 30))
    open_run: bool = False  # derived: requested end_date reaches today or later
    start_balance: float = 10_000.0
    source: str = "YF"
    off_calendar_sources: list[str] = field(default_factory=list)

    # Reference tickers — all strategies
    risk_free_ticker: TickerConfig = field(
        default_factory=lambda: TickerConfig(ticker="DTB3", source="FRED")
    )
    benchmark_ticker: TickerConfig = field(
        default_factory=lambda: TickerConfig(ticker="VFINX", source="YF")
    )
    inflation_ticker: TickerConfig = field(
        default_factory=lambda: TickerConfig(
            ticker="CPIAUCSL",
            source="FRED",
            backfill=TickerConfig(ticker="CPIAUCNS", source="FRED"),
        )
    )

    # Indicator list — TAA strategies only; empty for ASSET/PORTFOLIO
    indicators: list[str] = field(default_factory=list)

    # Strategy-specific sub-configs — exactly one is non-None for TAA/PORTFOLIO;
    # both are None for ASSET
    taa_config: TaaConfig | None = None
    portfolio_config: PortfolioConfig | None = None
    name: str = ""  # INI name value, or the model key when blank
    family: str = ""  # display family from the INI family key, with no runtime effect

    def __post_init__(self) -> None:
        """Fill the name from the key when no label was given."""
        if not self.name.strip():
            self.name = self.key

    @property
    def max_asset_slots(self) -> int:
        """Widest asset-slot count across the offensive and defensive sleeves."""
        return max(self.num_assets, self.num_defensive_assets)

    def indicator_config(self, universe: Universe, indicator: str) -> LbpConfig | None:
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
    """
    Indicator scores per universe — the Indicator layer's output contract.

    Produced by: IndicatorLayer.compute() (TAA strategies); buy-and-hold
                 strategies construct the empty stub by_universe={}.
    Consumed by: Signal and Simulation layers; Presentation (the three signal
                 worksheets' LBP scores, via BacktestResult.indicator_data).

    by_universe keys are Universe.value strings ("possession", "offensive",
    "defensive"). Each DataFrame:
        index:   trading_frequency dates (warmup included — not truncated)
        columns: MultiIndex (ticker, indicator), e.g. ("SPY", "lbp_score")
    Access pattern: df.xs("lbp_score", axis=1, level="indicator").

    Screened offensive frames also carry period_return per ticker.

    NaN score = ticker unavailable that period (availability mask applied);
    the Signal layer treats NaN as ineligible for ranking.
    """

    by_universe: dict[str, pd.DataFrame]
    trading_frequency: str  # carried forward


# ---------------------------------------------------------------------------
# Signal Layer
# ---------------------------------------------------------------------------


@dataclass
class SignalData:
    """
    Asset-selection signals per universe — the Signal layer's output.

    Produced by: SignalLayer.compute() (TAA strategies); buy-and-hold
                 strategies construct minimal stub frames.
    Consumed by: Decision and Presentation layers.

    by_universe frames (all on the trading_frequency index, full window):
      "possession" → column "next_possession":
                     "offensive" | "defensive" | NaN (warmup / all-NaN row)
      "offensive"  → columns "next_asset_1".."next_asset_T":
                     ticker string | NaN (slot unfilled)
      "defensive"  → columns "next_asset_1".."next_asset_TD"

    possession_winners is a boolean frame on the possession frame's index.
    True identifies a ticker that won or contributed to Gate 1 on that row.
    ABSOLUTE mode includes risk-free first plus the deduplicated possession
    assets; risk-free is True for a defensive fallback with an available rf
    score. BREADTH includes possession assets only and marks positive-momentum
    contributors on offensive rows. Rows without a faithful winner are all
    False. Buy-and-hold stubs leave this field as None.

    All values are END-of-period recommendations for the NEXT period —
    no shift applied here (Allocation's job). Screened models also carry the full offensive
    ranking and period returns for Decision. Scores remain in IndicatorData.
    """

    by_universe: dict[str, pd.DataFrame]
    trading_frequency: str  # carried forward
    possession_winners: pd.DataFrame | None = None
    offensive_ranking: pd.DataFrame | None = None
    offensive_period_returns: pd.DataFrame | None = None


# ---------------------------------------------------------------------------
# Decision Layer
# ---------------------------------------------------------------------------


@dataclass
class PeriodDecision:
    """
    Documents the per-row schema of DecisionData.decisions. Nothing
    constructs instances today — the decisions frame stores these fields
    as columns (string enum values, object dtype).
    """

    signal_reason: DecisionReason  # what Signal recommended
    final_reason: DecisionReason  # what Decision actually chose
    overridden: bool  # did Decision override Signal?
    override_cause: str | None  # e.g. "period_loss_screen" or "no_eligible_offensive"


@dataclass
class DecisionData:
    """
    Confirmed decisions + audit trail — the Decision layer's output.

    Produced by: DecisionLayer.compute(). Screened models store the offensive
    slot comparison and failed names in offensive_screen. A membership model
    can fall back to defense when its offensive selection is empty.
    Consumed by: Allocation; Presentation (Possession, Offensive, and
                 Defensive Signals worksheet columns).

    decisions stores STRING enum values ("best_asset"), object dtype — not
    DecisionReason members — so NaN warmup rows coexist with values and
    round-trips stay clean. NaN possession propagates NaN across all
    decision columns.
    """

    decisions: pd.DataFrame  # date × {signal_reason, final_reason,
    #          overridden, override_cause}
    # one row per rebalance period
    final_assets: pd.DataFrame  # date × slot (final_asset_1..max_asset_slots)
    universe_assets: dict[str, pd.DataFrame]
    # offensive -> date × next_asset_1..num_assets, unshifted
    # defensive -> date × next_asset_1..num_defensive_assets, unshifted
    final_possession: pd.Series  # date → "offensive"|"defensive"|NaN
    # confirmed possession stance after any overrides
    # normally mirrors SignalData; may carry the empty-offensive fallback
    trading_frequency: str
    offensive_screen: pd.DataFrame | None = None


# ---------------------------------------------------------------------------
# Allocation Layer
# ---------------------------------------------------------------------------


@dataclass
class AllocationSeries:
    """
    Portfolio weights per rebalance period — the Allocation layer's output.

    Produced by: AllocationLayer.compute() (TAA — this is where the
                 pipeline's single shift(1) is applied: row t reflects
                 decisions[t-1]); buy-and-hold strategies build their own
                 constant/target-weight series with NO shift.
    Consumed by: Simulation (weights index is the authoritative rebalance
                 date sequence); Analytics (held-period allocation stats).

    weights: fixed column set (offensive + defensive + risk_free, benchmark
    excluded), float64. Non-warmup rows sum to exactly 1.0 — weight spreads
    equally across FILLED slots only (no cash remainder for unfilled
    slots). Warmup rows are all-NaN; truncation happens in Simulation.
    """

    weights: pd.DataFrame  # date × ticker, sums to 1.0 per row
    possession: pd.Series  # date → "offensive"|"defensive"|NaN
    # ("cash" arrives when Decision's TIMEOUT lands)
    chosen_assets: pd.DataFrame  # date × slot (up to max_asset_slots), shifted
    chosen_universe_assets: dict[str, pd.DataFrame]
    # Per-sleeve widths: offensive num_assets, defensive num_defensive_assets
    signal_period: pd.Series  # date → date (audit trail: which signal drove this)
    # PORTFOLIO schedule extends one trading label past weights.
    rebalance_due: pd.Series | None = None
    # Post-return, pre-rebalance weights. Unavailable for membership portfolios.
    closing_weights: pd.DataFrame | None = None


# ---------------------------------------------------------------------------
# Simulation Layer
# ---------------------------------------------------------------------------

# Column key constants for BacktestResult unified DataFrames.
# Benchmark key is always model.benchmark_ticker.ticker — no constant.
# Asset keys are bare ticker strings (e.g. "VFINX", "CASH").
COL_KEY_MODEL = "model"
COL_KEY_OFFENSIVE = "offensive"
COL_KEY_DEFENSIVE = "defensive"

# Fixed worksheet names in one per-model results workbook. Model Store uses
# this neutral contract to reject MODEL constituent names that Excel cannot
# represent without colliding; Presentation consumes the same ordered tuple.
RESULT_WORKSHEET_NAMES = (
    "Model",
    "Read Me",
    "Parameters",
    "Metrics",
    "Trades",
    "Possession Signals",
    "Offensive Signals",
    "Defensive Signals",
    "Offensive",
    "Defensive",
)


@dataclass(frozen=True)
class AssetLeadingShortfall:
    """
    One (asset, role) leading-edge unavailability within the live simulation
    window. Produced by SimulationLayer; consumed by the orchestrator leading
    warning and the Excel Start-Date highlight (neither recomputes it).

    role is the Universe value ("possession"/"offensive"/"defensive") for TAA
    strategies, or None for a buy-and-hold traded ticker (no role).
    periods is the count of leading trading-frequency periods, from start_date,
    that the asset has no valid indicator score (TAA) or no price availability
    (buy-and-hold) in that role.
    membership_explained is true only for a membership ticker whose shortfall
    is shorter than its membership-active period count. Membership-free
    tickers and members with no usable period at all remain false.
    """

    ticker: str
    role: str | None
    periods: int
    membership_explained: bool = False


@dataclass
class BacktestResult:
    """
    Complete simulation output — assembled by SimulationLayer.run(), the
    pipeline's single warmup-truncation point. Consumed by Analytics and
    Presentation. Used by every strategy family.

    portfolio_value / period_returns are on the live (post-warmup) index;
    period_returns is NaN-free by construction (live-window gaps become 0.0
    with a logged warning).

    The four unified derived DataFrames share one column universe:

        column                 key                            NaN policy
        COL_KEY_MODEL          "model"                        never NaN
        COL_KEY_OFFENSIVE /    constants                      NaN when the shifted
        COL_KEY_DEFENSIVE                                     universe pick is NaN
        benchmark              model.benchmark_ticker.ticker  internal NaN filled
                                                              0.0; next-close trailing
                                                              execution gap stays NaN
        per-asset              bare ticker strings            NaN stays NaN

    The offensive/defensive columns are always-invested hypotheticals of
    the prior period's #1 universe pick held this period. They ignore actual
    possession stance.
    Per-asset columns cover simulation._resolve_asset_tickers(model)'s
    union (Model.tickers + universe lists + rf + benchmark); a ticker
    absent from that union is invisible to Analytics and Presentation.

    rf_period_returns is produced by Simulation on the same period index and
    execution basis as period_returns. Risk-free is part of the execution-required
    set, so the trailing edge of the effective live window is clipped to where
    risk-free executes; in normal use (a daily risk-free series) the result is
    NaN-free. A rare internal risk-free execution gap is not clipped and remains
    NaN — Analytics then aborts the run loudly (a data problem), rather than
    silently continuing.

    annual_returns_df uses an integer-year index. A year with some valid
    periods in a column compounds over just those periods (partial-year
    return); a year with no valid periods is NaN, never a fabricated 0.0.
    """

    # Strategy — named fields, load-bearing, touched by every layer
    portfolio_value: pd.Series  # date → float, model compounded value
    period_returns: pd.Series  # date → float, model period returns
    rf_period_returns: pd.Series  # matched execution-basis risk-free returns

    # Carried-forward layer outputs (unchanged)
    allocations: AllocationSeries
    price_data: PriceData
    indicator_data: IndicatorData  # carried forward for Presentation layer
    # (LBP scores used by the three signal worksheets)
    signal_data: SignalData
    decision_data: DecisionData

    # Unified derived DataFrames (all default None — populated by SimulationLayer)
    # Column keys: COL_KEY_MODEL, COL_KEY_OFFENSIVE, COL_KEY_DEFENSIVE,
    #              bm_ticker string, per-asset ticker strings
    period_returns_df: pd.DataFrame | None = None
    portfolio_values_df: pd.DataFrame | None = None
    drawdown_df: pd.DataFrame | None = None
    annual_returns_df: pd.DataFrame | None = None

    # Effective simulation window (populated by SimulationLayer after
    # dead-zone clipping). effective_start/effective_end are the first/last
    # simulated periods actually run. A shortfall flag is True when the
    # effective bound falls short of the model's requested window at
    # trading-frequency granularity (ME: year-month; W-*: ISO year-week;
    # D/B: > 4 calendar days). Presentation reads these — never recomputes.
    effective_start: date | None = None
    effective_end: date | None = None
    start_shortfall: bool = False
    end_shortfall: bool = False

    # Per-asset, per-role leading-edge unavailability, populated by SimulationLayer.
    # Empty = every configured asset selectable in every role from start_date.
    leading_asset_shortfalls: list[AssetLeadingShortfall] = field(default_factory=list)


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
        Batch-local filename/log label. Format:
        "{key}_Results_{timestamp}_{submission_index}", where key is the
        hydrated Model.key. The index
        makes same-model runs submitted in one batch produce distinct files;
        callers must not treat this wall-clock value as a stable identifier.
    timestamp : datetime
        Naive local wall-clock time immediately before Analytics. Stored as a
        datetime object; the Presentation layer formats it for display.
    """

    run_id: str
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

    periods_held: int
    pct_of_periods: float
    average_gain: float  # positive
    average_loss: float  # negative, or 0.0 if no losing periods
    geometric_mean_period: float


@dataclass
class ModelTrade:
    """
    One holding episode in a model's trade log - a maximal run of consecutive
    live-window ME periods with the same held possession and canonical
    per-ticker weight allocation. A new episode starts when the allocation
    changes or possession flips. Rank reshuffles and duplicate-slot reshaping
    that preserve per-ticker weights stay in one episode. The possession-flip
    rule makes the same allocation under offensive and defensive sleeves two
    rows.

    start_date is the inclusive first calendar day of the first held period;
    end_date is the last held period-end, and duration is the period count. These
    are period labels rather than literal execution dates, so under next_close
    start_date can precede the actual fill by a day or two. Returns are compounded
    over the episode. Missing benchmark coverage makes both benchmark_return and
    excess_return NaN. is_open marks the final currently held episode. is_partial
    means either Model.end_date falls before the terminal period's calendar
    month-end or an open next-close terminal period is still marked at its signal
    close because strict execution has not happened. as_of names the backing
    close for that provisional return. A completed final ME episode remains
    is_open=True but has is_partial=False and as_of=None, so Presentation logs it
    as closed.
    """

    number: int
    start_date: date
    end_date: date
    duration: int
    possession: str
    assets: tuple[str, ...]
    weights: tuple[float, ...]
    model_return: float
    benchmark_return: float
    excess_return: float
    is_open: bool = False
    is_partial: bool = False
    as_of: date | None = None


@dataclass
class SignalScoreRow:
    """
    One eligible terminal LBP score in a current-signal context table.

    is_selected is copied from terminal DecisionData, not inferred by re-ranking
    the score. Analytics pre-sorts rows according to the table weighting.
    """

    ticker: str
    score: float
    is_selected: bool


@dataclass
class SignalContextTable:
    """
    Terminal LBP scores for one universe, sorted for display.

    weighting records PERF or RANK for score formatting and best-first sorting;
    NaN-score tickers are excluded. For a BREADTH possession gate,
    breadth_count and breadth_threshold are populated. breadth_count counts
    exactly the possession-asset columns consumed by Signal: configured
    possession_tickers, or offensive_tickers when derived. The auto-added
    risk-free context column is outside that set, while a risk-free ticker
    explicitly listed as a gate asset is counted.
    """

    title: str
    universe: str
    weighting: str
    rows: list[SignalScoreRow]
    breadth_count: int | None = None
    breadth_threshold: int | None = None


@dataclass
class CurrentModelSignal:
    """
    Forward-looking terminal DecisionData stance and selected assets.

    stance and selected_assets come from final_possession and all filled
    final_assets slots on the terminal DecisionData row. Repeated tickers are
    aggregated to per-ticker weights in first-appearance slot order. The score
    tables are display context only. selected_assets is empty when the terminal
    stance exists but every active-universe selection slot is empty; the signal
    remains available so Presentation can render the stance and "no eligible
    asset".
    A non-empty awaiting list means the terminal selection was computed from a
    partial ranked field. Presentation retains selected_assets as score context
    but must not present it as the current pick.
    """

    signal_date: date
    stance: str
    selected_assets: tuple[str, ...]
    selected_weights: tuple[float, ...]
    context_tables: list[SignalContextTable]
    awaiting: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class PeriodSignalRow:
    """One scored asset in a period signal table."""

    place: int  # 1-based position, best first
    ticker: str
    score: float
    is_marked: bool  # possession table: a Gate 1 winner; selection table: held


@dataclass(frozen=True)
class PeriodSignalTable:
    """One universe's scores for one period, best first."""

    universe: str  # "possession" | "offensive" | "defensive"
    weighting: str  # "PERF" | "RANK"
    rows: tuple[PeriodSignalRow, ...]


@dataclass(frozen=True)
class PeriodSignal:
    """A model's decision for one period, with the facts behind it."""

    period_end: date  # label of the period the scores come from
    target_end: date  # label of the period the decision applies to
    is_final: bool
    is_started: bool  # False only for a period with no decision row
    is_upcoming: bool  # no row on an open run whose next period has not begun
    prices_through: date | None  # last calendar day in the period; None if none
    prices_ahead: bool  # prices_through is later than the as-of date
    stance: str | None  # "offensive" | "defensive"; None = no decision
    holdings: tuple[tuple[str, float], ...]  # (ticker, weight), display order
    possession_mode: str  # "ABSOLUTE" | "BREADTH"
    risk_free: str  # risk-free ticker
    breadth_count: int | None
    breadth_threshold: int | None
    override_cause: str | None  # "period_loss_screen" | "no_eligible_offensive"
    screened_out: tuple[str, ...]
    awaiting: tuple[str, ...]
    tables: tuple[PeriodSignalTable, ...]


@dataclass(frozen=True, eq=False)
class SleeveRun:
    """One MODEL sleeve as the blend ran it, supplied to Analytics."""

    reference: str
    model: Model
    result: BacktestResult


@dataclass(frozen=True)
class SleeveSignal:
    """One row of a blend's signal cards, with its target percentage."""

    reference: str
    name: str
    weight: int
    kind: str
    final: PeriodSignal | None
    current: PeriodSignal | None


@dataclass(frozen=True)
class SleeveMove:
    """One sleeve's holdings in the balance month and the target month."""

    name: str
    weight: int  # configured weight in the blend
    execution: str  # the sleeve model's trade_execution; a plain ticker
    # is "signal_close"
    held: tuple[str, ...]  # funds held in the balance month, display order
    target: tuple[str, ...]  # funds held in the target month, display order
    changed: bool


@dataclass(frozen=True)
class FundAllocation:
    """One row of a blend's allocation calculator."""

    fund: str  # ticker
    expected_weight: float | None  # share of the blend at the close of the
    # balance month; None if not held then
    target_weight: float  # share of the blend in the target month; 0.0 if none
    held: bool  # a sleeve held it in the balance month
    moves: tuple[tuple[str, float], ...]  # (fund, share of this balance)
    owners: tuple[tuple[str, float], ...]  # (sleeve name, share of balance)


@dataclass(frozen=True)
class BlendAllocation:
    """What a blend's report needs to turn typed balances into targets."""

    balance_end: date
    target_end: date
    rebalance_due: bool
    prices_basis: str  # "shared" | "mixed" | "none"
    prices_through: date | None  # set only when prices_basis is "shared"
    funds: tuple[FundAllocation, ...]
    sleeves: tuple[SleeveMove, ...]
    blocked_reason: str | None = None  # None = figures available
    blocked_sleeve: str | None = None  # sleeve name, when one sleeve blocks
    blocked_month: date | None = None  # label of the missing decision
    blocked_tickers: tuple[str, ...] = ()


@dataclass(frozen=True)
class BlendSignals:
    """Each sleeve's final and in-progress decision for a blend's report."""

    final_end: date
    final_target: date
    current_end: date
    current_target: date
    is_finished: bool
    is_upcoming: bool
    final_through: date | None
    current_through: date | None
    sleeves: tuple[SleeveSignal, ...]
    allocation: BlendAllocation | None = None


@dataclass(frozen=True)
class ModelSignals:
    """The final and in-progress signals of a monthly tactical model."""

    final: PeriodSignal | None  # None = no finished period yet
    current: PeriodSignal  # is_started False when the period has no row


@dataclass
class ModelTradesReport:
    """
    Trade episodes plus the forward-looking terminal model signal.

    trades contains the final currently held episode marked is_open. The current
    signal is None when the terminal decision stance is unavailable. The workbook
    reads current_signal. The report site reads the period decisions in signals.
    """

    trades: list[ModelTrade]
    current_signal: CurrentModelSignal | None
    signals: ModelSignals | None = None


@dataclass(frozen=True)
class DrawdownEpisode:
    """A ranked fall below a period-end high, measured in trading periods."""

    rank: int
    start: date
    trough: date
    recovery: date | None
    depth: float
    length: int
    recovery_periods: int | None
    underwater: int


@dataclass(frozen=True, eq=False)
class RollingReturnWindow:
    """Annualized rolling returns indexed by the end of each full window."""

    years: int
    average: float
    high: float
    low: float
    series: pd.Series


@dataclass(frozen=True)
class UpDownMarketRow:
    """Model performance relative to its benchmark over shared periods."""

    market: str
    periods: int
    periods_ahead: int
    share_ahead: float | None
    average_active_return: float | None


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

    model_name: str
    run_context: RunContext  # execution metadata — run_id, timestamp
    # Core returns
    cagr: float  # annualised geometric mean of period returns
    total_return: float  # (end_balance / start_balance) - 1
    simple_return: float  # arithmetic sum of period returns

    # Mean returns
    arithmetic_mean_period: float  # mean(period_returns)
    arithmetic_mean_annual: float  # (1 + arith_mean_period)^ppy - 1
    geometric_mean_period: float  # prod(1+r)^(1/N) - 1
    geometric_mean_annual: float  # (1 + gm_period)^ppy - 1

    # Risk-adjusted ratios
    sharpe: float  # annualised Sharpe ratio
    sortino: float  # annualised Sortino ratio (PV-matching)
    calmar_ratio: float  # CAGR(36m) / abs(max_dd(36m))
    ulcer_performance_index: float  # CAGR / ulcer_index
    treynor_ratio: float  # (CAGR - rf) / beta, annualised %

    # Volatility / dispersion
    annualised_volatility: float  # std(period_returns, ddof=1) * sqrt(ppy)
    volatility_period: float  # std(period_returns, ddof=1)
    downside_deviation_period: float  # sqrt(mean(min(0, r)^2))
    max_drawdown: float  # negative float, e.g. -0.35
    gain_loss_ratio: float  # avg_gain / avg_loss

    # Drawdown detail
    ulcer_index: float  # RMS of drawdown series
    max_drawdown_start: date  # first period of the max drawdown decline
    max_drawdown_end: date  # trough of max drawdown
    max_drawdown_duration: int  # periods from peak to trough

    # Period statistics
    num_periods: int
    positive_periods: int
    negative_periods: int
    win_rate: float  # positive_periods / num_periods
    average_gain: float  # mean of positive returns
    average_loss: float  # mean of abs(negative returns)
    best_period_return: float
    worst_period_return: float
    best_period_date: date
    worst_period_date: date

    # Annual statistics
    best_year_return: float
    worst_year_return: float
    best_year: int
    worst_year: int

    # Benchmark-relative metrics
    active_return: float  # annualised geometric excess return vs benchmark
    beta: float  # systematic risk vs benchmark
    alpha: float  # annualised Jensen's alpha
    r_squared: float  # fraction of variance explained by benchmark
    market_correlation: float  # Pearson correlation with benchmark returns
    tracking_error: float  # annualised std of active returns
    information_ratio: float  # active_return / tracking_error

    # Active-return series use the same portfolio / benchmark / risk-free
    # common frame as the benchmark-relative metrics. With at least two shared
    # periods, std(active_period_returns, ddof=1) * sqrt(ppy) equals
    # tracking_error; a single shared period retains its value while tracking
    # error uses the existing n < 2 guard value 0.0. Annual values subtract
    # compound returns calculated over shared periods within each calendar year.
    # Both fields are None on benchmark results and when no periods are shared.
    active_period_returns: pd.Series | None = None
    active_annual_returns: dict[int, float] | None = None

    # Inflation-aware reference metrics use a monthly CPI grid over the covered
    # window. Finite real values may trail the nominal endpoint by up to two CPI
    # months. NaN means CPI is absent, gap-broken, or at least three months stale;
    # nominal metrics remain valid. annual_inflation holds covered calendar-year
    # values and NaN for years affected by an unaccepted coverage gap.
    real_cagr: float = float("nan")
    real_end_balance: float = float("nan")
    annual_inflation: dict[int, float] | None = None

    # Per-universe and per-asset MetricsResult (computed by AnalyticsLayer)
    # Keys match BacktestResult DataFrame column keys.
    # benchmark_metrics remains a separate named field (established contract).
    universe_metrics: dict[str, MetricsResult] | None = None
    asset_metrics: dict[str, MetricsResult] | None = None

    # Held-period selection statistics — scoped to periods actually held.
    # Keys: bare ticker strings for assets, COL_KEY_OFFENSIVE/COL_KEY_DEFENSIVE for universes.
    # Ordered: possession tickers → offensive tickers → defensive tickers → universe keys.
    allocation_stats: dict[str, AllocationStats] | None = None

    # Trading activity is defined only for semantic single-held-asset models.
    # It remains unset on benchmark, universe, and asset MetricsResult objects.
    trade_count: int | None = None
    annualized_turnover: float | None = None
    average_turnover_per_period: float | None = None

    # Model Trades surface, populated only on the top-level monthly TAA result.
    trades_report: ModelTradesReport | None = None

    # Recursive benchmark (set by AnalyticsLayer.compute() after both MetricsResult are built)
    benchmark_metrics: MetricsResult | None = None

    # Deepest ten episodes on model and benchmark. Empty when no balance fell.
    drawdown_episodes: tuple[DrawdownEpisode, ...] | None = None
    # Full rolling windows on month-end model and benchmark results only.
    rolling_returns: tuple[RollingReturnWindow, ...] | None = None
    # Up, down and all shared periods on the top-level model result only.
    up_down_markets: tuple[UpDownMarketRow, ...] | None = None
    # Monthly blend report, populated from the embedded sleeve runs.
    blend_signals: BlendSignals | None = None
