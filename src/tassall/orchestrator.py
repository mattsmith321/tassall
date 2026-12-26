from __future__ import annotations

import dataclasses
import logging
import math
import multiprocessing
import os
import pickle
import subprocess
import sys
import time
from collections.abc import Callable, MutableMapping
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from tassall.allocation.allocation import AllocationLayer
from tassall.analytics import AnalyticsLayer, compute_batch_scores
from tassall.contracts import (
    EXECUTION_MAX_NATIVE_GAP_DAYS,
    EXECUTION_MIN_NATIVE_OBS,
    TRADE_EXECUTION_NEXT_CLOSE,
    AllocationSeries,
    BacktestResult,
    Constituent,
    DecisionData,
    IndicatorData,
    LbpConfig,
    Model,
    OrchestratorConfig,
    PortfolioConfig,
    PriceData,
    RunContext,
    RunSpec,
    RunSummaryRecord,
    SignalData,
    SiteRequest,
    SleeveRun,
    TaaConfig,
    Universe,
    VerifyBaseline,
    VerifyResult,
)
from tassall.decisions.decisions import DecisionLayer
from tassall.indicators.indicators import IndicatorLayer
from tassall.logging_setup import configure_logging
from tassall.market_data import (
    BatchInfrastructureError,
    CacheKey,
    MarketData,
    WriteLock,
    build_fetcher,
    build_registry,
)
from tassall.model_store.lbp_override_keys import LBP_OVERRIDE_KEYS, TAA_OVERRIDE_TYPES
from tassall.model_store.model_store import (
    LbpSymbolError,
    ModelError,
    ModelStore,
    _finalize_open_run,
    _normalize_trading_frequency,
    lbp_warmup_days,
    period_loss_warmup_days,
    validate_asset_cardinalities,
    validate_distinct_role_tickers,
    validate_model_status,
    validate_period_loss_threshold,
    validate_portfolio_trade_execution,
    validate_trade_execution,
    validate_universe_role_disjointness,
)
from tassall.presentation.excel import (
    ExcelPresenter,
    format_effective_window,
    write_batch_summary,
)
from tassall.presentation.web import WebPresenter
from tassall.signals.signals import SignalLayer
from tassall.simulation.simulation import SimulationLayer
from tassall.strategies import STRATEGY_REGISTRY
from tassall.strategies.base_strategy import BaseStrategy

if TYPE_CHECKING:
    # pandas is imported locally inside the Excel helpers below; this block
    # only exists so the module-level type annotations referencing `pd`
    # resolve for static tooling.
    import pandas as pd

logger = logging.getLogger(__name__)

RunTask = tuple[
    RunSpec, Path | None, bool, bool, bool, Path, int, int, SiteRequest | None
]
RunResult = tuple[RunSummaryRecord, list[Path]]
ConstituentResultKey = tuple[str, str, date, date, str]
ConstituentResult = tuple[Model, BacktestResult]

# ---------------------------------------------------------------------------
# Sub-monthly trading frequency aliases.
# ---------------------------------------------------------------------------
_SUB_MONTHLY_FREQUENCIES: frozenset[str] = frozenset(
    {
        "D",
        "B",
        "W",
        "W-MON",
        "W-TUE",
        "W-WED",
        "W-THU",
        "W-FRI",
        "QS",
        "Q",
    }
)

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
        cache_dir: Path = Path(".tassall_cache"),
        force_refresh: bool = False,
        max_cache_age_hours: int = 12,
        config_dir: Path = Path("configs"),
        data_dir: Path = Path("data"),
        today: date | None = None,
        timestamp_format: str = "%Y%m%dT%H%M%S",
    ) -> None:
        self._cache_dir = Path(cache_dir)
        self._force_refresh = force_refresh
        self._max_cache_age_hours = max_cache_age_hours
        self._config_dir = Path(config_dir)
        self._data_dir = Path(data_dir)
        self._today = today if today is not None else date.today()
        self._timestamp_format = timestamp_format
        self.model_store = ModelStore(
            config_dir=self._config_dir,
            today=self._today,
        )

        self._registry = build_registry(
            data_dir=self._data_dir,
        )
        fetcher = build_fetcher(
            registry=self._registry,
            cache_dir=self._cache_dir,
            force_refresh=self._force_refresh,
            max_cache_age_hours=self._max_cache_age_hours,
        )
        self.market_data = MarketData(fetcher=fetcher, registry=self._registry)
        self.indicator_layer = IndicatorLayer()
        self.signal_layer = SignalLayer()
        self.decision_layer = DecisionLayer()
        self.allocation_layer = AllocationLayer()
        self.simulation_layer = SimulationLayer()
        self.analytics_layer = AnalyticsLayer()
        self.excel_presenter = ExcelPresenter()
        self._constituent_result_cache: dict[
            ConstituentResultKey, ConstituentResult
        ] = {}

    def _worker_config(self) -> OrchestratorConfig:
        """Return the typed static configuration used to build workers."""
        return OrchestratorConfig(
            cache_dir=self._cache_dir,
            force_refresh=self._force_refresh,
            max_cache_age_hours=self._max_cache_age_hours,
            config_dir=self._config_dir,
            data_dir=self._data_dir,
            today=self._today,
            timestamp_format=self._timestamp_format,
        )

    @classmethod
    def from_config(cls, config: OrchestratorConfig) -> Orchestrator:
        """Build an Orchestrator from a picklable worker configuration."""
        return cls(
            cache_dir=config.cache_dir,
            force_refresh=config.force_refresh,
            max_cache_age_hours=config.max_cache_age_hours,
            config_dir=config.config_dir,
            data_dir=config.data_dir,
            today=config.today,
            timestamp_format=config.timestamp_format,
        )

    def run(
        self,
        model_names: list[str],
        config_dir: Path | None = None,
        excel_dump: bool = False,
        excel_results: bool = False,
        excel_assets: bool = False,
        output_dir: Path = Path("output"),
    ) -> list[RunSummaryRecord]:
        """
        Run one or more models by name with no parameter overrides.

        Thin wrapper over run_batch(). Constructs one RunSpec per model name
        with empty overrides and variant, delegates to run_batch(), and returns
        the summary records.

        Args:
            model_names:    List of model names to run.
            config_dir:     Optional config directory override.
            excel_dump:     Write debug Excel for each model.
            excel_results:  Write presentation Excel for each model.
            excel_assets:   Include optional per-asset presentation tabs.
            output_dir:     Output directory for Excel files.

        Returns:
            list[RunSummaryRecord] — one record per model (success or failure).
        """
        specs = [RunSpec(model_name=name) for name in model_names]
        return self.run_batch(
            runs=specs,
            config_dir=config_dir,
            excel_dump=excel_dump,
            excel_results=excel_results,
            excel_assets=excel_assets,
            output_dir=output_dir,
        )

    def run_batch(
        self,
        runs: list[RunSpec],
        config_dir: Path | None = None,
        excel_dump: bool = False,
        excel_results: bool = False,
        excel_assets: bool = False,
        excel_summary: bool = False,
        output_dir: Path = Path("output"),
        open_per_model: bool = False,
        open_summary: bool = False,
        workers: int = 1,
        site: SiteRequest | None = None,
    ) -> list[RunSummaryRecord]:
        """
        Run a batch of model runs described by RunSpec objects.

        Each RunSpec may carry parameter overrides (for sweep runs) and a
        variant label (for the summary line). The Orchestrator processes each
        spec independently — it never knows whether the batch is a sweep or a
        normal multi-model run.

        Args:
            runs:           List of RunSpec objects. One run per spec.
            config_dir:     Optional config directory override.
            excel_dump:     Write debug Excel for each run.
            excel_results:  Write presentation Excel for each run.
            excel_assets:   Include optional per-asset presentation tabs.
            excel_summary:  Write one consolidated summary workbook for the
                            whole batch after the loop completes
                            (outputs/{batch_run_id}_Summary.xlsx). Auto-enabled
                            in big-sweep mode (>= BIG_SWEEP_THRESHOLD runs),
                            where it replaces the inline Run Summary block.
            output_dir:     Output directory for Excel files.
            open_per_model: Open each written per-model workbook after the
                            batch. Defaults to False for API callers.
            open_summary:   Open the written summary workbook after the batch.
                            Defaults to False for API callers.
            workers:        Worker process count. One keeps execution serial.

        Returns:
            list[RunSummaryRecord] — one record per run (success or failure).
        """
        if workers < 1:
            raise ValueError("workers must be at least 1")

        self.market_data.reset_batch_cache()
        self._constituent_result_cache.clear()

        # Generate a single batch-level run_id for the log header.
        batch_timestamp = datetime.now().strftime(self._timestamp_format)
        batch_run_id = f"batch_Results_{batch_timestamp}"
        logger.info("[batch] run_id=%s, %d run(s)", batch_run_id, len(runs))

        # Big-sweep mode (#189): swap per-run lines for the rolling indicator
        # and the inline Run Summary block for the auto-enabled Excel summary.
        big_sweep = len(runs) >= BIG_SWEEP_THRESHOLD
        progress = _BatchProgress(len(runs)) if big_sweep else None

        # Never spawn more workers than tasks: a single-run batch (the most
        # common `tassall MODEL` invocation) stays serial and avoids the
        # multi-second spawn + Manager + re-import cost of a pool for one task.
        effective_workers = min(workers, len(runs))
        try:
            if effective_workers <= 1:
                summary_records, written_paths = self._run_batch_serial(
                    runs,
                    config_dir,
                    excel_dump,
                    excel_results,
                    excel_assets,
                    output_dir,
                    progress,
                    site,
                )
            else:
                summary_records, written_paths = self._run_batch_parallel(
                    runs,
                    config_dir,
                    excel_dump,
                    excel_results,
                    excel_assets,
                    output_dir,
                    effective_workers,
                    progress,
                    site,
                )
        finally:
            if progress is not None:
                progress.finish()

        scores = compute_batch_scores(summary_records)
        for record, score in zip(summary_records, scores, strict=True):
            record.score = score

        self._finalize_excel_outputs(
            summary_records,
            batch_run_id,
            output_dir,
            written_paths,
            excel_summary or big_sweep,
            open_per_model,
            open_summary,
            inline_suppressed=big_sweep,
        )

        return summary_records

    def _run_one_spec(
        self,
        spec: RunSpec,
        config_dir: Path | None,
        excel_dump: bool,
        excel_results: bool,
        excel_assets: bool,
        output_dir: Path,
        run_index: int,
        total_runs: int,
        site: SiteRequest | None = None,
    ) -> tuple[RunSummaryRecord, list[Path]]:
        """Execute one batch spec and isolate ordinary failures into a record."""
        variant = spec.variant
        summary_name = spec.display_name or spec.model_name
        label = summary_name + (f" [{variant}]" if variant else "")
        config: Model | None = None
        written_paths: list[Path] = []
        try:
            config = self.model_store.load(
                spec.model_name,
                config_dir=config_dir,
                source_override=_source_override(spec.overrides),
            )
            summary_name = spec.display_name or config.key
            label = config.key + (f" [{variant}]" if variant else "")
            timestamp = datetime.now().strftime(self._timestamp_format)
            width = len(str(total_runs))
            run_id = f"{config.key}_Results_{timestamp}_{run_index:0{width}d}"
            logger.info("[%s] run_id=%s", label, run_id)

            remaining = _post_load_overrides(spec.overrides)
            if remaining:
                config = _apply_overrides(
                    config,
                    remaining,
                    self.model_store,
                    config_dir=config_dir,
                )

            record = self._execute_loaded_run(
                spec,
                config,
                label,
                variant,
                run_id,
                excel_dump,
                excel_results,
                excel_assets,
                output_dir,
                written_paths,
                config_dir,
                site,
            )
            return record, written_paths
        except BatchInfrastructureError:
            raise
        except Exception as exc:
            logger.debug("[%s] failed", label, exc_info=True)
            return (
                _build_failure_record(config, summary_name, variant, str(exc)),
                written_paths,
            )

    def _run_batch_serial(
        self,
        runs: list[RunSpec],
        config_dir: Path | None,
        excel_dump: bool,
        excel_results: bool,
        excel_assets: bool,
        output_dir: Path,
        progress: "_BatchProgress | None" = None,
        site: SiteRequest | None = None,
    ) -> tuple[list[RunSummaryRecord], list[Path]]:
        """Execute batch specs serially and render their ordered results."""
        records: list[RunSummaryRecord] = []
        written_paths: list[Path] = []
        total_runs = len(runs)
        for run_index, spec in enumerate(runs, 1):
            record, paths = self._run_one_spec(
                spec,
                config_dir,
                excel_dump,
                excel_results,
                excel_assets,
                output_dir,
                run_index,
                total_runs,
                site,
            )
            records.append(record)
            written_paths.extend(paths)
            _render_progress(progress, run_index, total_runs, record)
        return records, written_paths

    def _run_batch_parallel(
        self,
        runs: list[RunSpec],
        config_dir: Path | None,
        excel_dump: bool,
        excel_results: bool,
        excel_assets: bool,
        output_dir: Path,
        workers: int,
        progress: "_BatchProgress | None" = None,
        site: SiteRequest | None = None,
    ) -> tuple[list[RunSummaryRecord], list[Path]]:
        """Execute batch specs in spawned workers and reassemble in order."""
        mp_context = multiprocessing.get_context("spawn")
        tasks: list[RunTask] = [
            (
                spec,
                config_dir,
                excel_dump,
                excel_results,
                excel_assets,
                output_dir,
                run_index,
                len(runs),
                site,
            )
            for run_index, spec in enumerate(runs, 1)
        ]
        records: list[RunSummaryRecord] = []
        written_paths: list[Path] = []
        log_level = logging.getLogger().getEffectiveLevel()
        with mp_context.Manager() as manager:
            write_lock: WriteLock = manager.Lock()
            refreshed_keys: MutableMapping[CacheKey, bool] | None = None
            if self._force_refresh:
                refreshed_keys = manager.dict()
            with ProcessPoolExecutor(
                max_workers=workers,
                mp_context=mp_context,
                initializer=_init_worker,
                initargs=(
                    self._worker_config(),
                    log_level,
                    write_lock,
                    refreshed_keys,
                ),
            ) as executor:
                try:
                    results = executor.map(
                        _run_spec_in_worker,
                        tasks,
                        chunksize=_resolve_chunksize(len(tasks), workers),
                    )
                    for run_index, (record, paths) in enumerate(results, 1):
                        records.append(record)
                        written_paths.extend(paths)
                        _render_progress(progress, run_index, len(runs), record)
                except BatchInfrastructureError as exc:
                    raise RuntimeError(
                        f"batch cache coordination failed: {exc}"
                    ) from exc
                except BrokenProcessPool as exc:
                    raise RuntimeError(
                        "a worker failed to start or terminated unexpectedly - "
                        "possibly resource exhaustion; try a lower --workers"
                    ) from exc
                except (pickle.PicklingError, AttributeError, TypeError) as exc:
                    raise RuntimeError(
                        "parallel batch tasks and results must be picklable"
                    ) from exc
        return records, written_paths

    def run_verify(
        self,
        checks: list[tuple[RunSpec, VerifyBaseline]],
        config_dir: Path | None = None,
        excel_dump: bool = False,
        excel_results: bool = False,
        excel_assets: bool = False,
        excel_summary: bool = False,
        output_dir: Path = Path("output"),
        open_per_model: bool = False,
        open_summary: bool = False,
    ) -> list[VerifyResult]:
        """Run pinned verification specs and compare their summary records."""
        records = self.run_batch(
            runs=[spec for spec, _ in checks],
            config_dir=config_dir,
            excel_dump=excel_dump,
            excel_results=excel_results,
            excel_assets=excel_assets,
            excel_summary=excel_summary,
            output_dir=output_dir,
            open_per_model=open_per_model,
            open_summary=open_summary,
        )
        return [
            compare_baseline(record, baseline)
            for record, (_, baseline) in zip(records, checks, strict=True)
        ]

    def _finalize_excel_outputs(
        self,
        summary_records: list[RunSummaryRecord],
        batch_run_id: str,
        output_dir: Path,
        written_paths: list[Path],
        excel_summary: bool,
        open_per_model: bool,
        open_summary: bool,
        inline_suppressed: bool = False,
    ) -> None:
        """Open unique per-model workbooks in write order, then the summary."""
        unique_paths = list(dict.fromkeys(written_paths))
        if open_per_model:
            for path in unique_paths:
                _open_file(path)
        elif unique_paths:
            print(
                f"{len(unique_paths)} workbook(s) written to {output_dir} "
                "(batch run, not auto-opened)"
            )

        if excel_summary:
            summary_path = write_batch_summary(
                summary_records, batch_run_id, output_dir
            )
            if inline_suppressed:
                print(
                    f"Run Summary: {len(summary_records):,} runs - inline "
                    f"summary suppressed; see {summary_path}"
                )
            if open_summary:
                _open_file(summary_path)

    def _execute_loaded_run(
        self,
        spec: RunSpec,
        config: Model,
        label: str,
        variant: str,
        run_id: str,
        excel_dump: bool,
        excel_results: bool,
        excel_assets: bool,
        output_dir: Path,
        written_paths: list[Path],
        config_dir: Path | None = None,
        site: SiteRequest | None = None,
    ) -> RunSummaryRecord:
        """Execute one loaded, overridden model and build its success record."""
        prices, result, sleeves = self._run_model_with_sleeves(
            config, label, config_dir
        )

        # Read layer outputs from result for logging and debug Excel.
        indicators = result.indicator_data
        signals = result.signal_data
        decisions = result.decision_data
        allocation = result.allocations

        run_context = RunContext(
            run_id=run_id,
            timestamp=datetime.now(),
        )

        metrics = self.analytics_layer.compute(
            result, config, run_context, sleeves=sleeves
        )
        del sleeves

        self._log_run_layers(label, prices, result, metrics)

        if excel_dump:
            dump_path = _dump_debug_excel(
                run_id=run_id,
                model_name=config.key,
                prices=prices,
                indicators=indicators,
                signals=signals,
                decisions=decisions,
                allocation=allocation,
                result=result,
                output_dir=output_dir,
            )
            if dump_path is not None:
                written_paths.append(dump_path)

        if excel_results:
            output_dir.mkdir(parents=True, exist_ok=True)
            results_path = self.excel_presenter.render(
                result,
                metrics,
                model=config,
                output_dir=output_dir,
                include_asset_tabs=excel_assets,
            )
            written_paths.append(results_path)

        constituents: tuple[Constituent, ...] = ()
        report_file = ""
        if site is not None:
            constituents = self._published_constituents(config, config_dir, site)
            report_file = WebPresenter().render_report(
                result,
                metrics,
                config,
                site,
                spec.display_name or config.key,
                constituents,
            )
        return _build_summary_record(
            config,
            result,
            metrics,
            variant,
            display_name=spec.display_name,
            constituents=constituents,
            report_file=report_file,
        )

    def _published_constituents(
        self, model: Model, config_dir: Path | None, site: SiteRequest
    ) -> tuple[Constituent, ...]:
        portfolio = model.portfolio_config
        if (
            portfolio is None
            or not portfolio.weights
            or len(portfolio.weights) != len(model.tickers)
        ):
            return ()
        published = {(path, section): name for path, section, name in site.published}
        parts = []
        for ticker, weight in zip(model.tickers, portfolio.weights, strict=True):
            if ticker.source == "MODEL":
                path, section = self.model_store.resolve_reference(
                    ticker.ticker, config_dir=config_dir
                )
                name = published.get((str(path.resolve()), section), "")
                parts.append(Constituent(ticker.ticker, weight, name))
        return tuple(parts)

    def _run_loaded_model(
        self,
        config: Model,
        label: str,
        config_dir: Path | None,
    ) -> tuple[PriceData, BacktestResult]:
        """Run through strategy output without Analytics or Presentation."""
        prices, result, _ = self._run_model_with_sleeves(config, label, config_dir)
        return prices, result

    def _run_model_with_sleeves(
        self,
        config: Model,
        label: str,
        config_dir: Path | None,
    ) -> tuple[PriceData, BacktestResult, list[SleeveRun]]:
        strategy_class = STRATEGY_REGISTRY.get(config.strategy)
        if strategy_class is None:
            raise ValueError(
                f"Unknown strategy: '{config.strategy}'. "
                f"Registered: {list(STRATEGY_REGISTRY.keys())}"
            )

        if _has_model_price_reference(config):
            prices, sleeves = self._fetch_composite_prices(config, label, config_dir)
        else:
            prices = self.market_data.fetch(config)
            sleeves = []

        # Log coverage warnings immediately after fetch, before any downstream layer.
        self._log_coverage_gaps(prices, label)

        Orchestrator.validate_frequency_compatibility(prices, config)

        strategy = self._build_strategy(strategy_class)
        result = strategy.run(prices=prices, model=config)
        self._log_leading_asset_shortfalls(result, label)
        self._log_membership_gap_summary(prices, result, label)
        return prices, result, sleeves

    def _fetch_composite_prices(
        self,
        composite: Model,
        label: str,
        config_dir: Path | None,
    ) -> tuple[PriceData, list[SleeveRun]]:
        """Return composite prices and the ticker sleeve runs used to build them."""
        sleeves = []
        synthetic_series: dict[str, pd.Series] = {}
        source_frequencies: dict[str, str] = {}
        live_indexes: dict[str, pd.DatetimeIndex] = {}
        for reference in [*composite.tickers, composite.benchmark_ticker]:
            if reference.source != "MODEL" or reference.ticker in synthetic_series:
                continue
            constituent, result = self._constituent_result(
                reference.ticker,
                composite,
                label,
                config_dir,
            )
            if reference in composite.tickers:
                sleeves.append(SleeveRun(reference.ticker, constituent, result))
            series, live_index = _build_synthetic_series(
                result,
                constituent,
                composite.trading_frequency,
            )
            synthetic_series[reference.ticker] = series
            live_indexes[reference.ticker] = live_index
            source_frequencies[reference.ticker] = (
                "ME" if constituent.trading_frequency == "ME" else "D"
            )
        prices = self.market_data.fetch_composite(
            composite,
            synthetic_series,
            source_frequencies,
            live_indexes,
        )
        return prices, sleeves

    def _constituent_result(
        self,
        reference: str,
        composite: Model,
        label: str,
        config_dir: Path | None,
    ) -> ConstituentResult:
        """Return one imposed-window constituent result from the batch memo."""
        file_path, section_name = self.model_store.resolve_reference(
            reference, config_dir=config_dir
        )
        catalog_scope = (config_dir or self._config_dir).resolve()
        key: ConstituentResultKey = (
            str(file_path.resolve()),
            section_name.casefold(),
            composite.start_date,
            composite.end_date,
            str(catalog_scope),
        )
        cached = self._constituent_result_cache.get(key)
        if cached is not None:
            replay_label = f"{label} / {reference}"
            self._log_coverage_gaps(cached[1].price_data, replay_label)
            self._log_leading_asset_shortfalls(cached[1], replay_label)
            self._log_membership_gap_summary(
                cached[1].price_data, cached[1], replay_label
            )
            return cached

        constituent = self.model_store.load_section(
            file_path,
            section_name,
            config_dir=config_dir,
        )
        imposed = _apply_overrides(
            constituent,
            {
                "start_date": composite.start_date,
                "end_date": composite.end_date,
            },
            self.model_store,
            config_dir=config_dir,
        )
        result = self._run_loaded_model(
            imposed,
            f"{label} / {reference}",
            config_dir,
        )[1]
        cached = (imposed, result)
        self._constituent_result_cache[key] = cached
        return cached

    def _log_coverage_gaps(self, prices: PriceData, label: str) -> None:
        """Log price-coverage warnings for a fetched price set."""
        for gap in prices.coverage_gaps:
            if gap.gap_type == "trailing":
                days_behind = (gap.window_end - gap.data_end).days
                log = logger.info if gap.membership_explained else logger.warning
                log(
                    "[%s] DATA GAP (trailing): %s data ends %s, "
                    "expected through %s (%d day(s) behind)",
                    label,
                    gap.ticker,
                    gap.data_end,
                    gap.window_end,
                    days_behind,
                )
        partial = [gap for gap in prices.coverage_gaps if gap.gap_type == "partial"]
        if partial:
            awaited = ", ".join(dict.fromkeys(gap.ticker for gap in partial))
            logger.warning(
                "[%s] PARTIAL DATA (last row %s): awaiting %s - "
                "current signal computed from a partial field",
                label,
                partial[0].window_end,
                awaited,
            )

    def _log_leading_asset_shortfalls(self, result: BacktestResult, label: str) -> None:
        """Log Simulation's per-asset leading selectability shortfalls."""
        for shortfall in result.leading_asset_shortfalls:
            log = logger.info if shortfall.membership_explained else logger.warning
            if shortfall.role is None:
                log(
                    "[%s] DATA GAP (leading): %s missing %d periods",
                    label,
                    shortfall.ticker,
                    shortfall.periods,
                )
            else:
                log(
                    "[%s] DATA GAP (leading): %s (%s) missing %d periods",
                    label,
                    shortfall.ticker,
                    shortfall.role,
                    shortfall.periods,
                )

    def _log_membership_gap_summary(
        self, prices: PriceData, result: BacktestResult, label: str
    ) -> None:
        """Summarize membership-explained gaps demoted to INFO."""
        trailing = sum(
            1
            for gap in prices.coverage_gaps
            if gap.gap_type == "trailing" and gap.membership_explained
        )
        leading = sum(
            1
            for shortfall in result.leading_asset_shortfalls
            if shortfall.membership_explained
        )
        if trailing or leading:
            logger.warning(
                "[%s] %d trailing / %d leading universe-member data gaps "
                "(expected for point-in-time universes; run with --info for detail)",
                label,
                trailing,
                leading,
            )

    def _log_run_layers(
        self, label: str, prices: PriceData, result: Any, metrics: Any
    ) -> None:
        """Log the per-layer run summary (prices, indicators, signals, decisions,
        allocation, simulation, analytics)."""
        indicators = result.indicator_data
        signals = result.signal_data
        decisions = result.decision_data
        allocation = result.allocations
        logger.debug(
            f"[{label}] PriceData:    {len(prices.tickers)} tickers, "
            f"{prices.date_range[0]} -> {prices.date_range[1]}, "
            f"{len(prices.prices)} rows"
        )
        if indicators.by_universe:
            for universe, df in indicators.by_universe.items():
                scores = _lbp_score_columns(df)
                n_valid = scores.dropna().shape[0] if not scores.empty else 0
                logger.info(
                    f"[{label}] Indicators [{universe}]: "
                    f"{scores.shape[1]} columns, {n_valid} non-warmup rows"
                )
        else:
            logger.info(f"[{label}] Indicators: N/A (buy-and-hold strategy)")
        _off = signals.by_universe.get("offensive")
        if _off is not None and "next_asset_1" in _off.columns:
            poss_df = signals.by_universe["possession"]
            off_df = signals.by_universe["offensive"]
            def_df = signals.by_universe["defensive"]
            logger.info(
                f"[{label}] Signals [possession]: "
                f"offensive={(poss_df['next_possession'] == 'offensive').sum()}, "
                f"defensive={(poss_df['next_possession'] == 'defensive').sum()} periods"
            )
            logger.info(
                f"[{label}] Signals [offensive]:  "
                f"{off_df['next_asset_1'].dropna().nunique()} unique asset(s) selected"
            )
            logger.info(
                f"[{label}] Signals [defensive]:  "
                f"{def_df['next_asset_1'].dropna().nunique()} unique asset(s) selected"
            )
            n_overrides = decisions.decisions["overridden"].eq(True).sum()
            logger.info(
                f"[{label}] Decisions:    "
                f"best_asset={decisions.decisions['final_reason'].eq('best_asset').sum()}, "
                f"overrides={n_overrides} periods"
            )
        else:
            logger.info(f"[{label}] Signals:   N/A (buy-and-hold strategy)")
            logger.info(f"[{label}] Decisions: N/A (buy-and-hold strategy)")

        live_weights = allocation.weights.dropna(how="all")
        n_offensive = (allocation.possession == "offensive").sum()
        n_defensive = (allocation.possession == "defensive").sum()
        first_weight_date = (
            live_weights.index[0].date() if not live_weights.empty else "n/a"
        )
        logger.info(
            f"[{label}] Allocation:   "
            f"offensive={n_offensive}, defensive={n_defensive} periods, "
            f"first weight date={first_weight_date}"
        )

        logger.info(
            f"[{label}] Simulation:   "
            f"portfolio end={result.portfolio_value.iloc[-1]:.2f}, "
            f"periods={len(result.portfolio_value)}"
        )
        logger.info(
            f"[{label}] Analytics:    "
            f"CAGR={metrics.cagr:.4f}, Sharpe={metrics.sharpe:.4f}, "
            f"MaxDD={metrics.max_drawdown:.4f}"
        )

    def _build_strategy(self, strategy_class: type) -> "BaseStrategy":
        """
        Instantiate a strategy with injected layer references.

        All layers are passed; each strategy constructor accepts only what it needs.
        TAA strategies (TAABaseStrategy subclasses) accept all five pipeline layers.
        Future B&H strategies will accept only simulation_layer.
        """
        strategy: BaseStrategy = strategy_class(
            indicator_layer=self.indicator_layer,
            signal_layer=self.signal_layer,
            decision_layer=self.decision_layer,
            allocation_layer=self.allocation_layer,
            simulation_layer=self.simulation_layer,
        )
        return strategy

    @staticmethod
    def validate_frequency_compatibility(prices: PriceData, model: Model) -> None:
        """
        Assert that source data frequencies are compatible with the model's
        trading frequency and indicator lookback units.

        Raises FrequencyCompatibilityError if any incompatibility is detected.
        """
        monthly_tickers = _monthly_incompatible_tickers(prices, model)

        if monthly_tickers and model.trading_frequency in _SUB_MONTHLY_FREQUENCIES:
            raise FrequencyCompatibilityError(
                f"Model '{model.key}' uses trading_frequency='{model.trading_frequency}' "
                f"but the following tickers are from monthly-native sources and cannot "
                f"support sub-monthly trading: {sorted(monthly_tickers)}. "
                f"Set trading_frequency to 'ME' or switch to a daily data source."
            )

        bad_units = _monthly_incompatible_lbp_units(model)
        if monthly_tickers and bad_units:
            raise FrequencyCompatibilityError(
                f"Model '{model.key}' uses LBP unit(s) {sorted(bad_units)} "
                f"which require sub-monthly data resolution, but the following "
                f"tickers are from monthly-native sources: {sorted(monthly_tickers)}. "
                f"Use only 'M' (monthly) LBP units with monthly-native sources."
            )

        if model.trade_execution == TRADE_EXECUTION_NEXT_CLOSE:
            _validate_execution_cadence(prices, model)


# ---------------------------------------------------------------------------
# Orchestrator helper functions
# ---------------------------------------------------------------------------


def _has_model_price_reference(model: Model) -> bool:
    """Return whether composite assembly is needed for a price column."""
    return any(
        config.source == "MODEL" for config in [*model.tickers, model.benchmark_ticker]
    )


def _build_synthetic_series(
    result: BacktestResult,
    constituent: Model,
    composite_frequency: str,
) -> tuple["pd.Series", "pd.DatetimeIndex"]:
    """Convert one constituent equity curve into an anchored price series."""
    import pandas as pd

    live_index = pd.DatetimeIndex(result.portfolio_value.index)
    if live_index.empty:
        raise ValueError(
            f"Constituent '{constituent.key}' produced an empty portfolio value series"
        )
    synthetic = (result.portfolio_value / constituent.start_balance).astype(float)
    first_live = live_index[0]
    first_bucket = (
        pd.Series([1.0], index=pd.DatetimeIndex([first_live]))
        .resample(composite_frequency)
        .last()
        .index[0]
    )
    prior_bucket = first_bucket - pd.tseries.frequencies.to_offset(composite_frequency)
    synthetic.loc[prior_bucket] = 1.0
    return synthetic.sort_index(), live_index


_WORKER_ORCHESTRATOR: Orchestrator | None = None


def _init_worker(
    worker_config: OrchestratorConfig,
    log_level: int,
    write_lock: WriteLock,
    refreshed_keys: MutableMapping[CacheKey, bool] | None,
) -> None:
    """Build and configure one worker-local Orchestrator under spawn."""
    global _WORKER_ORCHESTRATOR
    configure_logging(log_level)
    orchestrator = Orchestrator.from_config(worker_config)
    orchestrator.market_data.set_write_coordination(write_lock, refreshed_keys)
    _WORKER_ORCHESTRATOR = orchestrator


def _run_spec_in_worker(task: RunTask) -> RunResult:
    """Run one picklable task against the initialized worker Orchestrator."""
    assert _WORKER_ORCHESTRATOR is not None
    (
        spec,
        config_dir,
        excel_dump,
        excel_results,
        excel_assets,
        output_dir,
        run_index,
        total,
        site,
    ) = task
    return _WORKER_ORCHESTRATOR._run_one_spec(
        spec,
        config_dir,
        excel_dump,
        excel_results,
        excel_assets,
        output_dir,
        run_index,
        total,
        site,
    )


_MAX_MAP_CHUNKSIZE = 8


def _resolve_chunksize(total_runs: int, workers: int) -> int:
    """Choose a small ProcessPool map chunk size.

    `executor.map` surfaces results (and prints progress) only per completed
    chunk, so the chunk size is capped: a large chunk would stall the progress
    display for minutes on a big batch before dumping a burst of lines. Per-worker
    memoization spans the worker's whole lifetime, independent of chunk
    boundaries, so small chunks cost nothing there and keep feedback live.
    """
    balanced = math.ceil(total_runs / (workers * 4))
    return max(1, min(balanced, _MAX_MAP_CHUNKSIZE))


def _render_run_completion(
    run_index: int, total_runs: int, record: RunSummaryRecord
) -> None:
    """Render one ordered serial or parallel completion record."""
    width = len(str(total_runs))
    label = _run_label(record)
    print(f"[{run_index:>{width}}/{total_runs}] {label}")
    if record.failed:
        print(f"ERROR [{label}]: {record.error_msg}")


def _run_label(record: RunSummaryRecord) -> str:
    """Console label for one run: model name plus variant when present."""
    return record.model_name + (f" [{record.variant}]" if record.variant else "")


# Big-sweep mode (#189): at or above this run count the batch swaps per-run
# completion lines for a rolling progress indicator and the inline Run Summary
# block for the consolidated Excel summary workbook. Below it, output is the
# unchanged small-batch behavior.
BIG_SWEEP_THRESHOLD = 50

_PROGRESS_WARMUP_RUNS = 10
_PROGRESS_INTERVAL_SECONDS = 30.0
_PROGRESS_INTERVAL_FRACTION = 0.05


class _BatchProgress:
    """Rolling progress/ETA indicator for big-sweep batches (#189).

    Interactive terminals get one line updated in place via carriage return;
    redirected output gets a periodic printed line instead (every
    _PROGRESS_INTERVAL_FRACTION of the batch or _PROGRESS_INTERVAL_SECONDS,
    whichever fires first). ERROR lines always print immediately on their own
    line in both modes. The ETA uses the overall average completion rate since
    batch start and is withheld for the first _PROGRESS_WARMUP_RUNS
    completions to avoid a garbage estimate from too few data points.
    """

    def __init__(
        self,
        total_runs: int,
        interactive: bool | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._total = total_runs
        self._interactive = sys.stdout.isatty() if interactive is None else interactive
        self._clock = clock
        self._started = clock()
        self._last_emit = self._started
        self._completed = 0
        self._emit_every = max(1, math.ceil(total_runs * _PROGRESS_INTERVAL_FRACTION))
        self._line_length = 0

    def update(self, record: RunSummaryRecord) -> None:
        """Record one completion and refresh the indicator."""
        self._completed += 1
        if record.failed:
            self._break_line()
            print(f"ERROR [{_run_label(record)}]: {record.error_msg}")
        if self._interactive:
            self._render_in_place()
        elif self._periodic_line_due():
            self._print_periodic_line()

    def finish(self) -> None:
        """Terminate any active in-place line so later output starts fresh."""
        self._break_line()

    def _break_line(self) -> None:
        if self._line_length:
            print()
            self._line_length = 0

    def _periodic_line_due(self) -> bool:
        if self._completed == self._total:
            return True
        if self._completed % self._emit_every == 0:
            return True
        return self._clock() - self._last_emit >= _PROGRESS_INTERVAL_SECONDS

    def _render_in_place(self) -> None:
        line = self._format_line()
        # Pad with spaces so a shorter line fully overwrites the previous one.
        print(f"\r{line.ljust(self._line_length)}", end="", flush=True)
        self._line_length = len(line)

    def _print_periodic_line(self) -> None:
        print(self._format_line(), flush=True)
        self._last_emit = self._clock()

    def _format_line(self) -> str:
        percent = 100.0 * self._completed / self._total
        return (
            f"[{self._completed:,}/{self._total:,}] "
            f"{percent:.0f}% - {self._format_eta()}"
        )

    def _format_eta(self) -> str:
        if self._completed == self._total:
            return "done"
        if self._completed < _PROGRESS_WARMUP_RUNS:
            return "~-- left"
        elapsed = self._clock() - self._started
        remaining = elapsed / self._completed * (self._total - self._completed)
        if remaining < 60.0:
            return f"~{remaining:.0f} sec left"
        if remaining < 5400.0:
            return f"~{remaining / 60.0:.0f} min left"
        return f"~{remaining / 3600.0:.1f} hr left"


def _render_progress(
    progress: _BatchProgress | None,
    run_index: int,
    total_runs: int,
    record: RunSummaryRecord,
) -> None:
    """Dispatch one completion to per-run lines or the rolling indicator."""
    if progress is None:
        _render_run_completion(run_index, total_runs, record)
    else:
        progress.update(record)


def _monthly_incompatible_tickers(prices: PriceData, model: Model) -> list[str]:
    """
    Monthly-native tickers that constrain the model's trading frequency.

    The inflation ticker is a reference series (a deflator, not tradeable data),
    so it is excluded unless the same bare symbol is also independently required
    by a traded/universe/rf/benchmark role.
    """
    monthly_tickers = [
        ticker for ticker, freq in prices.source_frequencies.items() if freq == "ME"
    ]
    independently_required = {
        config.ticker
        for config in (
            model.tickers
            + model.possession_tickers
            + model.offensive_tickers
            + model.defensive_tickers
            + [model.risk_free_ticker, model.benchmark_ticker]
        )
    }
    inflation_ticker = model.inflation_ticker.ticker
    if inflation_ticker not in independently_required:
        return [ticker for ticker in monthly_tickers if ticker != inflation_ticker]
    return monthly_tickers


def _monthly_incompatible_lbp_units(model: Model) -> set[str]:
    """Return sub-monthly LBP units configured by a TAA model."""
    units: set[str] = set()
    if model.taa_config is not None:
        for universe in Universe:
            units.update(model.taa_config.lbp(universe).units)
    return units & _SUB_MONTHLY_LBP_UNITS


def _execution_tickers(model: Model) -> set[str]:
    """Return tickers whose realized outputs require execution cadence."""
    return {
        config.ticker
        for config in (
            model.tickers
            + model.possession_tickers
            + model.offensive_tickers
            + model.defensive_tickers
            + [model.risk_free_ticker, model.benchmark_ticker]
        )
    }


def _execution_window_start(model: Model) -> "pd.Timestamp":
    """Return one trading period before the requested model start."""
    import pandas as pd

    offset = pd.tseries.frequencies.to_offset(model.trading_frequency)
    return pd.Timestamp(model.start_date) - offset


def _find_excessive_gap(
    index: "pd.DatetimeIndex",
) -> "tuple[pd.Timestamp, pd.Timestamp, int] | None":
    """Return the first (start, end, days) gap beyond the cadence limit."""
    if len(index) < 2:
        return None
    day_diffs = index.to_series().diff().dt.days.iloc[1:]
    excessive = day_diffs[day_diffs > EXECUTION_MAX_NATIVE_GAP_DAYS]
    if excessive.empty:
        return None
    gap_end = excessive.index[0]
    gap_start = index[index.get_loc(gap_end) - 1]
    return gap_start, gap_end, int(excessive.iloc[0])


def _validate_ticker_execution_cadence(
    prices: PriceData,
    model: Model,
    ticker: str,
) -> None:
    """Validate pre-end cadence and the full-history post-end proof."""
    import pandas as pd

    window_start = _execution_window_start(model)
    native = prices.native_observations.get(ticker, pd.Series(dtype=float))
    pre_end = native[
        (native.index >= window_start) & (native.index <= pd.Timestamp(model.end_date))
    ]
    if len(pre_end) < EXECUTION_MIN_NATIVE_OBS:
        raise FrequencyCompatibilityError(
            f"Model '{model.key}' requests next_close (daily) execution, but "
            f"ticker '{ticker}' has only {len(pre_end)} native observations "
            f"between {window_start.date()} and {model.end_date}; at least "
            f"{EXECUTION_MIN_NATIVE_OBS} are required to establish daily cadence."
        )
    gap = _find_excessive_gap(pd.DatetimeIndex(pre_end.index))
    if gap is not None:
        gap_start, gap_end, gap_days = gap
        raise FrequencyCompatibilityError(
            f"Model '{model.key}' requests next_close (daily) execution, but "
            f"ticker '{ticker}' has a {gap_days}-day gap in its native data "
            f"from {gap_start.date()} to {gap_end.date()} (limit "
            f"{EXECUTION_MAX_NATIVE_GAP_DAYS} calendar days) - data at that "
            "point cannot supply a genuine next-day close. Gaps this size "
            "usually mean the window reaches into a lower-frequency backfill "
            "segment."
        )

    proof = prices.terminal_observations.get(ticker)
    if proof is None:
        return
    last_close = pre_end.index[-1]
    tail_days = (proof - last_close).days
    if tail_days > EXECUTION_MAX_NATIVE_GAP_DAYS:
        raise FrequencyCompatibilityError(
            f"Model '{model.key}' requests next_close (daily) execution, but "
            f"ticker '{ticker}'s first post-end native observation "
            f"({proof.date()}) is {tail_days} days after its last pre-end "
            f"close ({last_close.date()}), exceeding the "
            f"{EXECUTION_MAX_NATIVE_GAP_DAYS}-day daily-cadence limit."
        )


def _validate_execution_cadence(prices: PriceData, model: Model) -> None:
    """Fail loud when any execution ticker lacks daily native cadence."""
    for ticker in sorted(_execution_tickers(model)):
        _validate_ticker_execution_cadence(prices, model, ticker)


_TICKER_LIST_FIELDS = frozenset(
    {"tickers", "offensive_tickers", "defensive_tickers", "possession_tickers"}
)
_TICKER_SINGLE_FIELDS = frozenset(
    {"risk_free_ticker", "benchmark_ticker", "inflation_ticker"}
)


def _source_override(overrides: dict[str, Any]) -> str | None:
    """Return the source value consumed during Model Store loading."""
    return cast("str | None", overrides.get("source"))


def _post_load_overrides(overrides: dict[str, Any]) -> dict[str, Any]:
    """Return overrides that remain after the load-time source input."""
    return {key: value for key, value in overrides.items() if key != "source"}


def _build_failure_record(
    config: Model | None,
    summary_name: str,
    variant: str,
    error_msg: str,
) -> RunSummaryRecord:
    """Build the summary record for one failed model run."""
    return RunSummaryRecord(
        model_name=summary_name,
        variant=variant,
        start_date="",
        end_date="",
        start_balance=0.0,
        end_balance=0.0,
        cagr=0.0,
        stdev=0.0,
        best_year=0.0,
        worst_year=0.0,
        max_drawdown=0.0,
        sharpe=0.0,
        sortino=0.0,
        market_corr=0.0,
        ulcer_index=0.0,
        upi=0.0,
        strategy="",
        status=config.status if config is not None else "",
        data_source="",
        notes=config.notes if config is not None else "",
        title=config.title if config is not None else "",
        family=config.family if config is not None else "",
        failed=True,
        error_msg=error_msg,
    )


def _resolve_override_value(
    key: str,
    value: Any,
    model: Model,
    model_store: ModelStore,
) -> Any:
    """Resolve one model override value to its contract-level type."""
    value = _resolve_trade_execution_value(model, key, value)
    value = _resolve_string_override_value(model, key, value)
    if (
        key in _TICKER_LIST_FIELDS
        and isinstance(value, list)
        and value
        and isinstance(value[0], str)
    ):
        return [
            model_store._parse_ticker(t, default_source=model.source) for t in value
        ]
    elif key in _TICKER_SINGLE_FIELDS and isinstance(value, str):
        return model_store._parse_ticker(value, default_source=model.source)
    return value


def _resolve_trade_execution_value(model: Model, key: str, value: Any) -> Any:
    """Validate the execution enum when the current override targets it."""
    if key != "trade_execution":
        return value
    if not isinstance(value, str):
        raise ModelError(
            f"Model '{model.key}': 'trade_execution' must be a string; got {value!r}"
        )
    return validate_trade_execution(model.key, value)


def _resolve_string_override_value(model: Model, key: str, value: Any) -> Any:
    """Normalize model override strings with field-specific vocabularies."""
    if not isinstance(value, str):
        return value
    if key == "status":
        return validate_model_status(model.key, value)
    if key == "trading_frequency":
        return _normalize_trading_frequency(value)
    return value


def _validate_trade_execution_override(model: Model) -> Model:
    """Reject execution timing unsupported by the PORTFOLIO strategy."""
    validate_portfolio_trade_execution(
        model.key,
        model.trade_execution,
        model.portfolio_config,
    )
    return model


def _validate_weekly_unit_frequency_override(
    model: Model, model_store: ModelStore
) -> Model:
    """Reject a final override combination with W units on a non-weekly grid."""
    if model.taa_config is not None:
        model_store._validate_weekly_unit_frequency(
            model.key,
            model.trading_frequency,
            model.taa_config,
        )
    return model


def _lbp_score_columns(frame: "pd.DataFrame") -> "pd.DataFrame":
    """Return the lbp_score columns of an indicator frame for run logging."""
    if frame.empty or frame.columns.nlevels < 2:
        return frame
    return frame.loc[:, frame.columns.get_level_values(-1) == "lbp_score"]


def _finalize_screen_override(model: Model, base_model: Model) -> Model:
    validate_period_loss_threshold(model)
    if model.period_loss_threshold is not None:
        return dataclasses.replace(model, warmup_days=period_loss_warmup_days(model))
    if base_model.period_loss_threshold is not None:
        warmup = (
            lbp_warmup_days(model.taa_config) if model.taa_config is not None else 0
        )
        return dataclasses.replace(model, warmup_days=warmup)
    return model


def _validate_model_overrides(
    model: Model,
    model_store: ModelStore,
    *,
    base_model: Model,
    config_dir: Path | None = None,
) -> Model:
    """Apply cross-field validators to one final override result."""
    validate_asset_cardinalities(
        model.key,
        model.num_assets,
        model.num_defensive_assets,
    )
    validated = _validate_weekly_unit_frequency_override(
        _validate_trade_execution_override(model),
        model_store,
    )
    validate_distinct_role_tickers(validated)
    model_store.validate_model_references(validated, config_dir=config_dir)
    validate_universe_role_disjointness(validated)
    if validated.portfolio_config is not None:
        model_store.validate_portfolio_config(
            validated.key,
            validated.tickers,
            validated.portfolio_config,
        )
    return _finalize_screen_override(validated, base_model)


def _group_lbp_overrides(
    lbp_overrides: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Group flat LBP aliases by their nested TaaConfig target."""
    groups: dict[str, dict[str, Any]] = {}
    for key, value in lbp_overrides.items():
        if isinstance(value, list) and not value:
            raise ValueError(f"LBP override {key!r} cannot be an empty list.")
        target_attr, sub_field = LBP_OVERRIDE_KEYS[key]
        groups.setdefault(target_attr, {})[sub_field] = value
    return groups


def _alias_for_target(target_attr: str, sub_field: str) -> str:
    """Return the flat LBP alias for one nested target and sub-field."""
    return next(
        key
        for key, (attr, sub) in LBP_OVERRIDE_KEYS.items()
        if attr == target_attr and sub == sub_field
    )


def _rebuild_lbp_target(
    current: LbpConfig | None,
    fallback: LbpConfig | None,
    group: dict[str, Any],
    model: Model,
    target_attr: str,
    model_store: ModelStore,
) -> LbpConfig:
    """Rebuild and validate one default or per-universe LBP target."""
    if current is None:
        if target_attr == "default_lbp":
            raise ValueError(
                f"Model '{model.key}' has no default LBP config to override."
            )
        if fallback is None:
            universe = target_attr.removesuffix("_lbp")
            raise ValueError(
                f"Model '{model.key}' has no LBP config for universe "
                f"'{universe}' and no default LBP fallback."
            )
        current = fallback

    target_name = target_attr.removesuffix("_lbp")
    try:
        return model_store._seed_and_validate_lbp(
            current,
            group,
            model.key,
            f"{target_name} LBP override",
            weighting_field_label=_alias_for_target(target_attr, "weighting"),
        )
    except LbpSymbolError as exc:
        cause = exc.__cause__
        assert isinstance(cause, ValueError)
        weights_alias = _alias_for_target(target_attr, "weights")
        raise ModelError(
            f"Model '{model.key}': '{weights_alias}' symbol '{exc.symbol}': {cause}"
        ) from cause
    except ModelError as exc:
        aliases = [
            key for key, (attr, _) in LBP_OVERRIDE_KEYS.items() if attr == target_attr
        ]
        raise ModelError(
            f"{exc}. Override flags for this target: {', '.join(aliases)}."
        ) from exc


def _apply_lbp_overrides(
    model: Model,
    lbp_overrides: dict[str, Any],
    model_store: ModelStore,
) -> TaaConfig:
    """Rebuild and validate nested LBP configs from flat override aliases."""
    taa_config = model.taa_config
    if taa_config is None:
        raise ValueError(f"Model '{model.key}' has no TAA/LBP config to override.")

    groups = _group_lbp_overrides(lbp_overrides)
    replacements: dict[str, Any] = {}
    effective_default = taa_config.default_lbp

    default_group = groups.get("default_lbp")
    if default_group is not None:
        effective_default = _rebuild_lbp_target(
            effective_default,
            None,
            default_group,
            model,
            "default_lbp",
            model_store,
        )
        replacements["default_lbp"] = effective_default

    for target_attr in (
        "possession_lbp",
        "offensive_lbp",
        "defensive_lbp",
    ):
        group = groups.get(target_attr)
        if group is None:
            continue

        replacements[target_attr] = _rebuild_lbp_target(
            getattr(taa_config, target_attr),
            effective_default,
            group,
            model,
            target_attr,
            model_store,
        )

    return dataclasses.replace(taa_config, **replacements)


def _split_override_groups(
    overrides: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Split overrides into Model and supported nested projection groups."""
    flat_overrides: dict[str, Any] = {}
    lbp_overrides: dict[str, Any] = {}
    taa_overrides: dict[str, Any] = {}
    portfolio_overrides: dict[str, Any] = {}
    for key, value in overrides.items():
        if key in LBP_OVERRIDE_KEYS:
            lbp_overrides[key] = value
        elif key in TAA_OVERRIDE_TYPES:
            taa_overrides[key] = value
        elif key == "portfolio_weights":
            portfolio_overrides[key] = value
        else:
            flat_overrides[key] = value
    return flat_overrides, lbp_overrides, taa_overrides, portfolio_overrides


def _validate_override_conflicts(
    flat_overrides: dict[str, Any],
    lbp_overrides: dict[str, Any],
    taa_overrides: dict[str, Any],
    portfolio_overrides: dict[str, Any],
) -> None:
    """Reject conflicting flat and nested override combinations."""
    if (lbp_overrides or taa_overrides) and "taa_config" in flat_overrides:
        raise ValueError(
            "Cannot combine a direct taa_config override with LBP or TAA projection "
            "overrides; override the nested fields instead of the whole config."
        )
    if portfolio_overrides and "portfolio_config" in flat_overrides:
        raise ValueError(
            "Cannot combine a direct portfolio_config override with "
            "portfolio_weights; override the nested weights instead."
        )


def _partition_overrides(
    model: Model,
    overrides: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Partition flat/LBP/TAA overrides and run pre-resolution guards."""
    non_overridable_fields = {
        "key",
        "name",
        "title",
        "family",
        "open_run",
        "warmup_days",
    }
    valid_fields = {f.name for f in dataclasses.fields(model)} - non_overridable_fields
    flat_overrides, lbp_overrides, taa_overrides, portfolio_overrides = (
        _split_override_groups(overrides)
    )

    if "open_run" in flat_overrides:
        raise ValueError(
            "Derived Model field 'open_run' cannot be overridden; "
            "override 'end_date' instead."
        )
    if "warmup_days" in flat_overrides:
        raise ValueError(
            "Derived Model field 'warmup_days' cannot be overridden; "
            "it is computed from the effective LBP configuration."
        )
    if "family" in flat_overrides:
        raise ValueError(
            "Model field 'family' is display annotation read from the INI "
            "'family' key and cannot be overridden; edit the INI instead."
        )
    if "title" in flat_overrides:
        raise ValueError(
            "Model field 'title' is display annotation read from the INI 'name' key and cannot be overridden; edit the INI instead."
        )
    if "name" in flat_overrides:
        raise ValueError(
            "Model field 'name' is display annotation read from the INI 'name' key and cannot be overridden; edit the INI instead."
        )
    if "key" in flat_overrides:
        raise ValueError(
            "Model field 'key' is the model's identity and cannot be overridden; "
            "rename the INI section instead."
        )

    unknown = set(flat_overrides) - valid_fields
    if unknown:
        valid = (
            valid_fields
            | set(LBP_OVERRIDE_KEYS)
            | set(TAA_OVERRIDE_TYPES)
            | {"portfolio_weights"}
        )
        raise ValueError(
            f"Unknown Model field(s) in sweep overrides: {sorted(unknown)}. "
            f"Valid fields: {sorted(valid)}"
        )

    _validate_override_conflicts(
        flat_overrides,
        lbp_overrides,
        taa_overrides,
        portfolio_overrides,
    )
    return flat_overrides, lbp_overrides, taa_overrides, portfolio_overrides


def _apply_portfolio_overrides(
    model: Model,
    portfolio_overrides: dict[str, Any],
    model_store: ModelStore,
) -> PortfolioConfig:
    """Rebuild and validate the supported nested PortfolioConfig projection."""
    current = model.portfolio_config
    if current is None:
        raise ValueError(
            f"Model '{model.key}' is not PORTFOLIO; portfolio_weights cannot be overridden"
        )
    if any(ticker.membership is not None for ticker in model.tickers):
        raise ValueError(
            "portfolio_weights cannot be overridden on a universe_file model - "
            "weights are implicitly equal over the eligible members"
        )
    weights = portfolio_overrides["portfolio_weights"]
    if not isinstance(weights, list):
        raise ValueError("portfolio_weights must be a list of integers")
    # Consistency against tickers is validated on the FINAL model in
    # _validate_model_overrides: a tickers override in the same run may
    # still be unresolved here, so the pre-override list is not authoritative.
    return dataclasses.replace(current, weights=weights)


def _apply_taa_scalar_overrides(
    taa_config: TaaConfig,
    taa_overrides: dict[str, Any],
    model: Model,
    model_store: ModelStore,
) -> TaaConfig:
    """Apply and normalize scalar TAA projections."""
    for key, value in taa_overrides.items():
        expected_type = TAA_OVERRIDE_TYPES[key]
        if type(value) is not expected_type:
            raise ValueError(
                f"TAA override {key!r} must be a scalar {expected_type.__name__}; "
                f"got {value!r}."
            )

    possession_mode = taa_overrides.get("possession_mode", taa_config.possession_mode)
    threshold = taa_overrides.get(
        "possession_breadth_threshold",
        taa_config.possession_breadth_threshold,
    )
    possession_mode, threshold = model_store._normalize_and_validate_possession_fields(
        model.key,
        possession_mode,
        threshold,
    )
    return dataclasses.replace(
        taa_config,
        possession_mode=possession_mode,
        possession_breadth_threshold=threshold,
    )


def _validate_universe_owned_override(
    model: Model, flat_overrides: dict[str, Any]
) -> None:
    """Reject replacement of a role populated by a universe file."""
    owned_role = "tickers" if model.strategy == "PORTFOLIO" else "offensive_tickers"
    owned_configs = getattr(model, owned_role)
    if owned_role in flat_overrides and any(
        config.membership is not None for config in owned_configs
    ):
        raise ValueError(f"{owned_role} cannot be overridden on a universe_file model")


def _apply_overrides(
    model: "Model",
    overrides: dict[str, "Any"],
    model_store: "ModelStore",
    *,
    config_dir: Path | None = None,
) -> "Model":
    """
    Return a new Model with flat, nested LBP, and scalar TAA overrides applied.

    Keys are partitioned into Model fields, flat LBP aliases, and scalar TAA
    projections. Unknown keys fail before any value resolution. LBP aliases
    rebuild nested LbpConfig values default-first and rederive warmup. Scalar TAA
    projections compose onto the effective config and reuse Model Store validation.

    Ticker fields (offensive_tickers, defensive_tickers, possession_tickers,
    risk_free_ticker, benchmark_ticker) may arrive as raw strings or list[str]
    from _coerce_value(). These are resolved to TickerConfig using model.source
    before the dataclass is updated.

    Args:
        model:     The loaded Model to override.
        overrides: Model field, flat LBP alias, or scalar TAA projection values.

    Returns:
        New Model instance with overrides applied.

    Raises:
        ValueError: for unknown keys, invalid nested targets or value shapes, or
            conflicting direct and projected overrides.
        ModelError: if a rebuilt nested config violates its invariants.
    """
    flat_overrides, lbp_overrides, taa_overrides, portfolio_overrides = (
        _partition_overrides(model, overrides)
    )
    _validate_universe_owned_override(model, flat_overrides)
    resolved_flat_overrides = {
        key: _resolve_override_value(key, value, model, model_store)
        for key, value in flat_overrides.items()
    }
    if portfolio_overrides:
        resolved_flat_overrides["portfolio_config"] = _apply_portfolio_overrides(
            model,
            portfolio_overrides,
            model_store,
        )

    if not lbp_overrides and not taa_overrides:
        return _finalize_open_run(
            _validate_model_overrides(
                dataclasses.replace(model, **resolved_flat_overrides),
                model_store,
                base_model=model,
                config_dir=config_dir,
            ),
            model_store._today,
        )

    if model.taa_config is None:
        raise ValueError(f"Model '{model.key}' has no TAA/LBP config to override.")

    new_taa = model.taa_config
    if lbp_overrides:
        new_taa = _apply_lbp_overrides(model, lbp_overrides, model_store)
    if taa_overrides:
        new_taa = _apply_taa_scalar_overrides(
            new_taa,
            taa_overrides,
            model,
            model_store,
        )

    model_store._validate_breadth_not_rank(
        model.key,
        new_taa.possession_mode,
        new_taa.possession_lbp,
        new_taa.default_lbp,
    )

    if not lbp_overrides:
        return _finalize_open_run(
            _validate_model_overrides(
                dataclasses.replace(
                    model,
                    taa_config=new_taa,
                    **resolved_flat_overrides,
                ),
                model_store,
                base_model=model,
                config_dir=config_dir,
            ),
            model_store._today,
        )

    warmup_days = model_store._derive_warmup_days(new_taa)
    return _finalize_open_run(
        _validate_model_overrides(
            dataclasses.replace(
                model,
                taa_config=new_taa,
                warmup_days=warmup_days,
                **resolved_flat_overrides,
            ),
            model_store,
            base_model=model,
            config_dir=config_dir,
        ),
        model_store._today,
    )


def _build_summary_record(
    config: "Model",
    result: "Any",  # BacktestResult — avoid circular import at module level
    metrics: "Any",  # MetricsResult
    variant: str,
    display_name: str = "",
    constituents: tuple[Constituent, ...] = (),
    report_file: str = "",
) -> "RunSummaryRecord":
    """
    Build a RunSummaryRecord from a successful model run.

    Date strings come from format_effective_window(): a bound whose
    effective coverage fell short of the requested window (shortfall flag
    set by the Simulation layer) is reported as the asterisk-decorated
    EFFECTIVE date:
      - start shortfall → "*<effective_start>"  (e.g. "*2006-08-31")
      - end shortfall   → "<effective_end>*"    (e.g. "2026-04-30*")
    A fully covered historical bound is the plain requested config date. A
    healthy open run reports its effective edge without an asterisk. Per-ticker
    coverage gaps no longer decorate these dates — they are logged as
    WARNINGs and highlighted in the per-run workbook instead.

    Args:
        config:         The (possibly overridden) Model config for this run.
        result:         BacktestResult from SimulationLayer.
        metrics:        MetricsResult from AnalyticsLayer.
        variant:        Sweep variant label (empty string for non-sweep runs).
        display_name:   Optional Model-column display override from
                        RunSpec.display_name (e.g. "VFINX (assets.ini)" for
                        an ambiguous bare-name resolution). Empty = config.key.

    Returns:
        RunSummaryRecord ready for _print_summary_block().
    """
    start_str, end_str = format_effective_window(config, result)

    return RunSummaryRecord(
        model_name=display_name or config.key,
        variant=variant,
        strategy=config.strategy,
        status=config.status,
        data_source=config.source,
        notes=config.notes,
        title=config.title,
        family=config.family,
        constituents=constituents,
        report_file=report_file,
        start_date=start_str,
        end_date=end_str,
        start_balance=config.start_balance,
        end_balance=result.portfolio_value.iloc[-1],
        cagr=metrics.cagr,
        stdev=metrics.annualised_volatility,
        best_year=metrics.best_year_return,
        worst_year=metrics.worst_year_return,
        max_drawdown=metrics.max_drawdown,
        sharpe=metrics.sharpe,
        sortino=metrics.sortino,
        market_corr=metrics.market_correlation,
        ulcer_index=metrics.ulcer_index,
        upi=metrics.ulcer_performance_index,
        trade_count=metrics.trade_count,
        annualized_turnover=metrics.annualized_turnover,
        real_end_balance=metrics.real_end_balance,
        real_cagr=metrics.real_cagr,
    )


_SUMMARY_HEADER = (
    "Model,Strategy,Status,Variant,Start Date,End Date,"
    "Initial Balance,Final Balance,"
    "CAGR,Max. Drawdown,Sortino Ratio,UPI,"
    "Data Source,Stdev,Best Year,Worst Year,"
    "Sharpe Ratio,US Mkt Correlation,Ulcer Index,Real End Balance,Real CAGR"
)

_VERIFY_FIELD_NAMES = (
    "start",
    "end",
    "initial",
    "final",
    "CAGR",
    "MaxDD",
    "Sortino",
    "UPI",
    "source",
)
_VERIFY_FIELD_ORDER = ", ".join(_VERIFY_FIELD_NAMES)


def _format_verify_fields(
    values: "VerifyBaseline | RunSummaryRecord",
) -> tuple[str, ...]:
    """Return the canonical displayed nine-field verification slice."""
    start = (
        values.start_date.isoformat()
        if isinstance(values.start_date, date)
        else values.start_date
    )
    end = (
        values.end_date.isoformat()
        if isinstance(values.end_date, date)
        else values.end_date
    )
    return (
        start,
        end,
        format(values.start_balance, ".0f"),
        format(values.end_balance, ".0f"),
        format(values.cagr, ".4f"),
        format(values.max_drawdown, ".4f"),
        format(values.sortino, ".4f"),
        format(values.upi, ".4f"),
        values.data_source,
    )


def _verify_parse_error(detail: str) -> ValueError:
    return ValueError(
        f"Invalid verify baseline ({detail}). Expected fields: {_VERIFY_FIELD_ORDER}"
    )


def _parse_verify_date(value: str, field_name: str) -> date:
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise _verify_parse_error(f"{field_name} must be a plain ISO date") from exc
    if parsed.isoformat() != value:
        raise _verify_parse_error(f"{field_name} must be a plain ISO date")
    return parsed


def _parse_verify_number(value: str, field_name: str) -> float:
    try:
        return float(value)
    except ValueError as exc:
        raise _verify_parse_error(f"{field_name} must be numeric") from exc


def parse_verify_baseline(raw: str) -> VerifyBaseline:
    """Parse one trimmed nine-field verification baseline."""
    fields = [field.strip() for field in raw.split(",")]
    if len(fields) != len(_VERIFY_FIELD_NAMES):
        raise _verify_parse_error(f"found {len(fields)} fields, expected 9")
    if not fields[8]:
        raise _verify_parse_error("source must be a non-empty key")
    return VerifyBaseline(
        start_date=_parse_verify_date(fields[0], "start"),
        end_date=_parse_verify_date(fields[1], "end"),
        start_balance=_parse_verify_number(fields[2], "initial"),
        end_balance=_parse_verify_number(fields[3], "final"),
        cagr=_parse_verify_number(fields[4], "CAGR"),
        max_drawdown=_parse_verify_number(fields[5], "MaxDD"),
        sortino=_parse_verify_number(fields[6], "Sortino"),
        upi=_parse_verify_number(fields[7], "UPI"),
        data_source=fields[8],
    )


def compare_baseline(
    record: RunSummaryRecord,
    baseline: VerifyBaseline,
) -> VerifyResult:
    """Compare one summary record to its canonicalized verification baseline."""
    if record.failed:
        return VerifyResult(
            model_name=record.model_name,
            passed=False,
            error_msg=record.error_msg,
        )
    expected = _format_verify_fields(baseline)
    actual = _format_verify_fields(record)
    diffs = [
        f"{name}: {wanted} -> {got}"
        for name, wanted, got in zip(
            _VERIFY_FIELD_NAMES,
            expected,
            actual,
            strict=True,
        )
        if wanted != got
    ]
    return VerifyResult(
        model_name=record.model_name,
        passed=not diffs,
        diffs=diffs,
    )


def _print_verify_block(results: "list[VerifyResult]") -> None:
    """Print compact verification outcomes and a footer tally."""
    print()
    print("=== Verify ===")
    if not results:
        print("nothing to verify")
        return
    for result in results:
        status = "PASS" if result.passed else "FAIL"
        detail = result.error_msg or "; ".join(result.diffs)
        suffix = f" - {detail}" if detail else ""
        print(f"{status},{result.model_name}{suffix}")
    passed = sum(result.passed for result in results)
    print(f"{passed} passed, {len(results) - passed} failed")


def _print_summary_block(records: "list[RunSummaryRecord]") -> None:
    """
    Print the end-of-batch summary block to stdout.

    Format:
        === Run Summary ===
        <header CSV line>
        <one CSV row per record>

    Successful records: all fields populated.
    Failed records: Model, Strategy, Status, Variant, then ERROR: <message>;
    the short row stops there, omitting Data Source and all metric fields.

    The block is always printed even for a single-model run, except in
    big-sweep mode (#189): at or above BIG_SWEEP_THRESHOLD records the block
    would be an unreadable wall of rows, so it is skipped - run_batch has
    already written the consolidated summary workbook and printed a notice
    line pointing at it.
    """
    if len(records) >= BIG_SWEEP_THRESHOLD:
        return

    def _finite(value: float, fmt: str) -> str:
        return format(value, fmt) if math.isfinite(value) else "n/a"

    print()
    print("=== Run Summary ===")
    print(_SUMMARY_HEADER)
    for r in records:
        if r.failed:
            print(
                f"{r.model_name},{r.strategy},{r.status},{r.variant},"
                f"ERROR: {r.error_msg}"
            )
        else:
            verify_fields = _format_verify_fields(r)
            print(
                f"{r.model_name},{r.strategy},{r.status},{r.variant},"
                f"{','.join(verify_fields)},"
                f"{r.stdev:.4f},"
                f"{r.best_year:.4f},{r.worst_year:.4f},"
                f"{r.sharpe:.4f},{r.market_corr:.4f},{r.ulcer_index:.4f},"
                f"{_finite(r.real_end_balance, '.0f')},"
                f"{_finite(r.real_cagr, '.4f')}"
            )


# ---------------------------------------------------------------------------
# Debug Excel dump — raw layer output, no computation, no formatting.
# Triggered by --excel-dump / excel_dump=True. Not part of the Presentation
# layer — zero computed columns, zero formulas, no aggregation.
# File name: {run_id}_Debug.xlsx
# ---------------------------------------------------------------------------


def _screen_debug_sheets(
    signals: SignalData, decisions: DecisionData
) -> dict[str, pd.DataFrame]:
    import pandas as pd

    frames = {
        "sig_offensive_ranking": signals.offensive_ranking,
        "dec_offensive_screen": decisions.offensive_screen,
    }
    return {
        name: frame for name, frame in frames.items() if isinstance(frame, pd.DataFrame)
    }


def _collect_debug_sheets(
    prices: PriceData,
    indicators: IndicatorData,
    signals: SignalData,
    decisions: DecisionData,
    allocation: AllocationSeries,
    result: Any,  # BacktestResult
) -> "dict[str, pd.DataFrame]":
    """Collect raw layer DataFrames for the debug workbook."""
    sheets: dict[str, pd.DataFrame] = {}

    # Market Data layer
    calendar = prices.trading_calendar
    filtered_prices = prices.prices.loc[calendar]
    sheets["prices"] = filtered_prices
    off_calendar = prices.prices.loc[~prices.prices.index.isin(calendar)]
    if not off_calendar.empty:
        sheets["prices_off_calendar"] = off_calendar
    # Recomputed on the calendar so the tab is the derivative of the prices
    # tab; row-filtering PriceData.returns would misstate per-day moves for
    # columns whose chain trades off-calendar.
    sheets["returns"] = filtered_prices.pct_change()
    sheets["availability"] = prices.availability.astype(int).loc[calendar]
    if prices.source_tickers is not None:
        sheets["source_tickers"] = prices.source_tickers.loc[calendar]

    # Indicator layer — flatten MultiIndex columns to "ticker|indicator"
    for universe, df in indicators.by_universe.items():
        flat = df.copy()
        flat.columns = [f"{t}|{i}" for t, i in flat.columns]
        sheets[f"ind_{universe}"] = flat

    # Signal layer
    for universe, df in signals.by_universe.items():
        sheets[f"sig_{universe}"] = df

    # Decision layer
    sheets["dec_decisions"] = decisions.decisions
    sheets["dec_assets"] = decisions.final_assets
    sheets["dec_possession"] = decisions.final_possession.rename(
        "final_possession"
    ).to_frame()

    sheets.update(_screen_debug_sheets(signals, decisions))

    # Allocation layer
    sheets["alloc_weights"] = allocation.weights
    sheets["alloc_possession"] = allocation.possession.rename("possession").to_frame()
    sheets["alloc_assets"] = allocation.chosen_assets
    sheets["alloc_signal_period"] = allocation.signal_period.rename(
        "signal_period"
    ).to_frame()

    # Simulation layer
    sheets["sim_portfolio"] = result.portfolio_value.rename(
        "portfolio_value"
    ).to_frame()
    sheets["sim_returns"] = result.period_returns.rename("period_return").to_frame()
    if result.period_returns_df is not None:
        sheets["sim_period_returns"] = result.period_returns_df
    if result.portfolio_values_df is not None:
        sheets["sim_portfolio_values"] = result.portfolio_values_df
    if result.drawdown_df is not None:
        sheets["sim_drawdowns"] = result.drawdown_df
    if result.annual_returns_df is not None:
        sheets["sim_annual_returns"] = result.annual_returns_df

    return sheets


def _dump_debug_excel(
    run_id: str,
    model_name: str,
    prices: PriceData,
    indicators: IndicatorData,
    signals: SignalData,
    decisions: DecisionData,
    allocation: AllocationSeries,
    result: Any,  # BacktestResult — imported locally to avoid circular
    output_dir: Path,
) -> Path | None:
    """
    Write a single .xlsx file containing raw DataFrame output from every
    completed layer. One sheet per DataFrame. No formatting, no aggregation.

    File name: {run_id}_Debug.xlsx
    """
    try:
        import xlsxwriter  # noqa: F401 — presence check before doing any work
    except ImportError:
        logger.error(
            "xlsxwriter is required for --excel-dump. "
            "Install with: python -m pip install xlsxwriter"
        )
        return None

    import pandas as pd

    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"{run_id}_Debug.xlsx"

    sheets = _collect_debug_sheets(
        prices,
        indicators,
        signals,
        decisions,
        allocation,
        result,
    )

    with pd.ExcelWriter(path, engine="xlsxwriter") as writer:
        for sheet_name, df in sheets.items():
            df_out = _strip_time_from_index(df)
            df_out.to_excel(writer, sheet_name=sheet_name, index=True)
            _autofit_columns(writer, sheet_name, df_out)

    logger.info("[%s] Debug Excel written -> %s", model_name, path)
    return path


def _open_file(path: Path) -> None:
    """Open a workbook in the OS default application without failing a run."""
    try:
        if sys.platform == "win32":
            getattr(os, "startfile")(str(path))
        elif sys.platform == "darwin":
            subprocess.run(["open", str(path)], check=True)
        else:
            subprocess.run(["xdg-open", str(path)], check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        logger.warning("Could not auto-open %s: %s", path, exc)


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


def _autofit_columns(
    writer: "pd.ExcelWriter", sheet_name: str, df: "pd.DataFrame"
) -> None:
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
