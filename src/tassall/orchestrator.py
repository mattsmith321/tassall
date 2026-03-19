from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from tassall.contracts import (
    AllocationSeries, BacktestResult, DecisionData, IndicatorData,
    MetricsResult, Model, PriceData, SignalData,
)
from tassall.market_data import build_registry, build_fetcher, MarketData
from tassall.model_store.model_store import ModelStore
from tassall.strategies import STRATEGY_REGISTRY
from tassall.indicators.indicators import IndicatorLayer
from tassall.signals.signals import SignalLayer
from tassall.decisions.decisions import DecisionLayer
from tassall.allocation.allocation import AllocationLayer
from tassall.simulation.simulation import SimulationLayer
from tassall.analytics.analytics import AnalyticsLayer

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Sub-monthly trading frequency aliases.
# ---------------------------------------------------------------------------
_SUB_MONTHLY_FREQUENCIES: frozenset[str] = frozenset({
    "D", "B",
    "W", "W-MON", "W-TUE", "W-WED", "W-THU", "W-FRI",
    "QS", "Q",
})

_SUB_MONTHLY_LBP_UNITS: frozenset[str] = frozenset({"D", "B", "W"})


class FrequencyCompatibilityError(ValueError):
    """
    Raised when monthly-native source data is combined with a model
    configuration that requires sub-monthly resolution.

    Caught per-model in Orchestrator.run() — one model's incompatibility
    does not abort the batch run.
    """


class Orchestrator:
    def __init__(
        self,
        cache_dir: Path = Path("data/cache"),
        force_refresh: bool = False,
    ) -> None:
        self.model_store = ModelStore()

        self._registry = build_registry()
        fetcher = build_fetcher(
            registry=self._registry,
            cache_dir=cache_dir,
            force_refresh=force_refresh,
        )
        self.market_data = MarketData(fetcher=fetcher, registry=self._registry)
        self.indicator_layer = IndicatorLayer()
        self.signal_layer = SignalLayer()
        self.decision_layer = DecisionLayer()
        self.allocation_layer = AllocationLayer()
        self.simulation_layer = SimulationLayer()
        self.analytics_layer = AnalyticsLayer()

    def run(
        self,
        model_names: list[str],
        config_dir: Path | None = None,
        dump_excel: bool = False,
        output_dir: Path = Path("outputs"),
    ) -> None:
        for model_name in model_names:
            try:
                config = self.model_store.load(model_name, config_dir=config_dir)

                strategy_class = STRATEGY_REGISTRY.get(config.strategy)
                if strategy_class is None:
                    raise ValueError(
                        f"Unknown strategy: '{config.strategy}'. "
                        f"Registered: {list(STRATEGY_REGISTRY.keys())}"
                    )

                prices = self.market_data.fetch(config)

                Orchestrator.validate_frequency_compatibility(prices, config)

                indicators = self.indicator_layer.compute(prices, config)

                signals = self.signal_layer.compute(indicators, config)

                decisions = self.decision_layer.compute(signals, config)

                allocation = self.allocation_layer.compute(decisions, config)

                result = self.simulation_layer.run(
                    allocation, prices, signals, decisions, config
                )

                metrics = self.analytics_layer.compute(result, config)

                # --- Console output ---
                print(f"[{model_name}] PriceData:    {len(prices.tickers)} tickers, "
                      f"{prices.date_range[0]} → {prices.date_range[1]}, "
                      f"{len(prices.prices)} rows")
                for universe, df in indicators.by_universe.items():
                    n_valid = df.dropna().shape[0] if not df.empty else 0
                    print(f"[{model_name}] Indicators [{universe}]: "
                          f"{df.shape[1]} columns, {n_valid} non-warmup rows")
                poss_df = signals.by_universe["possession"]
                off_df  = signals.by_universe["offensive"]
                def_df  = signals.by_universe["defensive"]
                print(f"[{model_name}] Signals [possession]: "
                      f"offensive={( poss_df['next_possession'] == 'offensive').sum()}, "
                      f"defensive={(poss_df['next_possession'] == 'defensive').sum()} periods")
                print(f"[{model_name}] Signals [offensive]:  "
                      f"{off_df['next_asset_1'].dropna().nunique()} unique asset(s) selected")
                print(f"[{model_name}] Signals [defensive]:  "
                      f"{def_df['next_asset_1'].dropna().nunique()} unique asset(s) selected")
                n_overrides = decisions.decisions["overridden"].eq(True).sum()
                print(f"[{model_name}] Decisions:    "
                      f"best_asset={decisions.decisions['final_reason'].eq('best_asset').sum()}, "
                      f"overrides={n_overrides} periods")

                live_weights = allocation.weights.dropna(how="all")
                n_offensive  = (allocation.possession == "offensive").sum()
                n_defensive  = (allocation.possession == "defensive").sum()
                first_weight_date = live_weights.index[0].date() if not live_weights.empty else "n/a"
                print(f"[{model_name}] Allocation:   "
                      f"offensive={n_offensive}, defensive={n_defensive} periods, "
                      f"first weight date={first_weight_date}")

                print(f"[{model_name}] Simulation:   "
                      f"start={result.portfolio_value.iloc[0]:,.2f}, "
                      f"end={result.portfolio_value.iloc[-1]:,.2f}, "
                      f"periods={len(result.portfolio_value)}")

                print(f"[{model_name}] Analytics:    "
                      f"CAGR={metrics.cagr:.2%}, "
                      f"Sharpe={metrics.sharpe:.2f}, "
                      f"MaxDD={metrics.max_drawdown:.2%}")

                bm = metrics.benchmark_metrics
                if bm is not None:
                    print(f"[{model_name}] Benchmark [{bm.model_name}]: "
                          f"CAGR={bm.cagr:.2%}, "
                          f"Sharpe={bm.sharpe:.2f}, "
                          f"MaxDD={bm.max_drawdown:.2%}")

                if dump_excel:
                    _dump_debug_excel(
                        model_name=model_name,
                        prices=prices,
                        indicators=indicators,
                        signals=signals,
                        decisions=decisions,
                        allocation=allocation,
                        result=result,
                        metrics=metrics,
                        output_dir=output_dir,
                    )

            except Exception as e:
                logger.exception(f"[{model_name}] failed")
                print(f"ERROR [{model_name}]: {e}")
                continue

    @staticmethod
    def validate_frequency_compatibility(prices: PriceData, model: Model) -> None:
        """
        Assert that source data frequencies are compatible with the model's
        trading frequency and indicator lookback units.

        Raises FrequencyCompatibilityError if any incompatibility is detected.
        """
        monthly_tickers = [
            ticker
            for ticker, freq in prices.source_frequencies.items()
            if freq == "ME"
        ]

        if not monthly_tickers:
            return

        if model.trading_frequency in _SUB_MONTHLY_FREQUENCIES:
            raise FrequencyCompatibilityError(
                f"Model '{model.name}' uses trading_frequency='{model.trading_frequency}' "
                f"but the following tickers are from monthly-native sources and cannot "
                f"support sub-monthly trading: {sorted(monthly_tickers)}. "
                f"Set trading_frequency to 'ME' or switch to a daily data source."
            )

        from tassall.contracts import Universe
        all_lbp_units: set[str] = set()
        for universe in Universe:
            _, units, _, _ = model.lbp(universe)
            all_lbp_units.update(units)

        bad_units = all_lbp_units & _SUB_MONTHLY_LBP_UNITS
        if bad_units:
            raise FrequencyCompatibilityError(
                f"Model '{model.name}' uses LBP unit(s) {sorted(bad_units)} "
                f"which require sub-monthly data resolution, but the following "
                f"tickers are from monthly-native sources: {sorted(monthly_tickers)}. "
                f"Use only 'M' (monthly) LBP units with monthly-native sources."
            )


# ---------------------------------------------------------------------------
# Debug Excel dump — raw layer output, no computation, no formatting.
# Triggered by --dump-excel / dump_excel=True. Not part of the Presentation
# layer — zero computed columns, zero formulas, no aggregation.
# ---------------------------------------------------------------------------

def _dump_debug_excel(
    model_name: str,
    prices: PriceData,
    indicators: IndicatorData,
    signals: SignalData,
    decisions: DecisionData,
    allocation: AllocationSeries,
    result: BacktestResult,
    metrics: MetricsResult,
    output_dir: Path,
) -> None:
    """
    Write a single timestamped .xlsx file containing raw DataFrame output
    from every completed layer. One sheet per DataFrame.

    Sheet inventory:
      prices            — PriceData.prices (adj_close, date × ticker)
      returns           — PriceData.returns (daily returns, date × ticker)
      availability      — PriceData.availability as 0/1 (date × ticker)
      ind_possession    — IndicatorData possession universe (flattened columns)
      ind_offensive     — IndicatorData offensive universe (flattened columns)
      ind_defensive     — IndicatorData defensive universe (flattened columns)
      sig_possession    — SignalData possession (next_possession column)
      sig_offensive     — SignalData offensive (next_asset_1..N columns)
      sig_defensive     — SignalData defensive (next_asset_1..N columns)
      dec_decisions     — DecisionData.decisions audit trail (all four columns)
      dec_assets        — DecisionData.final_assets (final_asset_1..N columns)
      dec_possession    — DecisionData.final_possession as a single-column DataFrame
      alloc_weights     — AllocationSeries.weights
      alloc_possession  — AllocationSeries.possession
      alloc_assets      — AllocationSeries.chosen_assets
      alloc_signal_period — AllocationSeries.signal_period
      sim_portfolio_value — BacktestResult.portfolio_value
      sim_period_returns  — BacktestResult.period_returns
      analytics_strategy  — MetricsResult scalar fields as metric/value rows
      analytics_benchmark — benchmark_metrics scalar fields (if non-None)

    IndicatorData MultiIndex columns are flattened to "ticker|indicator"
    strings so Excel renders a single readable header row.

    Output path: {output_dir}/{model_name}_debug_{YYYYMMDDTHHMMSS}.xlsx
    """
    try:
        import xlsxwriter  # noqa: F401 — presence check before doing any work
    except ImportError:
        logger.error(
            "xlsxwriter is required for --dump-excel. "
            "Install with: python -m pip install xlsxwriter"
        )
        return

    import pandas as pd

    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    path = output_dir / f"{model_name}_debug_{timestamp}.xlsx"

    sheets: dict[str, pd.DataFrame] = {}

    # Market Data layer
    sheets["prices"]       = prices.prices
    sheets["returns"]      = prices.returns
    sheets["availability"] = prices.availability.astype(int)  # bool → 0/1

    # Indicator layer — flatten MultiIndex columns to "ticker|indicator"
    for universe, df in indicators.by_universe.items():
        flat = df.copy()
        flat.columns = [f"{t}|{i}" for t, i in flat.columns]
        sheets[f"ind_{universe}"] = flat

    # Signal layer
    for universe, df in signals.by_universe.items():
        sheets[f"sig_{universe}"] = df

    # Decision layer
    sheets["dec_decisions"]  = decisions.decisions
    sheets["dec_assets"]     = decisions.final_assets
    sheets["dec_possession"] = decisions.final_possession.rename("final_possession").to_frame()

    # Allocation layer
    sheets["alloc_weights"]       = allocation.weights
    sheets["alloc_possession"]    = allocation.possession.rename("possession").to_frame()
    sheets["alloc_assets"]        = allocation.chosen_assets
    sheets["alloc_signal_period"] = allocation.signal_period.rename("signal_period").to_frame()

    # Simulation layer
    sheets["sim_portfolio_value"] = result.portfolio_value.rename("portfolio_value").to_frame()
    sheets["sim_period_returns"]  = result.period_returns.rename("period_return").to_frame()

    # Analytics layer — flatten MetricsResult to metric/value rows.
    # parameters dict is serialised as JSON-like string; benchmark_metrics
    # gets its own sheet rather than being nested here.
    sheets["analytics_strategy"]  = _metrics_to_df(metrics)
    if metrics.benchmark_metrics is not None:
        sheets["analytics_benchmark"] = _metrics_to_df(metrics.benchmark_metrics)

    with pd.ExcelWriter(path, engine="xlsxwriter") as writer:
        for sheet_name, df in sheets.items():
            df_out = _strip_time_from_index(df)
            df_out.to_excel(writer, sheet_name=sheet_name, index=True)
            _autofit_columns(writer, sheet_name, df_out)

    print(f"[{model_name}] Debug Excel written → {path}")
    logger.info("Debug Excel written: %s", path)


def _metrics_to_df(metrics: MetricsResult) -> "pd.DataFrame":
    """
    Flatten a MetricsResult into a two-column DataFrame suitable for Excel.

    Columns: "Metric", "Value"
    One row per scalar field. Excluded fields:
      - parameters  (dict — serialised separately as a string row)
      - benchmark_metrics  (recursive MetricsResult — gets its own sheet)

    The parameters dict is included as a single string row at the top so
    the sheet is self-contained for debugging without being unreadable.
    """
    import pandas as pd
    from dataclasses import fields as dc_fields

    rows = []
    skip = {"benchmark_metrics"}

    for f in dc_fields(metrics):
        if f.name in skip:
            continue
        val = getattr(metrics, f.name)
        if f.name == "parameters":
            # Render as a compact string — enough for debugging
            val = str(val)
        rows.append({"Metric": f.name, "Value": val})

    return pd.DataFrame(rows).set_index("Metric")


def _strip_time_from_index(df: "pd.DataFrame") -> "pd.DataFrame":
    """
    Return a copy of df with its DatetimeIndex converted to date-only
    (YYYY-MM-DD) so Excel renders clean date values without a time component.
    Non-DatetimeIndex objects are returned unchanged.
    The underlying DataFrame in memory is not modified.
    """
    import pandas as pd
    if isinstance(df.index, pd.DatetimeIndex):
        out = df.copy()
        out.index = df.index.date
        out.index.name = df.index.name or "date"
        return out
    return df


def _autofit_columns(writer: "pd.ExcelWriter", sheet_name: str, df: "pd.DataFrame") -> None:
    """
    Set each column width to the maximum content length in that column,
    capped at 50 characters. Freeze the top row and index column.
    Operates on an xlsxwriter Worksheet via the ExcelWriter's book handle.

    xlsxwriter does not introspect written cell values, so widths are derived
    directly from the DataFrame and its index before writing completes.
    """
    import pandas as pd

    ws = writer.sheets[sheet_name]

    ws.freeze_panes(1, 1)  # freeze row 1 (header) and col 0 (index)

    # Index column — column 0 in the sheet
    index_width = max(len(str(v)) for v in df.index)
    index_width = min(max(index_width, len(str(df.index.name or "date"))) + 2, 50)
    ws.set_column(0, 0, index_width)

    # Data columns — start at sheet column 1
    for col_idx, col_name in enumerate(df.columns, start=1):
        header_len = len(str(col_name))
        data_len = df[col_name].astype(str).str.len().max() if len(df) > 0 else 0
        data_len = int(data_len) if not pd.isna(data_len) else 0
        width = min(max(header_len, data_len) + 2, 50)
        ws.set_column(col_idx, col_idx, width)