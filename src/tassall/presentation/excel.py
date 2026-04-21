"""
excel.py — Presentation layer Excel output (xlsxwriter implementation).

The Presentation layer is "The Display Board": it consumes BacktestResult
and MetricsResult and renders a formatted, user-facing Excel workbook.

## Responsibilities

  - Produce a single formatted .xlsx file suitable for end-user consumption.
  - Render six sheets: Summary, Metrics, Annual Returns, Monthly Returns,
    Drawdowns, Portfolio.
  - All values come directly from BacktestResult or MetricsResult — zero
    computation performed here.
  - Every data range is a named Excel Table (TableStyleMedium2, Blue).
  - Derive the output filename from metrics.run_context.run_id.
  - Charts reference visible table data only — no hidden helper columns.

## Hard invariants (from ARCHITECTURE.md and DECISIONS.md)

  - Zero computation. If a value must be calculated to render it, it belongs
    in a lower layer. This layer formats and arranges — nothing more.
  - Receives Model directly — reads model.start_balance, model.start_date,
    model.end_date, and other config fields. Never imports Model Store layer.
  - xlsxwriter exclusively — do not import or use openpyxl.
  - Entry point is render(), not run() or compute().

## Chart data sources

  - Portfolio Growth chart (Summary sheet) → Portfolio sheet columns
    "Portfolio Value" and "Benchmark Value".
  - Drawdowns chart (Drawdowns sheet) → Drawdowns sheet columns
    "Strategy Drawdown" and "Benchmark Drawdown".
  - All chart source data is visible in the workbook — no hidden columns.

## Patterns

  - ExcelPresenter class with a single render() method.
  - Internal helpers as module-level functions for testability.
  - DEBUG logging via logging.getLogger("tassall.presentation").
  - No dataclasses defined in this module — all imports from tassall.contracts.

## Formatting conventions

  - Positive currency/percentage values: green font (#006100).
  - Negative currency/percentage values: red font (#9C0006).
    Applied via conditional formatting rules (not per-cell), so the user
    can inspect and modify them directly in Excel.
  - Monthly Returns: 3-colour scale (red→white→green) plus green/red font rules.
  - Possession column: formula-based conditional format (orange = offensive,
    blue = defensive) so end-users can modify the rules in Excel.
  - Named tables: TableStyleMedium2, Blue variant.
  - No freeze panes — Excel table headers replace column letters when
    scrolling, so freeze panes are unnecessary.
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

# ---------------------------------------------------------------------------
# Colour palette (hex, no leading #)
# ---------------------------------------------------------------------------
_CLR_HEADER_BG      = "#D9D9D9"
_CLR_OFFENSIVE_BG   = "#FFE5CC"
_CLR_OFFENSIVE_BD   = "#FFB399"
_CLR_DEFENSIVE_BG   = "#CCEBFF"
_CLR_DEFENSIVE_BD   = "#99CCFF"
_CLR_RED_TEXT       = "#9C0006"
_CLR_GREEN_TEXT     = "#006100"
_CLR_SECTION_TEXT   = "#FFFFFF"
_CLR_SECTION_BG     = "#404040"

# Month labels for the monthly returns grid
_MONTH_LABELS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                 "Jul", "Aug", "Sep", "Oct", "Nov", "Dec", "Total"]

# xlsxwriter table style
_TABLE_STYLE = "Table Style Medium 2"


# ===========================================================================
# Public entry point
# ===========================================================================

class ExcelPresenter:
    """
    Renders BacktestResult + MetricsResult to a formatted user-facing Excel file.

    Consumes: BacktestResult, MetricsResult
    Produces: {run_id}.xlsx in output_dir

    Zero computation — all values come directly from the two input objects.
    """

    def render(
        self,
        result: BacktestResult,
        metrics: MetricsResult,
        model: Model,
        output_dir: Path | str = Path("outputs"),
    ) -> None:
        """
        Main entry point. Called by the Orchestrator after AnalyticsLayer.compute().

        Parameters
        ----------
        result : BacktestResult
        metrics : MetricsResult
        model : Model
        output_dir : Path | str
        """
        import xlsxwriter

        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        path = _output_path(metrics, output_dir)

        logger.info("ExcelPresenter.render() → %s", path)

        wb = xlsxwriter.Workbook(str(path))
        wb.set_properties({"title": metrics.model_name})

        styles = _make_styles(wb)

        # Sheet order: Portfolio first so the Summary chart can reference it
        # by name without forward-reference issues in xlsxwriter.
        write_portfolio_sheet(wb, result, model, styles)
        write_summary_sheet(wb, result, metrics, model, styles)
        write_metrics_sheet(wb, metrics, model, styles)
        write_annual_returns_sheet(wb, result, metrics, model, styles)
        write_monthly_returns_sheet(wb, result, metrics, model, styles)
        write_drawdowns_sheet(wb, result, metrics, model, styles)

        wb.close()
        logger.info("ExcelPresenter.render() complete → %s", path)
        print(f"[{metrics.model_name}] Presentation Excel written -> {path}")


# ===========================================================================
# Style factory
# ===========================================================================

def _make_styles(wb) -> dict[str, Any]:
    """
    Register all xlsxwriter formats on the workbook and return them as a dict.

    xlsxwriter formats are registered with wb.add_format() and referenced by
    the returned dict keys throughout the sheet writers.

    Conditional formatting (green/red sign colours, 3-colour scales, possession
    highlights) is applied per-sheet in the sheet writers — not here.
    """

    def _fmt(**kw) -> Any:
        defaults = {"font_name": "Arial", "font_size": 10}
        defaults.update(kw)
        return wb.add_format(defaults)

    s: dict[str, Any] = {}

    # --- Base ---
    s["default"]  = _fmt()
    s["bold"]     = _fmt(bold=True)

    # --- Excel-equivalent named styles ---
    # xlsxwriter cannot emit true named cell styles (they live in a different
    # XML layer from cell formats). These replicate the visual appearance of
    # Excel's built-in Heading 1 and Heading 2 from the default Office theme.
    # Heading 1: 15pt Calibri bold, dark-navy font, thick accent-blue bottom border
    s["heading1"] = wb.add_format({
        "font_name":    "Calibri",
        "font_size":    15,
        "bold":         True,
        "font_color":   "#17375E",
        "bottom":       2,              # thick border
        "bottom_color": "#4472C4",
    })
    # Heading 2: 13pt Calibri bold, dark-navy font, thin accent-blue bottom border
    s["heading2"] = wb.add_format({
        "font_name":    "Calibri",
        "font_size":    13,
        "bold":         True,
        "font_color":   "#17375E",
        "bottom":       1,              # thin border
        "bottom_color": "#4472C4",
    })

    # --- Headers (bold, no fill — table style controls header colour) ---
    s["header"]   = _fmt(bold=True)
    s["header_c"] = _fmt(bold=True, align="center")

    # --- Number formats ---
    s["currency"]   = _fmt(num_format="$#,##0",    align="right")
    s["percent"]    = _fmt(num_format="0.00%",      align="right")
    s["ratio"]      = _fmt(num_format="0.00",       align="right")
    s["integer"]    = _fmt(num_format="0",          align="right")
    s["date_fmt"]   = _fmt(num_format="yyyy-mm-dd", align="left",
                           num_format_index=14)

    # --- Signed percentage (explicit per-cell colour for isolated cells) ---
    # NOTE: broad green/red colouring is applied via conditional formatting
    # on columns/ranges; these are only for cells that need a guaranteed colour
    # regardless of the CF rules (e.g. section header overrides).
    s["pct_pos"]    = _fmt(num_format="0.00%", align="right",
                           font_color=_CLR_GREEN_TEXT)
    s["pct_neg"]    = _fmt(num_format="0.00%", align="right",
                           font_color=_CLR_RED_TEXT)

    # --- Monthly grid (centre-aligned percentages; sign colour via CF) ---
    s["month_pct"]  = _fmt(num_format="0.00%", align="center")
    s["month_hdr"]  = _fmt(bold=True, bg_color=_CLR_HEADER_BG,
                           border=1, border_color="#AAAAAA", align="center")

    # --- Conditional formatting formats (registered once on the workbook) ---
    # xlsxwriter CF formats must be created with wb.add_format(); they cannot
    # be created inside the conditional_format() call via ws.workbook because
    # Worksheet has no back-reference to its Workbook.
    s["cf_green"]     = wb.add_format({"font_color": _CLR_GREEN_TEXT})
    s["cf_red"]       = wb.add_format({"font_color": _CLR_RED_TEXT})
    s["cf_off_bg"]    = wb.add_format({"bg_color": _CLR_OFFENSIVE_BG,
                                       "border": 1,
                                       "border_color": _CLR_OFFENSIVE_BD})
    s["cf_def_bg"]    = wb.add_format({"bg_color": _CLR_DEFENSIVE_BG,
                                       "border": 1,
                                       "border_color": _CLR_DEFENSIVE_BD})

    return s


# ===========================================================================
# Conditional formatting helpers
# ===========================================================================

def _apply_sign_cf(ws, cell_range: str, styles: dict) -> None:
    """
    Apply green (positive) / red (negative) font conditional formatting
    to a cell range. Two rules: one for > 0, one for < 0.

    CF formats must be pre-created on the workbook (in _make_styles) and
    passed via the styles dict — xlsxwriter Worksheet has no .workbook
    back-reference, so add_format() cannot be called here.
    """
    ws.conditional_format(cell_range, {
        "type":     "cell",
        "criteria": ">",
        "value":    0,
        "format":   styles["cf_green"],
    })
    ws.conditional_format(cell_range, {
        "type":     "cell",
        "criteria": "<",
        "value":    0,
        "format":   styles["cf_red"],
    })


def _apply_3color_scale(ws, cell_range: str) -> None:
    """Apply a red → white → green 3-colour scale to a cell range."""
    ws.conditional_format(cell_range, {
        "type":       "3_color_scale",
        "min_color":  "#FF6666",
        "mid_color":  "#FFFFFF",
        "max_color":  "#66CC66",
        "mid_type":   "num",
        "mid_value":  0,
    })


# ===========================================================================
# Named table helper
# ===========================================================================

def _add_table(ws, first_row: int, first_col: int,
               last_row: int, last_col: int,
               columns: list[str],
               name: str | None = None) -> None:
    """
    Add a named Excel Table (TableStyleMedium2, Blue) to a worksheet.

    Parameters
    ----------
    ws         : xlsxwriter Worksheet
    first_row  : 0-based first row (header row)
    first_col  : 0-based first column
    last_row   : 0-based last row (last data row)
    last_col   : 0-based last column
    columns    : list of column header strings (must be unique)
    name       : optional table name (xlsxwriter auto-generates if None)
    """
    # Sanitise column names — Excel table column names must be unique strings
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
    """
    Write a percentage value to a cell, choosing green/red format explicitly.

    Used for isolated cells (e.g. Summary table data rows) where the value
    needs a guaranteed colour regardless of later CF pass order.
    For large column ranges, use _apply_sign_cf() instead.
    """
    if val is None or (isinstance(val, float) and pd.isna(val)):
        ws.write_blank(row, col, None, fmt_pct)
    elif val > 0:
        ws.write_number(row, col, val, fmt_pos)
    elif val < 0:
        ws.write_number(row, col, val, fmt_neg)
    else:
        ws.write_number(row, col, val, fmt_pct)


# ===========================================================================
# Data builders — pure functions, independently testable
# (no xlsxwriter dependencies — these are the canonical implementations)
# ===========================================================================

def build_summary_table(metrics: MetricsResult, model: Model) -> pd.DataFrame:
    """
    Build the two-row Performance Summary table.

    Columns: Portfolio | Start Date | End Date | Initial Balance | Final Balance |
             CAGR | Stdev | Best Year | Worst Year | Max Drawdown | Sharpe Ratio |
             Sortino Ratio | Market Correlation

    Start/End Date and start_balance come directly from Model.
    Both strategy and benchmark rows cover the same period.
    """
    start_bal  = model.start_balance
    start_date = str(model.start_date)
    end_date   = str(model.end_date)

    def _row(m: MetricsResult) -> dict:
        return {
            "Portfolio":          m.model_name,
            "Start Date":         start_date,
            "End Date":           end_date,
            "Initial Balance":    start_bal,
            "Final Balance":      start_bal * (1 + m.total_return),
            "CAGR":               m.cagr,
            "Stdev":              m.annualised_volatility,
            "Best Year":          m.best_year_return,
            "Worst Year":         m.worst_year_return,
            "Max Drawdown":       m.max_drawdown,
            "Sharpe Ratio":       m.sharpe,
            "Sortino Ratio":      m.sortino,
            "Market Correlation": m.market_correlation,
        }

    rows = [_row(metrics)]
    if metrics.benchmark_metrics is not None:
        rows.append(_row(metrics.benchmark_metrics))
    return pd.DataFrame(rows)


def build_metrics_table(metrics: MetricsResult, model: Model) -> pd.DataFrame:
    """Full Metric / Strategy / Benchmark table, four sections matching PV layout."""
    bm = metrics.benchmark_metrics
    start_bal = model.start_balance

    def _bm(attr, default=None):
        return getattr(bm, attr, default) if bm is not None else "N/A"

    rows = [
        {"Metric": "── Portfolio Performance ──",    "Strategy": "",   "Benchmark": ""},
        {"Metric": "Start Balance",                   "Strategy": start_bal,
                                                      "Benchmark": start_bal},
        {"Metric": "End Balance",                     "Strategy": start_bal * (1 + metrics.total_return),
                                                      "Benchmark": start_bal * (1 + _bm("total_return", 0.0)) if bm else "N/A"},
        {"Metric": "Annualized Return (CAGR)",        "Strategy": metrics.cagr,                 "Benchmark": _bm("cagr")},
        {"Metric": "Standard Deviation (annualized)", "Strategy": metrics.annualised_volatility, "Benchmark": _bm("annualised_volatility")},
        {"Metric": "Best Year",                       "Strategy": metrics.best_year_return,     "Benchmark": _bm("best_year_return")},
        {"Metric": "Worst Year",                      "Strategy": metrics.worst_year_return,    "Benchmark": _bm("worst_year_return")},
        {"Metric": "Maximum Drawdown",                "Strategy": metrics.max_drawdown,         "Benchmark": _bm("max_drawdown")},
        {"Metric": "Sharpe Ratio",                    "Strategy": metrics.sharpe,               "Benchmark": _bm("sharpe")},
        {"Metric": "Sortino Ratio",                   "Strategy": metrics.sortino,              "Benchmark": _bm("sortino")},
        {"Metric": "Market Correlation",              "Strategy": metrics.market_correlation,   "Benchmark": _bm("market_correlation")},
        {"Metric": "",                                "Strategy": "",   "Benchmark": ""},
        {"Metric": "── Risk and Return Metrics ──",  "Strategy": "",   "Benchmark": ""},
        {"Metric": "Arithmetic Mean (monthly)",       "Strategy": metrics.arithmetic_mean_period,   "Benchmark": _bm("arithmetic_mean_period")},
        {"Metric": "Arithmetic Mean (annualized)",    "Strategy": metrics.arithmetic_mean_annual,   "Benchmark": _bm("arithmetic_mean_annual")},
        {"Metric": "Geometric Mean (monthly)",        "Strategy": metrics.geometric_mean_period,    "Benchmark": _bm("geometric_mean_period")},
        {"Metric": "Geometric Mean (annualized)",     "Strategy": metrics.geometric_mean_annual,    "Benchmark": _bm("geometric_mean_annual")},
        {"Metric": "Standard Deviation (monthly)",    "Strategy": metrics.volatility_period,        "Benchmark": _bm("volatility_period")},
        {"Metric": "Downside Deviation (monthly)",    "Strategy": metrics.downside_deviation_period,"Benchmark": _bm("downside_deviation_period")},
        {"Metric": "Total Return",                    "Strategy": metrics.total_return,             "Benchmark": _bm("total_return")},
        {"Metric": "Simple Return",                   "Strategy": metrics.simple_return,            "Benchmark": _bm("simple_return")},
        {"Metric": "Beta",                            "Strategy": metrics.beta,                     "Benchmark": _bm("beta")},
        {"Metric": "Alpha (annualized)",              "Strategy": metrics.alpha,                    "Benchmark": _bm("alpha")},
        {"Metric": "R Squared",                       "Strategy": metrics.r_squared,                "Benchmark": _bm("r_squared")},
        {"Metric": "Treynor Ratio (%)",               "Strategy": metrics.treynor_ratio,            "Benchmark": _bm("treynor_ratio")},
        {"Metric": "Calmar Ratio",                    "Strategy": metrics.calmar_ratio,             "Benchmark": _bm("calmar_ratio")},
        {"Metric": "Active Return",                   "Strategy": metrics.active_return,            "Benchmark": "N/A"},
        {"Metric": "Tracking Error",                  "Strategy": metrics.tracking_error,           "Benchmark": "N/A"},
        {"Metric": "Information Ratio",               "Strategy": metrics.information_ratio,        "Benchmark": "N/A"},
        {"Metric": "Ulcer Index",                     "Strategy": metrics.ulcer_index,              "Benchmark": _bm("ulcer_index")},
        {"Metric": "Ulcer Performance Index",         "Strategy": metrics.ulcer_performance_index,  "Benchmark": _bm("ulcer_performance_index")},
        {"Metric": "",                                "Strategy": "",   "Benchmark": ""},
        {"Metric": "── Drawdown Detail ──",           "Strategy": "",   "Benchmark": ""},
        {"Metric": "Max Drawdown Start",              "Strategy": str(metrics.max_drawdown_start),  "Benchmark": str(_bm("max_drawdown_start", "N/A"))},
        {"Metric": "Max Drawdown End",                "Strategy": str(metrics.max_drawdown_end),    "Benchmark": str(_bm("max_drawdown_end", "N/A"))},
        {"Metric": "Max Drawdown Duration (periods)", "Strategy": metrics.max_drawdown_duration,    "Benchmark": _bm("max_drawdown_duration")},
        {"Metric": "",                                "Strategy": "",   "Benchmark": ""},
        {"Metric": "── Period Statistics ──",         "Strategy": "",   "Benchmark": ""},
        {"Metric": "Number of Periods",               "Strategy": metrics.num_periods,              "Benchmark": _bm("num_periods")},
        {"Metric": "Positive Periods",                "Strategy": metrics.positive_periods,         "Benchmark": _bm("positive_periods")},
        {"Metric": "Negative Periods",                "Strategy": metrics.negative_periods,         "Benchmark": _bm("negative_periods")},
        {"Metric": "Win Rate",                        "Strategy": metrics.win_rate,                 "Benchmark": _bm("win_rate")},
        {"Metric": "Average Gain",                    "Strategy": metrics.average_gain,             "Benchmark": _bm("average_gain")},
        {"Metric": "Average Loss",                    "Strategy": metrics.average_loss,             "Benchmark": _bm("average_loss")},
        {"Metric": "Gain/Loss Ratio",                 "Strategy": metrics.gain_loss_ratio,          "Benchmark": _bm("gain_loss_ratio")},
        {"Metric": "Best Period Return",              "Strategy": metrics.best_period_return,       "Benchmark": _bm("best_period_return")},
        {"Metric": "Worst Period Return",             "Strategy": metrics.worst_period_return,      "Benchmark": _bm("worst_period_return")},
        {"Metric": "Best Period Date",                "Strategy": str(metrics.best_period_date),    "Benchmark": str(_bm("best_period_date", "N/A"))},
        {"Metric": "Worst Period Date",               "Strategy": str(metrics.worst_period_date),   "Benchmark": str(_bm("worst_period_date", "N/A"))},
        {"Metric": "",                                "Strategy": "",   "Benchmark": ""},
        {"Metric": "── Annual Statistics ──",         "Strategy": "",   "Benchmark": ""},
        {"Metric": "Best Year Return",                "Strategy": metrics.best_year_return,         "Benchmark": _bm("best_year_return")},
        {"Metric": "Best Year",                       "Strategy": metrics.best_year,                "Benchmark": _bm("best_year")},
        {"Metric": "Worst Year Return",               "Strategy": metrics.worst_year_return,        "Benchmark": _bm("worst_year_return")},
        {"Metric": "Worst Year",                      "Strategy": metrics.worst_year,               "Benchmark": _bm("worst_year")},
    ]
    return pd.DataFrame(rows, columns=["Metric", "Strategy", "Benchmark"])


def build_annual_returns_table(result: BacktestResult, metrics: MetricsResult,
                               model: Model) -> pd.DataFrame:
    """Year × {strategy return, balance, benchmark return, balance, per-ticker returns}."""
    bm_ticker  = model.benchmark_ticker.ticker
    skip_keys  = {COL_KEY_MODEL, COL_KEY_OFFENSIVE, COL_KEY_DEFENSIVE}

    strat_annual = (1 + result.period_returns).resample("YE").prod() - 1
    strat_annual.index = strat_annual.index.year
    strat_balance = result.portfolio_value.resample("YE").last()
    strat_balance.index = strat_balance.index.year

    df = pd.DataFrame({
        "Year":             strat_annual.index,
        "Strategy Return":  strat_annual.values,
        "Strategy Balance": strat_balance.reindex(strat_annual.index).values,
    }).set_index("Year")

    has_bm = (
        result.annual_returns_df is not None
        and bm_ticker in result.annual_returns_df.columns
    )
    if has_bm:
        df["Benchmark Return"] = result.annual_returns_df[bm_ticker].reindex(df.index)
        if (result.portfolio_values_df is not None
                and bm_ticker in result.portfolio_values_df.columns):
            bm_balance = result.portfolio_values_df[bm_ticker].resample("YE").last()
            bm_balance.index = bm_balance.index.year
            df["Benchmark Balance"] = bm_balance.reindex(df.index)
        else:
            df["Benchmark Balance"] = float("nan")
    else:
        df["Benchmark Return"]  = float("nan")
        df["Benchmark Balance"] = float("nan")

    if result.annual_returns_df is not None:
        for col in result.annual_returns_df.columns:
            if col not in skip_keys and col != bm_ticker:
                df[f"{col} Return"] = result.annual_returns_df[col].reindex(df.index)

    return df


def build_monthly_returns_grid(period_returns: pd.Series, label: str) -> pd.DataFrame:
    """Pivot period_returns into a Year × Month calendar grid (Jan–Dec + Total)."""
    df = period_returns.to_frame("return")
    df["year"]  = df.index.year
    df["month"] = df.index.month

    pivot = df.pivot_table(index="year", columns="month", values="return", aggfunc="sum")
    month_map = {i: _MONTH_LABELS[i - 1] for i in range(1, 13)}
    pivot.rename(columns=month_map, inplace=True)

    for m in _MONTH_LABELS[:12]:
        if m not in pivot.columns:
            pivot[m] = float("nan")
    pivot = pivot[_MONTH_LABELS[:12]]
    pivot["Total"] = pivot.apply(lambda row: (1 + row.dropna()).prod() - 1, axis=1)

    logger.debug("build_monthly_returns_grid [%s]: %d years", label, len(pivot))
    return pivot


def build_drawdown_table(result: BacktestResult, model: Model) -> pd.DataFrame:
    """Per-period drawdown table: Date | Strategy Drawdown | Benchmark Drawdown."""
    bm_ticker = model.benchmark_ticker.ticker

    strat_dd = result.drawdown_df[COL_KEY_MODEL].copy()
    strat_dd.index = strat_dd.index.date
    strat_dd.index.name = "Date"
    df = strat_dd.rename("Strategy Drawdown").to_frame()

    has_bm = (
        result.drawdown_df is not None
        and bm_ticker in result.drawdown_df.columns
    )
    if has_bm:
        bm_dd = result.drawdown_df[bm_ticker].copy()
        bm_dd.index = bm_dd.index.date
        df["Benchmark Drawdown"] = bm_dd
    else:
        df["Benchmark Drawdown"] = float("nan")

    return df


def build_portfolio_table(result: BacktestResult, model: Model) -> pd.DataFrame:
    """
    Full period-by-period allocation audit trail, live periods only.

    Columns: Date | Portfolio Value | [Benchmark Value] | Period Return |
             Possession | Chosen Asset 1..N | Weight_{ticker}...
    """
    bm_ticker = model.benchmark_ticker.ticker
    live_idx  = result.portfolio_value.index

    df = pd.DataFrame({
        "Portfolio Value": result.portfolio_value,
        "Period Return":   result.period_returns,
        "Possession":      result.allocations.possession.reindex(live_idx),
    })

    has_bm = (
        result.portfolio_values_df is not None
        and bm_ticker in result.portfolio_values_df.columns
    )
    if has_bm:
        df.insert(1, "Benchmark Value",
                  result.portfolio_values_df[bm_ticker].reindex(live_idx))

    for col in result.allocations.chosen_assets.columns:
        df[col] = result.allocations.chosen_assets[col].reindex(live_idx)

    for ticker in result.allocations.weights.columns:
        df[f"Weight_{ticker}"] = result.allocations.weights[ticker].reindex(live_idx)

    df.index = df.index.date
    df.index.name = "Date"
    return df


# ===========================================================================
# Sheet writers
# ===========================================================================

def write_portfolio_sheet(wb, result: BacktestResult, model: Model, styles: dict) -> None:
    """
    Write the Portfolio sheet.

    Named table: tbl_portfolio.
    Possession column uses formula-based conditional formatting (orange =
    offensive, blue = defensive) so the user can modify rules in Excel.
    Period Return and Weight_ columns get sign-based green/red CF.
    """
    ws = wb.add_worksheet("Portfolio")

    df        = build_portfolio_table(result, model)
    headers   = ["Date"] + list(df.columns)
    n_cols    = len(headers)
    n_rows    = len(df)

    # Identify special columns (0-based indices in the final header list)
    possession_col = headers.index("Possession") if "Possession" in headers else None
    pct_col_indices = [i for i, h in enumerate(headers)
                       if h == "Period Return" or h.startswith("Weight_")]
    curr_col_indices = [i for i, h in enumerate(headers)
                        if h in ("Portfolio Value", "Benchmark Value")]

    # --- Header row (row 0) ---
    for col_idx, col_name in enumerate(headers):
        ws.write(0, col_idx, col_name, styles["header"])

    # --- Data rows ---
    for row_idx, (date_val, row) in enumerate(df.iterrows(), start=1):
        for col_idx, col_name in enumerate(headers):
            if col_name == "Date":
                ws.write_string(row_idx, col_idx, str(date_val), styles["date_fmt"])

            elif col_idx in curr_col_indices:
                val = row[col_name]
                if pd.isna(val):
                    ws.write_blank(row_idx, col_idx, None, styles["currency"])
                else:
                    ws.write_number(row_idx, col_idx, val, styles["currency"])

            elif col_idx in pct_col_indices:
                val = row[col_name]
                if pd.isna(val):
                    ws.write_blank(row_idx, col_idx, None, styles["percent"])
                else:
                    ws.write_number(row_idx, col_idx, val, styles["percent"])

            elif col_name == "Possession":
                val = row[col_name]
                ws.write(row_idx, col_idx, val if val else "", styles["default"])

            else:
                val = row.get(col_name, "")
                if not isinstance(val, str) and pd.isna(val):
                    ws.write_blank(row_idx, col_idx, None, styles["default"])
                else:
                    ws.write(row_idx, col_idx, val, styles["default"])

    # --- Named table ---
    _add_table(ws, 0, 0, n_rows, n_cols - 1, headers, name="tbl_portfolio")

    # --- Column widths ---
    ws.set_column(0, 0, 14)   # Date
    for col_idx, col_name in enumerate(headers):
        if col_name in ("Portfolio Value", "Benchmark Value"):
            ws.set_column(col_idx, col_idx, 18)
        elif col_name in ("Period Return", "Possession"):
            ws.set_column(col_idx, col_idx, 16)
        elif col_name.startswith("Weight_"):
            ws.set_column(col_idx, col_idx, 14)
        elif col_idx > 0:
            ws.set_column(col_idx, col_idx, 16)

    # --- Conditional formatting ---
    # Sign-based green/red font on Period Return and Weight_ columns
    if n_rows > 0:
        for col_idx in pct_col_indices:
            from xlsxwriter.utility import xl_rowcol_to_cell
            col_range = f"{xl_rowcol_to_cell(1, col_idx)}:{xl_rowcol_to_cell(n_rows, col_idx)}"
            _apply_sign_cf(ws, col_range, styles)

        # Possession: formula-based orange (offensive) / blue (defensive)
        if possession_col is not None:
            from xlsxwriter.utility import xl_col_to_name
            poss_col_letter = xl_col_to_name(possession_col)
            poss_range = f"A2:{_xl_col(n_cols - 1)}{n_rows + 1}"

            ws.conditional_format(poss_range, {
                "type":     "formula",
                "criteria": f'=${poss_col_letter}2="offensive"',
                "format":   styles["cf_off_bg"],
            })
            ws.conditional_format(poss_range, {
                "type":     "formula",
                "criteria": f'=${poss_col_letter}2="defensive"',
                "format":   styles["cf_def_bg"],
            })


def write_summary_sheet(wb, result: BacktestResult, metrics: MetricsResult,
                        model: Model, styles: dict) -> None:
    """
    Write the Summary sheet.

    Section 1: Performance Summary table (tbl_summary).
    Section 2: Portfolio Growth line chart referencing Portfolio sheet columns.
    """
    ws = wb.add_worksheet("Summary")

    summary_df = build_summary_table(metrics, model)
    headers    = list(summary_df.columns)
    n_data     = len(summary_df)

    pct_summary_cols  = {"CAGR", "Stdev", "Best Year", "Worst Year",
                         "Max Drawdown", "Market Correlation"}
    curr_summary_cols = {"Initial Balance", "Final Balance"}

    # Row 0: section label — Heading 1 style, written only in col 0 (not merged)
    ws.write(0, 0, "Performance Summary", styles["heading1"])

    # Row 1: header row
    for col_idx, col_name in enumerate(headers):
        ws.write(1, col_idx, col_name, styles["header"])

    # Rows 2+: data
    for row_offset, (_, row) in enumerate(summary_df.iterrows()):
        excel_row = 2 + row_offset
        for col_idx, col_name in enumerate(headers):
            val = row[col_name]
            if col_name in pct_summary_cols:
                _write_pct(ws, excel_row, col_idx, val,
                           styles["percent"], styles["pct_pos"], styles["pct_neg"])
            elif col_name in curr_summary_cols:
                ws.write_number(excel_row, col_idx, val, styles["currency"])
            elif col_name in ("Sharpe Ratio", "Sortino Ratio"):
                ws.write_number(excel_row, col_idx, val, styles["ratio"])
            elif col_name in ("Start Date", "End Date"):
                ws.write_string(excel_row, col_idx, str(val), styles["default"])
            else:
                ws.write(excel_row, col_idx, val, styles["default"])

    last_data_row = 1 + n_data   # 0-based
    _add_table(ws, 1, 0, last_data_row, len(headers) - 1,
               headers, name="tbl_summary")

    # Column widths: Portfolio name wider, all others 12
    ws.set_column(0, 0, 20)   # Portfolio name column
    for col_idx in range(1, len(headers)):
        ws.set_column(col_idx, col_idx, 12)

    # --- Portfolio Growth chart ---
    # Referencing Portfolio sheet by name — no worksheet object needed.
    port_df      = build_portfolio_table(result, model)
    port_headers = ["Date"] + list(port_df.columns)
    n_port       = len(port_df)

    pv_col   = port_headers.index("Portfolio Value")   # 0-based
    has_bm   = "Benchmark Value" in port_headers
    bm_col   = port_headers.index("Benchmark Value") if has_bm else None
    date_col = port_headers.index("Date")              # always 0

    chart = wb.add_chart({"type": "line"})
    chart.add_series({
        "name":       metrics.model_name,
        "values":     ["Portfolio", 1, pv_col, n_port, pv_col],
        "categories": ["Portfolio", 1, date_col, n_port, date_col],
    })
    if has_bm and bm_col is not None:
        bm_name = (metrics.benchmark_metrics.model_name
                   if metrics.benchmark_metrics else "Benchmark")
        chart.add_series({
            "name":       bm_name,
            "values":     ["Portfolio", 1, bm_col, n_port, bm_col],
            "categories": ["Portfolio", 1, date_col, n_port, date_col],
        })

    chart.set_title({"name": "Portfolio Growth"})
    chart.set_x_axis({"name": "Month", "label_position": "low"})
    chart.set_y_axis({"name": "Balance", "num_format": "$#,##0"})
    chart.set_legend({"position": "bottom"})
    # 10" wide × 5" tall. xlsxwriter default chart size is 480×288 pts (6.67"×4").
    # x_scale = 10/6.67 ≈ 1.5, y_scale = 5/4 = 1.25 — but the simpler/exact
    # approach is set_size with explicit pixel dimensions (96 dpi):
    # 10" × 96 = 960px wide, 5" × 96 = 480px tall.
    chart.set_size({"width": 960, "height": 480})

    chart_anchor_row = last_data_row + 2
    # x_offset of 36px ≈ 0.375" nudges the chart off the left edge.
    # A standard Excel column at default width (8.43 chars) is ~64px, so
    # 36px is roughly half a column — matches the requested ~0.5" offset.
    ws.insert_chart(chart_anchor_row, 0, chart, {"x_offset": 36, "y_offset": 4})


def write_metrics_sheet(wb, metrics: MetricsResult, model: Model,
                        styles: dict) -> None:
    """
    Write the Metrics sheet.

    Full Metric / Strategy / Benchmark table, four labelled sections.
    Named table: tbl_metrics.
    Section header rows use a dark background with white text.
    Numeric values use the appropriate number format; sign-based CF applied
    to the Strategy and Benchmark value columns for all percentage rows.
    """
    ws  = wb.add_worksheet("Metrics")
    df  = build_metrics_table(metrics, model)
    n   = len(df)

    section_markers = {
        "── Portfolio Performance ──", "── Risk and Return Metrics ──",
        "── Drawdown Detail ──", "── Period Statistics ──",
        "── Annual Statistics ──",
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

    # Row 0: header row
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
                ws.write(excel_row, col_idx, val if val is not None else "", styles["default"])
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


def write_annual_returns_sheet(wb, result: BacktestResult,
                                metrics: MetricsResult, model: Model,
                                styles: dict) -> None:
    """
    Write the Annual Returns sheet. Named table: tbl_annual_returns.

    Sign-based green/red CF applied to all Return columns.
    """
    ws = wb.add_worksheet("Annual Returns")

    df = build_annual_returns_table(result, metrics, model)
    df = df.reset_index()   # Year becomes a column

    return_cols  = [c for c in df.columns if "Return" in c]
    balance_cols = [c for c in df.columns if "Balance" in c]
    headers      = list(df.columns)
    n_rows       = len(df)

    # Header row (row 0)
    for col_idx, col_name in enumerate(headers):
        ws.write(0, col_idx, col_name, styles["header"])

    # Data rows
    for row_idx, (_, row) in enumerate(df.iterrows(), start=1):
        for col_idx, col_name in enumerate(headers):
            val = row[col_name]
            if col_name == "Year":
                ws.write_number(row_idx, col_idx, int(val), styles["integer"])
            elif col_name in return_cols:
                if pd.notna(val):
                    ws.write_number(row_idx, col_idx, val, styles["percent"])
                else:
                    ws.write_blank(row_idx, col_idx, None, styles["percent"])
            elif col_name in balance_cols:
                if pd.notna(val):
                    ws.write_number(row_idx, col_idx, val, styles["currency"])
                else:
                    ws.write_blank(row_idx, col_idx, None, styles["currency"])
            else:
                ws.write(row_idx, col_idx, val, styles["default"])

    _add_table(ws, 0, 0, n_rows, len(headers) - 1, headers,
               name="tbl_annual_returns")

    ws.set_column(0, 0, 8)   # Year
    for col_idx in range(1, len(headers)):
        ws.set_column(col_idx, col_idx, 18)

    # Sign CF on all Return columns
    if n_rows > 0:
        for col_idx, col_name in enumerate(headers):
            if col_name in return_cols:
                col_range = f"{_xl_col(col_idx)}2:{_xl_col(col_idx)}{n_rows + 1}"
                _apply_sign_cf(ws, col_range, styles)


def write_monthly_returns_sheet(wb, result: BacktestResult,
                                 metrics: MetricsResult, model: Model,
                                 styles: dict) -> None:
    """
    Write the Monthly Returns sheet.

    Two calendar grids (strategy then benchmark), each a named table.
    Conditional formatting:
      - 3-colour scale (red→white→green) on Jan–Dec data cells.
      - Separate 3-colour scale on Total column.
      - Sign-based green/red font on all data cells (layered over the scale).
    """
    ws = wb.add_worksheet("Monthly Returns")

    def _write_grid(grid: pd.DataFrame, label: str,
                    table_name: str, start_row: int) -> int:
        """Write one calendar grid; return the next available row (0-based)."""
        n_years = len(grid)

        # Label row
        ws.write(start_row, 0, label, styles["bold"])

        header_row = start_row + 1
        data_start = start_row + 2
        data_end   = data_start + n_years - 1   # inclusive

        # Header
        ws.write(header_row, 0, "Year", styles["month_hdr"])
        for col_offset, col_name in enumerate(_MONTH_LABELS, start=1):
            ws.write(header_row, col_offset, col_name, styles["month_hdr"])

        # Data
        for row_offset, (year, row) in enumerate(grid.iterrows()):
            excel_row = data_start + row_offset
            ws.write_number(excel_row, 0, int(year), styles["integer"])
            for col_offset, col_name in enumerate(_MONTH_LABELS, start=1):
                val = row.get(col_name, float("nan"))
                if pd.isna(val):
                    ws.write_blank(excel_row, col_offset, None, styles["month_pct"])
                else:
                    ws.write_number(excel_row, col_offset, val, styles["month_pct"])

        # Named table: header row through last data row, cols A–N (0–13)
        _add_table(ws, header_row, 0, data_end, 13,
                   ["Year"] + _MONTH_LABELS, name=table_name)

        # Conditional formatting on data cells only (data_start through data_end)
        if n_years > 0:
            # Jan–Dec: 3-colour scale (cols 1–12, B–M)
            month_range = (f"{_xl_col(1)}{data_start + 1}:"
                           f"{_xl_col(12)}{data_end + 1}")
            _apply_3color_scale(ws, month_range)
            _apply_sign_cf(ws, month_range, styles)

            # Total: separate 3-colour scale (col 13, N)
            total_range = (f"{_xl_col(13)}{data_start + 1}:"
                           f"{_xl_col(13)}{data_end + 1}")
            _apply_3color_scale(ws, total_range)
            _apply_sign_cf(ws, total_range, styles)

        return data_end + 2   # next available row (with one blank separator)

    strategy_grid = build_monthly_returns_grid(result.period_returns, "strategy")
    next_row = _write_grid(strategy_grid, metrics.model_name,
                           "tbl_monthly_strategy", start_row=0)

    bm_ticker = model.benchmark_ticker.ticker
    has_bm = (
        result.period_returns_df is not None
        and bm_ticker in result.period_returns_df.columns
    )
    if has_bm:
        bm_returns = result.period_returns_df[bm_ticker]
        bm_grid = build_monthly_returns_grid(bm_returns, "benchmark")
        bm_name = (metrics.benchmark_metrics.model_name
                   if metrics.benchmark_metrics else "Benchmark")
        _write_grid(bm_grid, bm_name, "tbl_monthly_benchmark", start_row=next_row)

    ws.set_column(0, 0, 8)    # Year
    ws.set_column(1, 13, 9)   # Jan–Total


def write_drawdowns_sheet(wb, result: BacktestResult,
                           metrics: MetricsResult, model: Model, styles: dict) -> None:
    """
    Write the Drawdowns sheet.

    Chart at top (A1), data table below.
    Named table: tbl_drawdowns.
    Sign-based CF on drawdown columns (all values ≤ 0, so only red triggers).
    """
    ws = wb.add_worksheet("Drawdowns")

    dd_df = build_drawdown_table(result, model)
    n     = len(dd_df)

    # Chart occupies rows 0–21 (approx 22 rows at default height).
    # Data table starts below to avoid overlap.
    CHART_ROWS   = 22
    data_start   = CHART_ROWS + 1   # 0-based header row

    headers = ["Date", "Strategy Drawdown", "Benchmark Drawdown"]

    # Header row
    for col_idx, col_name in enumerate(headers):
        ws.write(data_start, col_idx, col_name, styles["header"])

    # Data rows
    for row_offset, (date_val, row) in enumerate(dd_df.iterrows()):
        excel_row = data_start + 1 + row_offset
        ws.write_string(excel_row, 0, str(date_val), styles["date_fmt"])

        strat_dd = row["Strategy Drawdown"]
        if pd.notna(strat_dd):
            ws.write_number(excel_row, 1, strat_dd, styles["percent"])
        else:
            ws.write_blank(excel_row, 1, None, styles["percent"])

        bm_dd = row.get("Benchmark Drawdown")
        if pd.notna(bm_dd):
            ws.write_number(excel_row, 2, bm_dd, styles["percent"])
        else:
            ws.write_blank(excel_row, 2, None, styles["percent"])

    last_data_row = data_start + n   # 0-based, inclusive
    _add_table(ws, data_start, 0, last_data_row, 2, headers,
               name="tbl_drawdowns")

    ws.set_column(0, 0, 14)
    ws.set_column(1, 2, 22)

    # Sign CF — all drawdown values are ≤ 0, so only red triggers; still apply
    # both rules so the table is self-consistent if values are unexpectedly zero.
    if n > 0:
        for col_idx in (1, 2):
            col_range = (f"{_xl_col(col_idx)}{data_start + 2}:"
                         f"{_xl_col(col_idx)}{last_data_row + 1}")
            _apply_sign_cf(ws, col_range, styles)

    # --- Drawdowns line chart ---
    chart = wb.add_chart({"type": "line"})
    chart.add_series({
        "name":       "Strategy Drawdown",
        "values":     ["Drawdowns", data_start + 1, 1, last_data_row, 1],
        "categories": ["Drawdowns", data_start + 1, 0, last_data_row, 0],
    })
    chart.add_series({
        "name":       "Benchmark Drawdown",
        "values":     ["Drawdowns", data_start + 1, 2, last_data_row, 2],
        "categories": ["Drawdowns", data_start + 1, 0, last_data_row, 0],
    })

    chart.set_title({"name": "Drawdowns"})
    chart.set_x_axis({"name": "Month", "label_position": "low"})
    chart.set_y_axis({"name": "Drawdown", "num_format": "0.00%"})
    chart.set_legend({"position": "bottom"})
    chart.set_size({"x_scale": 2, "y_scale": 1.5})

    ws.insert_chart(0, 0, chart)


# ===========================================================================
# Internal utilities
# ===========================================================================

def _xl_col(col_idx: int) -> str:
    """Convert 0-based column index to Excel column letter(s)."""
    from xlsxwriter.utility import xl_col_to_name
    return xl_col_to_name(col_idx)