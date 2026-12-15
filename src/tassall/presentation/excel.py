"""Presentation-layer Excel output using xlsxwriter.

The fixed workbook tabs group three signal audit sheets before the Offensive
and Defensive result sheets. Possession Signals contains determinant scores
and the resulting stance and asset signals. Offensive Signals and Defensive
Signals contain role-universe scores and the resulting unshifted asset picks.
All three share a T0-plus-live date layout.

The Model Monthly Returns table owns the hold-era labels. TAA models show
Possession and Ticker; non-TAA models show Ticker. Winner conditional formats
on role and asset Return cells use the Model table's captured columns and
header row. Charts are inserted after the widest possible hub table, while each
cross-sheet series resolves its values from the source sheet's own layout.

Values come directly from BacktestResult, MetricsResult, or upstream-populated
RunSummaryRecord fields. Presentation only reindexes, groups, and formats them.
"""

from __future__ import annotations

import logging
import math
from pathlib import Path
from typing import Any, NamedTuple

import pandas as pd

from tassall.contracts import (
    COL_KEY_DEFENSIVE,
    COL_KEY_MODEL,
    COL_KEY_OFFENSIVE,
    LBP_WEIGHTING_RANK,
    POSSESSION_MODE_ABSOLUTE,
    RESULT_WORKSHEET_NAMES,
    AllocationStats,
    BacktestResult,
    CoverageGap,
    CurrentModelSignal,
    MetricsResult,
    Model,
    ModelTrade,
    RunSummaryRecord,
    SignalContextTable,
    TickerConfig,
    Universe,
)

logger = logging.getLogger("tassall.presentation")

# Fixed per-model result sheets; shared with Model Store collision validation.
(
    _SHEET_MODEL,
    _SHEET_READ_ME,
    _SHEET_PARAMETERS,
    _SHEET_METRICS,
    _SHEET_TRADES,
    _SHEET_POSSESSION_SIGNALS,
    _SHEET_OFFENSIVE_SIGNALS,
    _SHEET_DEFENSIVE_SIGNALS,
    _SHEET_OFFENSIVE,
    _SHEET_DEFENSIVE,
) = RESULT_WORKSHEET_NAMES

_ROLE_SIGNAL_SHEETS = {
    Universe.OFFENSIVE: (_SHEET_OFFENSIVE_SIGNALS, "tbl_offensive_signals"),
    Universe.DEFENSIVE: (_SHEET_DEFENSIVE_SIGNALS, "tbl_defensive_signals"),
}

_READ_ME_CONTENT: tuple[tuple[str, str], ...] = (
    (
        "Model",
        "The main results tab. Shows a performance summary comparing the model "
        "to its benchmark, annual and monthly returns in a long-format table, "
        "and return charts. Active Return columns and charts show this tab's "
        "return minus the benchmark's over the periods both have data; on the "
        "Active Returns chart each bar is green when the benchmark was up that "
        "period and red when it was down.",
    ),
    (
        "Parameters",
        "Lists the model's configuration: strategy type, simulation dates, "
        "universe compositions, lookback period settings, decision parameters, "
        "and reference tickers.",
    ),
    (
        "Metrics",
        "Side-by-side strategy vs benchmark statistics (CAGR, max drawdown, "
        "Sharpe, Sortino, Ulcer Performance Index, and others), plus an asset "
        "and universe allocation summary showing how often each asset was held.",
    ),
    (
        "Trades",
        "A log of every trade the model made: dates, assets moved in and out, "
        "returns per holding period, and the current signal at the end of the run.",
    ),
    (
        "Possession Signals",
        "The lookback indicator scores that determine which universe (offensive "
        "or defensive) the model is in at each period. Shows per-ticker scores, "
        "the composite possession signal, and the resulting asset signal.",
    ),
    (
        "Offensive Signals",
        "The lookback indicator scores for each offensive asset at each period. "
        "Shows the raw scores that drive asset selection within the offensive "
        "universe.",
    ),
    (
        "Defensive Signals",
        "The lookback indicator scores for each defensive asset at each period. "
        "Shows the raw scores that drive asset selection within the defensive "
        "universe.",
    ),
    (
        "Offensive",
        "Performance results for the offensive universe as a whole: summary "
        "statistics, annual and monthly returns, and charts - the same layout as "
        "the Model tab but scoped to offensive periods.",
    ),
    (
        "Defensive",
        "Performance results for the defensive universe as a whole: summary "
        "statistics, annual and monthly returns, and charts - the same layout as "
        "the Model tab but scoped to defensive periods.",
    ),
)

_READ_ME_ASSET_TABS_INCLUDED = (
    "Asset tabs",
    "The remaining tabs show the same performance view for each individual "
    "asset in the model's universes, plus the risk-free asset when applicable.",
)

_READ_ME_ASSET_TABS_OMITTED = (
    "Asset tabs",
    "Per-asset performance tabs are omitted by default to keep the workbook "
    "small. The benchmark tab is still included because the Model, Offensive "
    "and Defensive charts read from it, and the risk-free tab is retained when "
    "its usual rule applies. Re-run with --excel-results-with-assets to include "
    "a performance tab for every asset in the model's universes.",
)

# Number formats. Every percent surface shares one rule: thousands
# separator on, decimals per surface. Cells show two decimals; chart axes
# keep the coarser no-decimal ticks. Long-run compound returns exceed
# 1,000%, so the separator is what keeps them readable (#312).
_PCT_FMT = "#,##0.00%"
_PCT_AXIS_FMT = "#,##0%"

# ---------------------------------------------------------------------------
# Colour palette (hex) — every colour used in this file lives here.
#
# Where a colour matches one of Excel's built-in cell styles it is named
# for that style and uses that style's colours: Good (green), Bad (red),
# Neutral (yellow). Prefer these generic names/colours for new styling.
# Same-value constants with different meanings are kept separate
# (e.g. _CLR_SECTION_TEXT vs _CLR_SCALE_MID) — never merge them.
# ---------------------------------------------------------------------------
_CLR_HEADER_BG = "#D9D9D9"
_CLR_HEADING_TEXT = "#17375E"  # heading1/heading2 font (dark navy)
_CLR_HEADING_BD = "#4472C4"  # heading underline (accent blue)
_CLR_MONTH_HDR_BD = "#AAAAAA"
_CLR_OFFENSIVE_BG = "#DBF5E0"
_CLR_OFFENSIVE_BD = "#8CCB9C"
_CLR_DEFENSIVE_BG = "#FFD9DE"
_CLR_DEFENSIVE_BD = "#F0A0AA"
_CLR_SELECTED_BG = "#FDF0CF"
_CLR_SELECTED_BD = "#E0BC6A"
_CLR_GOOD_TEXT = "#006100"  # Excel 'Good' font
_CLR_GOOD_BG = "#C6EFCE"  # Excel 'Good' fill
_CLR_BAD_TEXT = "#9C0006"  # Excel 'Bad' font
_CLR_BAD_BG = "#FFC7CE"  # Excel 'Bad' fill
_CLR_NEUTRAL_TEXT = "#9C6500"  # Excel 'Neutral' font
_CLR_NEUTRAL_BG = "#FFEB9C"  # Excel 'Neutral' fill
_CLR_ALT_ROW_BG = "#F2F2F2"
_CLR_SECTION_TEXT = "#FFFFFF"
_CLR_SECTION_BG = "#404040"
_CLR_SCALE_BAD = "#F8696B"  # 3-colour-scale endpoints (Excel's default
_CLR_SCALE_GOOD = "#63BE7B"  #   scale palette) + white midpoint
_CLR_SCALE_MID = "#FFFFFF"

# xlsxwriter table style
_TABLE_STYLE = "Table Style Medium 6"

# ---------------------------------------------------------------------------
# Hub tab layout constants (0-based row/col)
# ---------------------------------------------------------------------------
_SUMMARY_TITLE_ROW = 0  # "Performance Summary" heading row
_SUMMARY_HDR_ROW = 1  # Table header row
# The optional trailing Active Return column sits after the six base columns
# of both the annual table (fixed) and the monthly table (plus label shift).
_ACTIVE_COL_OFFSET = 6
_CHART_GAP_COLS = 1  # blank columns between the widest hub table and the charts

# Chart sizing / positioning — adjust these to move/resize all charts at once
_CHART_TOP_ROW_OFFSET = (
    5  # chart 0 starts this many rows below row 0 (accounts for summary table)
)
_CHART_HEIGHT_ROWS = 23  # approximate height in rows (used for stacking)
_CHART_X_SCALE = 2.0
_CHART_Y_SCALE = 1.5

# Summary table column definitions (shared by all hub tabs)
_SUMMARY_COLS = [
    "Name",
    "Start Date",
    "End Date",
    "Initial Balance",
    "Final Balance",
    "CAGR",
    "Max Drawdown",
    "Sortino",
    "UPI",
    "Std Dev",
    "Best Year",
    "Worst Year",
    "Sharpe",
    "Market Correlation",
    "Ulcer Index",
]
_SUMMARY_PCT_COLS = frozenset(
    {"CAGR", "Std Dev", "Best Year", "Worst Year", "Max Drawdown", "Market Correlation"}
)
# Direction-neutral percent columns: whether higher or lower is "good" depends
# on the viewer's situation, so they get the plain percent style with no
# green/red pos-neg font (#218). Mirrors _BATCH_NEUTRAL_PCT_COLS and
# _METRIC_NEUTRAL_PCT_METRICS.
_SUMMARY_NEUTRAL_PCT_COLS = frozenset({"Std Dev", "Market Correlation"})
_SUMMARY_CURR_COLS = frozenset({"Initial Balance", "Final Balance"})
_SUMMARY_RATIO_COLS = frozenset({"Sharpe", "Sortino", "Ulcer Index", "UPI"})

# Annual table columns (Drawdown removed — not meaningful at annual level)
_ANNUAL_COLS = [
    "Year",
    "Inflation",
    "Return",
    "Cumulative Return",
    "Compound Return",
    "Balance",
]

# Monthly (long-format) table columns
_MONTHLY_COLS = [
    "Date",
    "Return",
    "Cumulative Return",
    "Compound Return",
    "Balance",
    "Drawdown",
]


class _ModelTabLayout(NamedTuple):
    """Physical Model table coordinates consumed cross-sheet."""

    annual_hdr_row: int
    monthly_hdr_row: int
    label_shift: int
    possession_col_letter: str | None
    ticker_col_letter: str | None
    chart_col: int


_ALLOC_COLS = [
    "Universe",
    "Asset",
    "Periods Held",
    "% of Periods",
    "Avg Return",
    "Avg Gain",
    "Avg Loss",
]
_ALLOC_PCT_COLS = frozenset({"% of Periods", "Avg Return", "Avg Gain", "Avg Loss"})
_ALLOC_INT_COLS = frozenset({"Periods Held"})
_ALLOC_SECTION_ASSETS = "-- Assets --"
_ALLOC_SECTION_UNIVERSES = "-- Universes --"
_ALLOC_SECTION_MARKERS = frozenset({_ALLOC_SECTION_ASSETS, _ALLOC_SECTION_UNIVERSES})
_ALLOC_UNIVERSE_LABELS = {
    COL_KEY_OFFENSIVE: "Offensive",
    COL_KEY_DEFENSIVE: "Defensive",
}
# Universe cell highlight style per label; the group order of the Assets section.
_ALLOC_UNIVERSE_STYLES = {"Offensive": "alloc_off", "Defensive": "alloc_def"}

_METRIC_SECTION_MARKERS = frozenset(
    {
        "-- Portfolio Performance --",
        "-- Risk and Return Metrics --",
        "-- Drawdown Detail --",
        "-- Period Statistics --",
        "-- Trading Activity --",
    }
)
_METRIC_PCT_METRICS = frozenset(
    {
        "Annualized Return (CAGR)",
        "Real CAGR (inflation-adjusted)",
        "Standard Deviation (annualized)",
        "Maximum Drawdown",
        "Arithmetic Mean (monthly)",
        "Arithmetic Mean (annualized)",
        "Geometric Mean (monthly)",
        "Geometric Mean (annualized)",
        "Standard Deviation (monthly)",
        "Downside Deviation (monthly)",
        "Total Return",
        "Simple Return",
        "Alpha (annualized)",
        "R Squared",
        "Active Return",
        "Tracking Error",
        "Win Rate",
        "Average Gain",
        "Average Loss",
        "Best Period Return",
        "Worst Period Return",
        "Best Year Return",
        "Worst Year Return",
        "Market Correlation",
        "Turnover (annualized)",
        "Turnover (avg per period)",
    }
)
# Direction-neutral subset of _METRIC_PCT_METRICS: plain percent style, no
# green/red pos-neg font (#218). Per-run analogs of _BATCH_NEUTRAL_PCT_COLS.
_METRIC_NEUTRAL_PCT_METRICS = frozenset(
    {
        "Standard Deviation (annualized)",
        "Standard Deviation (monthly)",
        "Turnover (annualized)",
        "Turnover (avg per period)",
        "Market Correlation",
    }
)
_METRIC_CURRENCY_METRICS = frozenset(
    {"Start Balance", "End Balance", "Real End Balance"}
)
_METRIC_INTEGER_METRICS = frozenset(
    {
        "Number of Periods",
        "Positive Periods",
        "Negative Periods",
        "Max Drawdown Duration (periods)",
        "Trade Count",
    }
)
_METRIC_YEAR_METRICS = frozenset({"Best Year", "Worst Year"})

# ---------------------------------------------------------------------------
# Batch summary workbook (write_batch_summary) layout
# ---------------------------------------------------------------------------
# One row per RunSummaryRecord. Score and Notes are intentionally Excel-only;
# all other columns preserve _print_summary_block's order.

_BATCH_SUMMARY_COLS = [
    "Model",
    "Strategy",
    "Status",
    "Score",
    "Variant",
    "Start Date",
    "End Date",
    "Initial Balance",
    "Final Balance",
    "CAGR",
    "Max. Drawdown",
    "Sortino Ratio",
    "UPI",
    "Data Source",
    "Stdev",
    "Trades",
    "Turnover",
    "Best Year",
    "Worst Year",
    "Sharpe Ratio",
    "US Mkt Correlation",
    "Ulcer Index",
    "Real End Balance",
    "Real CAGR",
    "Notes",
]

_BATCH_PCT_COLS = frozenset(
    {
        "CAGR",
        "Stdev",
        "Best Year",
        "Worst Year",
        "Max. Drawdown",
        "US Mkt Correlation",
        "Real CAGR",
        "Turnover",
    }
)
# Direction-neutral subset of _BATCH_PCT_COLS: plain percent style, no
# green/red pos-neg font, matching their absence from _BATCH_CF_DIRECTIONS
# below (#218).
_BATCH_NEUTRAL_PCT_COLS = frozenset({"Stdev", "Turnover", "US Mkt Correlation"})
_BATCH_CURR_COLS = frozenset({"Initial Balance", "Final Balance", "Real End Balance"})
_BATCH_RATIO_COLS = frozenset({"Sharpe Ratio", "Sortino Ratio", "Ulcer Index", "UPI"})
_BATCH_INT_COLS = frozenset({"Trades"})

# Direction-aware 3-colour scale per column: True = higher is better.
# Columns absent from this map get no colour scale: identity/date columns,
# Initial Balance (constant across most rows), and Stdev / Turnover /
# US Mkt Correlation (interpretation depends on the viewer's situation -
# deliberately not editorialized by the tool; their fonts are likewise
# neutral via _BATCH_NEUTRAL_PCT_COLS).
# Max. Drawdown is stored as a negative number — higher (closer to zero) is
# better, so high_is_good=True is numerically correct despite the name.
_BATCH_CF_DIRECTIONS: dict[str, bool] = {
    "Score": False,
    "Final Balance": True,
    "CAGR": True,
    "Best Year": True,
    "Worst Year": True,  # higher (less negative) worst year is better
    "Max. Drawdown": True,
    "Sharpe Ratio": True,
    "Sortino Ratio": True,
    "Ulcer Index": False,  # confirmed: lower = green (drawdown pain metric)
    "UPI": True,
    "Real End Balance": True,
    "Real CAGR": True,
}

# ---------------------------------------------------------------------------
# Signal-tab layout constants (0-based row indices)
# ---------------------------------------------------------------------------
# Table header row and first data row (T0 pre-period row).
_SIGNALS_TITLE_ROW = 0
_SIGNALS_HDR_ROW = 1
_SIGNALS_DATA_ROW = 2
# T₁ (first live period) is at row 3

# Trades tab layout constants (0-based row indices).
_TRADES_TITLE_ROW = 0
_TRADES_LOG_TITLE_ROW = 2
_TRADES_LOG_HDR_ROW = 3
_TRADES_HEADERS = [
    "#",
    "Start Date",
    "End Date",
    "Duration",
    "Possession",
    "Asset",
    "Model Return",
    "Benchmark Return",
    "Excess Return",
]


# ===========================================================================
# Public entry point
# ===========================================================================


class ExcelPresenter:
    """
    Renders BacktestResult + MetricsResult to a formatted user-facing Excel file.

    Zero computation — all values come directly from the input objects.
    """

    def render(
        self,
        result: BacktestResult,
        metrics: MetricsResult,
        model: Model,
        output_dir: Path | str = Path("output"),
        *,
        include_asset_tabs: bool = False,
    ) -> Path:
        import xlsxwriter

        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        path = _output_path(metrics, output_dir)

        logger.info("ExcelPresenter.render() -> %s", path)

        wb = xlsxwriter.Workbook(str(path))
        wb.set_properties({"title": metrics.model_name})
        styles = _make_styles(wb)

        bm_ticker = model.benchmark_ticker.ticker
        bm_metrics = metrics.benchmark_metrics

        # Pre-compute the complete set of hub sheet names that will be written.
        # _write_hub_charts uses this to gate benchmark cross-sheet series on actual
        # sheet existence — prevents xlsxwriter "Unknown worksheet reference" warnings.
        # The risk-free ticker keeps its asset_metrics entry (Sharpe/Sortino input
        # for every strategy) but only earns a tab per _show_risk_free_tab().
        all_asset_names: set[str] = set(metrics.asset_metrics or {})
        if not _show_risk_free_tab(result, model, bm_ticker):
            all_asset_names.discard(model.risk_free_ticker.ticker)
        asset_sheet_names = _select_asset_sheet_names(
            all_asset_names,
            model,
            result,
            include_asset_tabs,
            metrics.model_name,
        )
        hub_sheet_names: set[str] = {
            _SHEET_MODEL,
            _SHEET_OFFENSIVE,
            _SHEET_DEFENSIVE,
        } | asset_sheet_names

        # Tab order: Model | Read Me | Parameters | Metrics | Trades |
        # Possession Signals | Offensive Signals | Defensive Signals |
        # Offensive | Defensive | assets
        coverage_gaps = result.price_data.coverage_gaps if result.price_data else []
        spoke_label_shift = _spoke_label_shift(result)
        model_layout = write_hub_sheet(
            wb,
            _SHEET_MODEL,
            COL_KEY_MODEL,
            metrics,
            result,
            model,
            styles,
            annual_inflation=metrics.annual_inflation,
            bm_metrics=bm_metrics,
            hub_sheet_names=hub_sheet_names,
            coverage_gaps=coverage_gaps,
            spoke_label_shift=spoke_label_shift,
        )
        write_read_me_sheet(wb, styles, include_asset_tabs)
        write_parameters_sheet(wb, model, styles)
        write_metrics_sheet(wb, metrics, model, result, styles)
        write_trades_sheet(wb, metrics, model, styles)
        write_possession_signals_sheet(wb, result, model, styles)
        write_role_signals_sheet(wb, result, model, Universe.OFFENSIVE, styles)
        write_role_signals_sheet(wb, result, model, Universe.DEFENSIVE, styles)

        off_metrics = (metrics.universe_metrics or {}).get(COL_KEY_OFFENSIVE)
        def_metrics = (metrics.universe_metrics or {}).get(COL_KEY_DEFENSIVE)
        write_hub_sheet(
            wb,
            _SHEET_OFFENSIVE,
            COL_KEY_OFFENSIVE,
            off_metrics,
            result,
            model,
            styles,
            annual_inflation=metrics.annual_inflation,
            bm_metrics=bm_metrics,
            hub_sheet_names=hub_sheet_names,
            model_layout=model_layout,
            spoke_label_shift=spoke_label_shift,
        )
        write_hub_sheet(
            wb,
            _SHEET_DEFENSIVE,
            COL_KEY_DEFENSIVE,
            def_metrics,
            result,
            model,
            styles,
            annual_inflation=metrics.annual_inflation,
            bm_metrics=bm_metrics,
            hub_sheet_names=hub_sheet_names,
            model_layout=model_layout,
            spoke_label_shift=spoke_label_shift,
        )

        for ticker in sorted(asset_sheet_names):
            write_asset_sheet(
                wb,
                ticker,
                result,
                metrics,
                model,
                styles,
                hub_sheet_names=hub_sheet_names,
                model_layout=model_layout,
                spoke_label_shift=spoke_label_shift,
            )

        wb.close()
        logger.info("[%s] Presentation Excel written -> %s", metrics.model_name, path)
        return path


# ===========================================================================
# Style factory
# ===========================================================================


def _make_styles(wb: Any) -> dict[str, Any]:
    """Register all xlsxwriter formats on the workbook and return them as a dict."""

    def _fmt(**kw: Any) -> Any:
        defaults = {"font_name": "Arial", "font_size": 10}
        defaults.update(kw)
        return wb.add_format(defaults)

    s: dict[str, Any] = {}

    s["default"] = _fmt()
    s["read_me_body"] = _fmt(text_wrap=True)
    s["holding_wrapped"] = _fmt(text_wrap=True)
    s["bold"] = _fmt(bold=True)

    s["heading1"] = wb.add_format(
        {
            "font_name": "Calibri",
            "font_size": 15,
            "bold": True,
            "font_color": _CLR_HEADING_TEXT,
            "bottom": 2,
            "bottom_color": _CLR_HEADING_BD,
        }
    )
    s["heading2"] = wb.add_format(
        {
            "font_name": "Calibri",
            "font_size": 13,
            "bold": True,
            "font_color": _CLR_HEADING_TEXT,
            "bottom": 1,
            "bottom_color": _CLR_HEADING_BD,
        }
    )

    s["header"] = _fmt(bold=True)
    s["header_c"] = _fmt(bold=True, align="center")
    s["center"] = _fmt(align="center")

    s["currency"] = _fmt(num_format="$#,##0", align="right")
    s["percent"] = _fmt(num_format=_PCT_FMT, align="right")
    s["ratio"] = _fmt(num_format="0.00", align="right")
    s["integer"] = _fmt(num_format="0", align="right")
    s["date_fmt"] = _fmt(num_format="yyyy-mm-dd", align="left", num_format_index=14)
    s["date_ym"] = _fmt(num_format="yyyy-mm", align="left")

    s["pct_pos"] = _fmt(num_format=_PCT_FMT, align="right", font_color=_CLR_GOOD_TEXT)
    s["pct_neg"] = _fmt(num_format=_PCT_FMT, align="right", font_color=_CLR_BAD_TEXT)

    s["month_pct"] = _fmt(num_format=_PCT_FMT, align="center")
    s["month_hdr"] = _fmt(
        bold=True,
        bg_color=_CLR_HEADER_BG,
        border=1,
        border_color=_CLR_MONTH_HDR_BD,
        align="center",
    )

    s["cf_green"] = wb.add_format({"font_color": _CLR_GOOD_TEXT})
    s["cf_red"] = wb.add_format({"font_color": _CLR_BAD_TEXT})
    s["cf_off_bg"] = wb.add_format(
        {"bg_color": _CLR_OFFENSIVE_BG, "border": 1, "border_color": _CLR_OFFENSIVE_BD}
    )
    s["cf_def_bg"] = wb.add_format(
        {"bg_color": _CLR_DEFENSIVE_BG, "border": 1, "border_color": _CLR_DEFENSIVE_BD}
    )
    # Direct-write counterparts of cf_off_bg / cf_def_bg (same colours, table
    # font) for the allocation table's Universe cells.
    s["alloc_off"] = _fmt(
        bg_color=_CLR_OFFENSIVE_BG, border=1, border_color=_CLR_OFFENSIVE_BD
    )
    s["alloc_def"] = _fmt(
        bg_color=_CLR_DEFENSIVE_BG, border=1, border_color=_CLR_DEFENSIVE_BD
    )
    s["cf_neutral"] = wb.add_format(
        {"bg_color": _CLR_NEUTRAL_BG, "font_color": _CLR_NEUTRAL_TEXT}
    )
    s["cf_bad"] = wb.add_format({"bg_color": _CLR_BAD_BG, "font_color": _CLR_BAD_TEXT})
    s["cf_winner"] = wb.add_format(
        {
            "bg_color": _CLR_SELECTED_BG,
            "border": 1,
            "border_color": _CLR_SELECTED_BD,
            "bold": True,
        }
    )
    s["winner_percent"] = _fmt(
        num_format=_PCT_FMT,
        align="right",
        bg_color=_CLR_SELECTED_BG,
        border=1,
        border_color=_CLR_SELECTED_BD,
        bold=True,
    )
    s["winner_ratio"] = _fmt(
        num_format="0.00",
        align="right",
        bg_color=_CLR_SELECTED_BG,
        border=1,
        border_color=_CLR_SELECTED_BD,
        bold=True,
    )
    s["good_percent"] = _fmt(
        num_format=_PCT_FMT,
        align="right",
        bg_color=_CLR_SELECTED_BG,
        border=1,
        border_color=_CLR_SELECTED_BD,
        bold=True,
    )
    s["good_ratio"] = _fmt(
        num_format="0.00",
        align="right",
        bg_color=_CLR_SELECTED_BG,
        border=1,
        border_color=_CLR_SELECTED_BD,
        bold=True,
    )

    s["section"] = wb.add_format(
        {
            "bold": True,
            "bg_color": _CLR_SECTION_BG,
            "font_color": _CLR_SECTION_TEXT,
            "font_name": "Arial",
            "font_size": 10,
        }
    )
    s["alt_row"] = _fmt(bg_color=_CLR_ALT_ROW_BG)

    # Coverage gap warning — Excel 'Neutral' style, used on Start/End Date
    # cells when a per-ticker gap exists without a model-level window
    # shortfall.
    s["warn_bg"] = _fmt(bg_color=_CLR_NEUTRAL_BG, font_color=_CLR_NEUTRAL_TEXT)
    s["warn_percent"] = _fmt(
        num_format=_PCT_FMT,
        align="right",
        bg_color=_CLR_NEUTRAL_BG,
        font_color=_CLR_NEUTRAL_TEXT,
    )
    s["warn_ratio"] = _fmt(
        num_format="0.00",
        align="right",
        bg_color=_CLR_NEUTRAL_BG,
        font_color=_CLR_NEUTRAL_TEXT,
    )
    s["bad_bold"] = _fmt(bold=True, bg_color=_CLR_BAD_BG, font_color=_CLR_BAD_TEXT)

    # Effective-window shortfall — Excel 'Bad' style, used on Start/End
    # Date cells whose value is an asterisk-decorated effective date.
    s["exception_date"] = _fmt(bg_color=_CLR_BAD_BG, font_color=_CLR_BAD_TEXT)

    return s


# ===========================================================================
# Conditional formatting helpers
# ===========================================================================


def _apply_sign_cf(ws: Any, cell_range: str, styles: dict[str, Any]) -> None:
    """Green (>0) / red (<0) font CF on a cell range."""
    ws.conditional_format(
        cell_range,
        {
            "type": "cell",
            "criteria": ">",
            "value": 0,
            "format": styles["cf_green"],
        },
    )
    ws.conditional_format(
        cell_range,
        {
            "type": "cell",
            "criteria": "<",
            "value": 0,
            "format": styles["cf_red"],
        },
    )


def _apply_batch_3color_scale(ws: Any, cell_range: str, high_is_good: bool) -> None:
    """
    Red -> white -> green (or reversed) 3-colour scale across a column's
    actual value range in the batch. No fixed midpoint — Excel's default
    percentile-based midpoint is used.

    Uses Excel's own default colour-scale palette
    (_CLR_SCALE_BAD / _CLR_SCALE_GOOD).
    """
    lo, hi = (
        (_CLR_SCALE_BAD, _CLR_SCALE_GOOD)
        if high_is_good
        else (_CLR_SCALE_GOOD, _CLR_SCALE_BAD)
    )
    ws.conditional_format(
        cell_range,
        {
            "type": "3_color_scale",
            "min_color": lo,
            "mid_color": _CLR_SCALE_MID,
            "max_color": hi,
        },
    )


# ===========================================================================
# Named table helper
# ===========================================================================


def _add_table(
    ws: Any,
    first_row: int,
    first_col: int,
    last_row: int,
    last_col: int,
    columns: list[str],
    name: str | None = None,
) -> None:
    """Add a named Excel Table (TableStyleMedium2) to a worksheet."""
    safe_cols = _safe_table_columns(columns)

    options: dict[str, Any] = {
        "style": _TABLE_STYLE,
        "columns": [{"header": c} for c in safe_cols],
    }
    if name:
        options["name"] = name

    ws.add_table(first_row, first_col, last_row, last_col, options)


# ===========================================================================
# Utility helpers
# ===========================================================================


def _model_display(model: Model) -> str:
    """Return the model identity used on workbook display-name surfaces."""
    return model.name


def _benchmark_display(model: Model) -> str:
    """Return the benchmark identity used on workbook display-name surfaces."""
    return f"Benchmark ({model.benchmark_ticker.ticker})"


def _tab_display(sheet_name: str, model: Model) -> str:
    """Return a hub tab's display prefix, substituting the model identity."""
    return _model_display(model) if sheet_name == _SHEET_MODEL else sheet_name


def _safe_table_columns(columns: list[str]) -> list[str]:
    """Return trimmed, case-insensitively unique Excel table headers.

    Whitespace is trimmed before dedup because Excel normalizes table column
    names on load, so names differing only by surrounding spaces would still
    collide there even though xlsxwriter accepts them.
    """
    used: set[str] = set()
    safe_columns: list[str] = []
    for index, column in enumerate(columns):
        base = str(column).strip() if column else ""
        if not base:
            base = f"Column{index + 1}"
        candidate = base
        suffix = 0
        while candidate.casefold() in used:
            suffix += 1
            candidate = f"{base}_{suffix}"
        used.add(candidate.casefold())
        safe_columns.append(candidate)
    return safe_columns


def _output_path(metrics: MetricsResult, output_dir: Path) -> Path:
    """Derive output path from metrics.run_context.run_id."""
    run_id = metrics.run_context.run_id if metrics.run_context.run_id else None
    filename = f"{run_id}.xlsx" if run_id else f"{metrics.model_name}_Results.xlsx"
    return output_dir / filename


def _show_risk_free_tab(result: BacktestResult, model: Model, bm_ticker: str) -> bool:
    """
    Decide whether the risk-free ticker earns its own hub tab.

    The risk-free ticker is always present in metrics.asset_metrics
    (Sharpe/Sortino input for every strategy) — this only gates the tab.

    It gets a tab when BOTH hold:
      1. the signal/decision pipeline actually ran for this result —
         indicator_data.by_universe is non-empty (buy-and-hold strategies
         build an empty stub), AND
      2. Gate 1 ran in ABSOLUTE possession mode, where each candidate's LBP
         score is compared against the risk-free ticker's own score. In
         BREADTH mode the risk-free score is not used (signals.py Gate 1),
         so the tab is noise there.

    Keep-guard: when the risk-free ticker is independently a traded/universe
    member (e.g. BIL doubling as a defensive ticker) or is the benchmark,
    its tab is earned on those grounds and is never suppressed — this is a
    keep-condition layered on the rule above, not the gate itself.
    """
    rf = model.risk_free_ticker.ticker
    if rf == bm_ticker:
        return True
    member_tickers = {
        tc.ticker
        for tc in (
            model.tickers
            + model.possession_tickers
            + model.offensive_tickers
            + model.defensive_tickers
        )
    }
    if rf in member_tickers:
        return True

    pipeline_ran = result.indicator_data is not None and bool(
        result.indicator_data.by_universe
    )
    absolute_mode = (
        model.taa_config is not None
        and model.taa_config.possession_mode == POSSESSION_MODE_ABSOLUTE
    )
    return pipeline_ran and absolute_mode


def _select_asset_sheet_names(
    candidates: set[str],
    model: Model,
    result: BacktestResult,
    include_asset_tabs: bool,
    model_name: str,
) -> set[str]:
    """Choose which asset tabs to write; log the omitted count when suppressed."""
    if include_asset_tabs:
        return set(candidates)
    keep = _required_asset_sheet_names(candidates, model, result)
    omitted = len(candidates) - len(keep)
    if omitted:
        logger.info(
            "[%s] %d asset tabs omitted (--excel-results-with-assets includes them)",
            model_name,
            omitted,
        )
    return keep


def _required_asset_sheet_names(
    candidates: set[str], model: Model, result: BacktestResult
) -> set[str]:
    """Return asset tabs required even when optional per-asset tabs are hidden."""
    benchmark = model.benchmark_ticker.ticker
    risk_free = model.risk_free_ticker.ticker
    keep = {benchmark}
    if _show_risk_free_tab(result, model, benchmark):
        keep.add(risk_free)
    return keep & candidates


def _write_pct(
    ws: Any,
    row: int,
    col: int,
    val: Any,
    fmt_pct: Any,
    fmt_pos: Any,
    fmt_neg: Any,
) -> None:
    """Write a percentage value with caller-supplied base/positive/negative
    formats (direction-neutral callers pass the base format for all three)."""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        ws.write_blank(row, col, None, fmt_pct)
    elif val > 0:
        ws.write_number(row, col, val, fmt_pos)
    elif val < 0:
        ws.write_number(row, col, val, fmt_neg)
    else:
        ws.write_number(row, col, val, fmt_pct)


def _pct_style_args(styles: dict[str, Any], neutral: bool) -> tuple[Any, Any, Any]:
    """Return the (base, pos, neg) format triple for _write_pct; neutral
    columns get the plain percent style for all three - no good/bad font
    signal on direction-neutral metrics (#218)."""
    if neutral:
        return styles["percent"], styles["percent"], styles["percent"]
    return styles["percent"], styles["pct_pos"], styles["pct_neg"]


def _xl_col(col_idx: int) -> str:
    """Convert 0-based column index to Excel column letter(s)."""
    from xlsxwriter.utility import xl_col_to_name

    return str(xl_col_to_name(col_idx))


# ===========================================================================
# Data builders — pure functions, independently testable
# ===========================================================================


def _write_num_or_blank(ws: Any, row: int, col: int, val: Any, style: Any) -> None:
    """Write a number, or a blank cell when the value is NaN/None."""
    if pd.notna(val):
        ws.write_number(row, col, val, style)
    else:
        ws.write_blank(row, col, None, style)


def _is_blank_value(val: Any) -> bool:
    """True when a cell value should render blank (None or a non-finite number)."""
    return val is None or (
        isinstance(val, (int, float)) and not math.isfinite(float(val))
    )


def build_annual_hub_table(
    col_key: str,
    result: BacktestResult,
    model: Model,
    annual_inflation: dict[int, float] | None = None,
    active_annual_returns: dict[int, float] | None = None,
) -> pd.DataFrame | None:
    """
    Build the Annual Returns table for a hub tab by resampling monthly data.

    Columns: Inflation | Return | Cumulative Return | Compound Return | Balance
    Index: integer year.

    Resampling period_returns to annual is presentational grouping only —
    no business-logic computation occurs here.

    Returns None if the required data is not available for col_key.
    """
    if (
        result.period_returns_df is None
        or col_key not in result.period_returns_df.columns
    ):
        return None
    if (
        result.portfolio_values_df is None
        or col_key not in result.portfolio_values_df.columns
    ):
        return None

    period_ret = result.period_returns_df[col_key]  # index: DatetimeIndex
    port_val = result.portfolio_values_df[col_key]  # index: DatetimeIndex

    # Annual return = compound product of monthly returns within each year
    annual_ret = period_ret.resample("YE").apply(lambda r: (1 + r).prod() - 1)
    annual_ret.index = annual_ret.index.year

    # Cumulative return = simple sum of period returns up to year-end
    cum_ret = period_ret.cumsum().resample("YE").last()
    cum_ret.index = cum_ret.index.year

    # Compound return = compound growth since inception to year-end
    compound_ret = ((1 + period_ret).cumprod() - 1).resample("YE").last()
    compound_ret.index = compound_ret.index.year

    # Balance = portfolio value at year-end
    balance = port_val.resample("YE").last()
    balance.index = balance.index.year

    idx = annual_ret.index
    inflation = pd.Series(annual_inflation or {}, dtype=float)
    frame = pd.DataFrame(
        {
            "Inflation": inflation.reindex(idx).values,
            "Return": annual_ret.reindex(idx).values,
            "Cumulative Return": cum_ret.reindex(idx).values,
            "Compound Return": compound_ret.reindex(idx).values,
            "Balance": balance.reindex(idx).values,
        },
        index=idx,
    )
    if active_annual_returns is not None:
        active = pd.Series(active_annual_returns, dtype=float)
        frame["Active Return"] = active.reindex(idx).values
    return frame


def format_effective_window(model: Model, result: BacktestResult) -> tuple[str, str]:
    """
    Return (start_str, end_str) for summary display.

    A bound that fell short of the requested model window (shortfall flag
    set by the Simulation layer) is shown as the EFFECTIVE date, decorated
    with "*" on the gap side: "*2006-08-31" / "2026-04-30*". A bound with
    full coverage is the plain requested config date. An open run without a
    genuine end shortfall reports the earlier of its requested end and effective
    edge, undecorated; a genuine shortfall retains precedence and its asterisk.

    Single source of truth for this decoration — used by the per-run
    workbook's Performance Summary and by orchestrator._build_summary_record
    (stdout CSV + batch summary workbook).
    """
    start_str = str(model.start_date)
    end_str = str(model.end_date)
    if result.start_shortfall and result.effective_start is not None:
        start_str = f"*{result.effective_start}"
    if result.end_shortfall and result.effective_end is not None:
        end_str = f"{result.effective_end}*"
    elif model.open_run and result.effective_end is not None:
        end_str = str(min(model.end_date, result.effective_end))
    return start_str, end_str


def build_summary_row(
    m: MetricsResult,
    model: Model,
    start_date_str: str | None = None,
    end_date_str: str | None = None,
    display_name: str | None = None,
) -> dict[str, object]:
    """
    Build a single-row dict for the Performance Summary table.

    start_date_str / end_date_str override the plain model dates when the
    caller has effective-window strings (format_effective_window).
    """
    start_bal = model.start_balance
    return {
        "Name": display_name if display_name is not None else m.model_name,
        "Start Date": start_date_str or str(model.start_date),
        "End Date": end_date_str or str(model.end_date),
        "Initial Balance": start_bal,
        "Final Balance": start_bal * (1 + m.total_return),
        "CAGR": m.cagr,
        "Max Drawdown": m.max_drawdown,
        "Sortino": m.sortino,
        "UPI": m.ulcer_performance_index,
        "Std Dev": m.annualised_volatility,
        "Best Year": m.best_year_return,
        "Worst Year": m.worst_year_return,
        "Sharpe": m.sharpe,
        "Market Correlation": m.market_correlation,
        "Ulcer Index": m.ulcer_index,
    }


def build_parameters_table(model: Model) -> list[tuple[str, str | int, bool]]:
    """
    Build the Parameters tab content.

    Returns list of (key, value, is_section_header) tuples.
    Section headers have is_section_header=True and get bold dark formatting.
    """
    rows: list[tuple[str, str | int, bool]] = []

    def _sec(title: str) -> None:
        rows.append((title, "", True))

    def _row(key: str, val: object) -> None:
        rows.append((str(key), str(val) if val is not None else "", False))

    def _fmt_ticker(tc: TickerConfig, run_source: str) -> str:
        prefix = f"{tc.source}|" if tc.source != run_source else ""
        value = f"{prefix}{tc.ticker}"
        if tc.valid_from or tc.valid_to:
            value += f":{tc.valid_from or ''}:{tc.valid_to or ''}"
        return value

    def _tc_str(tc_list: list[TickerConfig]) -> str:
        return (
            ", ".join(_fmt_ticker(tc, model.source) for tc in tc_list)
            if tc_list
            else "(none)"
        )

    _sec("Model Identity")
    _row("Name", _model_display(model))
    _row("Description", model.description)
    _row("Strategy", model.strategy)
    _row("Source", model.source)
    if model.link is not None:
        _row("Link", model.link)

    _sec("Simulation")
    _row("Start Date", model.start_date)
    _row("End Date", model.end_date)
    _row("Start Balance", model.start_balance)
    _row("Trading Frequency", model.trading_frequency)
    _row("Trade Execution", model.trade_execution)

    _sec("Universe Compositions")
    if model.tickers:
        _row("Traded Tickers", _tc_str(model.tickers))
    _row(
        "Possession Tickers",
        _tc_str(model.possession_tickers) if model.possession_tickers else "(derived)",
    )
    _row("Offensive Tickers", _tc_str(model.offensive_tickers))
    _row("Defensive Tickers", _tc_str(model.defensive_tickers))

    if model.taa_config is not None and model.taa_config.default_lbp is not None:
        lbp = model.taa_config.default_lbp
        _sec("LBP Settings")
        _row("LBP Lengths", lbp.lengths)
        _row("LBP Units", lbp.units)
        _row("LBP Weights", lbp.weights)
        _row("LBP Weighting", lbp.weighting)

    _sec("Decision Parameters")
    _row("Num Assets", model.num_assets)
    _row("Num Defensive Assets", model.num_defensive_assets)
    if model.period_loss_threshold is not None:
        rows.append(("Period Loss Threshold", model.period_loss_threshold, False))

    _sec("Reference Tickers")
    bm = model.benchmark_ticker
    rf = model.risk_free_ticker
    inflation = model.inflation_ticker
    _row("Benchmark Ticker", _fmt_ticker(bm, model.source))
    _row("Risk-Free Ticker", _fmt_ticker(rf, model.source))
    _row("Inflation Ticker", _fmt_ticker(inflation, model.source))

    return rows


def _possession_ticker_order(model: Model) -> list[str]:
    """
    Return the ordered, deduplicated list of ticker column names for the
    Possession Signals indicator score columns.

    Order:
      1. Risk-free ticker (e.g. BIL)
      2. Possession universe tickers (model order), or offensive tickers when
         possession_tickers is empty

    Each ticker appears at most once — its first eligible position wins.

    Parameters
    ----------
    model : Model

    Returns
    -------
    list[str] — bare ticker strings (no source prefix).
    """
    seen: set[str] = set()
    ordered: list[str] = []

    possession = (
        model.possession_tickers
        if model.possession_tickers
        else model.offensive_tickers
    )
    candidates = [model.risk_free_ticker.ticker] + [tc.ticker for tc in possession]
    for t in candidates:
        if t not in seen:
            seen.add(t)
            ordered.append(t)
    return ordered


def _build_possession_scores(
    result: BacktestResult,
    ticker_cols: list[str],
    full_index: pd.DatetimeIndex,
) -> dict[str, pd.Series]:
    """Build per-ticker LBP score series from the possession universe only."""
    return _build_universe_scores(result, "possession", ticker_cols, full_index)


def _build_universe_scores(
    result: BacktestResult,
    universe_key: str,
    ticker_cols: list[str],
    full_index: pd.DatetimeIndex,
) -> dict[str, pd.Series]:
    """Build aligned per-ticker LBP score series for one signal universe."""
    score_series: dict[str, pd.Series] = {}
    if result.indicator_data is None:
        return score_series
    ind_df = result.indicator_data.by_universe.get(universe_key)
    if ind_df is None or ind_df.empty:
        return score_series

    for ticker in ticker_cols:
        if ticker not in ind_df.columns.get_level_values(0):
            continue
        ticker_slice = ind_df[ticker]
        if isinstance(ticker_slice, pd.DataFrame):
            # The indicator layer always names the column LBP_SCORE_COL
            # ("lbp_score"); the legacy-name and positional branches are
            # defensive fallbacks only.
            if "lbp_score" in ticker_slice.columns:
                raw = ticker_slice["lbp_score"]
            elif "LBP" in ticker_slice.columns:
                raw = ticker_slice["LBP"]
            else:
                raw = ticker_slice.iloc[:, 0]  # fallback: first indicator column
        else:
            raw = ticker_slice  # already a Series
        score_series[ticker] = raw.reindex(full_index)
    return score_series


def _signal_full_index(
    result: BacktestResult,
    decision_index: pd.DatetimeIndex,
) -> pd.DatetimeIndex | None:
    """Return the shared T0-through-live date window for a signal worksheet."""
    live_index = result.period_returns.index
    if live_index.empty:
        return None
    pre_periods = decision_index[decision_index < live_index[0]]
    if len(pre_periods) == 0:
        return live_index
    return pd.DatetimeIndex([pre_periods[-1]]).append(live_index)


def _role_ticker_order(model: Model, universe: Universe) -> list[str]:
    """Return role-universe tickers in configured model order, deduplicated."""
    configs = (
        model.offensive_tickers
        if universe == Universe.OFFENSIVE
        else model.defensive_tickers
    )
    return list(dict.fromkeys(config.ticker for config in configs))


def _role_signal_col_names(num_assets: int) -> list[str]:
    """Role-tab asset pick column headers, one per slot (shared by the table
    builder and the sheet writer so the names cannot silently diverge)."""
    if num_assets == 1:
        return ["Asset Signal"]
    return [f"Asset Signal {slot}" for slot in range(1, num_assets + 1)]


def _role_slot_count(model: Model, universe: Universe) -> int:
    """Return the configured asset-pick width for one role universe."""
    if universe == Universe.OFFENSIVE:
        return model.num_assets
    return model.num_defensive_assets


def _join_slot_labels(slots: pd.DataFrame) -> pd.Series:
    """Space-join each row's filled asset slots into one display label."""
    labels: list[str] = []
    for row in slots.itertuples(index=False, name=None):
        filled: list[str] = []
        for value in row:
            if pd.notna(value):
                label = str(value)
                if label:
                    filled.append(label)
        labels.append(" ".join(filled))
    return pd.Series(labels, index=slots.index, dtype=object)


def build_role_signals_table(
    result: BacktestResult,
    model: Model,
    universe: Universe,
) -> pd.DataFrame | None:
    """Build an Offensive or Defensive Signals table from indicator and decision data."""
    if result.indicator_data is None:
        return None
    universe_key = universe.value
    indicator_frame = result.indicator_data.by_universe.get(universe_key)
    if indicator_frame is None or indicator_frame.empty:
        return None

    decision_frame = result.decision_data.universe_assets.get(universe_key)
    if decision_frame is None:
        decision_frame = pd.DataFrame(index=indicator_frame.index)
    full_index = _signal_full_index(result, result.decision_data.final_possession.index)
    if full_index is None:
        return None

    ticker_cols = _role_ticker_order(model, universe)
    score_series = _build_universe_scores(result, universe_key, ticker_cols, full_index)
    data: dict[str, pd.Series] = {
        ticker: score_series.get(ticker, pd.Series(float("nan"), index=full_index))
        for ticker in ticker_cols
    }
    for slot, output_column in enumerate(
        _role_signal_col_names(_role_slot_count(model, universe)), start=1
    ):
        source_column = f"next_asset_{slot}"
        data[output_column] = (
            (
                decision_frame[source_column].reindex(full_index)
                if source_column in decision_frame.columns
                else pd.Series("", index=full_index)
            )
            .fillna("")
            .astype(object)
        )
    return pd.DataFrame(data, index=full_index)


def build_possession_table(result: BacktestResult, model: Model) -> pd.DataFrame | None:
    """
    Build the Possession Signals tab data table.

    Index: DatetimeIndex covering T₀ (last warmup period) through the last live
    period. T₀ is the period immediately before result.period_returns.index[0];
    in practice this is whatever period is in decision_data.final_possession that
    precedes the first live period.

    Columns
    -------
    <ticker columns>  — LBP composite score per ticker (from indicator_data).
                        Ordered by _possession_ticker_order(model).
    Possession Signal — possession decided at close of this period
                        (from decision_data.final_possession).
    Asset Signal      — asset decided at close of this period
                        (space-joined from decision_data.final_assets slots).

    Returns None when possession-universe indicator data is unavailable.

    Parameters
    ----------
    result : BacktestResult
    model : Model

    Returns
    -------
    pd.DataFrame | None
    """
    if result.indicator_data is None:
        logger.warning(
            "build_possession_table: result.indicator_data is None - "
            "Possession Signals tab will be empty."
        )
        return None

    possession_frame = result.indicator_data.by_universe.get("possession")
    if possession_frame is None or possession_frame.empty:
        return None

    live_index = result.period_returns.index  # T₁ .. T_N (DatetimeIndex)
    if live_index.empty:
        return None

    # Decision data covers all warmup periods and all live periods.
    # We want only T₀ (the single period immediately before T₁) plus the live periods.
    dec_poss = (
        result.decision_data.final_possession
    )  # date → "offensive"|"defensive"|NaN
    dec_assets = result.decision_data.final_assets  # date × slot DataFrame

    full_index = _signal_full_index(result, dec_poss.index)
    if full_index is None:
        return None

    # ---------- LBP indicator score columns ----------
    # IndicatorData.by_universe[universe] has MultiIndex columns: (ticker, indicator_name).
    # We want the possession universe's LBP score for each ticker. Configured
    # tickers absent from that frame remain present as blank table columns.
    ticker_cols = _possession_ticker_order(model)
    score_series = _build_possession_scores(result, ticker_cols, full_index)

    # ---------- Signal columns ----------
    poss_signal = dec_poss.reindex(full_index)
    asset_signal = (
        _join_slot_labels(dec_assets.reindex(full_index))
        if "final_asset_1" in dec_assets.columns
        else pd.Series("", index=full_index)
    )

    # ---------- Assemble ----------
    data: dict[str, pd.Series] = {}
    for ticker in ticker_cols:
        data[ticker] = score_series.get(
            ticker, pd.Series(float("nan"), index=full_index)
        )
    data["Possession Signal"] = poss_signal.fillna("").astype(object)
    data["Asset Signal"] = asset_signal.fillna("").astype(object)

    return pd.DataFrame(data, index=full_index)


def build_monthly_hub_table(
    col_key: str,
    result: BacktestResult,
    ticker_series: pd.Series | None = None,
    possession_series: pd.Series | None = None,
    active_period_returns: pd.Series | None = None,
) -> pd.DataFrame | None:
    """
    Build the Monthly Returns table for a hub tab (long format, one row per period).

    Columns: [Possession |] [Ticker |] Return | Cumulative Return |
    Compound Return | Balance | Drawdown. Optional labels are inserted in
    that order before the numeric columns.
    Index: DatetimeIndex (monthly periods).

    Returns None if required data is missing for col_key.
    """
    if (
        result.period_returns_df is None
        or col_key not in result.period_returns_df.columns
    ):
        return None
    if (
        result.portfolio_values_df is None
        or col_key not in result.portfolio_values_df.columns
    ):
        return None
    if result.drawdown_df is None or col_key not in result.drawdown_df.columns:
        return None

    period_ret = result.period_returns_df[col_key]
    port_val = result.portfolio_values_df[col_key]
    drawdown = result.drawdown_df[col_key]

    cum_ret = period_ret.cumsum()
    compound_ret = (1 + period_ret).cumprod() - 1

    idx = period_ret.index
    data = {}
    if possession_series is not None:
        data["Possession"] = possession_series.reindex(idx).fillna("").values
    if ticker_series is not None:
        data["Ticker"] = ticker_series.reindex(idx).fillna("").values

    data["Return"] = period_ret.values
    data["Cumulative Return"] = cum_ret.values
    data["Compound Return"] = compound_ret.values
    data["Balance"] = port_val.reindex(idx).values
    data["Drawdown"] = drawdown.reindex(idx).values
    if active_period_returns is not None:
        data["Active Return"] = active_period_returns.reindex(idx).values

    return pd.DataFrame(data, index=idx)


def _resolve_model_ticker_series(
    result: BacktestResult, model: Model
) -> pd.Series | None:
    """Return the Model tab's held-asset labels, joined only for TAA models."""
    chosen = result.allocations.chosen_assets
    if "final_asset_1" not in chosen.columns:
        return None
    if model.taa_config is not None:
        return _join_slot_labels(chosen)
    return chosen["final_asset_1"]


def _resolve_ticker_series(
    col_key: str,
    result: BacktestResult,
    model: Model,
) -> pd.Series | None:
    """
    Derive the Ticker column series for the Monthly Returns table.

    For the Model tab:
        Returns the model's canonical held label from allocations, independent of
        source provenance. TAA labels join every filled slot; ASSET and PORTFOLIO
        preserve their slot-1 label.

    For Offensive/Defensive tabs:
        Returns that sleeve's shifted canonical pick per period from allocations.

    For asset tabs (col_key is a bare ticker string):
        Returns the actual source ticker per row from source_tickers,
        revealing the backfill splice transition (e.g. VFINX → SPY).
    """
    # Allocation frames already live on the trading-period index the monthly
    # table uses, so they reindex label-for-label; a calendar ME resample
    # would blank every non-month-end row under a weekly trading_frequency.
    if col_key == COL_KEY_MODEL:
        return _resolve_model_ticker_series(result, model)

    source_tickers = (
        result.price_data.source_tickers if result.price_data is not None else None
    )
    if source_tickers is None:
        return None

    if col_key in {COL_KEY_OFFENSIVE, COL_KEY_DEFENSIVE}:
        chosen = result.allocations.chosen_universe_assets.get(col_key)
        if chosen is None or "next_asset_1" not in chosen.columns:
            return None
        return chosen["next_asset_1"]

    if col_key not in source_tickers.columns:
        return None
    series = source_tickers[col_key]
    # source_tickers is daily; resample to ME taking the last value in each
    # month so the ticker in effect at month-end aligns with that period.
    if isinstance(series.index, pd.DatetimeIndex):
        series = series.resample("ME").last()
    return series


def _resolve_possession_series(
    col_key: str,
    result: BacktestResult,
) -> pd.Series | None:
    """Return Model's held TAA stance, or None when the TAA pipeline did not run."""
    if col_key != COL_KEY_MODEL:
        return None
    if result.indicator_data is None or not result.indicator_data.by_universe:
        return None

    # The possession series lives on the trading-period index; reindex
    # label-for-label (no ME resample - see _resolve_ticker_series).
    series = result.allocations.possession
    if series.empty:
        return None

    monthly_index = (
        result.period_returns_df.index
        if result.period_returns_df is not None
        else series.index
    )
    return series if series.reindex(monthly_index).notna().any() else None


def build_allocation_table(
    metrics: MetricsResult,
    model: Model,
) -> pd.DataFrame:
    """
    Build the allocation summary table for the right-side panel of the Metrics sheet.

    Reads exclusively from metrics.allocation_stats — zero computation performed here.
    All held-period scoping is done in AnalyticsLayer._compute_allocation_stats();
    this function only labels and orders the rows for display (#319).

    Two sections in one table, Universes first (the higher-level grouping):
      -- Universes --  one row per universe present in allocation_stats
                       (Offensive then Defensive); Asset column blank
      -- Assets --     one row per ticker, grouped Offensive then Defensive,
                       each group sorted by Periods Held descending, ticker
                       alphabetical as tiebreak

    Columns: Universe | Asset | Periods Held | % of Periods | Avg Return | Avg Gain | Avg Loss

    Universe label rule: a ticker is "Offensive" if it is in the offensive
    universe, otherwise "Defensive". Only held tickers get stats and only role
    tickers get held, so Possession is never a label here; a ticker in both role
    universes appears once, under Offensive (matching the Analytics dedup order).

    Avg Return is the per-period geometric mean of held-period returns.
    Avg Gain / Avg Loss are the mean positive / negative held-period returns.
    average_loss is a negative float — _write_pct will colour it red automatically.
    """
    if not metrics.allocation_stats:
        return pd.DataFrame(columns=_ALLOC_COLS)

    universe_rows = _alloc_universe_rows(metrics.allocation_stats)
    ticker_rows = _alloc_asset_rows(metrics.allocation_stats, model)

    rows: list[dict[str, object]] = []
    if universe_rows:
        rows += [_alloc_marker(_ALLOC_SECTION_UNIVERSES)] + universe_rows
        rows.append(_alloc_marker(""))
    rows += [_alloc_marker(_ALLOC_SECTION_ASSETS)] + ticker_rows

    return pd.DataFrame(rows, columns=_ALLOC_COLS)


def _alloc_marker(text: str) -> dict[str, object]:
    """A section-marker (or, with "", blank separator) row for tbl_allocation."""
    return dict(zip(_ALLOC_COLS, [text] + [""] * (len(_ALLOC_COLS) - 1)))


def _alloc_row(universe: str, asset: str, s: AllocationStats) -> dict[str, object]:
    return {
        "Universe": universe,
        "Asset": asset,
        "Periods Held": s.periods_held,
        "% of Periods": s.pct_of_periods,
        "Avg Return": s.geometric_mean_period,
        "Avg Gain": s.average_gain,
        "Avg Loss": s.average_loss,
    }


def _alloc_universe_rows(
    allocation_stats: dict[str, AllocationStats],
) -> list[dict[str, object]]:
    """Universe rows, Offensive then Defensive, whichever are present."""
    return [
        _alloc_row(label, "", allocation_stats[col_key])
        for col_key, label in _ALLOC_UNIVERSE_LABELS.items()
        if col_key in allocation_stats
    ]


def _alloc_asset_rows(
    allocation_stats: dict[str, AllocationStats],
    model: Model,
) -> list[dict[str, object]]:
    """Asset rows grouped by displayed label, each group sorted by Periods
    Held descending then ticker."""
    offensive_tickers = {tc.ticker for tc in model.offensive_tickers}
    grouped: dict[str, list[tuple[str, AllocationStats]]] = {
        label: [] for label in _ALLOC_UNIVERSE_LABELS.values()
    }
    for key, s in allocation_stats.items():
        if key in _ALLOC_UNIVERSE_LABELS:
            continue
        label = "Offensive" if key in offensive_tickers else "Defensive"
        grouped[label].append((key, s))

    rows: list[dict[str, object]] = []
    for label, group in grouped.items():
        group.sort(key=lambda item: (-item[1].periods_held, item[0]))
        rows += [_alloc_row(label, key, s) for key, s in group]
    return rows


def build_metrics_table(metrics: MetricsResult, model: Model) -> pd.DataFrame:
    """Full Metric / Strategy / Benchmark table, including trading activity."""
    bm = metrics.benchmark_metrics
    start_bal = model.start_balance

    def _bm(attr: str, default: Any = None) -> Any:
        return getattr(bm, attr, default) if bm is not None else "N/A"

    rows: list[dict[str, object]] = [
        {"Metric": "-- Portfolio Performance --", "Strategy": "", "Benchmark": ""},
        {"Metric": "Start Balance", "Strategy": start_bal, "Benchmark": start_bal},
        {
            "Metric": "End Balance",
            "Strategy": start_bal * (1 + metrics.total_return),
            "Benchmark": start_bal * (1 + _bm("total_return", 0.0)) if bm else "N/A",
        },
        {
            "Metric": "Real End Balance",
            "Strategy": metrics.real_end_balance,
            "Benchmark": _bm("real_end_balance"),
        },
        {
            "Metric": "Annualized Return (CAGR)",
            "Strategy": metrics.cagr,
            "Benchmark": _bm("cagr"),
        },
        {
            "Metric": "Real CAGR (inflation-adjusted)",
            "Strategy": metrics.real_cagr,
            "Benchmark": _bm("real_cagr"),
        },
        {
            "Metric": "Standard Deviation (annualized)",
            "Strategy": metrics.annualised_volatility,
            "Benchmark": _bm("annualised_volatility"),
        },
        # Best/Worst Year is the calendar year (integer format); the return
        # sits beside it under its own label. One label, one meaning (#306).
        {
            "Metric": "Best Year",
            "Strategy": metrics.best_year,
            "Benchmark": _bm("best_year"),
        },
        {
            "Metric": "Best Year Return",
            "Strategy": metrics.best_year_return,
            "Benchmark": _bm("best_year_return"),
        },
        {
            "Metric": "Worst Year",
            "Strategy": metrics.worst_year,
            "Benchmark": _bm("worst_year"),
        },
        {
            "Metric": "Worst Year Return",
            "Strategy": metrics.worst_year_return,
            "Benchmark": _bm("worst_year_return"),
        },
        {
            "Metric": "Maximum Drawdown",
            "Strategy": metrics.max_drawdown,
            "Benchmark": _bm("max_drawdown"),
        },
        {
            "Metric": "Sharpe Ratio",
            "Strategy": metrics.sharpe,
            "Benchmark": _bm("sharpe"),
        },
        {
            "Metric": "Sortino Ratio",
            "Strategy": metrics.sortino,
            "Benchmark": _bm("sortino"),
        },
        {
            "Metric": "Market Correlation",
            "Strategy": metrics.market_correlation,
            "Benchmark": _bm("market_correlation"),
        },
        {"Metric": "", "Strategy": "", "Benchmark": ""},
        {"Metric": "-- Risk and Return Metrics --", "Strategy": "", "Benchmark": ""},
        {
            "Metric": "Arithmetic Mean (monthly)",
            "Strategy": metrics.arithmetic_mean_period,
            "Benchmark": _bm("arithmetic_mean_period"),
        },
        {
            "Metric": "Arithmetic Mean (annualized)",
            "Strategy": metrics.arithmetic_mean_annual,
            "Benchmark": _bm("arithmetic_mean_annual"),
        },
        {
            "Metric": "Geometric Mean (monthly)",
            "Strategy": metrics.geometric_mean_period,
            "Benchmark": _bm("geometric_mean_period"),
        },
        {
            "Metric": "Geometric Mean (annualized)",
            "Strategy": metrics.geometric_mean_annual,
            "Benchmark": _bm("geometric_mean_annual"),
        },
        {
            "Metric": "Standard Deviation (monthly)",
            "Strategy": metrics.volatility_period,
            "Benchmark": _bm("volatility_period"),
        },
        {
            "Metric": "Downside Deviation (monthly)",
            "Strategy": metrics.downside_deviation_period,
            "Benchmark": _bm("downside_deviation_period"),
        },
        {
            "Metric": "Total Return",
            "Strategy": metrics.total_return,
            "Benchmark": _bm("total_return"),
        },
        {
            "Metric": "Simple Return",
            "Strategy": metrics.simple_return,
            "Benchmark": _bm("simple_return"),
        },
        {"Metric": "Beta", "Strategy": metrics.beta, "Benchmark": _bm("beta")},
        {
            "Metric": "Alpha (annualized)",
            "Strategy": metrics.alpha,
            "Benchmark": _bm("alpha"),
        },
        {
            "Metric": "R Squared",
            "Strategy": metrics.r_squared,
            "Benchmark": _bm("r_squared"),
        },
        {
            "Metric": "Treynor Ratio (%)",
            "Strategy": metrics.treynor_ratio,
            "Benchmark": _bm("treynor_ratio"),
        },
        {
            "Metric": "Calmar Ratio",
            "Strategy": metrics.calmar_ratio,
            "Benchmark": _bm("calmar_ratio"),
        },
        {
            "Metric": "Active Return",
            "Strategy": metrics.active_return,
            "Benchmark": "N/A",
        },
        {
            "Metric": "Tracking Error",
            "Strategy": metrics.tracking_error,
            "Benchmark": "N/A",
        },
        {
            "Metric": "Information Ratio",
            "Strategy": metrics.information_ratio,
            "Benchmark": "N/A",
        },
        {
            "Metric": "Ulcer Index",
            "Strategy": metrics.ulcer_index,
            "Benchmark": _bm("ulcer_index"),
        },
        {
            "Metric": "Ulcer Performance Index",
            "Strategy": metrics.ulcer_performance_index,
            "Benchmark": _bm("ulcer_performance_index"),
        },
        {"Metric": "", "Strategy": "", "Benchmark": ""},
        {"Metric": "-- Drawdown Detail --", "Strategy": "", "Benchmark": ""},
        {
            "Metric": "Max Drawdown Start",
            "Strategy": str(metrics.max_drawdown_start),
            "Benchmark": str(_bm("max_drawdown_start", "N/A")),
        },
        {
            "Metric": "Max Drawdown End",
            "Strategy": str(metrics.max_drawdown_end),
            "Benchmark": str(_bm("max_drawdown_end", "N/A")),
        },
        {
            "Metric": "Max Drawdown Duration (periods)",
            "Strategy": metrics.max_drawdown_duration,
            "Benchmark": _bm("max_drawdown_duration"),
        },
        {"Metric": "", "Strategy": "", "Benchmark": ""},
        {"Metric": "-- Period Statistics --", "Strategy": "", "Benchmark": ""},
        {
            "Metric": "Number of Periods",
            "Strategy": metrics.num_periods,
            "Benchmark": _bm("num_periods"),
        },
        {
            "Metric": "Positive Periods",
            "Strategy": metrics.positive_periods,
            "Benchmark": _bm("positive_periods"),
        },
        {
            "Metric": "Negative Periods",
            "Strategy": metrics.negative_periods,
            "Benchmark": _bm("negative_periods"),
        },
        {
            "Metric": "Win Rate",
            "Strategy": metrics.win_rate,
            "Benchmark": _bm("win_rate"),
        },
        {
            "Metric": "Average Gain",
            "Strategy": metrics.average_gain,
            "Benchmark": _bm("average_gain"),
        },
        {
            "Metric": "Average Loss",
            "Strategy": metrics.average_loss,
            "Benchmark": _bm("average_loss"),
        },
        {
            "Metric": "Gain/Loss Ratio",
            "Strategy": metrics.gain_loss_ratio,
            "Benchmark": _bm("gain_loss_ratio"),
        },
        {
            "Metric": "Best Period Return",
            "Strategy": metrics.best_period_return,
            "Benchmark": _bm("best_period_return"),
        },
        {
            "Metric": "Worst Period Return",
            "Strategy": metrics.worst_period_return,
            "Benchmark": _bm("worst_period_return"),
        },
        {
            "Metric": "Best Period Date",
            "Strategy": str(metrics.best_period_date),
            "Benchmark": str(_bm("best_period_date", "N/A")),
        },
        {
            "Metric": "Worst Period Date",
            "Strategy": str(metrics.worst_period_date),
            "Benchmark": str(_bm("worst_period_date", "N/A")),
        },
        {"Metric": "", "Strategy": "", "Benchmark": ""},
        {"Metric": "-- Trading Activity --", "Strategy": "", "Benchmark": ""},
        {
            "Metric": "Trade Count",
            "Strategy": (
                metrics.trade_count if metrics.trade_count is not None else "N/A"
            ),
            "Benchmark": "N/A",
        },
        {
            "Metric": "Turnover (annualized)",
            "Strategy": (
                metrics.annualized_turnover
                if metrics.annualized_turnover is not None
                else "N/A"
            ),
            "Benchmark": "N/A",
        },
        {
            "Metric": "Turnover (avg per period)",
            "Strategy": (
                metrics.average_turnover_per_period
                if metrics.average_turnover_per_period is not None
                else "N/A"
            ),
            "Benchmark": "N/A",
        },
    ]
    return pd.DataFrame(rows, columns=["Metric", "Strategy", "Benchmark"])


# ===========================================================================
# Hub tab section writers (internal helpers)
# ===========================================================================


def _summary_date_fmt(
    col_name: str,
    start_shortfall: bool,
    end_shortfall: bool,
    has_leading: bool,
    has_trailing: bool,
    styles: dict[str, Any],
) -> Any:
    """Return the date-cell decoration format, or None.

    Red exception_date for a model-level window shortfall; otherwise
    yellow warn_bg for a per-ticker leading shortfall or trailing coverage gap.
    None for non-date cells.
    """
    if col_name == "Start Date":
        if start_shortfall:
            return styles["exception_date"]
        if has_leading:
            return styles["warn_bg"]
    elif col_name == "End Date":
        if end_shortfall:
            return styles["exception_date"]
        if has_trailing:
            return styles["warn_bg"]
    return None


def _write_summary_cell(
    ws: Any,
    row: int,
    col: int,
    col_name: str,
    val: object,
    date_warn_fmt: Any,
    styles: dict[str, Any],
) -> None:
    """Write one summary-table cell with type-appropriate formatting."""
    if val is None:
        ws.write_blank(row, col, None, date_warn_fmt or styles["default"])
    elif col_name in _SUMMARY_PCT_COLS:
        neutral = col_name in _SUMMARY_NEUTRAL_PCT_COLS
        _write_pct(ws, row, col, val, *_pct_style_args(styles, neutral))
    elif col_name in _SUMMARY_CURR_COLS:
        ws.write_number(row, col, val, styles["currency"])
    elif col_name in _SUMMARY_RATIO_COLS:
        ws.write_number(row, col, val, styles["ratio"])
    elif col_name in ("Start Date", "End Date"):
        ws.write_string(row, col, str(val), date_warn_fmt or styles["default"])
    else:
        ws.write(row, col, val if val is not None else "", styles["default"])


def _write_summary_rows(
    ws: Any,
    rows: list[dict[str, object]],
    hdr_row: int,
    start_shortfall: bool,
    end_shortfall: bool,
    has_leading: bool,
    has_trailing: bool,
    styles: dict[str, Any],
) -> None:
    """Write all Performance Summary data rows.

    The yellow per-asset warning applies to the first (strategy) row only;
    the red effective-window decoration applies to every row.
    """
    for row_offset, row_dict in enumerate(rows):
        excel_row = hdr_row + 1 + row_offset
        is_strategy_row = row_offset == 0
        for col_idx, col_name in enumerate(_SUMMARY_COLS):
            val = row_dict.get(col_name)
            date_warn_fmt = _summary_date_fmt(
                col_name,
                start_shortfall,
                end_shortfall,
                has_leading and is_strategy_row,
                has_trailing and is_strategy_row,
                styles,
            )
            _write_summary_cell(
                ws, excel_row, col_idx, col_name, val, date_warn_fmt, styles
            )


def _summary_asset_warnings(
    sheet_name: str,
    result: "BacktestResult | None",
    coverage_gaps: "list[CoverageGap] | None",
) -> tuple[bool, bool]:
    """(has_leading, has_trailing) yellow-warning flags for a hub tab (#317).

    Only the Model tab warns, and only on unexplained records: the flags
    describe the model's universe, and membership-explained records (#310)
    are expected, not warnings.
    """
    if sheet_name != _SHEET_MODEL:
        return False, False
    shortfalls = result.leading_asset_shortfalls if result is not None else []
    has_leading = any(not s.membership_explained for s in shortfalls)
    has_trailing = any(
        g.gap_type == "trailing" and not g.membership_explained
        for g in (coverage_gaps or [])
    )
    return has_leading, has_trailing


def _write_summary_section(
    ws: Any,
    sheet_name: str,
    tab_metrics: MetricsResult,
    bm_metrics: MetricsResult | None,
    model: Model,
    styles: dict[str, Any],
    coverage_gaps: "list[CoverageGap] | None" = None,
    result: "BacktestResult | None" = None,
) -> int:
    """
    Write 'Performance Summary' heading + table starting at row 0.

    Returns the row index immediately after the last table row.

    Date cell semantics:
      - Model-level window shortfall (result.start_shortfall /
        end_shortfall): the cell shows the asterisk-decorated EFFECTIVE
        date (format_effective_window) with the red exception_date style.
        This is a property of the run, so it decorates both rows on every
        hub tab.
      - Otherwise, an UNEXPLAINED per-asset leading shortfall or trailing
        coverage gap keeps the plain requested date with the yellow warn_bg
        style - on the Model tab's strategy row only (#317). The flags
        describe the model's universe, not the benchmark or any spoke
        series, and membership-explained records (#310) are expected, not
        warnings.
    """
    has_leading, has_trailing = _summary_asset_warnings(
        sheet_name, result, coverage_gaps
    )
    start_shortfall = bool(result is not None and result.start_shortfall)
    end_shortfall = bool(result is not None and result.end_shortfall)

    if result is not None:
        start_str, end_str = format_effective_window(model, result)
    else:
        start_str, end_str = None, None

    ws.write(_SUMMARY_TITLE_ROW, 0, "Performance Summary", styles["heading1"])

    hdr_row = _SUMMARY_HDR_ROW  # = 1
    for col_idx, col_name in enumerate(_SUMMARY_COLS):
        ws.write(hdr_row, col_idx, col_name, styles["header"])

    rows = [
        build_summary_row(
            tab_metrics,
            model,
            start_str,
            end_str,
            display_name=_tab_display(sheet_name, model),
        )
    ]
    if bm_metrics is not None:
        rows.append(
            build_summary_row(
                bm_metrics,
                model,
                start_str,
                end_str,
                display_name=_benchmark_display(model),
            )
        )

    _write_summary_rows(
        ws,
        rows,
        hdr_row,
        start_shortfall,
        end_shortfall,
        has_leading,
        has_trailing,
        styles,
    )

    n_data = len(rows)
    last_table_row = hdr_row + n_data
    _add_table(ws, hdr_row, 0, last_table_row, len(_SUMMARY_COLS) - 1, _SUMMARY_COLS)
    return last_table_row + 1  # caller starts next section here


def _write_annual_section(
    ws: Any, annual_df: pd.DataFrame, start_row: int, styles: dict[str, Any]
) -> int:
    """
    Write 'Annual Returns' heading + table starting at start_row.

    Columns: Year | Inflation | Return | Cumulative Return | Compound Return |
    Balance [| Active Return]. The trailing Active Return column is present
    when annual_df carries it (every hub tab except the benchmark's).
    Returns number of data rows written (0 if empty).
    """
    if annual_df is None or annual_df.empty:
        return 0

    ws.write(start_row, 0, "Annual Returns", styles["heading1"])
    hdr_row = start_row + 1

    col_headers = list(_ANNUAL_COLS)
    # (col_name, col_idx, style) for every numeric column after Year
    value_columns = [
        ("Inflation", 1, "percent"),
        ("Return", 2, "percent"),
        ("Cumulative Return", 3, "percent"),
        ("Compound Return", 4, "percent"),
        ("Balance", 5, "currency"),
    ]
    sign_columns = [2, 3, 4]
    if "Active Return" in annual_df.columns:
        col_headers.append("Active Return")
        value_columns.append(("Active Return", _ACTIVE_COL_OFFSET, "percent"))
        sign_columns.append(_ACTIVE_COL_OFFSET)

    for col_idx, col_name in enumerate(col_headers):
        ws.write(hdr_row, col_idx, col_name, styles["header"])

    n_years = len(annual_df)
    for row_offset, (year, row) in enumerate(annual_df.iterrows()):
        excel_row = hdr_row + 1 + row_offset
        ws.write_number(excel_row, 0, int(year), styles["integer"])
        for col_name, col_idx, style_name in value_columns:
            _write_num_or_blank(
                ws, excel_row, col_idx, row[col_name], styles[style_name]
            )

    last_data_row = hdr_row + n_years
    _add_table(ws, hdr_row, 0, last_data_row, len(col_headers) - 1, col_headers)

    # Sign CF on Return, Cumulative Return, Compound Return [, Active Return]
    if n_years > 0:
        for col_idx in sign_columns:
            col_range = (
                f"{_xl_col(col_idx)}{hdr_row + 2}:{_xl_col(col_idx)}{last_data_row + 1}"
            )
            _apply_sign_cf(ws, col_range, styles)

    return n_years


def _write_monthly_data_rows(
    ws: Any,
    monthly_df: pd.DataFrame,
    hdr_row: int,
    label_columns: list[str],
    col_return: int,
    col_balance: int,
    col_drawdown: int,
    col_active: int | None,
    styles: dict[str, Any],
) -> None:
    """Write all Monthly Returns table data rows."""
    # (col_name, col_idx, style) for every numeric column after the labels
    value_columns = [
        ("Return", col_return, styles["percent"]),
        ("Cumulative Return", col_return + 1, styles["percent"]),
        ("Compound Return", col_return + 2, styles["percent"]),
        ("Balance", col_balance, styles["currency"]),
        ("Drawdown", col_drawdown, styles["percent"]),
    ]
    if col_active is not None:
        value_columns.append(("Active Return", col_active, styles["percent"]))

    for row_offset, (dt, row) in enumerate(monthly_df.iterrows()):
        excel_row = hdr_row + 1 + row_offset

        # Date (col 0) — written as a real Excel date so it sorts/filters correctly,
        # displayed as yyyy-mm (e.g. "1998-01") via the date_ym number format.
        ws.write_datetime(
            excel_row,
            0,
            dt.to_pydatetime() if hasattr(dt, "to_pydatetime") else dt,
            styles["date_ym"],
        )

        # Ticker (col 1) — only when backfill is active
        for label_col, label_name in enumerate(label_columns, start=1):
            label_val = row.get(label_name, "")
            ws.write_string(
                excel_row,
                label_col,
                label_val if isinstance(label_val, str) else "",
                styles["default"],
            )

        for col_name, col_idx, style in value_columns:
            _write_num_or_blank(ws, excel_row, col_idx, row[col_name], style)


def _write_monthly_cf(
    ws: Any,
    n_periods: int,
    hdr_row: int,
    last_data_row: int,
    col_return: int,
    col_cum_ret: int,
    col_comp_ret: int,
    col_drawdown: int,
    col_active: int | None,
    winner_cf_formula: str | None,
    styles: dict[str, Any],
) -> None:
    """Apply sign and winner conditional formatting to Monthly Returns."""
    if n_periods > 0:
        # Sign CF on Return, Cumulative Return, Compound Return, Drawdown
        sign_columns = [col_return, col_cum_ret, col_comp_ret, col_drawdown]
        if col_active is not None:
            sign_columns.append(col_active)
        for col_idx in sign_columns:
            col_range = (
                f"{_xl_col(col_idx)}{hdr_row + 2}:{_xl_col(col_idx)}{last_data_row + 1}"
            )
            _apply_sign_cf(ws, col_range, styles)

        # Winner highlight on Return column only — applied after sign CF so it takes
        # precedence (xlsxwriter applies CF rules in registration order; last wins).
        if winner_cf_formula is not None:
            return_col_letter = _xl_col(col_return)
            return_range = (
                f"{return_col_letter}{hdr_row + 2}:"
                f"{return_col_letter}{last_data_row + 1}"
            )
            ws.conditional_format(
                return_range,
                {
                    "type": "formula",
                    "criteria": winner_cf_formula,
                    "format": styles["cf_winner"],
                },
            )


def _write_monthly_section(
    ws: Any,
    monthly_df: pd.DataFrame,
    start_row: int,
    styles: dict[str, Any],
    winner_cf_formula: str | None = None,
) -> int:
    """
    Write 'Monthly Returns' heading + long-format table starting at start_row.

    Columns: Date | [Ticker |] Return | Cumulative Return | Compound Return | Balance | Drawdown
    The Ticker column is present when monthly_df has a "Ticker" column (backfill active).
    Returns number of data rows written (0 if empty/None).

    winner_cf_formula : str | None
        If provided, applied as a formula-based CF on the Return column to highlight
        rows where this tab was the selected possession/asset.
    """
    if monthly_df is None or monthly_df.empty:
        return 0

    label_columns = [
        column for column in ("Possession", "Ticker") if column in monthly_df.columns
    ]
    label_shift = len(label_columns)

    col_return = 1 + label_shift
    col_cum_ret = 2 + label_shift
    col_comp_ret = 3 + label_shift
    col_balance = 4 + label_shift
    col_drawdown = 5 + label_shift
    col_active = (
        _ACTIVE_COL_OFFSET + label_shift
        if "Active Return" in monthly_df.columns
        else None
    )

    col_headers = ["Date", *label_columns, *_MONTHLY_COLS[1:]]
    if col_active is not None:
        col_headers.append("Active Return")

    ws.write(start_row, 0, "Monthly Returns", styles["heading1"])
    hdr_row = start_row + 1

    for col_idx, col_name in enumerate(col_headers):
        ws.write(hdr_row, col_idx, col_name, styles["header"])

    n_periods = len(monthly_df)
    _write_monthly_data_rows(
        ws,
        monthly_df,
        hdr_row,
        label_columns,
        col_return,
        col_balance,
        col_drawdown,
        col_active,
        styles,
    )

    last_data_row = hdr_row + n_periods
    _add_table(ws, hdr_row, 0, last_data_row, len(col_headers) - 1, col_headers)

    _write_monthly_cf(
        ws,
        n_periods,
        hdr_row,
        last_data_row,
        col_return,
        col_cum_ret,
        col_comp_ret,
        col_drawdown,
        col_active,
        winner_cf_formula,
        styles,
    )

    if "Possession" in label_columns:
        first_data_excel_row = hdr_row + 2
        _apply_stance_cf(
            ws,
            f"B{first_data_excel_row}:B{last_data_row + 1}",
            f"B{first_data_excel_row}",
            styles,
        )

    return n_periods


def _hub_chart_series_specs(
    sheet_name: str,
    col_key: str,
    model: Model,
    include_benchmark: bool,
) -> list[tuple[str, str]]:
    """Ordered (series_name, source_sheet) pairs for a hub tab's charts.

    Canonical legend order on every tab: Model, Benchmark, universe/asset.
    On the Model tab the sheet's own series IS the Model series, so it leads
    and there is no separate trailing series (issue #130).

    include_benchmark is the caller's already-resolved gate (benchmark metrics
    AND benchmark worksheet exists AND this tab is not itself the benchmark),
    named for intent rather than "has a benchmark tab".
    """
    bm_ticker = model.benchmark_ticker.ticker
    specs: list[tuple[str, str]] = [(_model_display(model), _SHEET_MODEL)]
    if include_benchmark and col_key != bm_ticker:
        specs.append((_benchmark_display(model), bm_ticker))
    if sheet_name != _SHEET_MODEL:
        specs.append((sheet_name, sheet_name))
    return specs


def _hub_date_axis_options() -> dict[str, Any]:
    """Shared period-axis settings for line and active-return charts."""
    return {
        "name": "Date",
        "date_axis": True,
        "major_unit": 12,
        "major_unit_type": "months",
        "label_position": "low",
    }


def _monthly_source_layout(
    source_sheet: str,
    sheet_name: str,
    monthly_hdr_row: int,
    label_shift: int,
    model_layout: _ModelTabLayout | None,
    spoke_label_shift: int,
) -> tuple[int, int]:
    """Return the source sheet's monthly header row and label shift."""
    if source_sheet == sheet_name:
        return monthly_hdr_row, label_shift
    if source_sheet == _SHEET_MODEL and model_layout is not None:
        return model_layout.monthly_hdr_row, model_layout.label_shift
    return monthly_hdr_row, spoke_label_shift


def _annual_source_header(
    source_sheet: str,
    sheet_name: str,
    annual_hdr_row: int,
    model_layout: _ModelTabLayout | None,
) -> int:
    """Return the source sheet's annual table header row."""
    if source_sheet == _SHEET_MODEL and source_sheet != sheet_name:
        if model_layout is not None:
            return model_layout.annual_hdr_row
    return annual_hdr_row


def _insert_hub_chart(ws: Any, chart: Any, slot: int, chart_col: int) -> None:
    """Insert one chart in the next contiguous vertical slot."""
    chart_row = _CHART_TOP_ROW_OFFSET + slot * _CHART_HEIGHT_ROWS
    ws.insert_chart(chart_row, chart_col, chart)


def _active_return_points(
    bm_period_returns: pd.Series | None,
    active_period_returns: pd.Series | None,
    n_periods: int,
) -> list[dict[str, dict[str, str]] | None]:
    """Build per-bar benchmark-direction colours without calculating returns."""
    if bm_period_returns is None or active_period_returns is None:
        return [None] * n_periods

    points: list[dict[str, dict[str, str]] | None] = []
    for bm_return, active_return in zip(
        bm_period_returns.iloc[:n_periods],
        active_period_returns.iloc[:n_periods],
        strict=True,
    ):
        if pd.isna(bm_return) or pd.isna(active_return):
            points.append(None)
        else:
            color = _CLR_GOOD_TEXT if bm_return >= 0 else _CLR_BAD_TEXT
            points.append({"fill": {"color": color}})
    return points


def _write_hub_bar_charts(
    wb: Any,
    ws: Any,
    sheet_name: str,
    col_key: str,
    model: Model,
    monthly_hdr_row: int,
    n_periods: int,
    annual_hdr_row: int,
    n_years: int,
    has_bm_tab: bool,
    has_active_annual: bool,
    has_active_period: bool,
    bm_period_returns: pd.Series | None,
    active_period_returns: pd.Series | None,
    chart_col: int,
    label_shift: int,
    model_layout: _ModelTabLayout | None,
    slot: int,
) -> int:
    """Write the annual and active-return bar charts; return the next slot."""
    tab_prefix = _tab_display(sheet_name, model)
    first_year_row = annual_hdr_row + 1
    last_year_row = annual_hdr_row + n_years

    if n_years > 0:
        chart = wb.add_chart({"type": "column"})
        for series_name, source_sheet in _hub_chart_series_specs(
            sheet_name, col_key, model, include_benchmark=has_bm_tab
        ):
            source_hdr_row = _annual_source_header(
                source_sheet, sheet_name, annual_hdr_row, model_layout
            )
            chart.add_series(
                {
                    "name": series_name,
                    "values": [
                        source_sheet,
                        source_hdr_row + 1,
                        2,
                        source_hdr_row + n_years,
                        2,
                    ],
                    "categories": [
                        sheet_name,
                        first_year_row,
                        0,
                        last_year_row,
                        0,
                    ],
                }
            )
        chart.set_title({"name": f"{tab_prefix} - Annual Returns"})
        chart.set_x_axis({"name": "Year"})
        chart.set_y_axis({"name": "Return", "num_format": _PCT_AXIS_FMT})
        chart.set_legend({"position": "bottom"})
        chart.set_size({"x_scale": _CHART_X_SCALE, "y_scale": _CHART_Y_SCALE})
        _insert_hub_chart(ws, chart, slot, chart_col)
        slot += 1

    if n_years > 0 and has_active_annual:
        chart = wb.add_chart({"type": "column"})
        chart.add_series(
            {
                "name": "Active Return",
                "values": [
                    sheet_name,
                    first_year_row,
                    _ACTIVE_COL_OFFSET,
                    last_year_row,
                    _ACTIVE_COL_OFFSET,
                ],
                "categories": [sheet_name, first_year_row, 0, last_year_row, 0],
            }
        )
        chart.set_title({"name": f"{tab_prefix} - Annual Active Return"})
        chart.set_x_axis({"name": "Year"})
        chart.set_y_axis({"name": "Active Return", "num_format": _PCT_AXIS_FMT})
        chart.set_legend({"none": True})
        chart.set_size({"x_scale": _CHART_X_SCALE, "y_scale": _CHART_Y_SCALE})
        _insert_hub_chart(ws, chart, slot, chart_col)
        slot += 1

    if n_periods > 0 and has_active_period:
        first_period_row = monthly_hdr_row + 1
        last_period_row = monthly_hdr_row + n_periods
        chart = wb.add_chart({"type": "column"})
        chart.add_series(
            {
                "name": "Active Return",
                "values": [
                    sheet_name,
                    first_period_row,
                    _ACTIVE_COL_OFFSET + label_shift,
                    last_period_row,
                    _ACTIVE_COL_OFFSET + label_shift,
                ],
                "categories": [
                    sheet_name,
                    first_period_row,
                    0,
                    last_period_row,
                    0,
                ],
                "points": _active_return_points(
                    bm_period_returns, active_period_returns, n_periods
                ),
                "gap": 50,
            }
        )
        chart.set_title({"name": f"{tab_prefix} - Active Returns"})
        chart.set_x_axis(_hub_date_axis_options())
        chart.set_y_axis({"name": "Active Return", "num_format": _PCT_AXIS_FMT})
        chart.set_legend({"none": True})
        chart.set_size({"x_scale": _CHART_X_SCALE, "y_scale": _CHART_Y_SCALE})
        _insert_hub_chart(ws, chart, slot, chart_col)
        slot += 1

    return slot


def _write_hub_charts(
    wb: Any,
    ws: Any,
    sheet_name: str,
    col_key: str,
    model: Model,
    monthly_hdr_row: int,
    n_periods: int,
    annual_hdr_row: int,
    n_years: int,
    has_bm_tab: bool,
    has_active_annual: bool,
    has_active_period: bool,
    bm_period_returns: pd.Series | None,
    active_period_returns: pd.Series | None,
    chart_col: int,
    styles: dict[str, Any],
    label_shift: int = 0,
    model_layout: _ModelTabLayout | None = None,
    spoke_label_shift: int = 0,
) -> None:
    """Write four line charts followed by available annual/active bar charts."""
    if n_periods == 0:
        return

    chart_defs = [
        (2, "Cumulative Return", _PCT_AXIS_FMT, "Cumulative Return"),
        (3, "Compound Return", _PCT_AXIS_FMT, "Compound Return"),
        (4, "Balance", "$#,##0", "Portfolio Value ($)"),
        (5, "Drawdown", _PCT_AXIS_FMT, "Drawdown"),
    ]
    series_specs = _hub_chart_series_specs(
        sheet_name, col_key, model, include_benchmark=has_bm_tab
    )
    tab_prefix = _tab_display(sheet_name, model)

    for slot, (base_dcol, raw_title, y_fmt, y_label) in enumerate(chart_defs):
        chart = wb.add_chart({"type": "line"})
        for series_name, source_sheet in series_specs:
            source_hdr_row, source_shift = _monthly_source_layout(
                source_sheet,
                sheet_name,
                monthly_hdr_row,
                label_shift,
                model_layout,
                spoke_label_shift,
            )
            first_data_row = source_hdr_row + 1
            last_data_row = source_hdr_row + n_periods
            data_col = base_dcol + source_shift
            chart.add_series(
                {
                    "name": series_name,
                    "values": [
                        source_sheet,
                        first_data_row,
                        data_col,
                        last_data_row,
                        data_col,
                    ],
                    "categories": [
                        source_sheet,
                        first_data_row,
                        0,
                        last_data_row,
                        0,
                    ],
                }
            )

        x_axis_options = _hub_date_axis_options()
        if raw_title == "Drawdown":
            x_axis_options["crossing"] = "min"
        chart.set_title({"name": f"{tab_prefix} - {raw_title}"})
        chart.set_x_axis(x_axis_options)
        chart.set_y_axis({"name": y_label, "num_format": y_fmt})
        chart.set_legend({"position": "bottom"})
        chart.set_size({"x_scale": _CHART_X_SCALE, "y_scale": _CHART_Y_SCALE})
        _insert_hub_chart(ws, chart, slot, chart_col)

    chart_count = _write_hub_bar_charts(
        wb,
        ws,
        sheet_name,
        col_key,
        model,
        monthly_hdr_row,
        n_periods,
        annual_hdr_row,
        n_years,
        has_bm_tab,
        has_active_annual,
        has_active_period,
        bm_period_returns,
        active_period_returns,
        chart_col,
        label_shift,
        model_layout,
        len(chart_defs),
    )
    logger.debug("_write_hub_charts [%s]: %d charts inserted", sheet_name, chart_count)


# ===========================================================================
# Sheet writers
# ===========================================================================


def _compute_winner_formula(
    col_key: str,
    monthly_hdr_row: int,
    model_layout: _ModelTabLayout | None,
) -> str | None:
    """Return a winner formula keyed to Model's held stance or ticker column."""
    if model_layout is None or col_key == COL_KEY_MODEL:
        return None
    row_offset = monthly_hdr_row - model_layout.monthly_hdr_row

    if col_key in {COL_KEY_OFFENSIVE, COL_KEY_DEFENSIVE}:
        source_col = model_layout.possession_col_letter
        if source_col is None:
            return None
        winner = "offensive" if col_key == COL_KEY_OFFENSIVE else "defensive"
        return f'=INDIRECT("Model!${source_col}"&(ROW()-{row_offset}))="{winner}"'
    # Asset tab — col_key is the bare ticker string (e.g. "VFINX").
    # Key on Asset (col C) — the hold-era column — not Asset Signal.
    # Asset Signal is the decision made at period T, driving the hold at T+1.
    # Asset is the hold in effect at T, matching the Return on this tab at T.
    # Space-padded containment so each member of a joined TAA label matches
    # without substring collisions.
    source_col = model_layout.ticker_col_letter
    if source_col is None:
        return None
    return (
        f'=ISNUMBER(FIND(" {col_key} "," "&INDIRECT('
        f'"Model!${source_col}"&(ROW()-{row_offset}))&" "))'
    )


def _label_column_width(labels: "pd.Series | None", minimum: int = 14) -> int:
    """Column width fitting the longest label, never below the shared minimum."""
    if labels is None or labels.empty:
        return minimum
    longest = max((len(str(v)) for v in labels if pd.notna(v)), default=0)
    return max(minimum, longest + 2)


def _monthly_ticker_width(monthly_df: "pd.DataFrame | None") -> int:
    """Width for the monthly Ticker column, sized to its joined labels."""
    if monthly_df is None or "Ticker" not in monthly_df.columns:
        return _label_column_width(None)
    return _label_column_width(monthly_df["Ticker"])


def _set_hub_column_widths(ws: Any, label_shift: int, ticker_width: int = 14) -> None:
    """Set shared summary, annual, and monthly hub-table column widths."""
    ws.set_column(0, 0, 20)  # Name / Year / Date
    if label_shift:
        # Physical column 1 is shared with the never-shifted Performance
        # Summary, whose Start Date lives there: a worksheet column has one
        # width, so it gets 14 (not the ~10 a ticker needs) to keep
        # YYYY-MM-DD dates un-clipped and match unshifted tabs (#210).
        ws.set_column(1, 1, ticker_width if label_shift == 1 else 14)
    if label_shift == 2:
        ws.set_column(2, 2, ticker_width)  # Ticker
    ws.set_column(1 + label_shift, 1 + label_shift, 14)  # Inflation / Return
    ws.set_column(2 + label_shift, 2 + label_shift, 18)  # Return / Cumulative
    ws.set_column(3 + label_shift, 3 + label_shift, 16)  # Cumulative / Compound
    ws.set_column(4 + label_shift, 4 + label_shift, 14)  # Compound / Balance
    ws.set_column(5 + label_shift, 5 + label_shift, 14)  # Balance / Drawdown
    active_col = _ACTIVE_COL_OFFSET + label_shift
    ws.set_column(active_col, active_col, 14)  # Active Return
    # Performance Summary metrics remain at fixed indices 5..14 regardless of
    # label_shift; keep their widths uniform and independent of metric order.
    ws.set_column(5, len(_SUMMARY_COLS) - 1, 14)


def _write_hub_charts_if_available(
    wb: Any,
    ws: Any,
    sheet_name: str,
    col_key: str,
    model: Model,
    bm_metrics: MetricsResult | None,
    hub_sheet_names: set[str] | None,
    monthly_hdr_row: int,
    n_periods: int,
    annual_hdr_row: int,
    n_years: int,
    has_active_annual: bool,
    has_active_period: bool,
    bm_period_returns: pd.Series | None,
    active_period_returns: pd.Series | None,
    styles: dict[str, Any],
    label_shift: int,
    model_layout: _ModelTabLayout | None,
    spoke_label_shift: int,
    chart_col: int,
) -> None:
    """Write hub charts when monthly data is available."""
    bm_ticker = model.benchmark_ticker.ticker
    # Benchmark cross-sheet series is only safe when bm_ticker has its own hub sheet.
    bm_sheet_exists = hub_sheet_names is not None and bm_ticker in hub_sheet_names
    has_bm_series = bm_metrics is not None and bm_sheet_exists and col_key != bm_ticker
    if n_periods > 0:
        _write_hub_charts(
            wb,
            ws,
            sheet_name,
            col_key,
            model,
            monthly_hdr_row,
            n_periods,
            annual_hdr_row,
            n_years,
            has_bm_series,
            has_active_annual,
            has_active_period,
            bm_period_returns,
            active_period_returns,
            chart_col,
            styles,
            label_shift=label_shift,
            model_layout=model_layout,
            spoke_label_shift=spoke_label_shift,
        )


def _spoke_label_shift(result: BacktestResult) -> int:
    """Return the workbook-uniform provenance label shift for spoke tabs."""
    source_tickers = (
        result.price_data.source_tickers if result.price_data is not None else None
    )
    return 1 if source_tickers is not None else 0


def build_period_table(
    col_key: str,
    result: BacktestResult,
    model: Model,
    active_period_returns: pd.Series | None = None,
) -> pd.DataFrame | None:
    """Return the period table with the same holding and stance labels as the workbook."""
    return build_monthly_hub_table(
        col_key,
        result,
        ticker_series=_resolve_ticker_series(col_key, result, model),
        possession_series=_resolve_possession_series(col_key, result),
        active_period_returns=active_period_returns,
    )


def _build_monthly_hub_layout(
    col_key: str,
    result: BacktestResult,
    model: Model,
    annual_hdr_row: int,
    monthly_hdr_row: int,
    active_period_returns: pd.Series | None,
    spoke_label_shift: int,
) -> tuple[pd.DataFrame | None, _ModelTabLayout]:
    """Build one monthly frame and record its physical label coordinates."""
    monthly_df = build_period_table(col_key, result, model, active_period_returns)
    if monthly_df is None:
        has_possession = _resolve_possession_series(col_key, result) is not None
        has_ticker = _resolve_ticker_series(col_key, result, model) is not None
    else:
        has_possession = "Possession" in monthly_df
        has_ticker = "Ticker" in monthly_df
    label_shift = 0
    if monthly_df is not None:
        label_shift = sum(
            column in monthly_df.columns for column in ("Possession", "Ticker")
        )
    possession_letter = "B" if has_possession else None
    ticker_letter = _xl_col(1 + int(has_possession)) if has_ticker else None
    # Widest possible hub table (Date + labels + numeric columns + the always-
    # reserved Active Return column) plus the blank gap.
    chart_col = (
        1 + max(label_shift, spoke_label_shift) + _ACTIVE_COL_OFFSET + _CHART_GAP_COLS
    )
    return monthly_df, _ModelTabLayout(
        annual_hdr_row,
        monthly_hdr_row,
        label_shift,
        possession_letter,
        ticker_letter,
        chart_col,
    )


def _hub_chart_return_inputs(
    result: BacktestResult,
    model: Model,
    tab_metrics: MetricsResult,
    annual_df: pd.DataFrame | None,
    monthly_df: pd.DataFrame | None,
) -> tuple[bool, bool, pd.Series | None, pd.Series | None]:
    """Align the already-computed series used for chart gating and colours."""
    has_active_annual = annual_df is not None and "Active Return" in annual_df.columns
    has_active_period = monthly_df is not None and "Active Return" in monthly_df.columns
    active_returns = tab_metrics.active_period_returns
    if monthly_df is None or not has_active_period or active_returns is None:
        # Only the Active Returns chart consumes the aligned series; skip the
        # reindexing on tabs that will not draw it (the benchmark tab).
        return has_active_annual, has_active_period, None, None

    benchmark_returns = None
    period_frame = result.period_returns_df
    bm_ticker = model.benchmark_ticker.ticker
    if period_frame is not None and bm_ticker in period_frame.columns:
        benchmark_returns = period_frame[bm_ticker].reindex(monthly_df.index)

    active_returns = active_returns.reindex(monthly_df.index)
    return has_active_annual, has_active_period, benchmark_returns, active_returns


def _chart_layout_for_tab(
    col_key: str,
    local_layout: _ModelTabLayout,
    model_layout: _ModelTabLayout | None,
) -> _ModelTabLayout | None:
    """Use the captured Model layout for spokes and the local layout for Model."""
    return local_layout if col_key == COL_KEY_MODEL else model_layout


def write_hub_sheet(
    wb: Any,
    sheet_name: str,
    col_key: str,
    tab_metrics: MetricsResult | None,
    result: BacktestResult,
    model: Model,
    styles: dict[str, Any],
    annual_inflation: dict[int, float] | None = None,
    bm_metrics: MetricsResult | None = None,
    hub_sheet_names: set[str] | None = None,
    coverage_gaps: "list[CoverageGap] | None" = None,
    model_layout: _ModelTabLayout | None = None,
    spoke_label_shift: int | None = None,
) -> _ModelTabLayout | None:
    """
    Write a hub tab (Model, Offensive, Defensive, or asset ticker).

    Layout:
      Heading 1: "Performance Summary"  (row 0)
      Summary table                     (rows 1-2/3)
      [blank row]
      Heading 1: "Annual Returns"
      Annual table
      [blank row]
      Heading 1: "Monthly Returns"
      Monthly long-format table
      Charts (right side, one blank column after the widest hub table)

    hub_sheet_names: the complete set of hub tab names being written in this
    workbook. Used to gate benchmark cross-sheet chart series on actual sheet
    existence, preventing xlsxwriter "Unknown worksheet reference" warnings.
    """
    ws = wb.add_worksheet(sheet_name)

    if tab_metrics is None:
        ws.write(0, 0, f"{sheet_name} - data not available", styles["default"])
        return None

    # 1. Performance Summary
    next_row = _write_summary_section(
        ws,
        sheet_name,
        tab_metrics,
        bm_metrics,
        model,
        styles,
        coverage_gaps=coverage_gaps,
        result=result,
    )

    # 2. Annual Returns table  (blank row separator, then heading inside writer)
    annual_start = next_row + 1  # +1 blank row
    annual_df = build_annual_hub_table(
        col_key,
        result,
        model,
        annual_inflation=annual_inflation,
        active_annual_returns=tab_metrics.active_annual_returns,
    )
    n_years = 0
    if annual_df is not None and not annual_df.empty:
        n_years = _write_annual_section(ws, annual_df, annual_start, styles)

    # 3. Monthly Returns table (blank row separator, then heading inside writer)
    monthly_start = annual_start + (n_years + 2 if n_years > 0 else 0) + 1
    monthly_hdr_row = monthly_start + 1
    if spoke_label_shift is None:
        spoke_label_shift = _spoke_label_shift(result)
    monthly_df, local_layout = _build_monthly_hub_layout(
        col_key,
        result,
        model,
        annual_start + 1,
        monthly_hdr_row,
        tab_metrics.active_period_returns,
        spoke_label_shift,
    )
    label_shift = local_layout.label_shift
    n_periods = 0
    if monthly_df is not None and not monthly_df.empty:
        # A spoke's first monthly data row maps to Model's first monthly data
        # row through the captured header-row offset.
        winner_formula = _compute_winner_formula(
            col_key,
            monthly_hdr_row,
            local_layout if col_key == COL_KEY_MODEL else model_layout,
        )

        n_periods = _write_monthly_section(
            ws, monthly_df, monthly_start, styles, winner_cf_formula=winner_formula
        )

    (
        has_active_annual,
        has_active_period,
        bm_period_returns,
        active_period_returns,
    ) = _hub_chart_return_inputs(result, model, tab_metrics, annual_df, monthly_df)

    # monthly_hdr_row is the table header row inside _write_monthly_section
    # 4. Charts (sourced from monthly table)
    chart_layout = _chart_layout_for_tab(col_key, local_layout, model_layout)
    _write_hub_charts_if_available(
        wb,
        ws,
        sheet_name,
        col_key,
        model,
        bm_metrics,
        hub_sheet_names,
        monthly_hdr_row,
        n_periods,
        annual_start + 1,
        n_years,
        has_active_annual,
        has_active_period,
        bm_period_returns,
        active_period_returns,
        styles,
        label_shift,
        chart_layout,
        spoke_label_shift,
        chart_layout.chart_col if chart_layout is not None else local_layout.chart_col,
    )

    # Column widths (covers summary, annual, and monthly columns); the Ticker
    # column widens past 14 only when joined multi-slot labels need it.
    _set_hub_column_widths(ws, label_shift, _monthly_ticker_width(monthly_df))
    return local_layout


def write_asset_sheet(
    wb: Any,
    ticker: str,
    result: BacktestResult,
    metrics: MetricsResult,
    model: Model,
    styles: dict[str, Any],
    hub_sheet_names: set[str] | None = None,
    model_layout: _ModelTabLayout | None = None,
    spoke_label_shift: int | None = None,
) -> None:
    """Write a hub tab for a single asset ticker."""
    tab_metrics = (metrics.asset_metrics or {}).get(ticker)
    bm_metrics = metrics.benchmark_metrics
    write_hub_sheet(
        wb,
        ticker,
        ticker,
        tab_metrics,
        result,
        model,
        styles,
        annual_inflation=metrics.annual_inflation,
        bm_metrics=bm_metrics,
        hub_sheet_names=hub_sheet_names,
        model_layout=model_layout,
        spoke_label_shift=spoke_label_shift,
    )


def write_read_me_sheet(
    wb: Any, styles: dict[str, Any], include_asset_tabs: bool
) -> None:
    """Write the workbook orientation tab with the active asset-tab policy."""
    ws = wb.add_worksheet(_SHEET_READ_ME)
    ws.write(0, 0, _SHEET_READ_ME, styles["heading1"])

    row_idx = 2
    asset_tabs_entry = (
        _READ_ME_ASSET_TABS_INCLUDED
        if include_asset_tabs
        else _READ_ME_ASSET_TABS_OMITTED
    )
    for heading, body in (*_READ_ME_CONTENT, asset_tabs_entry):
        ws.write(row_idx, 0, heading, styles["bold"])
        ws.write(row_idx + 1, 0, body, styles["read_me_body"])
        row_idx += 3

    ws.set_column(0, 0, 90)


def write_parameters_sheet(wb: Any, model: Model, styles: dict[str, Any]) -> None:
    """
    Write the Parameters tab.

    Plain key-value table with bold section headers.
    Sections: Model Identity, Simulation, Universe Compositions,
              LBP Settings, Decision Parameters, Reference Tickers.
    """
    ws = wb.add_worksheet(_SHEET_PARAMETERS)
    rows = build_parameters_table(model)

    ws.write(0, 0, "Parameter", styles["header"])
    ws.write(0, 1, "Value", styles["header"])

    for row_idx, (key, val, is_section) in enumerate(rows, start=1):
        if is_section:
            ws.write(row_idx, 0, key, styles["section"])
            ws.write(row_idx, 1, "", styles["section"])
        else:
            fmt = styles["alt_row"] if row_idx % 2 == 0 else styles["default"]
            ws.write(row_idx, 0, key, fmt)
            ws.write(row_idx, 1, val, fmt)

    ws.set_column(0, 0, 30)
    ws.set_column(1, 1, 60)


def _write_possession_score_cell(
    ws: Any, row: int, col: int, val: Any, score_style: Any
) -> None:
    """Write one Possession-table indicator score cell."""
    if val is None or (not isinstance(val, str) and pd.isna(val)):
        ws.write_blank(row, col, None, score_style)
    else:
        ws.write_number(row, col, float(val), score_style)


def _terminal_awaiting(result: BacktestResult, df: pd.DataFrame) -> set[str]:
    """Awaited tickers to mark on df's terminal row.

    Empty when there are no partial gaps, or when the displayed tail ends
    before the partial anchor (a Simulation-clipped tail must not put the
    marker on an earlier, complete row).
    """
    partial = [
        gap for gap in result.price_data.coverage_gaps if gap.gap_type == "partial"
    ]
    if not partial or df.index[-1].date() < max(gap.window_end for gap in partial):
        return set()
    return {gap.ticker for gap in partial}


def _score_cell_style(
    is_terminal_row: bool,
    ticker: str,
    awaiting: set[str],
    score_style: Any,
    warn_style: Any,
) -> Any:
    """Score style for one signal cell; warning fill on awaited terminal cells."""
    if is_terminal_row and ticker in awaiting:
        return warn_style
    return score_style


def _possession_score_cell_style(
    is_winner: bool,
    is_terminal_row: bool,
    ticker: str,
    awaiting: set[str],
    score_style: Any,
    warn_style: Any,
    winner_style: Any,
) -> Any:
    """Possession score style; winner identity takes warning precedence."""
    if is_winner:
        return winner_style
    return _score_cell_style(is_terminal_row, ticker, awaiting, score_style, warn_style)


def _write_possession_data_rows(
    ws: Any,
    df: pd.DataFrame,
    data_row: int,
    ticker_cols: list[str],
    ticker_start: int,
    poss_sig_idx: int,
    asset_sig_idx: int,
    is_rank: bool,
    awaiting: set[str],
    winners: pd.DataFrame | None,
    styles: dict[str, Any],
) -> None:
    """Write all Possession-table data rows."""
    score_style = styles["ratio"] if is_rank else styles["percent"]
    warn_style = styles["warn_ratio"] if is_rank else styles["warn_percent"]
    winner_style = styles["winner_ratio"] if is_rank else styles["winner_percent"]
    last_offset = len(df) - 1
    for row_offset, (dt, row) in enumerate(df.iterrows()):
        excel_row = data_row + row_offset

        # Date — write as real Excel date, display as yyyy-mm
        ws.write_datetime(
            excel_row,
            0,
            dt.to_pydatetime() if hasattr(dt, "to_pydatetime") else dt,
            styles["date_ym"],
        )

        # Indicator score columns
        for col_offset, ticker in enumerate(ticker_cols):
            col_idx = ticker_start + col_offset
            val = row.get(ticker)
            cell_style = _possession_score_cell_style(
                winners is not None and bool(winners.at[dt, ticker]),
                row_offset == last_offset,
                ticker,
                awaiting,
                score_style,
                warn_style,
                winner_style,
            )
            _write_possession_score_cell(ws, excel_row, col_idx, val, cell_style)

        # Possession Signal
        ps_val = row.get("Possession Signal", "")
        ws.write(excel_row, poss_sig_idx, ps_val if ps_val else "", styles["default"])

        # Asset Signal
        as_val = row.get("Asset Signal", "")
        ws.write(excel_row, asset_sig_idx, as_val if as_val else "", styles["default"])


def _apply_stance_cf(
    ws: Any,
    cell_range: str,
    first_cell: str,
    styles: dict[str, Any],
) -> None:
    """Colour offensive and defensive stance cells."""
    for stance, style_name in (
        ("offensive", "cf_off_bg"),
        ("defensive", "cf_def_bg"),
    ):
        ws.conditional_format(
            cell_range,
            {
                "type": "formula",
                "criteria": f'=${first_cell}="{stance}"',
                "format": styles[style_name],
            },
        )


def _write_possession_cf(
    ws: Any,
    n_rows: int,
    stance_col_idx: int,
    ticker_cols: list[str],
    ticker_start: int,
    ticker_end: int,
    data_row: int,
    last_row: int,
    has_lbp: bool,
    is_rank: bool,
    styles: dict[str, Any],
) -> None:
    """Apply Possession-table state and PERF sign conditional formatting."""
    if n_rows > 0:
        stance_col_letter = _xl_col(stance_col_idx)

        # 1. Possession Signal: orange = offensive, blue = defensive.
        stance_range = (
            f"{stance_col_letter}{data_row + 1}:{stance_col_letter}{last_row + 1}"
        )
        _apply_stance_cf(
            ws,
            stance_range,
            f"{stance_col_letter}{data_row + 1}",
            styles,
        )

        # 2. Sign CF on PERF indicator scores only. RANK values are always
        #    positive, and non-LBP sheets contain no numeric score values.
        if ticker_cols and has_lbp and not is_rank:
            score_range = (
                f"{_xl_col(ticker_start)}{data_row + 1}:"
                f"{_xl_col(ticker_end)}{last_row + 1}"
            )
            _apply_sign_cf(ws, score_range, styles)


def _resolve_possession_lbp_mode(
    result: BacktestResult, model: Model
) -> tuple[bool, bool]:
    """Return (has_lbp, is_rank) for Possession-sheet formatting."""
    return _resolve_universe_lbp_mode(result, model, Universe.POSSESSION)


def _resolve_universe_lbp_mode(
    result: BacktestResult,
    model: Model,
    universe: Universe,
) -> tuple[bool, bool]:
    """Return (has_lbp, is_rank) for one universe signal worksheet."""
    # Check for produced scores first: indicator_config() raises when a TAA
    # model has a taa_config but no resolvable LBP config, and Presentation
    # must not introduce that raise path. Scores exist only if a config
    # produced them, so indicator_config() is safe to call below.
    if result.indicator_data is None:
        return False, False
    scores = (result.indicator_data.by_universe or {}).get(universe.value)
    if scores is None or scores.empty:
        return False, False
    config = model.indicator_config(universe, "LBP")
    if config is None:
        return False, False
    return True, config.weighting == LBP_WEIGHTING_RANK


def _write_trade_headers(ws: Any, row: int, styles: dict[str, Any]) -> None:
    """Write the nine Model Trades columns."""
    for col, header in enumerate(_TRADES_HEADERS):
        ws.write(row, col, header, styles["header"])


def _trade_possession_style(trade: ModelTrade, styles: dict[str, Any]) -> Any:
    """Return the existing possession fill for one trade row."""
    if trade.possession == "offensive":
        return styles["cf_off_bg"]
    if trade.possession == "defensive":
        return styles["cf_def_bg"]
    return styles["default"]


def _format_holding_cell(
    assets: tuple[str, ...], weights: tuple[float, ...]
) -> tuple[str, bool]:
    """Format contract-provided holdings for a Trades worksheet cell."""
    if len(assets) <= 1:
        return (assets[0] if assets else ""), False
    lines = [
        f"{weight:.2%} {asset}" for asset, weight in zip(assets, weights, strict=True)
    ]
    return "\n".join(lines), True


def _write_trade_row(
    ws: Any,
    row: int,
    trade: ModelTrade,
    styles: dict[str, Any],
    open_end: bool = False,
) -> None:
    """Write one precomputed ModelTrade row."""
    ws.write_number(row, 0, trade.number, styles["integer"])
    ws.write_datetime(
        row, 1, pd.Timestamp(trade.start_date).to_pydatetime(), styles["date_fmt"]
    )
    if open_end:
        ws.write_string(row, 2, "open", styles["default"])
    else:
        ws.write_datetime(
            row, 2, pd.Timestamp(trade.end_date).to_pydatetime(), styles["date_fmt"]
        )
    ws.write_number(row, 3, trade.duration, styles["integer"])
    ws.write(
        row,
        4,
        trade.possession,
        _trade_possession_style(trade, styles),
    )
    asset_text, is_multi_line = _format_holding_cell(trade.assets, trade.weights)
    asset_style = styles["holding_wrapped"] if is_multi_line else styles["default"]
    ws.write_string(row, 5, asset_text, asset_style)
    if is_multi_line:
        ws.set_row(row, 15 * len(trade.assets))
    _write_num_or_blank(ws, row, 6, trade.model_return, styles["percent"])
    _write_num_or_blank(ws, row, 7, trade.benchmark_return, styles["percent"])
    _write_num_or_blank(ws, row, 8, trade.excess_return, styles["percent"])


def _write_trade_log(
    ws: Any,
    trades: list[ModelTrade],
    styles: dict[str, Any],
) -> int:
    """Write all holding episodes and return the next section's start row."""
    if not trades:
        return _TRADES_LOG_TITLE_ROW

    open_trade = next(
        (trade for trade in trades if trade.is_open and trade.is_partial), None
    )
    ws.write(_TRADES_LOG_TITLE_ROW, 0, "Trade Log", styles["heading2"])
    _write_trade_headers(ws, _TRADES_LOG_HDR_ROW, styles)
    for offset, trade in enumerate(trades, start=1):
        _write_trade_row(
            ws,
            _TRADES_LOG_HDR_ROW + offset,
            trade,
            styles,
            open_end=trade.is_open and trade.is_partial,
        )

    last_row = _TRADES_LOG_HDR_ROW + len(trades)
    _add_table(
        ws,
        _TRADES_LOG_HDR_ROW,
        0,
        last_row,
        len(_TRADES_HEADERS) - 1,
        _TRADES_HEADERS,
        name="tbl_trades",
    )
    # Sign-CF the three return columns (G:I) over the data rows only. The start
    # row is derived from the header-row constant, not hardcoded, so it tracks any
    # layout change (Excel is 1-based: first data row = _TRADES_LOG_HDR_ROW + 2).
    _apply_sign_cf(ws, f"G{_TRADES_LOG_HDR_ROW + 2}:I{last_row + 1}", styles)
    if open_trade is None:
        return last_row + 2

    note = f"partial - includes returns through {open_trade.as_of}"
    ws.write(last_row + 1, 0, note, styles["default"])
    return last_row + 3


def _signal_context_heading(
    table: SignalContextTable, signal: CurrentModelSignal
) -> str:
    """Compose a context heading from precomputed contract fields."""
    if table.breadth_count is None or table.breadth_threshold is None:
        return table.title
    return (
        f"{table.title} ({table.breadth_count} positive, threshold "
        f"{table.breadth_threshold} -> {signal.stance})"
    )


def _write_signal_context(
    ws: Any,
    row: int,
    table: SignalContextTable,
    signal: CurrentModelSignal,
    styles: dict[str, Any],
) -> int:
    """Write one terminal score context table and return the next row."""
    ws.write(row, 0, _signal_context_heading(table, signal), styles["heading2"])
    ws.write(row + 1, 0, "Asset", styles["header"])
    ws.write(row + 1, 1, "Score", styles["header"])
    score_style = (
        styles["ratio"] if table.weighting == LBP_WEIGHTING_RANK else styles["percent"]
    )
    selected_score_style = (
        styles["good_ratio"]
        if table.weighting == LBP_WEIGHTING_RANK
        else styles["good_percent"]
    )
    for offset, score_row in enumerate(table.rows, start=2):
        data_row = row + offset
        ticker_style = (
            styles["cf_winner"] if score_row.is_selected else styles["default"]
        )
        value_style = selected_score_style if score_row.is_selected else score_style
        ws.write_string(data_row, 0, score_row.ticker, ticker_style)
        ws.write_number(data_row, 1, score_row.score, value_style)

    if table.rows and table.weighting != LBP_WEIGHTING_RANK:
        first_row = row + 3
        last_row = row + 2 + len(table.rows)
        _apply_sign_cf(ws, f"B{first_row}:B{last_row}", styles)
    return row + len(table.rows) + 3


def _write_current_model_signal(
    ws: Any,
    row: int,
    signal: CurrentModelSignal | None,
    styles: dict[str, Any],
) -> None:
    """Write the terminal DecisionData signal and its score context."""
    if signal is None:
        ws.write(row, 0, "Current Model Signal - unavailable", styles["heading1"])
        return

    ws.write(
        row,
        0,
        f"Current Model Signal - as of {signal.signal_date}",
        styles["heading1"],
    )
    if signal.awaiting:
        awaited = ", ".join(signal.awaiting)
        next_text = f"Next: {signal.stance} - PARTIAL DATA (awaiting: {awaited})"
        ws.write(row + 1, 0, next_text, styles["bad_bold"])
        next_row = row + 3
    elif len(signal.selected_assets) > 1:
        ws.write(row + 1, 0, f"Next: {signal.stance} -", styles["bold"])
        holdings_text, _ = _format_holding_cell(
            signal.selected_assets, signal.selected_weights
        )
        for offset, line in enumerate(holdings_text.splitlines(), start=2):
            ws.write(row + offset, 0, line, styles["bold"])
        # +3 keeps the one-blank-row separator before the first context
        # table that every other branch leaves.
        next_row = row + 3 + len(signal.selected_assets)
    else:
        selected = (
            signal.selected_assets[0] if signal.selected_assets else "no eligible asset"
        )
        next_text = f"Next: {signal.stance} - {selected}"
        ws.write(row + 1, 0, next_text, styles["bold"])
        next_row = row + 3
    for table in signal.context_tables:
        next_row = _write_signal_context(ws, next_row, table, signal, styles) + 1


def write_trades_sheet(
    wb: Any,
    metrics: MetricsResult,
    model: Model,
    styles: dict[str, Any],
) -> None:
    """Render the precomputed TAA-only Model Trades report."""
    report = metrics.trades_report
    if report is None:
        return

    ws = wb.add_worksheet(_SHEET_TRADES)
    ws.write(
        _TRADES_TITLE_ROW, 0, f"{_model_display(model)} Trades", styles["heading1"]
    )
    next_row = _write_trade_log(ws, report.trades, styles)
    _write_current_model_signal(ws, next_row, report.current_signal, styles)

    ws.set_column(0, 0, 12)
    ws.set_column(1, 2, 14)
    ws.set_column(3, 3, 10)
    ws.set_column(4, 5, 14)
    ws.set_column(6, 8, 18)
    ws.freeze_panes(_TRADES_LOG_HDR_ROW + 1, 0)


def write_possession_signals_sheet(
    wb: Any, result: BacktestResult, model: Model, styles: dict[str, Any]
) -> int:
    """
    Write the Possession Signals tab.

    Layout (0-based rows):
      Row 0: "Possession Signals" heading1
      Row 1: table header
      Row 2: T₀ pre-period row (last warmup period — indicators + signal, no hold)
      Row 3+: T₁ onward, one row per live period

    Columns: Date | <LBP scores...> | Possession Signal | Asset Signal

    Named table: tbl_possession_signals.

    Conditional formatting:
      - Possession Signal column: orange bg = offensive, blue bg = defensive.
      - PERF indicator score columns: green/red sign CF; RANK has no sign CF.
      - Winning possession determinants receive the selected-gold highlight.

    Returns
    -------
    int
        0-based row index of the first data row (_SIGNALS_DATA_ROW = 2).
    """
    ws = wb.add_worksheet(_SHEET_POSSESSION_SIGNALS)

    df = build_possession_table(result, model)
    if df is None or df.empty:
        ws.write(0, 0, "Possession Signals data not available.", styles["default"])
        return _SIGNALS_DATA_ROW

    ticker_cols = _possession_ticker_order(model)
    # Only keep tickers that are actually present in df
    ticker_cols = [t for t in ticker_cols if t in df.columns]

    headers = ["Date"] + ticker_cols + ["Possession Signal", "Asset Signal"]
    n_cols = len(headers)
    n_rows = len(df)
    hdr_row = _SIGNALS_HDR_ROW
    data_row = _SIGNALS_DATA_ROW
    last_row = data_row + n_rows - 1  # 0-based, inclusive

    # Identify column indices for CF
    ticker_start = 1
    ticker_end = ticker_start + len(ticker_cols) - 1  # inclusive
    poss_sig_idx = headers.index("Possession Signal")
    asset_sig_idx = headers.index("Asset Signal")

    has_lbp, is_rank = _resolve_possession_lbp_mode(result, model)
    awaiting = _terminal_awaiting(result, df)
    raw_winners = result.signal_data.possession_winners
    winners = (
        raw_winners.reindex(
            index=df.index,
            columns=ticker_cols,
            fill_value=False,
        )
        .fillna(False)
        .astype(bool)
        if raw_winners is not None
        else None
    )

    # --- Heading ---
    ws.write(_SIGNALS_TITLE_ROW, 0, "Possession Signals", styles["heading1"])

    # --- Header row ---
    for col_idx, col_name in enumerate(headers):
        ws.write(hdr_row, col_idx, col_name, styles["header"])

    # --- Data rows ---
    _write_possession_data_rows(
        ws,
        df,
        data_row,
        ticker_cols,
        ticker_start,
        poss_sig_idx,
        asset_sig_idx,
        is_rank,
        awaiting,
        winners,
        styles,
    )

    # --- Named table ---
    _add_table(
        ws,
        hdr_row,
        0,
        last_row,
        n_cols - 1,
        headers,
        name="tbl_possession_signals",
    )

    # --- Column widths ---
    ws.set_column(0, 0, 12)  # Date
    for col_idx in range(ticker_start, ticker_start + len(ticker_cols)):
        ws.set_column(col_idx, col_idx, 10)
    ws.set_column(poss_sig_idx, poss_sig_idx, 18)  # Possession Signal
    ws.set_column(  # Asset Signal; widens past 14 only for joined labels
        asset_sig_idx, asset_sig_idx, _label_column_width(df["Asset Signal"])
    )

    # --- Conditional formatting ---
    _write_possession_cf(
        ws,
        n_rows,
        poss_sig_idx,
        ticker_cols,
        ticker_start,
        ticker_end,
        data_row,
        last_row,
        has_lbp,
        is_rank,
        styles,
    )

    logger.debug(
        "write_possession_signals_sheet: %d rows written, %d ticker columns, "
        "data_start_row=%d",
        n_rows,
        len(ticker_cols),
        _SIGNALS_DATA_ROW,
    )

    return _SIGNALS_DATA_ROW


def _role_signal_columns(
    model: Model,
    universe: Universe,
    df: pd.DataFrame,
) -> tuple[list[str], list[str]]:
    ticker_cols = [
        ticker for ticker in _role_ticker_order(model, universe) if ticker in df.columns
    ]
    return ticker_cols, _role_signal_col_names(_role_slot_count(model, universe))


def _write_role_signal_rows(
    ws: Any,
    df: pd.DataFrame,
    ticker_cols: list[str],
    signal_cols: list[str],
    score_style: Any,
    warn_style: Any,
    awaiting: set[str],
    styles: dict[str, Any],
) -> None:
    """Write shared Date, score, and asset-pick rows for a role signal tab."""
    last_offset = len(df) - 1
    for offset, (dt, row) in enumerate(df.iterrows()):
        excel_row = _SIGNALS_DATA_ROW + offset
        ws.write_datetime(
            excel_row,
            0,
            dt.to_pydatetime() if hasattr(dt, "to_pydatetime") else dt,
            styles["date_ym"],
        )
        for column, ticker in enumerate(ticker_cols, start=1):
            cell_style = _score_cell_style(
                offset == last_offset, ticker, awaiting, score_style, warn_style
            )
            _write_possession_score_cell(
                ws, excel_row, column, row.get(ticker), cell_style
            )
        for column, signal_col in enumerate(signal_cols, start=1 + len(ticker_cols)):
            value = row.get(signal_col, "")
            ws.write_string(
                excel_row,
                column,
                value if isinstance(value, str) else "",
                styles["default"],
            )


def _format_role_signal_sheet(
    ws: Any,
    ticker_cols: list[str],
    signal_cols: list[str],
    last_row: int,
    has_sign_cf: bool,
    styles: dict[str, Any],
) -> None:
    """Set role signal widths and score conditional formatting."""
    ws.set_column(0, 0, 12)
    if ticker_cols:
        ws.set_column(1, len(ticker_cols), 10)
    if signal_cols:
        ws.set_column(1 + len(ticker_cols), len(ticker_cols) + len(signal_cols), 14)
    if ticker_cols and has_sign_cf:
        _apply_sign_cf(
            ws,
            f"B{_SIGNALS_DATA_ROW + 1}:{_xl_col(len(ticker_cols))}{last_row + 1}",
            styles,
        )

    signal_col_letters = [
        _xl_col(1 + len(ticker_cols) + offset) for offset in range(len(signal_cols))
    ]
    first_data_row = _SIGNALS_DATA_ROW + 1
    for ticker_col, ticker in enumerate(ticker_cols, start=1):
        escaped_ticker = ticker.replace('"', '""')
        comparisons = [
            f'${signal_col}{first_data_row}="{escaped_ticker}"'
            for signal_col in signal_col_letters
        ]
        formula = (
            f"={comparisons[0]}"
            if len(comparisons) == 1
            else f"=OR({','.join(comparisons)})"
        )
        ticker_col_letter = _xl_col(ticker_col)
        ws.conditional_format(
            f"{ticker_col_letter}{first_data_row}:{ticker_col_letter}{last_row + 1}",
            {
                "type": "formula",
                "criteria": formula,
                "format": styles["cf_winner"],
            },
        )


def write_role_signals_sheet(
    wb: Any,
    result: BacktestResult,
    model: Model,
    universe: Universe,
    styles: dict[str, Any],
) -> int:
    """Write an Offensive Signals or Defensive Signals audit worksheet."""
    sheet_config = _ROLE_SIGNAL_SHEETS.get(universe)
    if sheet_config is None:
        raise ValueError(
            "role signal worksheets require an offensive or defensive universe"
        )
    sheet_name, table_name = sheet_config
    ws = wb.add_worksheet(sheet_name)
    df = build_role_signals_table(result, model, universe)
    if df is None or df.empty:
        ws.write(0, 0, f"{sheet_name} data not available.", styles["default"])
        return _SIGNALS_DATA_ROW

    ticker_cols, signal_cols = _role_signal_columns(model, universe, df)
    headers = ["Date", *ticker_cols, *signal_cols]
    n_rows = len(df)
    last_row = _SIGNALS_DATA_ROW + n_rows - 1
    has_lbp, is_rank = _resolve_universe_lbp_mode(result, model, universe)
    score_style = styles["ratio"] if is_rank else styles["percent"]
    warn_style = styles["warn_ratio"] if is_rank else styles["warn_percent"]
    awaiting = _terminal_awaiting(result, df)

    ws.write(_SIGNALS_TITLE_ROW, 0, sheet_name, styles["heading1"])
    for column, header in enumerate(headers):
        ws.write(_SIGNALS_HDR_ROW, column, header, styles["header"])
    _write_role_signal_rows(
        ws, df, ticker_cols, signal_cols, score_style, warn_style, awaiting, styles
    )

    _add_table(
        ws,
        _SIGNALS_HDR_ROW,
        0,
        last_row,
        len(headers) - 1,
        headers,
        name=table_name,
    )
    _format_role_signal_sheet(
        ws, ticker_cols, signal_cols, last_row, has_lbp and not is_rank, styles
    )
    return _SIGNALS_DATA_ROW


def _write_metric_cell(
    ws: Any,
    row: int,
    col: int,
    metric_name: str,
    val: Any,
    styles: dict[str, Any],
) -> None:
    """Write one tbl_metrics value cell with type-appropriate formatting."""
    if val in ("N/A", "", None):
        ws.write(row, col, val if val is not None else "", styles["default"])
    elif not isinstance(val, (int, float)):
        ws.write(row, col, str(val), styles["default"])
    elif not math.isfinite(float(val)):
        ws.write_blank(row, col, None, styles["default"])
    elif metric_name in _METRIC_CURRENCY_METRICS:
        ws.write_number(row, col, val, styles["currency"])
    elif metric_name in _METRIC_YEAR_METRICS:
        ws.write_number(row, col, int(val), styles["integer"])
    elif metric_name in _METRIC_INTEGER_METRICS:
        ws.write_number(row, col, int(val), styles["integer"])
    elif metric_name in _METRIC_PCT_METRICS:
        neutral = metric_name in _METRIC_NEUTRAL_PCT_METRICS
        _write_pct(ws, row, col, val, *_pct_style_args(styles, neutral))
    else:
        ws.write_number(row, col, val, styles["ratio"])


def _write_metrics_left_table(
    ws: Any, df: pd.DataFrame, model: Model, styles: dict[str, Any]
) -> None:
    """Write the Metric / model / benchmark table on the Metrics sheet."""
    n = len(df)
    headers = _safe_table_columns(
        ["Metric", _model_display(model), _benchmark_display(model)]
    )

    for col_idx, col_name in enumerate(headers):
        ws.write(0, col_idx, col_name, styles["header"])

    for row_idx in range(n):
        excel_row = row_idx + 1
        metric_name = df.iloc[row_idx]["Metric"]
        strat_val = df.iloc[row_idx]["Strategy"]
        bm_val = df.iloc[row_idx]["Benchmark"]

        if metric_name in _METRIC_SECTION_MARKERS:
            ws.write(excel_row, 0, metric_name, styles["heading2"])
            ws.write_blank(excel_row, 1, None, styles["default"])
            ws.write_blank(excel_row, 2, None, styles["default"])
            continue

        if not metric_name:
            ws.write_blank(excel_row, 0, None, styles["default"])
            ws.write_blank(excel_row, 1, None, styles["default"])
            ws.write_blank(excel_row, 2, None, styles["default"])
            continue

        ws.write(excel_row, 0, metric_name, styles["default"])
        for col_idx, val in ((1, strat_val), (2, bm_val)):
            _write_metric_cell(ws, excel_row, col_idx, metric_name, val, styles)

    _add_table(ws, 0, 0, n, 2, headers, name="tbl_metrics")
    ws.set_column(0, 0, 36)
    ws.set_column(1, 1, 22)
    ws.set_column(2, 2, 22)


def write_metrics_sheet(
    wb: Any,
    metrics: MetricsResult,
    model: Model,
    result: BacktestResult,
    styles: dict[str, Any],
) -> None:
    """
    Write the Metrics sheet.

    Left side  (cols A–C): Full Metric / Strategy / Benchmark table.  Named table: tbl_metrics.
    Right side (cols E-K): Universe / Asset allocation summary table. Named table: tbl_allocation.

    The two tables are top-aligned (both start at row 0). A blank gap column (D)
    separates them visually.
    """
    ws = wb.add_worksheet(_SHEET_METRICS)
    df = build_metrics_table(metrics, model)

    # ---------------------------------------------------------------------------
    # Left table - Metric / model / benchmark
    # ---------------------------------------------------------------------------
    _write_metrics_left_table(ws, df, model, styles)

    # ---------------------------------------------------------------------------
    # Right table - Universe / Asset allocation summary (starts at col 4 = "E")
    # ---------------------------------------------------------------------------
    _write_allocation_table(wb, ws, metrics, model, styles)


def _write_alloc_cell(
    ws: Any,
    row: int,
    col: int,
    col_name: str,
    val: Any,
    styles: dict[str, Any],
) -> None:
    """Write one tbl_allocation data cell with type-appropriate formatting."""
    if val == "" or val is None:
        ws.write_blank(row, col, None, styles["default"])
    elif col_name == "Universe" and val in _ALLOC_UNIVERSE_STYLES:
        ws.write(row, col, str(val), styles[_ALLOC_UNIVERSE_STYLES[val]])
    elif col_name in _ALLOC_PCT_COLS and isinstance(val, (int, float)):
        _write_pct(
            ws, row, col, val, styles["percent"], styles["pct_pos"], styles["pct_neg"]
        )
    elif col_name in _ALLOC_INT_COLS and isinstance(val, (int, float)):
        ws.write_number(row, col, int(val), styles["integer"])
    elif isinstance(val, (int, float)):
        ws.write_number(row, col, val, styles["ratio"])
    else:
        ws.write(row, col, str(val), styles["default"])


def _write_alloc_rows(
    ws: Any,
    alloc_df: pd.DataFrame,
    start_col: int,
    cols: list[str],
    styles: dict[str, Any],
) -> None:
    """Write the section, separator, and data rows for tbl_allocation.

    Section markers and the blank separator sit in the first (Universe) column;
    a data row always carries a Universe label.
    """
    for row_idx in range(len(alloc_df)):
        excel_row = row_idx + 1
        first_val = alloc_df.iloc[row_idx][cols[0]]

        if first_val in _ALLOC_SECTION_MARKERS:
            # Section marker: write in heading2 style, blank remaining columns
            ws.write(excel_row, start_col, first_val, styles["heading2"])
            for ci in range(1, len(cols)):
                ws.write_blank(excel_row, start_col + ci, None, styles["heading2"])
            continue

        if not first_val:
            # Blank separator row
            for ci in range(len(cols)):
                ws.write_blank(excel_row, start_col + ci, None, styles["default"])
            continue

        # Data row
        for ci, col_name in enumerate(cols):
            val = alloc_df.iloc[row_idx][col_name]
            _write_alloc_cell(ws, excel_row, start_col + ci, col_name, val, styles)


def _alloc_row_counts(alloc_df: pd.DataFrame) -> tuple[int, int]:
    """Return the asset-row and universe-row counts for debug logging.

    A universe row has a blank Asset cell; an asset row names its ticker.
    """
    data_rows = alloc_df[
        ~alloc_df["Universe"].isin(_ALLOC_SECTION_MARKERS)
        & (alloc_df["Universe"] != "")
    ]
    n_universe = int((data_rows["Asset"] == "").sum())
    return len(data_rows) - n_universe, n_universe


def _write_allocation_table(
    wb: Any,
    ws: Any,
    metrics: MetricsResult,
    model: Model,
    styles: dict[str, Any],
) -> None:
    """
    Write the tbl_allocation table to the right of tbl_metrics on the Metrics sheet.

    Layout: starts at row 0, col 4 (Excel column E), with col 3 (D) as a gap.
    Columns: Universe | Asset | Periods Held | % of Periods | Avg Return | Avg Gain | Avg Loss

    Section marker rows ("-- Universes --", "-- Assets --") use heading2 style,
    spanning all 7 columns (merged visually via blank cells in same style).
    Blank separator rows between sections use default style. Universe cells
    carry the Offensive / Defensive highlight (alloc_off / alloc_def styles).
    """
    _ALLOC_START_COL = 4  # col E (0-based)

    alloc_df = build_allocation_table(metrics, model)
    na = len(alloc_df)

    # Header row
    for ci, col_name in enumerate(_ALLOC_COLS):
        ws.write(0, _ALLOC_START_COL + ci, col_name, styles["header"])

    _write_alloc_rows(ws, alloc_df, _ALLOC_START_COL, _ALLOC_COLS, styles)

    # xlsxwriter tables need at least one data row — pad when empty. ASSET
    # (single buy-and-hold) models have no allocation breakdown, so alloc_df is
    # empty; without the pad add_table() warns "Must have at least one data row".
    _add_table(
        ws,
        0,
        _ALLOC_START_COL,
        max(na, 1),
        _ALLOC_START_COL + len(_ALLOC_COLS) - 1,
        _ALLOC_COLS,
        name="tbl_allocation",
    )

    # Column widths for allocation table
    ws.set_column(_ALLOC_START_COL + 0, _ALLOC_START_COL + 0, 12)  # Universe
    ws.set_column(_ALLOC_START_COL + 1, _ALLOC_START_COL + 1, 14)  # Asset
    ws.set_column(_ALLOC_START_COL + 2, _ALLOC_START_COL + 2, 14)  # Periods Held
    ws.set_column(_ALLOC_START_COL + 3, _ALLOC_START_COL + 3, 14)  # % of Periods
    ws.set_column(_ALLOC_START_COL + 4, _ALLOC_START_COL + 4, 12)  # Avg Return
    ws.set_column(_ALLOC_START_COL + 5, _ALLOC_START_COL + 5, 12)  # Avg Gain
    ws.set_column(_ALLOC_START_COL + 6, _ALLOC_START_COL + 6, 12)  # Avg Loss

    n_assets, n_universe = _alloc_row_counts(alloc_df)
    logger.debug(
        "_write_allocation_table: %d rows written (%d assets, %d universe rows)",
        na,
        n_assets,
        n_universe,
    )


def _write_batch_cell(
    ws: Any,
    row: int,
    col: int,
    col_name: str,
    val: Any,
    failed: bool,
    styles: dict[str, Any],
) -> None:
    """Write one batch-summary cell with type-appropriate formatting."""
    if _is_blank_value(val):
        ws.write_blank(row, col, None, styles["default"])
    elif col_name == "Notes":
        ws.write_string(row, col, str(val), styles["default"])
    elif col_name in _BATCH_PCT_COLS:
        neutral = col_name in _BATCH_NEUTRAL_PCT_COLS
        _write_pct(ws, row, col, val, *_pct_style_args(styles, neutral))
    elif col_name in _BATCH_CURR_COLS:
        ws.write_number(row, col, val, styles["currency"])
    elif col_name in _BATCH_RATIO_COLS:
        ws.write_number(row, col, val, styles["ratio"])
    elif col_name in _BATCH_INT_COLS:
        ws.write_number(row, col, int(val), styles["integer"])
    elif col_name in ("Start Date", "End Date") and not failed and "*" in str(val):
        # Asterisk-decorated effective date — the run's data window
        # fell short of the requested model window.
        ws.write(row, col, str(val), styles["exception_date"])
    else:
        ws.write(row, col, str(val), styles["default"])


def _write_score_cell(
    ws: Any, row: int, col: int, record: RunSummaryRecord, styles: dict[str, Any]
) -> None:
    """Write a guarded live Score formula, or a blank for a failed row."""
    if record.failed:
        ws.write_blank(row, col, None, styles["center"])
        return
    # This-row references MUST use the longhand [[#This Row],[COL]] form, not
    # the [@COL] shorthand. xlsxwriter writes the formula string verbatim into
    # the file's <f> node; [@COL] is Excel's formula-bar display shorthand, not
    # its stored form, so Excel's file loader cannot bind it and renders #REF!.
    # Whole-column refs are identical in both forms. Do not "simplify" these
    # back to [@CAGR]/[@[Sortino Ratio]]/[@UPI].
    formula = (
        "=IF(COUNT([[#This Row],[CAGR]],"
        "[[#This Row],[Sortino Ratio]],"
        "[[#This Row],[UPI]])=3,"
        "SUM(RANK([[#This Row],[CAGR]],[CAGR]),"
        "RANK([[#This Row],[Sortino Ratio]],[Sortino Ratio]),"
        'RANK([[#This Row],[UPI]],[UPI])),"")'
    )
    cached_score: float | str = record.score if record.score is not None else ""
    ws.write_formula(row, col, formula, styles["center"], cached_score)


def _order_batch_records(records: list[RunSummaryRecord]) -> list[RunSummaryRecord]:
    """Return a stable order with unrankable rows first and low Scores last."""
    return sorted(
        records,
        key=lambda record: (
            record.score is not None,
            -record.score if record.score is not None else 0.0,
        ),
    )


def _write_batch_cf(
    ws: Any,
    records: list[RunSummaryRecord],
    hdr_row: int,
    styles: dict[str, Any],
) -> None:
    """Apply live conditional formatting to populated batch-summary rows."""
    if records:
        first_data = hdr_row + 2  # 1-based first data row
        last_data = hdr_row + 1 + len(records)  # 1-based last data row
        for col_name, high_is_good in _BATCH_CF_DIRECTIONS.items():
            col_letter = _xl_col(_BATCH_SUMMARY_COLS.index(col_name))
            cell_range = f"{col_letter}{first_data}:{col_letter}{last_data}"
            _apply_batch_3color_scale(ws, cell_range, high_is_good)

        status_letter = _xl_col(_BATCH_SUMMARY_COLS.index("Status"))
        status_range = f"{status_letter}{first_data}:{status_letter}{last_data}"
        ws.conditional_format(
            status_range,
            {
                "type": "formula",
                "criteria": f'=${status_letter}{first_data}="benchmark"',
                "format": styles["cf_neutral"],
            },
        )

        ws.conditional_format(
            status_range,
            {
                "type": "formula",
                "criteria": f'=${status_letter}{first_data}="excluded"',
                "format": styles["cf_bad"],
            },
        )


def write_batch_summary(
    records: list[RunSummaryRecord],
    batch_run_id: str,
    output_dir: Path | str = Path("output"),
) -> Path:
    """
    Write the consolidated batch summary workbook — one worksheet ("Summary"),
    one Excel Table, one row per RunSummaryRecord.

    Record-backed cells come directly from RunSummaryRecord fields. Score is an
    upstream Analytics value rendered as a live formula evaluated by Excel on
    open; Presentation performs no cross-run arithmetic. Scores must have been
    computed over exactly this record population.

    Failed runs get their identity columns (Model / Strategy / Status /
    Data Source / Variant), retained Notes, and the error message in the Start
    Date column; all metric cells stay blank so they do not pollute the column
    colour scales.

    File name: {batch_run_id}_Summary.xlsx — batch_run_id is the id generated
    at the top of Orchestrator.run_batch(), so the summary file's timestamp
    matches the batch's log output exactly.

    Returns the path of the written workbook.
    """
    import xlsxwriter

    ordered = _order_batch_records(records)

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"{batch_run_id}_Summary.xlsx"

    logger.info("write_batch_summary() -> %s", path)

    wb = xlsxwriter.Workbook(str(path))
    wb.set_properties({"title": batch_run_id})
    styles = _make_styles(wb)
    ws = wb.add_worksheet("Summary")

    hdr_row = 0
    for col_idx, col_name in enumerate(_BATCH_SUMMARY_COLS):
        ws.write(hdr_row, col_idx, col_name, styles["header"])

    for row_offset, r in enumerate(ordered):
        excel_row = hdr_row + 1 + row_offset

        if r.failed:
            values: dict[str, object] = {
                "Model": r.model_name,
                "Strategy": r.strategy,
                "Status": r.status,
                "Data Source": r.data_source,
                "Variant": r.variant,
                "Start Date": f"ERROR: {r.error_msg}",
                "Notes": r.notes,
            }
        else:
            values = {
                "Model": r.model_name,
                "Strategy": r.strategy,
                "Status": r.status,
                "Data Source": r.data_source,
                "Variant": r.variant,
                "Start Date": r.start_date,
                "End Date": r.end_date,
                "Initial Balance": r.start_balance,
                "Final Balance": r.end_balance,
                "CAGR": r.cagr,
                "Stdev": r.stdev,
                "Trades": r.trade_count,
                "Turnover": r.annualized_turnover,
                "Best Year": r.best_year,
                "Worst Year": r.worst_year,
                "Max. Drawdown": r.max_drawdown,
                "Sharpe Ratio": r.sharpe,
                "Sortino Ratio": r.sortino,
                "US Mkt Correlation": r.market_corr,
                "Ulcer Index": r.ulcer_index,
                "UPI": r.upi,
                "Real End Balance": r.real_end_balance,
                "Real CAGR": r.real_cagr,
                "Notes": r.notes,
            }

        for col_idx, col_name in enumerate(_BATCH_SUMMARY_COLS):
            if col_name == "Score":
                _write_score_cell(ws, excel_row, col_idx, r, styles)
                continue
            val = values.get(col_name)
            _write_batch_cell(
                ws,
                excel_row,
                col_idx,
                col_name,
                val,
                r.failed,
                styles,
            )

    # xlsxwriter tables need at least one data row — pad when records is empty.
    last_row = hdr_row + max(len(ordered), 1)
    _add_table(
        ws,
        hdr_row,
        0,
        last_row,
        len(_BATCH_SUMMARY_COLS) - 1,
        _BATCH_SUMMARY_COLS,
        name="tbl_batch_summary",
    )

    _write_batch_cf(ws, ordered, hdr_row, styles)

    ws.set_column(0, 0, 24)  # Model
    ws.set_column(1, 2, 12)  # Strategy, Status
    ws.set_column(3, 3, 8)  # Score
    ws.set_column(4, 4, 20)  # Variant
    ws.set_column(5, 6, 12)  # Start Date, End Date
    ws.set_column(7, 12, 14)  # Initial Balance .. UPI
    ws.set_column(13, 13, 12)  # Data Source
    ws.set_column(14, 23, 14)  # Stdev .. Real CAGR
    ws.set_column(24, 24, 60)  # Notes

    wb.close()
    logger.info("[batch] Summary Excel written -> %s", path)
    return path
