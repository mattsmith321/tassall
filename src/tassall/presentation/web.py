"""Render the static site from completed runs and the workbook table builders."""

from __future__ import annotations

import ctypes
import html
import json
import math
import os
import re
import shutil
import sys
import tempfile
from collections.abc import Iterator
from dataclasses import asdict
from datetime import date
from importlib.resources import files
from itertools import combinations
from pathlib import Path, PureWindowsPath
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
    RollingReturnWindow,
    RunSummaryRecord,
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


def _metric_format(name: str) -> str:
    if name in excel._METRIC_CURRENCY_METRICS:
        return "money"
    if name in excel._METRIC_YEAR_METRICS:
        return "year"
    if name in excel._METRIC_INTEGER_METRICS:
        return "integer"
    if name in excel._METRIC_PCT_METRICS:
        return "percent"
    return "ratio"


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
            row = dict(group=group, name=name, model=value, format=_metric_format(name))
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


def _with_benchmark_labels(
    rows: list[dict[str, Any]], bench_rows: list[dict[str, Any]], label: str
) -> list[dict[str, Any]]:
    """Keep a chart or table row for a label appearing on either side."""
    by_label = {row[label]: row for row in rows}
    for row in bench_rows:
        by_label.setdefault(row[label], {label: row[label]})
    return [by_label[key] for key in sorted(by_label)]


def _monthly_grid(
    periods: list[dict[str, Any]], label: str
) -> dict[str, list[Any]] | None:
    if label != "Monthly":
        return None
    grid: dict[str, list[Any]] = {}
    for row in periods:
        day = row["d"]
        grid.setdefault(str(day.year), [None] * 12)[day.month - 1] = row["r"]
    return grid


def _rolling_summary(window: RollingReturnWindow) -> dict[str, float]:
    return dict(average=window.average, high=window.high, low=window.low)


def _rolling_pairs(window: RollingReturnWindow) -> list[list[Any]]:
    return [
        [pd.Timestamp(label).date(), value] for label, value in window.series.items()
    ]


def _rolling_payload(
    windows: tuple[RollingReturnWindow, ...] | None,
    benchmark_windows: tuple[RollingReturnWindow, ...] | None,
) -> dict[str, Any] | None:
    if not windows:
        return None
    by_years = {w.years: w for w in benchmark_windows or ()}
    summaries, charts = [], []
    for window in windows:
        bench = by_years.get(window.years)
        summaries.append(
            dict(
                years=window.years,
                model=_rolling_summary(window),
                bench=_rolling_summary(bench) if bench else None,
            )
        )
        if window.years in (3, 5):
            charts.append(
                dict(
                    years=window.years,
                    model=_rolling_pairs(window),
                    bench=_rolling_pairs(bench) if bench else None,
                )
            )
    return dict(windows=summaries, charts=charts)


def _episode_rows(metrics: MetricsResult) -> list[dict[str, Any]]:
    return [asdict(episode) for episode in metrics.drawdown_episodes or ()]


def _report_figures(metrics: MetricsResult, compared: bool) -> dict[str, Any]:
    bench = metrics.benchmark_metrics if compared else None
    return dict(
        drawdowns=dict(
            model=_episode_rows(metrics),
            bench=_episode_rows(bench) if bench else None,
        ),
        rolling=_rolling_payload(
            metrics.rolling_returns, bench.rolling_returns if bench else None
        ),
        updown=[asdict(row) for row in metrics.up_down_markets]
        if compared and metrics.up_down_markets
        else None,
    )


def _report_results(
    result: BacktestResult, metrics: MetricsResult, model: Model, title: str
) -> dict[str, Any]:
    window = excel.format_effective_window(model, result)
    summary = [excel.build_summary_row(metrics, model, *window, title)]
    compared = _compared(model, metrics)
    annual = excel.build_annual_hub_table(
        COL_KEY_MODEL,
        result,
        model,
        metrics.annual_inflation,
        metrics.active_annual_returns if compared else None,
    )
    periods = excel.build_period_table(
        COL_KEY_MODEL,
        result,
        model,
        metrics.active_period_returns if compared else None,
    )
    period_rows = _periods(periods)
    label = _period_label(model.trading_frequency)
    grid = _monthly_grid(period_rows, label)
    annual_rows = _annual(annual)
    benchmark = model.benchmark_ticker.ticker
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
        annual_rows = _with_benchmark_labels(annual_rows, bench["annual"], "Year")
        period_rows = _with_benchmark_labels(period_rows, bench["periods"], "d")
    trades = metrics.trades_report
    data = dict(
        model=dict(
            summary=summary,
            period_label=label,
            annual=annual_rows,
            periods=period_rows,
            grid=grid,
        ),
        bench=bench,
        benchmark=benchmark,
        metrics=_metric_rows(metrics, model, compared),
        **_report_figures(metrics, compared),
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


_MARKER = ".tassall-site"
_MARKER_TEXT = "Generated by tassall --publish. Everything in this folder is replaced on every publish.\n"
_RESERVED = {"assets", "models", "models.html", _MARKER}


class CopyRefused(ValueError):
    """The destination failed its pre-copy checks or marker establishment."""


def _link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _marker_valid(marker: Path) -> bool:
    return not _link(marker) and marker.is_file()


def _check_owned(path: Path) -> None:
    if not path.exists():
        return
    if path.is_dir() and (_marker_valid(path / _MARKER) or not any(path.iterdir())):
        return
    raise ValueError(f"Unowned publish folder: {path}")


def check_roots(build: Path, destination: Path | None, pages: Path | None) -> None:
    paths = [p for p in (build, destination, pages) if p is not None]
    for p in paths:
        if _link(p):
            raise ValueError(f"Publish root is a link: {p}")
    _check_overlap(paths)
    _check_owned(build)
    if destination is not None:
        _check_owned(destination)
        _check_reachable(destination)


def _check_overlap(paths: list[Path]) -> None:
    resolved = [Path(os.path.normcase(p.resolve())) for p in paths]
    for first, second in combinations(resolved, 2):
        if first == second or first in second.parents or second in first.parents:
            raise ValueError(f"Publish folders overlap: {first} and {second}")


def _check_reachable(destination: Path) -> None:
    ancestor = destination
    while not ancestor.exists() and ancestor != ancestor.parent:
        ancestor = ancestor.parent
    if not ancestor.is_dir():
        raise ValueError(f"Destination is unreachable: {destination}")


def _establish_marker(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    marker = root / _MARKER
    if _marker_valid(marker):
        return
    try:
        with marker.open("x", encoding="utf-8") as output:
            output.write(_MARKER_TEXT)
    except FileExistsError:
        if not _marker_valid(marker):
            raise ValueError(f"Invalid publish marker: {marker}") from None


def _remove_entry(path: Path) -> None:
    if path.is_junction():
        path.rmdir()
    elif path.is_symlink() or not path.is_dir():
        path.unlink()
    else:
        for child in path.iterdir():
            _remove_entry(child)
        path.rmdir()


def prepare_build(build: Path, destination: Path | None, pages: Path | None) -> None:
    check_roots(build, destination, pages)
    _establish_marker(build)
    for child in build.iterdir():
        if not _is_marker(child):
            _remove_entry(child)
    for name in ("models", "assets"):
        (build / name).mkdir()


def _is_marker(path: Path) -> bool:
    return os.path.normcase(path.name) == _MARKER


def _page_name(path: Path, seen: set[str]) -> bool:
    name = path.name.lower()
    if name in seen or name in _RESERVED:
        raise ValueError(f"Duplicate or reserved page entry: {path.name}")
    seen.add(name)
    if name == "index.html" and not path.is_file():
        raise ValueError(f"Index must be a regular file: {path}")
    if not path.is_file() or not name.endswith(".html"):
        return False
    if not re.fullmatch(r"[A-Za-z0-9._-]+", path.name) or _device_name(path.name):
        raise ValueError(f"Invalid page file name: {path.name}")
    return True


def _walk_pages(folder: Path, *, top: bool = True) -> Iterator[tuple[Path, bool]]:
    if _link(folder) or not folder.is_dir():
        raise ValueError(f"Invalid pages folder: {folder}")
    seen: set[str] = set()
    for entry in sorted(folder.iterdir()):
        if _link(entry):
            raise ValueError(f"Link in pages folder: {entry}")
        wrapped = top and _page_name(entry, seen)
        yield entry, wrapped
        if entry.is_dir():
            yield from _walk_pages(entry, top=False)


def discover_pages(folder: Path | None) -> tuple[str, ...]:
    if folder is None:
        return ()
    return tuple(p.name for p, wrapped in _walk_pages(folder) if wrapped)


def _page_href(name: str) -> str:
    return "index.html" if name.lower() == "index.html" else name


def navigation(names: tuple[str, ...]) -> tuple[tuple[str, str], ...]:
    home = any(n.lower() == "index.html" for n in names)
    links = (
        [("Home", "index.html"), ("Models", "models.html")]
        if home
        else [("Models", "index.html")]
    )
    for name in sorted(names, key=str.lower):
        if name.lower() != "index.html":
            # Capitalise each word but keep its other letters, so FAQ stays FAQ.
            words = re.split("[-_]", Path(name).stem)
            label = " ".join(word[:1].upper() + word[1:] for word in words)
            links.append((label, name))
    return tuple(links)


def write_pages(
    site: SiteRequest, folder: Path | None, planned: tuple[str, ...]
) -> None:
    if folder is None:
        return
    observed = set()
    for entry, wrapped in _walk_pages(folder):
        target = site.build_dir / entry.relative_to(folder)
        if wrapped:
            if entry.name not in planned:
                raise ValueError(f"Page added after check: {entry}")
            observed.add(entry.name)
            href = _page_href(entry.name)
            label = next(label for label, link in site.navigation if link == href)
            page = _page(
                site, label, {"kind": "page"}, body=entry.read_text(encoding="utf-8")
            )
            (site.build_dir / href).write_text(page, encoding="utf-8")
        elif entry.is_dir():
            target.mkdir(exist_ok=True)
        else:
            shutil.copyfile(entry, target)
    missing = set(planned) - observed
    if missing:
        raise ValueError(f"Page removed after check: {', '.join(sorted(missing))}")


def validate_models(names: list[str], trading: tuple[str, ...]) -> None:
    seen: dict[str, str] = {}
    for name in names:
        filename = report_file_name(name).lower()
        if filename in seen:
            raise ValueError(f"Report filename collision: {seen[filename]} and {name}")
        seen[filename] = name
    for name in trading:
        if name not in names:
            raise ValueError(f"Unknown publish.trading model: {name}")


def _windows_hard_links(path: Path, kernel: Any) -> bool | None:
    if PureWindowsPath(path).drive.startswith("\\\\"):
        return None
    root = ctypes.create_unicode_buffer(32768)
    if not kernel.GetVolumePathNameW(str(path), root, len(root)):
        return None
    if kernel.GetDriveTypeW(root) in (0, 1, 4):
        return None
    flags = ctypes.c_uint32()
    if not kernel.GetVolumeInformationW(
        root, None, 0, None, None, ctypes.byref(flags), None, 0
    ):
        return None
    return bool(flags.value & 0x00400000)


def _volume_hard_links(path: Path) -> bool | None:
    if sys.platform == "win32":
        return _windows_hard_links(path.resolve(), ctypes.windll.kernel32)
    return None


def _link_count(path: Path) -> int:
    return os.lstat(path).st_nlink


def _replace_file(path: Path, support: bool | None) -> bool:
    count = _link_count(path)
    return count > 1 or (count == 0 and support is not False)


def _reconcile(source: Path, target: Path, support: bool | None) -> None:
    if _link(source):
        raise OSError(f"Link in built site: {source}")
    directory = source.is_dir()
    if _link(target):
        _remove_entry(target)
    elif target.exists() and (
        directory != target.is_dir()
        or (not directory and _replace_file(target, support))
    ):
        _remove_entry(target)
    if directory:
        target.mkdir(exist_ok=True)
        for entry in source.iterdir():
            _reconcile(entry, target / entry.name, support)
    else:
        shutil.copyfile(source, target)


def _prune(source: Path, target: Path, *, top: bool = True) -> None:
    for entry in target.iterdir():
        if top and _is_marker(entry):
            continue
        original = source / entry.name
        if _link(entry) or not original.exists():
            _remove_entry(entry)
        elif entry.is_dir():
            _prune(original, entry, top=False)


def publish_site(build_dir: Path, destination: Path, pages_dir: Path | None) -> None:
    try:
        check_roots(build_dir, destination, pages_dir)
        _establish_marker(destination)
    except (OSError, ValueError) as exc:
        raise CopyRefused(str(exc)) from exc
    support = _volume_hard_links(destination)
    for entry in build_dir.iterdir():
        if not _is_marker(entry):
            _reconcile(entry, destination / entry.name, support)
    _prune(build_dir, destination)


def _trading_tags(
    records: dict[str, RunSummaryRecord], trading: tuple[str, ...]
) -> dict[str, str]:
    """Tag each traded model and its published sleeves; the first tag wins."""
    tags: dict[str, str] = {}
    for name in trading:
        if name not in records:
            continue
        record = records[name]
        tags.setdefault(name, "Trading")
        for part in sorted(record.constituents, key=lambda c: -c.weight):
            if part.published_name in records:
                tags.setdefault(
                    part.published_name,
                    f"Sleeve of {record.title or name}, {part.weight}%",
                )
    return tags


def _models_row(record: RunSummaryRecord) -> dict[str, Any]:
    return dict(
        name=record.model_name,
        title=record.title or record.model_name,
        family=record.family,
        href=record.report_file,
        start=record.start_date,
        category=model_type(record.status, record.strategy, record.constituents),
        score=record.score,
        cagr=record.cagr,
        maxdd=record.max_drawdown,
        sortino=record.sortino,
        upi=record.upi,
        stdev=record.stdev,
        best=record.best_year,
        worst=record.worst_year,
        sharpe=record.sharpe,
        corr=record.market_corr,
        final=record.end_balance,
    )


def _lede(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "No model ran."
    years = sorted({row["start"].lstrip("*")[:4] for row in rows})
    basis = (
        f"Every model starts in {years[0]}."
        if len(years) == 1
        else f"Start dates differ ({', '.join(years)}). Compare rows with care."
    )
    count = "1 model" if len(rows) == 1 else f"{len(rows)} models"
    return f"{count}. {basis}"


def assemble_site(
    site: SiteRequest, records: list[RunSummaryRecord], trading: tuple[str, ...]
) -> None:
    resources = files("tassall.presentation").joinpath("site_assets")
    for asset in resources.iterdir():
        (site.build_dir / "assets" / asset.name).write_bytes(asset.read_bytes())
    successful = {r.model_name: r for r in records if not r.failed}
    tags = _trading_tags(successful, trading)
    rows = [dict(_models_row(r), tag=tags.get(name)) for name, r in successful.items()]
    errors = []
    for r in records:
        if r.failed:
            title = r.title or r.model_name
            href = "models/" + report_file_name(r.model_name)
            errors.append(dict(name=title, message=r.error_msg, href=href))
            payload = dict(
                kind="failed",
                title=title,
                message=f"This model did not run in the publish of {site.run_label}.",
                error=r.error_msg,
            )
            (site.build_dir / href).write_text(
                _page(site, title, payload, "../"), encoding="utf-8"
            )
    models = dict(kind="models", models=rows, lede=_lede(rows), errors=errors)
    (site.build_dir / site.models_href).write_text(
        _page(site, "All models", models), encoding="utf-8"
    )
