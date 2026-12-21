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
    BlendAllocation,
    BlendSignals,
    Constituent,
    FundAllocation,
    MetricsResult,
    Model,
    ModelTrade,
    ModelTradesReport,
    PeriodSignal,
    PeriodSignalRow,
    PeriodSignalTable,
    RollingReturnWindow,
    RunSummaryRecord,
    SiteRequest,
    SleeveMove,
    SleeveSignal,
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


def _word_list(words: tuple[str, ...]) -> str:
    if len(words) < 2:
        return "".join(words)
    return ", ".join(words[:-1]) + " and " + words[-1]


def _holdings_text(signal: PeriodSignal) -> str:
    if len({weight for _, weight in signal.holdings}) <= 1:
        return _word_list(tuple(ticker for ticker, _ in signal.holdings))
    return _word_list(
        tuple(f"{ticker} {weight:.0%}" for ticker, weight in signal.holdings)
    )


def _signal_day(stamp: date) -> str:
    return f"{stamp:%b} {stamp.day}, {stamp.year}"


def _signal_titles(signal: PeriodSignal) -> tuple[str, str]:
    month = signal.period_end.strftime("%B %Y")
    target = signal.target_end.strftime("%B %Y")
    stamp = signal.prices_through
    day = _signal_day(stamp) if stamp else ""
    if signal.is_final:
        return (
            f"{month} signals for {target}",
            f"Final. Prices through {day}." if day else "Final.",
        )
    sub = (
        f"Provisional until {month} is finished."
        if signal.is_started or signal.is_upcoming
        else ""
    )
    if day:
        qualifier = "stamped" if signal.prices_ahead else "as of"
        return f"Current data ({qualifier} {day}) for {target}", sub
    return f"Current data for {target}", sub


def _signal_message(signal: PeriodSignal, final: PeriodSignal | None) -> str | None:
    month = signal.period_end.strftime("%B %Y")
    if not signal.is_started:
        message = (
            f"{month} has not started."
            if signal.is_upcoming
            else f"This run has no signal for {month}."
        )
        if final and final.stance and not final.awaiting:
            message += f" The {final.period_end:%B %Y} signals are the latest."
        return message
    if signal.awaiting:
        return f"Waiting for prices for {_word_list(signal.awaiting)}. The scores below are incomplete, so no pick is shown."
    if signal.stance is None:
        return f"No signal is available for {month}."
    return None


def _gate_conclusion(signal: PeriodSignal, *, fallback: bool = False) -> str:
    if fallback:
        verb = "falls back" if signal.is_final else "would fall back"
        return f"but no offensive asset is eligible, so the model {verb} to defensive."
    verb = "is" if signal.is_final else "would be"
    return f"so the model {verb} {signal.stance}."


def _gate_result(signal: PeriodSignal, table: PeriodSignalTable | None) -> str:
    fallback = signal.override_cause == "no_eligible_offensive"
    if signal.possession_mode == "BREADTH" and signal.breadth_count is not None:
        count, threshold = signal.breadth_count, signal.breadth_threshold
        assets = "asset is" if count == 1 else "assets are"
        needed = "is" if threshold == 1 else "are"
        return (
            f"{count} gate {assets} positive and {threshold} {needed} needed, "
            + _gate_conclusion(signal, fallback=fallback)
        )
    if table and signal.possession_mode == "ABSOLUTE":
        sentence = _absolute_result(signal, table, fallback)
        if sentence:
            return sentence
    verb = "is" if signal.is_final else "would be"
    return f"The model {verb} {signal.stance}."


def _marked_rows(table: PeriodSignalTable | None) -> tuple[PeriodSignalRow, ...]:
    if table is None:
        return ()
    return tuple(row for row in table.rows if row.is_marked)


def _absolute_result(
    signal: PeriodSignal, table: PeriodSignalTable, fallback: bool
) -> str | None:
    marks = tuple(row.ticker for row in _marked_rows(table))
    winners = tuple(name for name in marks if name != signal.risk_free)
    if winners and (fallback or signal.stance == "offensive"):
        beat = "beats" if len(winners) == 1 else "beat"
        return f"{_word_list(winners)} {beat} {signal.risk_free}, " + _gate_conclusion(
            signal, fallback=fallback
        )
    if signal.stance == "defensive" and signal.risk_free in marks:
        return f"Nothing beats {signal.risk_free}, " + _gate_conclusion(signal)
    return None


def _pick_result(signal: PeriodSignal, table: PeriodSignalTable | None) -> str:
    verb = "holds" if signal.is_final else "would hold"
    if not signal.holdings:
        return f"No {signal.stance} asset is eligible, so the model {verb} nothing."
    held = _holdings_text(signal)
    if (
        signal.stance == "offensive"
        and signal.override_cause == "period_loss_screen"
        and signal.screened_out
    ):
        return f"The one-period loss screen passed over {_word_list(signal.screened_out)}, so the model {verb} {held}."
    places = [row.place for row in _marked_rows(table)]
    count = len(signal.holdings)
    if places == list(range(1, count + 1)):
        if count == 1:
            return f"{held} has the best score, so the model {verb} {held}."
        return f"The model {verb} the {count} best scores: {held}."
    return f"The model {verb} {held}."


def _score_table(
    table: PeriodSignalTable | None, mode: str, *, marked: bool = True
) -> dict[str, Any] | None:
    if table is None:
        return None
    tag = "Selected"
    if table.universe == "possession":
        tag = "Positive" if mode == "BREADTH" else "Winner"
    direction = "higher" if table.weighting == "PERF" else "lower"
    return dict(
        score_label=f"Score ({direction} is better)",
        weighting=table.weighting,
        tag=tag,
        rows=[[r.place, r.ticker, r.score, marked and r.is_marked] for r in table.rows],
    )


def _decision_card(signal: PeriodSignal) -> dict[str, Any]:
    assert signal.stance is not None
    tables = {t.universe: t for t in signal.tables}
    gate, pick = tables.get("possession"), tables.get(signal.stance)
    other = "defensive" if signal.stance == "offensive" else "offensive"
    mode = signal.possession_mode
    action = "Hold" if signal.is_final else "Leaning to"
    call = (
        f"{action} {_holdings_text(signal)}" if signal.holdings else "No eligible asset"
    )
    return dict(
        stance=signal.stance,
        call=f"{call} for {signal.target_end:%B %Y}",
        steps=[
            dict(
                heading="Offensive or defensive?",
                table=_score_table(gate, mode),
                result=_gate_result(signal, gate),
            ),
            dict(
                heading=f"{signal.stance.capitalize()} pick",
                table=_score_table(pick, mode),
                result=_pick_result(signal, pick),
            ),
        ],
        unused=dict(
            heading=f"{other.capitalize()} assets",
            table=_score_table(tables[other], mode, marked=False),
        )
        if other in tables
        else None,
    )


def _signal_card(
    signal: PeriodSignal | None, final: PeriodSignal | None
) -> dict[str, Any]:
    card: dict[str, Any] = dict(
        title="Final signal",
        sub="",
        message="No finished period yet.",
        stance=None,
        call=None,
        steps=[],
        unused=None,
    )
    if signal is None:
        return card
    card["title"], card["sub"] = _signal_titles(signal)
    card["message"] = _signal_message(signal, final)
    if card["message"] is None:
        card.update(_decision_card(signal))
    elif signal.awaiting:
        card["steps"] = [
            dict(
                heading=f"{t.universe.capitalize()} scores",
                table=_score_table(t, signal.possession_mode, marked=False),
                result=None,
            )
            for t in signal.tables
        ]
    return card


def _signal_summary(final: PeriodSignal | None) -> str:
    if final is None:
        return "No finished period yet."
    if final.awaiting:
        return f"Final signal: waiting for prices for {_word_list(final.awaiting)}."
    if final.stance is None:
        return f"Final signal: none available for {final.period_end:%B %Y}."
    action = f"hold {_holdings_text(final)}" if final.holdings else "no eligible asset"
    return f"Final signal: {action} for {final.target_end:%B %Y} ({final.stance})."


def _signals(report: ModelTradesReport | None) -> dict[str, Any] | None:
    if report is None or report.signals is None:
        return None
    signals = report.signals
    return dict(
        summary=_signal_summary(signals.final),
        final=_signal_card(signals.final, signals.final),
        current=_signal_card(signals.current, signals.final),
    )


def _sleeve_decision(
    kind: str, signal: PeriodSignal | None, month: str
) -> tuple[str | None, str]:
    if kind == "fixed":
        return None, "No signal: fixed holding"
    if kind == "tactical":
        return None, "No signal view for this model"
    if signal is not None and signal.awaiting:
        return None, f"Waiting for prices for {_word_list(signal.awaiting)}"
    if signal is None or signal.stance is None:
        return None, f"No signal for {month}"
    return signal.stance, _holdings_text(
        signal
    ) if signal.holdings else "No eligible asset"


def _sleeve_row(
    sleeve: SleeveSignal, signal: PeriodSignal | None, month: str, links: dict[str, str]
) -> dict[str, Any]:
    stance, text = _sleeve_decision(sleeve.kind, signal, month)
    link = links.get(sleeve.reference)
    if link and sleeve.kind == "signal":
        link += "#signals"
    return dict(
        title=sleeve.title, weight=sleeve.weight, link=link, stance=stance, text=text
    )


def _sleeve_note(rows: list[dict[str, Any]]) -> str | None:
    if any(row["link"] for row in rows):
        return "Select a linked sleeve to open its report."
    return None


def _blend_signals(
    signals: BlendSignals | None, constituents: tuple[Constituent, ...]
) -> dict[str, Any] | None:
    if signals is None:
        return None
    links = {
        c.reference: report_file_name(c.published_name)
        for c in constituents
        if c.published_name
    }
    month = signals.final_end.strftime("%B %Y")
    rows = [_sleeve_row(s, s.final, month, links) for s in signals.sleeves]
    final = dict(
        title=f"{month} signals for {signals.final_target:%B %Y}",
        sub=f"Final. Prices through {_signal_day(signals.final_through)}."
        if signals.final_through
        else "Final.",
        message=None,
        column="Holds",
        rows=rows,
        note=_sleeve_note(rows),
    )
    return dict(
        final=final,
        current=_current_blend_card(signals, links, rows),
        calculator=_blend_calculator(signals),
    )


_CALCULATOR_BLOCKS = {
    "unsupported_weights": "This blend has a negative weight.",
    "membership": "This blend's weights follow a membership file.",
    "no_weights": "The blend has no weights for {month}.",
    "no_schedule": "The blend has no rebalance schedule for {month}.",
    "no_run": "{sleeve} was not run for this report.",
    "nested_blend": "{sleeve} is a blend, and its holdings are not listed.",
    "not_monthly": "{sleeve} has no monthly signal.",
    "waiting": "{sleeve} is waiting for prices for {tickers}.",
    "no_signal": "{sleeve} has no signal for {month}.",
    "no_holding": "{sleeve} holds nothing in {month}.",
}


def _calculator_message(card: BlendAllocation) -> str | None:
    if not card.blocked_reason:
        return None
    detail = _CALCULATOR_BLOCKS[card.blocked_reason].format(
        month=card.blocked_month.strftime("%B %Y") if card.blocked_month else "",
        sleeve=card.blocked_sleeve,
        tickers=_word_list(card.blocked_tickers),
    )
    return f"No figures for {card.target_end:%B %Y}. {detail}"


def _calculator_intro(card: BlendAllocation) -> str:
    month = card.balance_end.strftime("%B %Y")
    sentences = [f"From the final {month} signals."]
    if card.prices_basis == "shared":
        assert card.prices_through is not None
        sentences.append(
            f"The tactical sleeves' prices run through {_signal_day(card.prices_through)}."
        )
    elif card.prices_basis == "mixed":
        sentences.append(
            "A common price day is not available for the tactical sleeves."
        )
    if not card.blocked_reason:
        sentences.append(
            f"Type one account's balances at the end of {month}. Nothing typed here is saved or added to the site."
        )
    return " ".join(sentences)


def _calculator_fund(row: FundAllocation, card: BlendAllocation) -> dict[str, Any]:
    tag = None
    if not row.held:
        tag = f"new for {card.target_end:%B}"
    elif row.target_weight == 0:
        tag = f"held in {card.balance_end:%B} only"
    return dict(
        name=row.fund,
        tag=tag,
        expected=row.expected_weight,
        target=row.target_weight,
        moves=list(row.moves),
    )


def _sleeve_change_note(move: SleeveMove) -> str:
    if set(move.held) == set(move.target):
        return f"{move.title} changes its weights in {_word_list(move.target)}."
    return (
        f"{move.title} moves from {_word_list(move.held)} to {_word_list(move.target)}."
    )


def _follow_notes(card: BlendAllocation) -> list[str]:
    notes = [
        "Not rebalanced. The account keeps its own percentages. Only a sleeve whose holdings change trades, unless you change the cash target."
    ]
    notes.extend(_sleeve_change_note(move) for move in card.sleeves if move.changed)
    unchanged = tuple(move.title for move in card.sleeves if not move.changed)
    if unchanged:
        action = "keeps its" if len(unchanged) == 1 else "keep their"
        notes.append(f"{_word_list(unchanged)} {action} holdings.")
    for row in card.funds:
        if row.owners:
            owners = _word_list(
                tuple(f"{share:.1%} {title}" for title, share in row.owners)
            )
            notes.append(
                f"{row.fund} was held by {len(row.owners)} sleeves. Its balance is counted as {owners}, by the weights the sleeves had in the blend at the end of {card.balance_end:%B %Y}."
            )
    return notes


def _calculator_basis_notes(card: BlendAllocation) -> list[str]:
    month = card.balance_end.strftime("%B %Y")
    estimate = f"Expected % and the split of a shared fund are estimates for the end of {month}."
    notes = [
        f"{s.title} trades at the next close, so its return for {month} can run to a close after the month ends. {estimate}"
        for s in card.sleeves
        if s.execution != "signal_close"
    ]
    notes.extend(
        f"{s.title} holds several funds, counted at the weights it chose for {month}. {estimate}"
        for s in card.sleeves
        if len(s.held) > 1
    )
    return notes


def _blend_calculator(signals: BlendSignals) -> dict[str, Any] | None:
    card = signals.allocation
    if card is None:
        return None
    month = card.target_end.strftime("%B %Y")
    status = "is" if card.rebalance_due else "is not"
    weights = ", ".join(f"{s.title} {s.weight}%" for s in card.sleeves)
    return dict(
        title=f"Allocation calculator for {month}",
        intro=_calculator_intro(card),
        message=_calculator_message(card),
        rebalance=card.rebalance_due,
        rebalance_note=f"{month} {status} a rebalance month for this blend.",
        balance_heading=f"Balance at end of {card.balance_end:%B %Y}",
        target_heading=f"Target for {month}",
        copy_title=f"allocation for {month}",
        expected_note=f"Expected %: where the blend itself stood at the end of {card.balance_end:%B %Y}, from its target weights at the last rebalance and each sleeve's returns since.",
        funds=[_calculator_fund(row, card) for row in card.funds],
        follow_notes=[] if card.blocked_reason else _follow_notes(card),
        rebalance_notes=[]
        if card.blocked_reason
        else [
            f"Rebalanced. The total, less cash, is split by the blend's target weights: {weights}."
        ],
        basis_notes=_calculator_basis_notes(card),
    )


def _current_blend_card(
    signals: BlendSignals, links: dict[str, str], final_rows: list[dict[str, Any]]
) -> dict[str, Any]:
    month = signals.current_end.strftime("%B %Y")
    stamp = signals.current_through
    qualifier = (
        f" (as of {_signal_day(stamp)})" if stamp and not signals.is_finished else ""
    )
    sub = f"Provisional until {month} is finished."
    rows = []
    message = None
    if signals.is_finished:
        if signals.is_upcoming:
            message = f"{month} has not started."
        else:
            sub = ""
            message = f"This run has no signal for {month}."
        if any(row["stance"] for row in final_rows):
            message += f" The {signals.final_end:%B %Y} signals are the latest."
    else:
        rows = [_sleeve_row(s, s.current, month, links) for s in signals.sleeves]
    return dict(
        title=f"Current data{qualifier} for {signals.current_target:%B %Y}",
        sub=sub,
        column="Leaning to",
        message=message,
        rows=rows,
        note=_sleeve_note(rows),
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
        signals=_signals(trades),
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
            blend_signals=_blend_signals(metrics.blend_signals, constituents),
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
