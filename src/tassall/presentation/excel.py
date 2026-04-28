"""
excel.py — Presentation layer Excel output (xlsxwriter implementation).

Hub-and-spoke layout:
  Model | Parameters | Metrics | Possession | Offensive | Defensive | [asset tabs]

Each hub tab has three zones:
  - Performance Summary table (top, row 0), preceded by a Heading 1 title
  - Annual Returns table + Monthly Returns table (long format, one row per period)
  - 4 stacked line charts: Cumulative Return, Compound Return, Balance, Drawdown

Zero computation — all values come directly from BacktestResult or MetricsResult.
Exception: resampling period_returns to annual for the Annual table is pure
presentational grouping (acceptable in Presentation layer); no business logic.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pandas as pd

from tassall.contracts import (
    COL_KEY_DEFENSIVE,
    COL_KEY_MODEL,
    COL_KEY_OFFENSIVE,
    BacktestResult,
    MetricsResult,
    Model,
)

logger = logging.getLogger("tassall.presentation")

# Sheets
_SHEET_MODEL     = "Model"
_SHEET_OFFENSIVE = "Offensive"
_SHEET_DEFENSIVE = "Defensive"

# ---------------------------------------------------------------------------
# Colour palette (hex)
# ---------------------------------------------------------------------------
_CLR_HEADER_BG    = "#D9D9D9"
_CLR_OFFENSIVE_BG = "#FFE5CC"
_CLR_OFFENSIVE_BD = "#FFB399"
_CLR_DEFENSIVE_BG = "#CCEBFF"
_CLR_DEFENSIVE_BD = "#99CCFF"
_CLR_RED_TEXT     = "#9C0006"
_CLR_GREEN_TEXT   = "#006100"
_CLR_SECTION_TEXT = "#FFFFFF"
_CLR_SECTION_BG   = "#404040"

# xlsxwriter table style
_TABLE_STYLE = "Table Style Medium 6"

# ---------------------------------------------------------------------------
# Hub tab layout constants (0-based row/col)
# ---------------------------------------------------------------------------
_SUMMARY_TITLE_ROW  = 0   # "Performance Summary" heading row
_SUMMARY_HDR_ROW    = 1   # Table header row
_ANNUAL_TABLE_COLS  = 5   # Year + Return + Cumulative Return + Compound Return + Balance
_MONTHLY_TABLE_COLS = 6   # Date + Return + Cumulative Return + Compound Return + Balance + Drawdown
_CHART_START_COL    = 7   # = _ANNUAL_TABLE_COLS + 2

# Chart sizing / positioning — adjust these to move/resize all charts at once
_CHART_TOP_ROW_OFFSET = 5   # chart 0 starts this many rows below row 0 (accounts for summary table)
_CHART_WIDTH_COLS     = 8   # approximate width in columns
_CHART_HEIGHT_ROWS    = 23  # approximate height in rows (used for stacking)
_CHART_X_SCALE        = 2.0
_CHART_Y_SCALE        = 1.5

# Summary table column definitions (shared by all hub tabs)
_SUMMARY_COLS      = [
    "Name", "Start Date", "End Date", "Initial Balance", "Final Balance",
    "CAGR", "Std Dev", "Best Year", "Worst Year", "Max Drawdown",
    "Sharpe", "Sortino", "Market Correlation",
]
_SUMMARY_PCT_COLS  = frozenset({"CAGR", "Std Dev", "Best Year", "Worst Year",
                                 "Max Drawdown", "Market Correlation"})
_SUMMARY_CURR_COLS = frozenset({"Initial Balance", "Final Balance"})
_SUMMARY_RATIO_COLS = frozenset({"Sharpe", "Sortino"})

# Annual table columns (Drawdown removed — not meaningful at annual level)
_ANNUAL_COLS = ["Year", "Return", "Cumulative Return", "Compound Return", "Balance"]

# Monthly (long-format) table columns
_MONTHLY_COLS = ["Date", "Return", "Cumulative Return", "Compound Return", "Balance", "Drawdown"]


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
        output_dir: Path | str = Path("outputs"),
    ) -> None:
        import xlsxwriter

        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        path = _output_path(metrics, output_dir)

        logger.info("ExcelPresenter.render() -> %s", path)

        wb = xlsxwriter.Workbook(str(path))
        wb.set_properties({"title": metrics.model_name})
        styles = _make_styles(wb)

        bm_ticker  = model.benchmark_ticker.ticker
        bm_metrics = metrics.benchmark_metrics

        # Pre-compute the complete set of hub sheet names that will be written.
        # _write_hub_charts uses this to gate benchmark cross-sheet series on actual
        # sheet existence — prevents xlsxwriter "Unknown worksheet reference" warnings.
        asset_sheet_names: set[str] = set(sorted(metrics.asset_metrics or {}))
        hub_sheet_names: set[str] = {_SHEET_MODEL, _SHEET_OFFENSIVE, _SHEET_DEFENSIVE} | asset_sheet_names

        # Tab order: Model | Parameters | Metrics | Possession | Offensive | Defensive | assets
        write_hub_sheet(wb, _SHEET_MODEL, COL_KEY_MODEL, metrics, result, model,
                        styles, bm_metrics=bm_metrics, hub_sheet_names=hub_sheet_names)
        write_parameters_sheet(wb, model, styles)
        write_metrics_sheet(wb, metrics, model, styles)
        write_possession_sheet(wb, styles)

        off_metrics = (metrics.universe_metrics or {}).get(COL_KEY_OFFENSIVE)
        def_metrics = (metrics.universe_metrics or {}).get(COL_KEY_DEFENSIVE)
        write_hub_sheet(wb, _SHEET_OFFENSIVE, COL_KEY_OFFENSIVE, off_metrics, result, model,
                        styles, bm_metrics=bm_metrics, hub_sheet_names=hub_sheet_names)
        write_hub_sheet(wb, _SHEET_DEFENSIVE, COL_KEY_DEFENSIVE, def_metrics, result, model,
                        styles, bm_metrics=bm_metrics, hub_sheet_names=hub_sheet_names)

        for ticker in sorted(metrics.asset_metrics or {}):
            write_asset_sheet(wb, ticker, result, metrics, model, styles,
                              hub_sheet_names=hub_sheet_names)

        wb.close()
        logger.info("ExcelPresenter.render() complete -> %s", path)
        print(f"[{metrics.model_name}] Presentation Excel written -> {path}")


# ===========================================================================
# Style factory
# ===========================================================================

def _make_styles(wb) -> dict[str, Any]:
    """Register all xlsxwriter formats on the workbook and return them as a dict."""

    def _fmt(**kw) -> Any:
        defaults = {"font_name": "Arial", "font_size": 10}
        defaults.update(kw)
        return wb.add_format(defaults)

    s: dict[str, Any] = {}

    s["default"]  = _fmt()
    s["bold"]     = _fmt(bold=True)

    s["heading1"] = wb.add_format({
        "font_name": "Calibri", "font_size": 15, "bold": True,
        "font_color": "#17375E", "bottom": 2, "bottom_color": "#4472C4",
    })
    s["heading2"] = wb.add_format({
        "font_name": "Calibri", "font_size": 13, "bold": True,
        "font_color": "#17375E", "bottom": 1, "bottom_color": "#4472C4",
    })

    s["header"]   = _fmt(bold=True)
    s["header_c"] = _fmt(bold=True, align="center")

    s["currency"] = _fmt(num_format="$#,##0",    align="right")
    s["percent"]  = _fmt(num_format="0.00%",      align="right")
    s["ratio"]    = _fmt(num_format="0.00",       align="right")
    s["integer"]  = _fmt(num_format="0",          align="right")
    s["date_fmt"] = _fmt(num_format="yyyy-mm-dd", align="left",
                         num_format_index=14)
    s["date_ym"]  = _fmt(num_format="yyyy-mm",    align="left")

    s["pct_pos"]  = _fmt(num_format="0.00%", align="right",
                         font_color=_CLR_GREEN_TEXT)
    s["pct_neg"]  = _fmt(num_format="0.00%", align="right",
                         font_color=_CLR_RED_TEXT)

    s["month_pct"] = _fmt(num_format="0.00%", align="center")
    s["month_hdr"] = _fmt(bold=True, bg_color=_CLR_HEADER_BG,
                          border=1, border_color="#AAAAAA", align="center")

    s["cf_green"]  = wb.add_format({"font_color": _CLR_GREEN_TEXT})
    s["cf_red"]    = wb.add_format({"font_color": _CLR_RED_TEXT})
    s["cf_off_bg"] = wb.add_format({"bg_color": _CLR_OFFENSIVE_BG,
                                    "border": 1, "border_color": _CLR_OFFENSIVE_BD})
    s["cf_def_bg"] = wb.add_format({"bg_color": _CLR_DEFENSIVE_BG,
                                    "border": 1, "border_color": _CLR_DEFENSIVE_BD})

    s["section"] = wb.add_format({
        "bold": True, "bg_color": _CLR_SECTION_BG,
        "font_color": _CLR_SECTION_TEXT,
        "font_name": "Arial", "font_size": 10,
    })
    s["alt_row"]  = _fmt(bg_color="#F2F2F2")

    return s


# ===========================================================================
# Conditional formatting helpers
# ===========================================================================

def _apply_sign_cf(ws, cell_range: str, styles: dict) -> None:
    """Green (>0) / red (<0) font CF on a cell range."""
    ws.conditional_format(cell_range, {
        "type": "cell", "criteria": ">", "value": 0, "format": styles["cf_green"],
    })
    ws.conditional_format(cell_range, {
        "type": "cell", "criteria": "<", "value": 0, "format": styles["cf_red"],
    })


def _apply_3color_scale(ws, cell_range: str) -> None:
    """Red -> white -> green 3-colour scale on a cell range."""
    ws.conditional_format(cell_range, {
        "type":      "3_color_scale",
        "min_color": "#FF6666",
        "mid_color": "#FFFFFF",
        "max_color": "#66CC66",
        "mid_type":  "num",
        "mid_value": 0,
    })


# ===========================================================================
# Named table helper
# ===========================================================================

def _add_table(ws, first_row: int, first_col: int,
               last_row: int, last_col: int,
               columns: list[str],
               name: str | None = None) -> None:
    """Add a named Excel Table (TableStyleMedium2) to a worksheet."""
    seen: dict[str, int] = {}
    safe_cols = []
    for col in columns:
        c = str(col) if col else ""
        if c in seen:
            seen[c] += 1
            c = f"{c}_{seen[c]}"
        else:
            seen[c] = 0
        safe_cols.append(c)

    options: dict[str, Any] = {
        "style":   _TABLE_STYLE,
        "columns": [{"header": c} for c in safe_cols],
    }
    if name:
        options["name"] = name

    ws.add_table(first_row, first_col, last_row, last_col, options)


# ===========================================================================
# Utility helpers
# ===========================================================================

def _output_path(metrics: MetricsResult, output_dir: Path) -> Path:
    """Derive output path from metrics.run_context.run_id."""
    run_id = metrics.run_context.run_id if metrics.run_context.run_id else None
    filename = f"{run_id}.xlsx" if run_id else f"{metrics.model_name}_Results.xlsx"
    return output_dir / filename


def _write_pct(ws, row: int, col: int, val, fmt_pct, fmt_pos, fmt_neg) -> None:
    """Write a percentage value with explicit green/red colour."""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        ws.write_blank(row, col, None, fmt_pct)
    elif val > 0:
        ws.write_number(row, col, val, fmt_pos)
    elif val < 0:
        ws.write_number(row, col, val, fmt_neg)
    else:
        ws.write_number(row, col, val, fmt_pct)


def _xl_col(col_idx: int) -> str:
    """Convert 0-based column index to Excel column letter(s)."""
    from xlsxwriter.utility import xl_col_to_name
    return xl_col_to_name(col_idx)


# ===========================================================================
# Data builders — pure functions, independently testable
# ===========================================================================

def build_annual_hub_table(col_key: str, result: BacktestResult,
                           model: Model) -> pd.DataFrame | None:
    """
    Build the Annual Returns table for a hub tab by resampling monthly data.

    Columns: Return | Cumulative Return | Compound Return | Balance
    Index: integer year.

    Resampling period_returns to annual is presentational grouping only —
    no business-logic computation occurs here.

    Returns None if the required data is not available for col_key.
    """
    if result.period_returns_df is None or col_key not in result.period_returns_df.columns:
        return None
    if result.portfolio_values_df is None or col_key not in result.portfolio_values_df.columns:
        return None

    period_ret = result.period_returns_df[col_key]       # index: DatetimeIndex
    port_val   = result.portfolio_values_df[col_key]     # index: DatetimeIndex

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
    return pd.DataFrame({
        "Return":           annual_ret.reindex(idx).values,
        "Cumulative Return": cum_ret.reindex(idx).values,
        "Compound Return":  compound_ret.reindex(idx).values,
        "Balance":          balance.reindex(idx).values,
    }, index=idx)


def build_summary_row(m: MetricsResult, model: Model) -> dict:
    """Build a single-row dict for the Performance Summary table."""
    start_bal = model.start_balance
    return {
        "Name":               m.model_name,
        "Start Date":         str(model.start_date),
        "End Date":           str(model.end_date),
        "Initial Balance":    start_bal,
        "Final Balance":      start_bal * (1 + m.total_return),
        "CAGR":               m.cagr,
        "Std Dev":            m.annualised_volatility,
        "Best Year":          m.best_year_return,
        "Worst Year":         m.worst_year_return,
        "Max Drawdown":       m.max_drawdown,
        "Sharpe":             m.sharpe,
        "Sortino":            m.sortino,
        "Market Correlation": m.market_correlation,
    }


def build_parameters_table(model: Model) -> list[tuple[str, str, bool]]:
    """
    Build the Parameters tab content.

    Returns list of (key, value, is_section_header) tuples.
    Section headers have is_section_header=True and get bold dark formatting.
    """
    rows: list[tuple[str, str, bool]] = []

    def _sec(title: str) -> None:
        rows.append((title, "", True))

    def _row(key: str, val) -> None:
        rows.append((str(key), str(val) if val is not None else "", False))

    def _tc_str(tc_list) -> str:
        parts = []
        for tc in tc_list:
            s = f"{tc.source}|{tc.ticker}"
            if tc.valid_from or tc.valid_to:
                s += f":{tc.valid_from or ''}:{tc.valid_to or ''}"
            parts.append(s)
        return ", ".join(parts) if parts else "(none)"

    _sec("Model Identity")
    _row("Name", model.name)
    _row("Description", model.description)
    _row("Strategy", model.strategy)
    if model.link is not None:
        _row("Link", model.link)

    _sec("Simulation")
    _row("Start Date", model.start_date)
    _row("End Date", model.end_date)
    _row("Start Balance", model.start_balance)
    _row("Trading Frequency", model.trading_frequency)

    _sec("Universe Compositions")
    _row("Possession Tickers", _tc_str(model.possession_tickers) or "(derived)")
    _row("Offensive Tickers",  _tc_str(model.offensive_tickers))
    _row("Defensive Tickers",  _tc_str(model.defensive_tickers))

    _sec("LBP Settings")
    _row("LBP Lengths",    model.lbp_lengths)
    _row("LBP Units",      model.lbp_units)
    _row("LBP Weights",    model.lbp_weights)
    _row("LBP Weighting",  model.lbp_weighting)

    _sec("Decision Parameters")
    _row("Num Assets",               model.num_assets)
    _row("Asset Drawdown Threshold", model.asset_drawdown_threshold)

    _sec("Reference Tickers")
    bm = model.benchmark_ticker
    rf = model.risk_free_ticker
    _row("Benchmark Ticker", f"{bm.source}|{bm.ticker}")
    _row("Risk-Free Ticker", f"{rf.source}|{rf.ticker}")

    return rows


def build_monthly_hub_table(col_key: str, result: BacktestResult) -> pd.DataFrame | None:
    """
    Build the Monthly Returns table for a hub tab (long format, one row per period).

    Columns: Date | Return | Cumulative Return | Compound Return | Balance | Drawdown
    Index: DatetimeIndex (monthly periods).

    Returns None if required data is missing for col_key.
    """
    if result.period_returns_df is None or col_key not in result.period_returns_df.columns:
        return None
    if result.portfolio_values_df is None or col_key not in result.portfolio_values_df.columns:
        return None
    if result.drawdown_df is None or col_key not in result.drawdown_df.columns:
        return None

    period_ret = result.period_returns_df[col_key]
    port_val   = result.portfolio_values_df[col_key]
    drawdown   = result.drawdown_df[col_key]

    cum_ret      = period_ret.cumsum()
    compound_ret = (1 + period_ret).cumprod() - 1

    idx = period_ret.index
    return pd.DataFrame({
        "Return":           period_ret.values,
        "Cumulative Return": cum_ret.values,
        "Compound Return":  compound_ret.values,
        "Balance":          port_val.reindex(idx).values,
        "Drawdown":         drawdown.reindex(idx).values,
    }, index=idx)


def build_metrics_table(metrics: MetricsResult, model: Model) -> pd.DataFrame:
    """Full Metric / Strategy / Benchmark table, five sections."""
    bm = metrics.benchmark_metrics
    start_bal = model.start_balance

    def _bm(attr, default=None):
        return getattr(bm, attr, default) if bm is not None else "N/A"

    rows = [
        {"Metric": "-- Portfolio Performance --",    "Strategy": "",   "Benchmark": ""},
        {"Metric": "Start Balance",                   "Strategy": start_bal,
                                                      "Benchmark": start_bal},
        {"Metric": "End Balance",
         "Strategy": start_bal * (1 + metrics.total_return),
         "Benchmark": start_bal * (1 + _bm("total_return", 0.0)) if bm else "N/A"},
        {"Metric": "Annualized Return (CAGR)",        "Strategy": metrics.cagr,                  "Benchmark": _bm("cagr")},
        {"Metric": "Standard Deviation (annualized)", "Strategy": metrics.annualised_volatility,  "Benchmark": _bm("annualised_volatility")},
        {"Metric": "Best Year",                       "Strategy": metrics.best_year_return,       "Benchmark": _bm("best_year_return")},
        {"Metric": "Worst Year",                      "Strategy": metrics.worst_year_return,      "Benchmark": _bm("worst_year_return")},
        {"Metric": "Maximum Drawdown",                "Strategy": metrics.max_drawdown,           "Benchmark": _bm("max_drawdown")},
        {"Metric": "Sharpe Ratio",                    "Strategy": metrics.sharpe,                 "Benchmark": _bm("sharpe")},
        {"Metric": "Sortino Ratio",                   "Strategy": metrics.sortino,                "Benchmark": _bm("sortino")},
        {"Metric": "Market Correlation",              "Strategy": metrics.market_correlation,     "Benchmark": _bm("market_correlation")},
        {"Metric": "",                                "Strategy": "",   "Benchmark": ""},
        {"Metric": "-- Risk and Return Metrics --",  "Strategy": "",   "Benchmark": ""},
        {"Metric": "Arithmetic Mean (monthly)",       "Strategy": metrics.arithmetic_mean_period,    "Benchmark": _bm("arithmetic_mean_period")},
        {"Metric": "Arithmetic Mean (annualized)",    "Strategy": metrics.arithmetic_mean_annual,    "Benchmark": _bm("arithmetic_mean_annual")},
        {"Metric": "Geometric Mean (monthly)",        "Strategy": metrics.geometric_mean_period,     "Benchmark": _bm("geometric_mean_period")},
        {"Metric": "Geometric Mean (annualized)",     "Strategy": metrics.geometric_mean_annual,     "Benchmark": _bm("geometric_mean_annual")},
        {"Metric": "Standard Deviation (monthly)",    "Strategy": metrics.volatility_period,         "Benchmark": _bm("volatility_period")},
        {"Metric": "Downside Deviation (monthly)",    "Strategy": metrics.downside_deviation_period, "Benchmark": _bm("downside_deviation_period")},
        {"Metric": "Total Return",                    "Strategy": metrics.total_return,              "Benchmark": _bm("total_return")},
        {"Metric": "Simple Return",                   "Strategy": metrics.simple_return,             "Benchmark": _bm("simple_return")},
        {"Metric": "Beta",                            "Strategy": metrics.beta,                      "Benchmark": _bm("beta")},
        {"Metric": "Alpha (annualized)",              "Strategy": metrics.alpha,                     "Benchmark": _bm("alpha")},
        {"Metric": "R Squared",                       "Strategy": metrics.r_squared,                 "Benchmark": _bm("r_squared")},
        {"Metric": "Treynor Ratio (%)",               "Strategy": metrics.treynor_ratio,             "Benchmark": _bm("treynor_ratio")},
        {"Metric": "Calmar Ratio",                    "Strategy": metrics.calmar_ratio,              "Benchmark": _bm("calmar_ratio")},
        {"Metric": "Active Return",                   "Strategy": metrics.active_return,             "Benchmark": "N/A"},
        {"Metric": "Tracking Error",                  "Strategy": metrics.tracking_error,            "Benchmark": "N/A"},
        {"Metric": "Information Ratio",               "Strategy": metrics.information_ratio,         "Benchmark": "N/A"},
        {"Metric": "Ulcer Index",                     "Strategy": metrics.ulcer_index,               "Benchmark": _bm("ulcer_index")},
        {"Metric": "Ulcer Performance Index",         "Strategy": metrics.ulcer_performance_index,   "Benchmark": _bm("ulcer_performance_index")},
        {"Metric": "",                                "Strategy": "",   "Benchmark": ""},
        {"Metric": "-- Drawdown Detail --",           "Strategy": "",   "Benchmark": ""},
        {"Metric": "Max Drawdown Start",              "Strategy": str(metrics.max_drawdown_start),   "Benchmark": str(_bm("max_drawdown_start", "N/A"))},
        {"Metric": "Max Drawdown End",                "Strategy": str(metrics.max_drawdown_end),     "Benchmark": str(_bm("max_drawdown_end", "N/A"))},
        {"Metric": "Max Drawdown Duration (periods)", "Strategy": metrics.max_drawdown_duration,     "Benchmark": _bm("max_drawdown_duration")},
        {"Metric": "",                                "Strategy": "",   "Benchmark": ""},
        {"Metric": "-- Period Statistics --",         "Strategy": "",   "Benchmark": ""},
        {"Metric": "Number of Periods",               "Strategy": metrics.num_periods,               "Benchmark": _bm("num_periods")},
        {"Metric": "Positive Periods",                "Strategy": metrics.positive_periods,          "Benchmark": _bm("positive_periods")},
        {"Metric": "Negative Periods",                "Strategy": metrics.negative_periods,          "Benchmark": _bm("negative_periods")},
        {"Metric": "Win Rate",                        "Strategy": metrics.win_rate,                  "Benchmark": _bm("win_rate")},
        {"Metric": "Average Gain",                    "Strategy": metrics.average_gain,              "Benchmark": _bm("average_gain")},
        {"Metric": "Average Loss",                    "Strategy": metrics.average_loss,              "Benchmark": _bm("average_loss")},
        {"Metric": "Gain/Loss Ratio",                 "Strategy": metrics.gain_loss_ratio,           "Benchmark": _bm("gain_loss_ratio")},
        {"Metric": "Best Period Return",              "Strategy": metrics.best_period_return,        "Benchmark": _bm("best_period_return")},
        {"Metric": "Worst Period Return",             "Strategy": metrics.worst_period_return,       "Benchmark": _bm("worst_period_return")},
        {"Metric": "Best Period Date",                "Strategy": str(metrics.best_period_date),     "Benchmark": str(_bm("best_period_date", "N/A"))},
        {"Metric": "Worst Period Date",               "Strategy": str(metrics.worst_period_date),    "Benchmark": str(_bm("worst_period_date", "N/A"))},
        {"Metric": "",                                "Strategy": "",   "Benchmark": ""},
        {"Metric": "-- Annual Statistics --",         "Strategy": "",   "Benchmark": ""},
        {"Metric": "Best Year Return",                "Strategy": metrics.best_year_return,          "Benchmark": _bm("best_year_return")},
        {"Metric": "Best Year",                       "Strategy": metrics.best_year,                 "Benchmark": _bm("best_year")},
        {"Metric": "Worst Year Return",               "Strategy": metrics.worst_year_return,         "Benchmark": _bm("worst_year_return")},
        {"Metric": "Worst Year",                      "Strategy": metrics.worst_year,                "Benchmark": _bm("worst_year")},
    ]
    return pd.DataFrame(rows, columns=["Metric", "Strategy", "Benchmark"])


# ===========================================================================
# Hub tab section writers (internal helpers)
# ===========================================================================

def _write_summary_section(ws, tab_metrics: MetricsResult,
                            bm_metrics: MetricsResult | None,
                            model: Model, styles: dict) -> int:
    """
    Write 'Performance Summary' heading + table starting at row 0.

    Returns the row index immediately after the last table row.
    """
    ws.write(_SUMMARY_TITLE_ROW, 0, "Performance Summary", styles["heading1"])

    hdr_row = _SUMMARY_HDR_ROW  # = 1
    for col_idx, col_name in enumerate(_SUMMARY_COLS):
        ws.write(hdr_row, col_idx, col_name, styles["header"])

    rows = [build_summary_row(tab_metrics, model)]
    if bm_metrics is not None:
        rows.append(build_summary_row(bm_metrics, model))

    for row_offset, row_dict in enumerate(rows):
        excel_row = hdr_row + 1 + row_offset
        for col_idx, col_name in enumerate(_SUMMARY_COLS):
            val = row_dict.get(col_name)
            if val is None:
                ws.write_blank(excel_row, col_idx, None, styles["default"])
            elif col_name in _SUMMARY_PCT_COLS:
                _write_pct(ws, excel_row, col_idx, val,
                           styles["percent"], styles["pct_pos"], styles["pct_neg"])
            elif col_name in _SUMMARY_CURR_COLS:
                ws.write_number(excel_row, col_idx, val, styles["currency"])
            elif col_name in _SUMMARY_RATIO_COLS:
                ws.write_number(excel_row, col_idx, val, styles["ratio"])
            elif col_name in ("Start Date", "End Date"):
                ws.write_string(excel_row, col_idx, str(val), styles["default"])
            else:
                ws.write(excel_row, col_idx, val if val is not None else "",
                         styles["default"])

    n_data = len(rows)
    last_table_row = hdr_row + n_data
    _add_table(ws, hdr_row, 0, last_table_row, len(_SUMMARY_COLS) - 1, _SUMMARY_COLS)
    return last_table_row + 1  # caller starts next section here


def _write_annual_section(ws, annual_df: pd.DataFrame,
                          start_row: int, styles: dict) -> int:
    """
    Write 'Annual Returns' heading + table starting at start_row.

    Columns: Year | Return | Cumulative Return | Compound Return | Balance
    Returns number of data rows written (0 if empty).
    """
    if annual_df is None or annual_df.empty:
        return 0

    ws.write(start_row, 0, "Annual Returns", styles["heading1"])
    hdr_row = start_row + 1

    for col_idx, col_name in enumerate(_ANNUAL_COLS):
        ws.write(hdr_row, col_idx, col_name, styles["header"])

    n_years = len(annual_df)
    for row_offset, (year, row) in enumerate(annual_df.iterrows()):
        excel_row = hdr_row + 1 + row_offset

        ws.write_number(excel_row, 0, int(year), styles["integer"])

        # Return (col 1), Cumulative Return (col 2), Compound Return (col 3)
        for col_idx, col_name in enumerate(["Return", "Cumulative Return", "Compound Return"],
                                           start=1):
            val = row[col_name]
            if pd.notna(val):
                ws.write_number(excel_row, col_idx, val, styles["percent"])
            else:
                ws.write_blank(excel_row, col_idx, None, styles["percent"])

        # Balance (col 4)
        val = row["Balance"]
        if pd.notna(val):
            ws.write_number(excel_row, 4, val, styles["currency"])
        else:
            ws.write_blank(excel_row, 4, None, styles["currency"])

    last_data_row = hdr_row + n_years
    _add_table(ws, hdr_row, 0, last_data_row, len(_ANNUAL_COLS) - 1, _ANNUAL_COLS)

    # Sign CF on Return (1), Cumulative Return (2), Compound Return (3)
    if n_years > 0:
        for col_idx in (1, 2, 3):
            col_range = (f"{_xl_col(col_idx)}{hdr_row + 2}:"
                         f"{_xl_col(col_idx)}{last_data_row + 1}")
            _apply_sign_cf(ws, col_range, styles)

    return n_years


def _write_monthly_section(ws, monthly_df: pd.DataFrame,
                            start_row: int, styles: dict) -> int:
    """
    Write 'Monthly Returns' heading + long-format table starting at start_row.

    Columns: Date | Return | Cumulative Return | Compound Return | Balance | Drawdown
    Returns number of data rows written (0 if empty/None).
    """
    if monthly_df is None or monthly_df.empty:
        return 0

    ws.write(start_row, 0, "Monthly Returns", styles["heading1"])
    hdr_row = start_row + 1

    for col_idx, col_name in enumerate(_MONTHLY_COLS):
        ws.write(hdr_row, col_idx, col_name, styles["header"])

    n_periods = len(monthly_df)
    for row_offset, (dt, row) in enumerate(monthly_df.iterrows()):
        excel_row = hdr_row + 1 + row_offset

        # Date (col 0) — written as a real Excel date so it sorts/filters correctly,
        # displayed as yyyy-mm (e.g. "1998-01") via the date_ym number format.
        ws.write_datetime(excel_row, 0,
                          dt.to_pydatetime() if hasattr(dt, "to_pydatetime") else dt,
                          styles["date_ym"])

        # Return (1), Cumulative Return (2), Compound Return (3) — percent cols
        for col_idx, col_name in enumerate(
            ["Return", "Cumulative Return", "Compound Return"], start=1
        ):
            val = row[col_name]
            if pd.notna(val):
                ws.write_number(excel_row, col_idx, val, styles["percent"])
            else:
                ws.write_blank(excel_row, col_idx, None, styles["percent"])

        # Balance (col 4)
        val = row["Balance"]
        if pd.notna(val):
            ws.write_number(excel_row, 4, val, styles["currency"])
        else:
            ws.write_blank(excel_row, 4, None, styles["currency"])

        # Drawdown (col 5)
        val = row["Drawdown"]
        if pd.notna(val):
            ws.write_number(excel_row, 5, val, styles["percent"])
        else:
            ws.write_blank(excel_row, 5, None, styles["percent"])

    last_data_row = hdr_row + n_periods
    _add_table(ws, hdr_row, 0, last_data_row, len(_MONTHLY_COLS) - 1, _MONTHLY_COLS)

    if n_periods > 0:
        # Sign CF on Return (1), Cumulative Return (2), Compound Return (3), Drawdown (5)
        for col_idx in (1, 2, 3, 5):
            col_range = (f"{_xl_col(col_idx)}{hdr_row + 2}:"
                         f"{_xl_col(col_idx)}{last_data_row + 1}")
            _apply_sign_cf(ws, col_range, styles)

    return n_periods


def _write_hub_charts(wb, ws, sheet_name: str, col_key: str, bm_ticker: str,
                      monthly_hdr_row: int, n_periods: int,
                      has_bm_tab: bool, styles: dict) -> None:
    """
    Write 4 stacked line charts to the right of the data tables.

    All charts source from the Monthly Returns table on this sheet.
    Charts: Cumulative Return | Compound Return | Balance | Drawdown

    Positioning is controlled by the module-level _CHART_* constants.
    """
    if n_periods == 0:
        return

    first_data_row = monthly_hdr_row + 1   # 0-based first data row in monthly table
    last_data_row  = monthly_hdr_row + n_periods
    date_col       = 0   # "Date" column index in monthly table

    # (monthly_table_col_idx, title, y_format, y_axis_label)
    chart_defs = [
        (2, "Cumulative Return", "0%",  "Cumulative Return"),
        (3, "Compound Return",   "0%",  "Compound Return"),
        (4, "Balance",           "$#,##0", "Portfolio Value ($)"),
        (5, "Drawdown",          "0%",  "Drawdown"),
    ]

    for chart_idx, (dcol, raw_title, y_fmt, y_label) in enumerate(chart_defs):
        full_title = f"{sheet_name} — {raw_title}"
        chart = wb.add_chart({"type": "line"})

        if sheet_name != _SHEET_MODEL:
            chart.add_series({
                "name":       _SHEET_MODEL,
                "values":     [_SHEET_MODEL, first_data_row, dcol, last_data_row, dcol],
                "categories": [_SHEET_MODEL, first_data_row, date_col,
                            last_data_row, date_col],
            })

        if has_bm_tab and col_key != bm_ticker:
            chart.add_series({
                "name":       f"Benchmark ({bm_ticker})",
                "values":     [bm_ticker, first_data_row, dcol, last_data_row, dcol],
                "categories": [bm_ticker, first_data_row, date_col,
                               last_data_row, date_col],
            })

        chart.add_series({
            "name":       sheet_name,
            "values":     [sheet_name, first_data_row, dcol, last_data_row, dcol],
            "categories": [sheet_name, first_data_row, date_col,
                           last_data_row, date_col],
        })

        _x_axis_opts = {
            "name":            "Date",
            "date_axis":       True,
            "major_unit":      12,
            "major_unit_type": "months",
            "label_position":  "low",
        }

        chart.set_title({"name": full_title})
        chart.set_x_axis(_x_axis_opts if raw_title != "Drawdown"
                         else {**_x_axis_opts, "crossing": "min"})
        chart.set_y_axis({"name": y_label, "num_format": y_fmt})
        chart.set_legend({"position": "bottom"})
        chart.set_size({"x_scale": _CHART_X_SCALE, "y_scale": _CHART_Y_SCALE})

        chart_row = _CHART_TOP_ROW_OFFSET + chart_idx * _CHART_HEIGHT_ROWS
        ws.insert_chart(chart_row, _CHART_START_COL, chart)

    logger.debug("_write_hub_charts [%s]: 4 charts inserted", sheet_name)


# ===========================================================================
# Sheet writers
# ===========================================================================

def write_hub_sheet(
    wb,
    sheet_name: str,
    col_key: str,
    tab_metrics: MetricsResult | None,
    result: BacktestResult,
    model: Model,
    styles: dict,
    bm_metrics: MetricsResult | None = None,
    hub_sheet_names: set[str] | None = None,
) -> None:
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
      Charts (right side, col 7+)

    hub_sheet_names: the complete set of hub tab names being written in this
    workbook. Used to gate benchmark cross-sheet chart series on actual sheet
    existence, preventing xlsxwriter "Unknown worksheet reference" warnings.
    """
    ws = wb.add_worksheet(sheet_name)

    if tab_metrics is None:
        ws.write(0, 0, f"{sheet_name} — data not available", styles["default"])
        return

    # 1. Performance Summary
    next_row = _write_summary_section(ws, tab_metrics, bm_metrics, model, styles)

    # 2. Annual Returns table  (blank row separator, then heading inside writer)
    annual_start = next_row + 1   # +1 blank row
    annual_df = build_annual_hub_table(col_key, result, model)
    n_years = 0
    if annual_df is not None and not annual_df.empty:
        n_years = _write_annual_section(ws, annual_df, annual_start, styles)

    # 3. Monthly Returns table (blank row separator, then heading inside writer)
    monthly_start = annual_start + (n_years + 2 if n_years > 0 else 0) + 1
    monthly_df = build_monthly_hub_table(col_key, result)
    n_periods = 0
    if monthly_df is not None and not monthly_df.empty:
        n_periods = _write_monthly_section(ws, monthly_df, monthly_start, styles)

    # monthly_hdr_row is the table header row inside _write_monthly_section
    monthly_hdr_row = monthly_start + 1   # heading1 at monthly_start, header at +1

    # 4. Charts (sourced from monthly table)
    bm_ticker = model.benchmark_ticker.ticker
    # Benchmark cross-sheet series is only safe when bm_ticker has its own hub sheet.
    bm_sheet_exists = (hub_sheet_names is not None and bm_ticker in hub_sheet_names)
    has_bm_series   = bm_metrics is not None and bm_sheet_exists and col_key != bm_ticker
    if n_periods > 0:
        _write_hub_charts(wb, ws, sheet_name, col_key, bm_ticker,
                          monthly_hdr_row, n_periods, has_bm_series, styles)

    # Column widths (covers summary, annual, and monthly columns)
    ws.set_column(0, 0, 20)   # Name / Year / Date
    ws.set_column(1, 1, 14)   # Start Date / Return
    ws.set_column(2, 2, 18)   # End Date / Cumulative Return
    ws.set_column(3, 3, 16)   # Initial Balance / Compound Return
    ws.set_column(4, 4, 14)   # Final Balance / Balance
    ws.set_column(5, 5, 14)   # CAGR / Drawdown
    ws.set_column(6, 12, 14)  # Std Dev .. Market Correlation


def write_asset_sheet(wb, ticker: str, result: BacktestResult,
                      metrics: MetricsResult, model: Model, styles: dict,
                      hub_sheet_names: set[str] | None = None) -> None:
    """Write a hub tab for a single asset ticker."""
    tab_metrics = (metrics.asset_metrics or {}).get(ticker)
    bm_metrics  = metrics.benchmark_metrics
    write_hub_sheet(wb, ticker, ticker, tab_metrics, result, model, styles,
                    bm_metrics=bm_metrics, hub_sheet_names=hub_sheet_names)


def write_parameters_sheet(wb, model: Model, styles: dict) -> None:
    """
    Write the Parameters tab.

    Plain key-value table with bold section headers.
    Sections: Model Identity, Simulation, Universe Compositions,
              LBP Settings, Decision Parameters, Reference Tickers.
    """
    ws   = wb.add_worksheet("Parameters")
    rows = build_parameters_table(model)

    ws.write(0, 0, "Parameter", styles["header"])
    ws.write(0, 1, "Value",     styles["header"])

    for row_idx, (key, val, is_section) in enumerate(rows, start=1):
        if is_section:
            ws.write(row_idx, 0, key, styles["section"])
            ws.write(row_idx, 1, "",  styles["section"])
        else:
            fmt = styles["alt_row"] if row_idx % 2 == 0 else styles["default"]
            ws.write(row_idx, 0, key, fmt)
            ws.write(row_idx, 1, val, fmt)

    ws.set_column(0, 0, 30)
    ws.set_column(1, 1, 60)


def write_possession_sheet(wb, styles: dict) -> None:
    """Stub tab — Possession detail coming soon."""
    ws = wb.add_worksheet("Possession")
    ws.write(0, 0, "Possession detail — coming soon.", styles["default"])


def write_metrics_sheet(wb, metrics: MetricsResult, model: Model,
                        styles: dict) -> None:
    """
    Write the Metrics sheet.

    Full Metric / Strategy / Benchmark table, five labelled sections.
    Named table: tbl_metrics.
    """
    ws  = wb.add_worksheet("Metrics")
    df  = build_metrics_table(metrics, model)
    n   = len(df)

    section_markers = {
        "-- Portfolio Performance --", "-- Risk and Return Metrics --",
        "-- Drawdown Detail --", "-- Period Statistics --",
        "-- Annual Statistics --",
    }
    pct_metrics = {
        "Annualized Return (CAGR)", "Standard Deviation (annualized)",
        "Maximum Drawdown",
        "Arithmetic Mean (monthly)", "Arithmetic Mean (annualized)",
        "Geometric Mean (monthly)", "Geometric Mean (annualized)",
        "Standard Deviation (monthly)", "Downside Deviation (monthly)",
        "Total Return", "Simple Return", "Alpha (annualized)",
        "R Squared", "Active Return", "Tracking Error", "Win Rate",
        "Average Gain", "Average Loss", "Best Period Return",
        "Worst Period Return", "Best Year Return", "Worst Year Return",
        "Market Correlation",
    }
    currency_metrics = {"Start Balance", "End Balance"}
    integer_metrics  = {"Number of Periods", "Positive Periods", "Negative Periods",
                        "Max Drawdown Duration (periods)"}
    year_metrics     = {"Best Year", "Worst Year"}

    for col_idx, col_name in enumerate(["Metric", "Strategy", "Benchmark"]):
        ws.write(0, col_idx, col_name, styles["header"])

    for row_idx in range(n):
        excel_row   = row_idx + 1
        metric_name = df.iloc[row_idx]["Metric"]
        strat_val   = df.iloc[row_idx]["Strategy"]
        bm_val      = df.iloc[row_idx]["Benchmark"]

        if metric_name in section_markers:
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
            if val == "N/A" or val == "" or val is None:
                ws.write(excel_row, col_idx,
                         val if val is not None else "", styles["default"])
            elif metric_name in currency_metrics and isinstance(val, (int, float)):
                ws.write_number(excel_row, col_idx, val, styles["currency"])
            elif metric_name in year_metrics and isinstance(val, (int, float)):
                ws.write_number(excel_row, col_idx, int(val), styles["integer"])
            elif metric_name in integer_metrics and isinstance(val, (int, float)):
                ws.write_number(excel_row, col_idx, int(val), styles["integer"])
            elif metric_name in pct_metrics and isinstance(val, (int, float)):
                _write_pct(ws, excel_row, col_idx, val,
                           styles["percent"], styles["pct_pos"], styles["pct_neg"])
            elif isinstance(val, (int, float)):
                ws.write_number(excel_row, col_idx, val, styles["ratio"])
            else:
                ws.write(excel_row, col_idx, str(val), styles["default"])

    _add_table(ws, 0, 0, n, 2, ["Metric", "Strategy", "Benchmark"],
               name="tbl_metrics")

    ws.set_column(0, 0, 36)
    ws.set_column(1, 1, 22)
    ws.set_column(2, 2, 22)