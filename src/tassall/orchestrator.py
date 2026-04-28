from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from tassall.contracts import AllocationSeries, DecisionData, IndicatorData, Model, PriceData, RunContext, SignalData
from tassall.market_data import build_registry, build_fetcher, MarketData
from tassall.model_store.model_store import ModelStore
from tassall.strategies import STRATEGY_REGISTRY
from tassall.indicators.indicators import IndicatorLayer
from tassall.signals.signals import SignalLayer
from tassall.decisions.decisions import DecisionLayer
from tassall.allocation.allocation import AllocationLayer
from tassall.simulation.simulation import SimulationLayer
from tassall.analytics.analytics import AnalyticsLayer
from tassall.presentation.excel import ExcelPresenter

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
        self.excel_presenter = ExcelPresenter()

    def run(
        self,
        model_names: list[str],
        config_dir: Path | None = None,
        dump_excel: bool = False,
        generate_excel: bool = False,
        output_dir: Path = Path("outputs"),
    ) -> None:
        for model_name in model_names:
            try:
                # --- Generate run_id once per model run ---
                # Format: {ModelName}_Results_{YYYYMMDDTHHMMSS}
                # Used for both the presentation Excel and debug Excel filenames.
                timestamp = datetime.now().strftime("%Y%m%dT%H%M%S")
                run_id = f"{model_name}_Results_{timestamp}"
                logger.info("[%s] run_id=%s", model_name, run_id)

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
                    allocation=allocation,
                    prices=prices,
                    indicators=indicators,
                    signals=signals,
                    decisions=decisions,
                    model=config,
                )

                run_context = RunContext(
                    run_id=run_id,
                    timestamp=datetime.now(),
                )

                metrics = self.analytics_layer.compute(result, config, run_context)

                print(f"[{model_name}] PriceData:    {len(prices.tickers)} tickers, "
                      f"{prices.date_range[0]} -> {prices.date_range[1]}, "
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
                      f"portfolio end={result.portfolio_value.iloc[-1]:.2f}, "
                      f"periods={len(result.portfolio_value)}")
                print(f"[{model_name}] Analytics:    "
                      f"CAGR={metrics.cagr:.4f}, Sharpe={metrics.sharpe:.4f}, "
                      f"MaxDD={metrics.max_drawdown:.4f}")
                print(f"[{model_name}] Analytics:    "
                      f"{config.start_date},{config.end_date},"
                      f"{config.start_balance:.0f},{result.portfolio_value.iloc[-1]:.0f},"
                      f"{metrics.cagr:.4f},{metrics.annualised_volatility:.4f},"
                      f"{metrics.best_year_return:.4f},{metrics.worst_year_return:.4f},"
                      f"{metrics.max_drawdown:.4f},"
                      f"{metrics.sharpe:.4f},{metrics.sortino:.4f},"
                      f"{metrics.market_correlation:.4f}")


                if dump_excel:
                    _dump_debug_excel(
                        run_id=run_id,
                        model_name=model_name,
                        prices=prices,
                        indicators=indicators,
                        signals=signals,
                        decisions=decisions,
                        allocation=allocation,
                        result=result,
                        output_dir=output_dir,
                    )

                if generate_excel:
                    output_dir.mkdir(parents=True, exist_ok=True)
                    self.excel_presenter.render(result, metrics, model=config, output_dir=output_dir)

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
# File name: {run_id}_Debug.xlsx
# ---------------------------------------------------------------------------

def _dump_debug_excel(
    run_id: str,
    model_name: str,
    prices: PriceData,
    indicators: IndicatorData,
    signals: SignalData,
    decisions: DecisionData,
    allocation: AllocationSeries,
    result,              # BacktestResult — imported locally to avoid circular
    output_dir: Path,
) -> None:
    """
    Write a single .xlsx file containing raw DataFrame output from every
    completed layer. One sheet per DataFrame. No formatting, no aggregation.

    File name: {run_id}_Debug.xlsx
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
    path = output_dir / f"{run_id}_Debug.xlsx"

    sheets: dict[str, pd.DataFrame] = {}

    # Market Data layer
    sheets["prices"]       = prices.prices
    sheets["returns"]      = prices.returns
    sheets["availability"] = prices.availability.astype(int)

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
    sheets["sim_portfolio"]  = result.portfolio_value.rename("portfolio_value").to_frame()
    sheets["sim_returns"]    = result.period_returns.rename("period_return").to_frame()
    if result.period_returns_df is not None:
        sheets["sim_period_returns"] = result.period_returns_df
    if result.portfolio_values_df is not None:
        sheets["sim_portfolio_values"] = result.portfolio_values_df
    if result.drawdown_df is not None:
        sheets["sim_drawdowns"] = result.drawdown_df
    if result.annual_returns_df is not None:
        sheets["sim_annual_returns"] = result.annual_returns_df

    with pd.ExcelWriter(path, engine="xlsxwriter") as writer:
        for sheet_name, df in sheets.items():
            df_out = _strip_time_from_index(df)
            df_out.to_excel(writer, sheet_name=sheet_name, index=True)
            _autofit_columns(writer, sheet_name, df_out)

    print(f"[{model_name}] Debug Excel written → {path}")
    logger.info("Debug Excel written: %s", path)


def _strip_time_from_index(df: "pd.DataFrame") -> "pd.DataFrame":
    """
    Return a copy of df with its DatetimeIndex converted to date-only
    (YYYY-MM-DD) so Excel renders clean date values without a time component.
    Non-DatetimeIndex objects are returned unchanged.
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
    """
    import pandas as pd

    ws = writer.sheets[sheet_name]
    ws.freeze_panes(1, 1)

    index_width = max(len(str(v)) for v in df.index)
    index_width = min(max(index_width, len(str(df.index.name or "date"))) + 2, 50)
    ws.set_column(0, 0, index_width)

    for col_idx, col_name in enumerate(df.columns, start=1):
        header_len = len(str(col_name))
        data_len = df[col_name].astype(str).str.len().max() if len(df) > 0 else 0
        data_len = int(data_len) if not pd.isna(data_len) else 0
        width = min(max(header_len, data_len) + 2, 50)
        ws.set_column(col_idx, col_idx, width)