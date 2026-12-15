"""Static report payloads and site filesystem behavior."""

import json
import re
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from tassall.contracts import (
    COL_KEY_MODEL,
    Constituent,
    PortfolioConfig,
    SiteRequest,
    TickerConfig,
)
from tassall.presentation import excel, web
from tests.presentation.test_excel import (
    _make_backtest_result,
    _make_metrics,
    _make_model,
    _make_trades_report,
)


def read_page(path):
    content = path.read_text(encoding="utf-8")
    scripts = re.findall(
        r'<script id="data" type="application/json">(.*?)</script>', content, re.S
    )
    assert len(scripts) == 1
    return json.loads(scripts[0], parse_constant=lambda x: pytest.fail(x))


@pytest.mark.parametrize(
    "navigation",
    [
        (("Models", "index.html"),),
        (("Models", "index.html"), ("Notes", "notes.html")),
        (("Home", "index.html"), ("Models", "models.html"), ("Notes", "notes.html")),
    ],
)
def test_report_round_trip(tmp_path, navigation):
    site = SiteRequest(
        tmp_path, "December 14, 2026", (), navigation, dict(navigation)["Models"]
    )
    (tmp_path / "models").mkdir()
    model = _make_model()
    model.notes = "A </script> & B"
    metrics = _make_metrics()
    metrics.cagr = float("nan")
    metrics.trades_report = _make_trades_report(partial=True)
    result = _make_backtest_result()
    report = web.WebPresenter().render_report(
        result, metrics, model, site, model.name, ()
    )
    path = tmp_path / report
    data = read_page(path)
    assert data["meta"]["notes"] == model.notes
    assert data["models_href"] == "../" + site.models_href
    assert all(
        f'href="../{href}"' in path.read_text(encoding="utf-8")
        for _, href in navigation
    )
    r = data["results"]
    assert r["model"]["summary"][0]["CAGR"] is None
    assert (
        r["model"]["summary"][0]["Final Balance"]
        == excel.build_summary_row(metrics, model)["Final Balance"]
    )
    periods = excel.build_period_table(
        COL_KEY_MODEL, result, model, metrics.active_period_returns
    )
    assert np.allclose(
        [row["bal"] for row in r["model"]["periods"]], periods["Balance"]
    )
    annual = excel.build_annual_hub_table(
        COL_KEY_MODEL,
        result,
        model,
        metrics.annual_inflation,
        metrics.active_annual_returns,
    )
    assert np.allclose([a["Return"] for a in r["model"]["annual"]], annual["Return"])
    assert r["trades"][-1]["ret"] == metrics.trades_report.trades[-1].model_return
    assert all(
        r["model"]["grid"][d[:4]][int(d[5:7]) - 1] == row["r"]
        for row in r["model"]["periods"]
        for d in [row["d"]]
    )


def test_normalize_missing_and_text():
    assert web._normalize([pd.NA, pd.NaT, None, np.inf, "N/A", ""]) == [
        None,
        None,
        None,
        None,
        "N/A",
        "",
    ]


@pytest.mark.parametrize(
    "frequency,label",
    [("W-FRI", "Weekly"), ("D", "Daily"), ("B", "Daily"), ("Q", "Period")],
)
def test_nonmonthly_report(frequency, label):
    model = replace(_make_model(), trading_frequency=frequency)
    r = web._report_results(_make_backtest_result(), _make_metrics(), model, model.name)
    assert r["model"]["grid"] is None
    assert r["model"]["period_label"] == label
    assert not r["trades"]


def test_partial_month_cells_and_year_total():
    result = _make_backtest_result(n=5, start="1998-04-30")
    for frame in (
        result.period_returns_df,
        result.portfolio_values_df,
        result.drawdown_df,
    ):
        frame.index = pd.DatetimeIndex([*frame.index[:-1], pd.Timestamp("1998-08-14")])
    model = _make_model()
    r = web._report_results(result, _make_metrics(n=5), model, model.name)["model"]
    assert r["grid"]["1998"][:3] == [None] * 3
    assert r["grid"]["1998"][7] == r["periods"][-1]["r"]
    assert r["grid"]["1998"][8:] == [None] * 4
    assert (
        r["annual"][0]["Return"]
        == excel.build_annual_hub_table(COL_KEY_MODEL, result, model).iloc[0]["Return"]
    )


def test_benchmark_identity_and_portfolio_parts():
    model = _make_model()
    model.strategy = "ASSET"
    model.tickers = [model.benchmark_ticker]
    assert not web._compared(model, _make_metrics())
    model.status = "benchmark"
    model.tickers = [TickerConfig("SPY", "YF")]
    assert web._compared(model, _make_metrics())
    model.strategy = "PORTFOLIO"
    model.tickers += [
        TickerConfig("core.ini", "MODEL"),
        TickerConfig("Excluded", "MODEL"),
    ]
    model.portfolio_config = PortfolioConfig([30, 50, 20])
    parts = web._parts(
        model, (Constituent("core.ini", 50, "Core"), Constituent("Excluded", 20))
    )
    assert [p["link"] for p in parts] == [None, "Core.html", None]
    model.portfolio_config.weights = []
    assert not web._parts(model, ())


def test_signal_variants():
    assert web._signal(None) is None
    for assets, awaiting, expected in [
        ((), [], "no eligible asset"),
        (("A", "B"), [], "50.00% B"),
        (("A",), ["B"], "awaiting: B"),
    ]:
        report = _make_trades_report(
            partial=True, selected_assets=assets, awaiting=awaiting
        )
        assert expected in web._signal(report.current_signal)["next"]


def test_interrupted_page_write_cleans_temp(tmp_path, monkeypatch):
    site = SiteRequest(tmp_path, "Today", (), (("Models", "index.html"),), "index.html")
    (tmp_path / "models").mkdir()

    def fail(source, dest):
        assert source.is_file() and not dest.exists()
        raise OSError("interrupted")

    monkeypatch.setattr(web.os, "replace", fail)
    with pytest.raises(OSError, match="interrupted"):
        web.WebPresenter().render_report(
            _make_backtest_result(), _make_metrics(), _make_model(), site, "Model", ()
        )
    assert not list((tmp_path / "models").iterdir())
