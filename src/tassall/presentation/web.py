"""Render the static site from completed runs and the workbook table builders."""

from __future__ import annotations

import html
import json
import math
import os
import re
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from tassall.contracts import (
    COL_KEY_MODEL,
    BacktestResult,
    Constituent,
    CurrentModelSignal,
    MetricsResult,
    Model,
    ModelTrade,
    SiteRequest,
)
from tassall.presentation import excel


def _device_name(filename: str) -> bool:
    return bool(
        re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]", filename.split(".")[0], re.I)
    )


def report_file_name(name: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-.")
    if not stem or len(stem) > 100 or _device_name(stem):
        raise ValueError(f"Invalid report file name for model {name!r}")
    return stem + ".html"


def model_type(
    status: str, strategy: str, constituents: tuple[Constituent, ...]
) -> str:
    if status == "benchmark":
        return "Benchmark"
    if strategy == "PORTFOLIO" and constituents:
        return "Blend"
    return {
        "PORTFOLIO": "Portfolio",
        "ASSET": "Asset",
        "XDM": "Tactical",
        "BAA": "Tactical",
    }.get(strategy, strategy)


def _scalar(value: Any) -> Any:
    if pd.isna(value):
        return None
    if isinstance(value, date):
        return value.isoformat()
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _normalize(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _normalize(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_normalize(v) for v in value]
    return _scalar(value)


def _page(
    site: SiteRequest,
    title: str,
    data: dict[str, Any],
    root: str = "",
    body: str = '<div id="app"></div>',
) -> str:
    blob = json.dumps(
        _normalize(data), allow_nan=False, separators=(",", ":")
    ).translate({ord("<"): r"\u003c", ord(">"): r"\u003e", ord("&"): r"\u0026"})
    esc = html.escape
    nav = "".join(
        f'<a href="{root}{esc(href)}">{esc(label)}</a>'
        for label, href in site.navigation
    )
    assets = root + "assets/"
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title><link rel="icon" href="{assets}tassall-chart-favicon.ico"><link rel="icon" type="image/svg+xml" href="{assets}tassall-chart-favicon.svg">
<link rel="stylesheet" href="{assets}site.css"></head><body class="viz-root">
<header class="site"><a class="brand" href="{root}{esc(site.navigation[0][1])}"><picture>
<source media="(prefers-color-scheme: dark)" srcset="{assets}tassall-chart-logo-dark.svg">
<img src="{assets}tassall-chart-logo.svg" alt="Tassall" width="144" height="36"></picture></a>
<nav>{nav}</nav><span class="asof">Run of {esc(site.run_label)}</span></header>
<main>{body}</main><footer class="site">Backtested results, not a record of money actually invested.</footer>
<script id="data" type="application/json">{blob}</script><script src="{assets}site.js"></script></body></html>'''


def _period_label(frequency: str) -> str:
    if frequency.startswith("W-"):
        return "Weekly"
    return {"ME": "Monthly", "B": "Daily", "D": "Daily"}.get(frequency, "Period")


def _periods(frame: pd.DataFrame | None) -> list[dict[str, Any]]:
    if frame is None:
        return []
    return [
        dict(
            d=pd.Timestamp(label).date(),
            r=row["Return"],
            bal=row["Balance"],
            dd=row["Drawdown"],
            act=row.get("Active Return"),
            tk=row.get("Ticker"),
            poss=row.get("Possession"),
        )
        for label, row in frame.iterrows()
    ]


def _annual(frame: pd.DataFrame | None) -> list[dict[str, Any]]:
    if frame is None:
        return []
    return [dict(Year=year, **row.to_dict()) for year, row in frame.iterrows()]


def _metric_rows(
    metrics: MetricsResult, model: Model, compared: bool
) -> list[dict[str, Any]]:
    group = ""
    rows = []
    for name, value, benchmark in excel.build_metrics_table(metrics, model).itertuples(
        index=False, name=None
    ):
        if name.startswith("--"):
            group = name.strip("- ")
        else:
            row = dict(group=group, name=name, model=value)
            if compared:
                row["bench"] = benchmark
            rows.append(row)
    return rows


def _holdings(metrics: MetricsResult, model: Model) -> list[dict[str, Any]]:
    rows = excel.build_allocation_table(metrics, model).itertuples(
        index=False, name=None
    )
    return [
        dict(
            universe=universe,
            asset=asset,
            periods=periods,
            share=share,
            avg=avg,
            gain=gain,
            loss=loss,
        )
        for universe, asset, periods, share, avg, gain, loss in rows
        if periods != ""
    ]


def _parameters(model: Model) -> list[dict[str, Any]]:
    rows = []
    group = ""
    for key, value, header in excel.build_parameters_table(model):
        if header:
            group = key
        else:
            rows.append(dict(group=group, key=key, value=str(value)))
    return rows


def _trade(trade: ModelTrade) -> dict[str, Any]:
    return dict(
        n=trade.number,
        start=trade.start_date,
        end="open" if trade.is_open and trade.is_partial else trade.end_date,
        is_open=trade.is_open,
        as_of=trade.as_of,
        dur=trade.duration,
        poss=trade.possession,
        asset=excel._format_holding_cell(trade.assets, trade.weights)[0],
        ret=trade.model_return,
        bench=trade.benchmark_return,
        excess=trade.excess_return,
    )


def _signal(signal: CurrentModelSignal | None) -> dict[str, Any] | None:
    if signal is None:
        return None
    selection = (
        excel._format_holding_cell(signal.selected_assets, signal.selected_weights)[0]
        or "no eligible asset"
    )
    if signal.awaiting:
        selection = f"PARTIAL DATA (awaiting: {', '.join(signal.awaiting)})"
    return dict(
        title=f"Current Model Signal - as of {signal.signal_date}",
        next=f"{signal.stance} - {selection}",
        tables=[
            dict(
                name=excel._signal_context_heading(t, signal),
                weighting=t.weighting,
                rows=[(r.ticker, r.score) for r in t.rows],
            )
            for t in signal.context_tables
        ],
    )


def _parts(model: Model, constituents: tuple[Constituent, ...]) -> list[dict[str, Any]]:
    config = model.portfolio_config
    if config is None or len(config.weights) != len(model.tickers):
        return []
    links = {
        c.reference: report_file_name(c.published_name)
        for c in constituents
        if c.published_name
    }
    return [
        dict(
            name=t.ticker,
            weight=w,
            link=links.get(t.ticker) if t.source == "MODEL" else None,
        )
        for t, w in zip(model.tickers, config.weights, strict=True)
    ]


def _compared(model: Model, metrics: MetricsResult) -> bool:
    own_benchmark = (
        model.strategy == "ASSET"
        and model.tickers[0].ticker == model.benchmark_ticker.ticker
    )
    return metrics.benchmark_metrics is not None and not own_benchmark


def _report_results(
    result: BacktestResult, metrics: MetricsResult, model: Model, title: str
) -> dict[str, Any]:
    window = excel.format_effective_window(model, result)
    summary = [excel.build_summary_row(metrics, model, *window, title)]
    annual = excel.build_annual_hub_table(
        COL_KEY_MODEL,
        result,
        model,
        metrics.annual_inflation,
        metrics.active_annual_returns,
    )
    periods = excel.build_period_table(
        COL_KEY_MODEL, result, model, metrics.active_period_returns
    )
    period_rows = _periods(periods)
    label = _period_label(model.trading_frequency)
    grid: dict[str, list[Any]] | None = None
    if label == "Monthly":
        grid = {}
        for row in period_rows:
            day = row["d"]
            grid.setdefault(str(day.year), [None] * 12)[day.month - 1] = row["r"]
    benchmark = model.benchmark_ticker.ticker
    compared = _compared(model, metrics)
    bench = None
    if compared:
        assert metrics.benchmark_metrics is not None
        summary.append(
            excel.build_summary_row(
                metrics.benchmark_metrics, model, *window, benchmark
            )
        )
        bench = dict(
            periods=_periods(excel.build_monthly_hub_table(benchmark, result)),
            annual=_annual(
                excel.build_annual_hub_table(
                    benchmark, result, model, metrics.annual_inflation
                )
            ),
        )
    trades = metrics.trades_report
    data = dict(
        model=dict(
            summary=summary,
            period_label=label,
            annual=_annual(annual),
            periods=period_rows,
            grid=grid,
        ),
        bench=bench,
        benchmark=benchmark,
        metrics=_metric_rows(metrics, model, compared),
        holdings=_holdings(metrics, model),
        params=_parameters(model),
        trades=[_trade(t) for t in trades.trades] if trades else [],
        has_trades=trades is not None,
        signal=_signal(trades.current_signal) if trades else None,
    )
    for key, m in (metrics.universe_metrics or {}).items():
        data[key] = [{"CAGR": m.cagr, "Max Drawdown": m.max_drawdown}]
    return data


class WebPresenter:
    """Render a hydrated model and its completed results as a static report."""

    def render_report(
        self,
        result: BacktestResult,
        metrics: MetricsResult,
        model: Model,
        site: SiteRequest,
        summary_name: str,
        constituents: tuple[Constituent, ...],
    ) -> str:
        title = model.title or summary_name
        path = Path("models") / report_file_name(summary_name)
        payload = dict(
            kind="report",
            models_href="../" + site.models_href,
            meta=dict(
                name=title,
                description=model.description,
                strategy=model.strategy,
                source=model.source,
                category=model_type(model.status, model.strategy, constituents),
                notes=model.notes,
            ),
            parts=_parts(model, constituents),
            rebalance=model.portfolio_config.rebalance_frequency
            if model.portfolio_config
            else None,
            results=_report_results(result, metrics, model, title),
        )
        page = _page(site, title, payload, "../")
        with tempfile.NamedTemporaryFile(
            dir=site.build_dir / "models", delete=False
        ) as tmp:
            temporary = Path(tmp.name)
        try:
            temporary.write_text(page, encoding="utf-8")
            os.replace(temporary, site.build_dir / path)
        finally:
            temporary.unlink(missing_ok=True)
        return path.as_posix()
