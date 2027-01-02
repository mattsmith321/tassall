"""Static report payloads and site filesystem behavior."""

import json
import re
from dataclasses import asdict, replace
from datetime import date

import numpy as np
import pandas as pd
import pytest

from tassall.contracts import (
    COL_KEY_MODEL,
    BlendAllocation,
    BlendSignals,
    Constituent,
    DrawdownEpisode,
    FundAllocation,
    ModelSignals,
    PeriodSignal,
    PeriodSignalRow,
    PeriodSignalTable,
    PortfolioConfig,
    RollingReturnWindow,
    SiteRequest,
    SleeveMove,
    SleeveSignal,
    TickerConfig,
    UpDownMarketRow,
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
        result, metrics, model, site, f"{model.key} (example.ini)", ()
    )
    assert report == "models/" + web.report_file_name(f"{model.key} (example.ini)")
    path = tmp_path / report
    data = read_page(path)
    assert data["blend_signals"] is None
    assert data["meta"]["notes"] == model.notes
    assert data["meta"]["name"] == model.key
    assert f"<title>{model.key}</title>" in path.read_text(encoding="utf-8")
    assert data["results"]["model"]["summary"][0]["Name"] == model.key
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
    r = web._report_results(_make_backtest_result(), _make_metrics(), model, model.key)
    assert r["model"]["grid"] is None
    assert r["model"]["period_label"] == label
    assert not r["trades"]
    assert r["signals"] is None and "signal" not in r


def test_partial_month_cells_and_year_total():
    result = _make_backtest_result(n=5, start="1998-04-30")
    for frame in (
        result.period_returns_df,
        result.portfolio_values_df,
        result.drawdown_df,
    ):
        frame.index = pd.DatetimeIndex([*frame.index[:-1], pd.Timestamp("1998-08-14")])
    model = _make_model()
    r = web._report_results(result, _make_metrics(n=5), model, model.key)["model"]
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


def _period_signal(**changes):
    rows = (PeriodSignalRow(1, "A", 0.1, True), PeriodSignalRow(2, "RF", 0.01, False))
    tables = tuple(
        PeriodSignalTable(name, "PERF", rows)
        for name in ("possession", "offensive", "defensive")
    )
    signal = PeriodSignal(
        period_end=date(2026, 11, 30),
        target_end=date(2026, 12, 31),
        is_final=True,
        is_started=True,
        is_upcoming=False,
        prices_through=date(2026, 11, 30),
        prices_ahead=False,
        stance="offensive",
        holdings=(("A", 1.0),),
        possession_mode="ABSOLUTE",
        risk_free="RF",
        breadth_count=None,
        breadth_threshold=None,
        override_cause=None,
        screened_out=(),
        awaiting=(),
        tables=tables,
    )
    return replace(signal, **changes)


def test_signals_serializer_and_summary():
    report = _make_trades_report(partial=True)
    assert web._signals(None) is None and web._signals(report) is None
    final = _period_signal()
    current = replace(
        final,
        is_final=False,
        period_end=date(2026, 12, 31),
        target_end=date(2027, 1, 31),
        prices_through=date(2026, 12, 16),
    )
    report.signals = ModelSignals(final, current)
    data = web._signals(report)
    assert data["summary"] == "Final signal: hold A for December 2026 (offensive)."
    assert data["final"]["title"] == "November 2026 signals for December 2026"
    assert data["final"]["sub"] == "Final. Prices through Nov 30, 2026."
    assert (
        data["current"]["title"] == "Current data (as of Dec 16, 2026) for January 2027"
    )
    assert data["current"]["sub"] == "Provisional until December 2026 is finished."
    for key, verb, hold, call in [
        ("final", "is", "holds", "Hold A for December 2026"),
        ("current", "would be", "would hold", "Leaning to A for January 2027"),
    ]:
        card = data[key]
        assert card["message"] is None and card["call"] == call
        gate, pick = card["steps"]
        assert gate["result"] == f"A beats RF, so the model {verb} offensive."
        assert pick["result"] == f"A has the best score, so the model {hold} A."
        assert gate["table"]["tag"] == "Winner" and pick["table"]["tag"] == "Selected"
        assert gate["table"]["score_label"] == "Score (higher is better)"
        assert not any(row[-1] for row in card["unused"]["table"]["rows"])


@pytest.mark.parametrize("is_final", [True, False])
def test_gate_sentences(is_final):
    signal = _period_signal(is_final=is_final, stance="defensive")
    verb = "is" if is_final else "would be"
    fallback = "falls back" if is_final else "would fall back"
    table = signal.tables[0]
    assert web._gate_result(signal, None) == f"The model {verb} defensive."
    rf = replace(table, rows=(PeriodSignalRow(1, "RF", 0.1, True),))
    assert (
        web._gate_result(signal, rf)
        == f"Nothing beats RF, so the model {verb} defensive."
    )
    winners = replace(
        table,
        rows=(PeriodSignalRow(1, "A", 0.1, True), PeriodSignalRow(2, "B", 0.09, True)),
    )
    assert (
        web._gate_result(replace(signal, stance="offensive"), winners)
        == f"A and B beat RF, so the model {verb} offensive."
    )
    fallback_signal = replace(signal, override_cause="no_eligible_offensive")
    suffix = (
        f"but no offensive asset is eligible, so the model {fallback} to defensive."
    )
    assert web._gate_result(fallback_signal, winners) == "A and B beat RF, " + suffix
    for count, threshold, phrase in [
        (1, 1, "1 gate asset is positive and 1 is needed"),
        (2, 2, "2 gate assets are positive and 2 are needed"),
    ]:
        breadth = replace(
            signal,
            possession_mode="BREADTH",
            breadth_count=count,
            breadth_threshold=threshold,
        )
        assert (
            web._gate_result(breadth, rf) == f"{phrase}, so the model {verb} defensive."
        )
        assert (
            web._gate_result(
                replace(breadth, override_cause="no_eligible_offensive"), rf
            )
            == f"{phrase}, " + suffix
        )
    ranked = web._score_table(replace(rf, weighting="RANK"), "BREADTH")
    assert ranked["tag"] == "Positive" and ranked["rows"][0][-1]
    assert ranked["score_label"] == "Score (lower is better)"


@pytest.mark.parametrize("is_final", [True, False])
def test_pick_sentences(is_final):
    signal = _period_signal(is_final=is_final, holdings=(("A", 2 / 3), ("B", 1 / 3)))
    verb = "holds" if is_final else "would hold"
    held = "A 67% and B 33%"
    table = replace(
        signal.tables[1],
        rows=(PeriodSignalRow(1, "A", 0.1, True), PeriodSignalRow(2, "B", 0.08, True)),
    )
    assert (
        web._pick_result(signal, table)
        == f"The model {verb} the 2 best scores: {held}."
    )
    assert web._pick_result(signal, None) == f"The model {verb} {held}."
    assert (
        web._pick_result(replace(signal, holdings=()), None)
        == f"No offensive asset is eligible, so the model {verb} nothing."
    )
    screen = replace(
        signal, override_cause="period_loss_screen", screened_out=("A1", "B1", "C1")
    )
    assert (
        web._pick_result(screen, None)
        == f"The one-period loss screen passed over A1, B1 and C1, so the model {verb} {held}."
    )
    assert (
        web._pick_result(replace(screen, stance="defensive"), None)
        == f"The model {verb} {held}."
    )
    assert (
        web._holdings_text(replace(signal, holdings=(("A", 0.5), ("B", 0.5))))
        == "A and B"
    )


@pytest.mark.parametrize(
    "upcoming,message",
    [
        (True, "November 2026 has not started."),
        (False, "This run has no signal for November 2026."),
    ],
)
def test_no_row_and_waiting_cards(upcoming, message):
    final = _period_signal(period_end=date(2026, 10, 31), target_end=date(2026, 11, 30))
    current = _period_signal(
        is_started=False,
        is_final=False,
        is_upcoming=upcoming,
        stance=None,
        prices_through=None,
        tables=(),
        holdings=(),
    )
    card = web._signal_card(current, final)
    assert card["title"] == "Current data for December 2026"
    assert card["message"] == message + " The October 2026 signals are the latest."
    assert card["sub"] == (
        "Provisional until November 2026 is finished." if upcoming else ""
    )
    waiting = replace(final, awaiting=("A", "B"))
    assert web._signal_card(current, waiting)["message"] == message
    assert (
        web._signal_summary(waiting) == "Final signal: waiting for prices for A and B."
    )
    card = web._signal_card(waiting, waiting)
    assert (
        card["message"]
        == "Waiting for prices for A and B. The scores below are incomplete, so no pick is shown."
    )
    assert not card["unused"] and card["stance"] is None and card["call"] is None
    assert [step["heading"] for step in card["steps"]] == [
        "Possession scores",
        "Offensive scores",
        "Defensive scores",
    ]
    assert all(
        step["result"] is None and not any(r[-1] for r in step["table"]["rows"])
        for step in card["steps"]
    )


def test_missing_signal_data_and_stamped_titles():
    assert (
        web._signal_card(None, None)["message"]
        == web._signal_summary(None)
        == "No finished period yet."
    )
    final = _period_signal(stance=None, prices_through=None)
    assert web._signal_card(final, final)["sub"] == "Final."
    assert (
        web._signal_card(final, final)["message"]
        == "No signal is available for November 2026."
    )
    assert (
        web._signal_summary(final) == "Final signal: none available for November 2026."
    )
    empty = _period_signal(holdings=(), tables=())
    assert (
        web._signal_card(empty, empty)["call"] == "No eligible asset for December 2026"
    )
    assert (
        web._signal_summary(empty)
        == "Final signal: no eligible asset for December 2026 (offensive)."
    )
    assert all(
        s["table"] is None and s["result"]
        for s in web._signal_card(empty, empty)["steps"]
    )
    current = _period_signal(is_final=False, prices_ahead=True)
    assert (
        web._signal_titles(current)[0]
        == "Current data (stamped Nov 30, 2026) for December 2026"
    )
    assert (
        web._signal_titles(replace(current, prices_through=None, prices_ahead=False))[0]
        == "Current data for December 2026"
    )
    assert (
        web._signal_titles(
            replace(current, prices_through=date(2026, 11, 2), prices_ahead=False)
        )[0]
        == "Current data (as of Nov 2, 2026) for December 2026"
    )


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


def link_directory(link, target):
    import os

    if os.name == "nt":
        import _winapi

        try:
            _winapi.CreateJunction(str(target), str(link))
            return
        except OSError:
            pass
    try:
        link.symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"Cannot create a test directory link: {exc}")


@pytest.mark.parametrize("name", ["---", "x" * 101, "cOn", "CoN.notes", "lPt1.returns"])
def test_invalid_report_name(name):
    with pytest.raises(ValueError, match="Invalid report"):
        web.report_file_name(name)


def test_report_names_and_collisions():
    assert (
        web.report_file_name("LifeStrategy Growth (80/20)")
        == "LifeStrategy-Growth-80-20.html"
    )
    assert web.report_file_name("CONSOLE.notes") == "CONSOLE.notes.html"
    with pytest.raises(ValueError, match="a/b and a b"):
        web.validate_models(["a/b", "a b"], ())


@pytest.mark.parametrize("pair", [(0, 1), (0, 2), (1, 2)])
@pytest.mark.parametrize("relation", ["same", "parent", "child"])
def test_root_overlap(tmp_path, pair, relation):
    paths = [tmp_path / "output" / "site", tmp_path / "dest", tmp_path / "pages"]
    a, b = pair
    paths[b] = {
        "same": paths[a],
        "parent": paths[a].parent,
        "child": paths[a] / "inner",
    }[relation]
    sentinel = tmp_path / "keep"
    sentinel.touch()
    with pytest.raises(ValueError, match="overlap"):
        web.check_roots(*paths)
    assert sentinel.exists()


@pytest.mark.skipif(__import__("os").name != "nt", reason="Windows case aliases")
def test_windows_case_overlap(tmp_path):
    with pytest.raises(ValueError, match="overlap"):
        web.check_roots(tmp_path / "build", tmp_path / "BUILD", None)


@pytest.mark.parametrize("which", ["build", "destination", "pages"])
def test_link_root_and_dangling_root(tmp_path, which):
    target = tmp_path / "trusted"
    target.mkdir()
    (target / web._MARKER).touch()
    sentinel = target / "keep"
    sentinel.touch()
    link = tmp_path / "alias"
    link_directory(link, target)
    roots = [tmp_path / "build", tmp_path / "dest", tmp_path / "pages"]
    roots[["build", "destination", "pages"].index(which)] = link
    with pytest.raises(ValueError, match="link"):
        web.check_roots(*roots)
    assert sentinel.exists()
    target.rename(tmp_path / "moved")
    with pytest.raises(ValueError, match="link"):
        web.check_roots(*roots)


def test_trusted_parent_and_build_recheck(tmp_path):
    build = tmp_path / "output" / "site"
    target = tmp_path / "disk"
    target.mkdir()
    link_directory(build.parent, target)
    web.prepare_build(build, None, None)
    stale = build / "models" / "old.html"
    stale.touch()
    web.prepare_build(build, None, None)
    assert not stale.exists()
    build.rename(build.with_name("saved"))
    link_directory(build, build.with_name("saved"))
    with pytest.raises(ValueError, match="link"):
        web.prepare_build(build, None, None)
    with pytest.raises(web.CopyRefused):
        web.publish_site(build, tmp_path / "dest", None)


def test_ownership_and_reachability(tmp_path):
    build, dest = tmp_path / "build", tmp_path / "new" / "deep"
    web.check_roots(build, dest, None)
    assert not dest.exists()
    build.mkdir()
    web.check_roots(build, dest, None)
    (build / "foreign").touch()
    with pytest.raises(ValueError, match="Unowned"):
        web.check_roots(build, dest, None)
    (build / web._MARKER).mkdir()
    with pytest.raises(ValueError, match="Unowned"):
        web.check_roots(build, None, None)
    (build / web._MARKER).rmdir()
    (build / web._MARKER).touch()
    dest.parent.touch()
    with pytest.raises(ValueError, match="unreachable"):
        web.check_roots(build, dest, None)


@pytest.mark.parametrize("phase", ["build", "copy"])
@pytest.mark.parametrize("kind", ["valid", "dir", "link"])
def test_marker_collision(tmp_path, monkeypatch, phase, kind):
    build, dest = tmp_path / "build", tmp_path / "dest"
    web.prepare_build(build, None, None)
    root = dest if phase == "copy" else tmp_path / "empty"
    root.mkdir()
    marker = root / web._MARKER
    sentinel = root / "foreign"
    original = type(root).open

    def collide(path, mode="r", *args, **kwargs):
        if path == marker and mode == "x":
            sentinel.touch()
            if kind == "valid":
                path.write_text("witness")
            elif kind == "dir":
                path.mkdir()
            else:
                link_directory(path, build)
            raise FileExistsError(str(path))
        return original(path, mode, *args, **kwargs)

    monkeypatch.setattr(type(root), "open", collide)

    def run():
        if phase == "copy":
            web.publish_site(build, dest, None)
        else:
            web.prepare_build(root, None, None)

    if kind == "valid":
        run()
        assert marker.read_text() == "witness"
    else:
        with pytest.raises(ValueError, match="marker"):
            run()
        assert sentinel.exists() and marker.is_dir()
        assert not (root / "models").exists() and not (root / "assets").exists()


def test_copy_reconciles_then_prunes(tmp_path):
    import os

    build, dest = tmp_path / "build", tmp_path / "dest"
    web.prepare_build(build, None, None)
    (build / "models" / "new").write_text("new")
    (build / "file").write_text("new file")
    (build / "same").write_text("new")
    dest.mkdir()
    (dest / "same").write_text("old")
    with pytest.raises(web.CopyRefused):
        web.publish_site(build, dest, None)
    witness = tmp_path / "witness"
    (dest / web._MARKER).write_text("ownership")
    witness.hardlink_to(dest / web._MARKER)
    old = (dest / "same").stat().st_ino
    (dest / "models").touch()
    (dest / "file").mkdir()
    (dest / "file" / "nested").touch()
    (dest / "stale").mkdir()
    (dest / "stale" / "file").touch()
    (dest / "stale-file").touch()
    target = tmp_path / "target"
    target.mkdir()
    (target / "safe").touch()
    link_directory(dest / "stale" / "link", target)
    link_directory(dest / "top-link", target)
    web.publish_site(build, dest, None)
    assert os.path.samefile(witness, dest / web._MARKER)
    assert witness.read_text() == "ownership"
    assert (dest / "same").stat().st_ino == old
    assert (dest / "assets").is_dir() and not any((dest / "assets").iterdir())
    assert (dest / "file").read_text() == "new file"
    assert (dest / "models" / "new").read_text() == "new"
    assert not any(
        (dest / name).exists() for name in ("stale", "stale-file", "top-link")
    )
    assert (target / "safe").exists()
    (build / web._MARKER).unlink()
    (build / web._MARKER).hardlink_to(witness)
    web.prepare_build(build, None, None)
    assert (
        os.path.samefile(witness, build / web._MARKER)
        and witness.read_text() == "ownership"
    )


@pytest.mark.parametrize(
    "count,support,replaced",
    [(0, None, True), (0, True, True), (0, False, False), (2, False, True)],
)
def test_hardlinked_file_policy(tmp_path, monkeypatch, count, support, replaced):
    build, dest = tmp_path / "build", tmp_path / "dest"
    web.prepare_build(build, None, None)
    (build / "report").write_text("new")
    dest.mkdir()
    (dest / web._MARKER).touch()
    (dest / "report").write_text("old")
    witness = tmp_path / "witness"
    witness.hardlink_to(dest / "report")
    monkeypatch.setattr(web, "_volume_hard_links", lambda path: support)
    monkeypatch.setattr(web, "_link_count", lambda path: count)
    web.publish_site(build, dest, None)
    assert witness.read_text() == ("old" if replaced else "new")
    assert (dest / "report").read_text() == "new"


@pytest.mark.parametrize(
    "path,drive,lookup,info,expected",
    [
        ("C:/site", 3, True, True, False),
        ("//server/share/site", 3, True, True, None),
        ("N:/site", 4, True, True, None),
        ("C:/site", 0, True, True, None),
        ("C:/site", 1, True, True, None),
        ("C:/site", 3, False, True, None),
        ("C:/site", 3, True, False, None),
    ],
)
def test_windows_volume_helper(path, drive, lookup, info, expected):
    from pathlib import PureWindowsPath
    from unittest.mock import Mock

    api = Mock()
    api.GetVolumePathNameW.return_value = lookup
    api.GetVolumeInformationW.return_value = info
    api.GetDriveTypeW.return_value = drive
    assert web._windows_hard_links(PureWindowsPath(path), api) is expected


@pytest.mark.parametrize(
    "name",
    [
        "aSsets",
        "MoDeLs",
        "MODELS.Html",
        ".TASSALL-SITE",
        "space name.html",
        "aux.html",
        "CON.notes.html",
        "index.html",
    ],
)
def test_page_rules(tmp_path, name):
    path = tmp_path / name
    if name == "index.html":
        path.mkdir()
    else:
        path.touch()
    with pytest.raises(ValueError, match=re.escape(name)):
        web.discover_pages(tmp_path)


def test_page_case_duplicate(tmp_path):
    (tmp_path / "same.html").touch()
    (tmp_path / "SAME.html").touch()
    if len(list(tmp_path.iterdir())) < 2:
        seen = {"same.html"}
        with pytest.raises(ValueError, match="Duplicate"):
            web._page_name(tmp_path / "SAME.html", seen)
    else:
        with pytest.raises(ValueError, match="Duplicate"):
            web.discover_pages(tmp_path)


@pytest.mark.parametrize("change", ["add", "remove", "link", "root-link"])
def test_pages_rechecked_on_copy(tmp_path, change):
    pages, build = tmp_path / "pages", tmp_path / "build"
    pages.mkdir()
    (pages / "faq.html").write_text("faq")
    folder = pages / "outer" / "inner"
    folder.mkdir(parents=True)
    web.prepare_build(build, None, pages)
    planned = web.discover_pages(pages)
    if change == "add":
        (pages / "INDEX.HTML").touch()
    elif change == "remove":
        (pages / "faq.html").unlink()
    elif change == "link":
        folder.rmdir()
        link_directory(folder, build)
        with pytest.raises(ValueError, match="inner"):
            web.discover_pages(pages)
    else:
        pages.rename(tmp_path / "original")
        link_directory(pages, build)
    site = SiteRequest(build, "Today", (), web.navigation(planned), "index.html")
    with pytest.raises(ValueError):
        web.write_pages(site, pages, planned)
    assert not (build / "outer" / "inner" / web._MARKER).exists()


def test_navigation_labels_keep_acronym_case():
    assert web.navigation(("how-it_works.html", "FAQ.html", "questions.html")) == (
        ("Models", "index.html"),
        ("FAQ", "FAQ.html"),
        ("How It Works", "how-it_works.html"),
        ("Questions", "questions.html"),
    )


@pytest.mark.parametrize("home", [False, True])
def test_pages_assets_models_and_failures(tmp_path, home):
    from importlib.resources import files

    from tests.presentation.test_excel import _make_summary_record

    pages, build = tmp_path / "pages", tmp_path / "build"
    pages.mkdir()
    (pages / "my-notes.html").write_text("<b>Content</b>")
    (pages / "book").mkdir()
    (pages / "book" / "other.html").write_text("untouched")
    (pages / "guide.txt").write_text("text")
    if home:
        (pages / "INDEX.HTML").write_text("home")
    web.prepare_build(build, None, pages)
    planned = web.discover_pages(pages)
    nav = web.navigation(planned)
    site = SiteRequest(build, "Today", (), nav, dict(nav)["Models"])
    web.write_pages(site, pages, planned)
    assert nav[-1] == ("My Notes", "my-notes.html")
    assert read_page(build / "my-notes.html") == {"kind": "page"}
    assert "<main><b>Content</b></main>" in (build / "my-notes.html").read_text()
    assert (build / "book" / "other.html").read_text() == "untouched"
    assert (build / "guide.txt").read_text() == "text"
    if home:
        assert "<main>home</main>" in (build / "index.html").read_text()
    records = [
        _make_summary_record(name, strategy=strategy)
        for name, strategy in [
            ("Core", "PORTFOLIO"),
            ("Alpha", "XDM"),
            ("Beta", "ASSET"),
            ("Plain", "PORTFOLIO"),
            ("Ref", "ASSET"),
        ]
    ]
    records[0].constituents = (
        Constituent("alpha.ini", 10, "Alpha"),
        Constituent("beta", 85, "Beta"),
        Constituent("off", 5),
    )
    records[0].name = "Core blend"
    records[0].family = "Lazy Portfolios"
    records[1].notes = "OWNER-ONLY-NOTE"
    records[1].start_date = "*2003-04-01"
    records[1].score = None
    records[-1].status = "benchmark"
    records.append(_make_summary_record("Bad", failed=True))
    web.assemble_site(site, records, ("Core", "Alpha"))
    data = read_page(build / site.models_href)
    rows = data["models"]
    assert [r["family"] for r in rows] == ["Lazy Portfolios", "", "", "", ""]
    assert all("notes" not in row for row in rows)
    assert "OWNER-ONLY-NOTE" not in (build / site.models_href).read_text(
        encoding="utf-8"
    )
    assert [r["category"] for r in rows] == [
        "Blend",
        "Tactical",
        "Asset",
        "Portfolio",
        "Benchmark",
    ]
    # Rows keep record order and carry no pin: tagged rows sort with the rest.
    assert [r["key"] for r in rows] == ["Core", "Alpha", "Beta", "Plain", "Ref"]
    assert all("pin" not in r for r in rows)
    # Alpha is also in the trading list, but its earlier sleeve tag wins.
    assert [r["tag"] for r in rows] == [
        "Trading",
        "Sleeve of Core blend, 10%",
        "Sleeve of Core blend, 85%",
        None,
        None,
    ]
    assert rows[1]["score"] is None
    assert "Every model starts in 2003" in data["lede"]
    assert "2003, 2004" in web._lede(
        [{"start": "*2003-01-01"}, {"start": "2004-01-01"}]
    )
    assert web._lede([]) == "No model ran."
    assert web._lede([{"start": "2004-01-01"}]) == (
        "1 model. Every model starts in 2004."
    )
    assert rows[0]["name"] == "Core blend"
    assert all("title" not in row for row in rows)
    (err,) = data["errors"]
    assert err["name"] == "Bad"
    assert read_page(build / err["href"])["error"] == "boom"
    records[-1].name = "Failed label"
    web.assemble_site(site, records, ("Core",))
    (err,) = read_page(build / site.models_href)["errors"]
    assert err["name"] == "Failed label"
    failed = read_page(build / err["href"])
    assert failed["name"] == "Failed label"
    assert "title" not in failed
    for asset in files("tassall.presentation").joinpath("site_assets").iterdir():
        assert (build / "assets" / asset.name).read_bytes() == asset.read_bytes()
    for path in build.rglob("*"):
        if path.suffix in (".html", ".js", ".svg", ".css"):
            assert not re.search(
                r'(?:src|href)=["\x27]https?://', path.read_text(encoding="utf-8")
            )


def test_metrics_holdings_and_signal_without_open_trade():
    from tassall.contracts import COL_KEY_OFFENSIVE
    from tests.presentation.test_excel import _alloc

    metrics = _make_metrics()
    metrics.allocation_stats = {COL_KEY_OFFENSIVE: _alloc(3)}
    metrics.universe_metrics = {}
    metrics.trades_report = _make_trades_report(partial=True)
    metrics.trades_report.trades.clear()
    metrics.trades_report.signals = ModelSignals(None, _period_signal(is_final=False))
    model = _make_model()
    payload = web._report_results(_make_backtest_result(), metrics, model, model.key)
    assert payload["signals"] and "signal" not in payload and not payload["trades"]
    assert payload["holdings"][0]["periods"] == 3 and COL_KEY_OFFENSIVE not in payload
    expected = excel.build_metrics_table(metrics, model)
    rows = {r["name"]: r for r in payload["metrics"]}
    for name, value, benchmark in expected.itertuples(index=False, name=None):
        if not name.startswith("--"):
            assert web._normalize(rows[name]["model"]) == web._normalize(value)
            assert web._normalize(rows[name]["bench"]) == web._normalize(benchmark)


def test_hard_link_detected_by_real_lstat(tmp_path):
    build, dest = tmp_path / "build", tmp_path / "dest"
    web.prepare_build(build, None, None)
    (build / "report").write_text("new")
    web.publish_site(build, dest, None)
    witness = tmp_path / "outside"
    witness.hardlink_to(dest / "report")
    (build / "report").write_text("next")
    web.publish_site(build, dest, None)
    assert witness.read_text() == "new" and (dest / "report").read_text() == "next"


def _written_results(tmp_path, result, metrics, model):
    site = SiteRequest(tmp_path, "Today", (), (("Models", "index.html"),), "index.html")
    (tmp_path / "models").mkdir()
    path = web.WebPresenter().render_report(result, metrics, model, site, model.key, ())
    return read_page(tmp_path / path)["results"]


@pytest.mark.parametrize("compared", [True, False])
def test_written_report_figures(tmp_path, compared):
    result = _make_backtest_result(n=61)
    metrics = _make_metrics(n=61)
    model = _make_model()
    if not compared:
        model.strategy = "ASSET"
        model.tickers = [model.benchmark_ticker]
    idx = result.period_returns.index
    dates = idx.date
    first = DrawdownEpisode(1, dates[1], dates[3], dates[5], -0.3, 3, 2, 5)
    last = DrawdownEpisode(2, dates[-1], dates[-1], None, -0.1, 1, None, 1)
    metrics.drawdown_episodes = (first, last)
    bm = metrics.benchmark_metrics
    bm.drawdown_episodes = (last,)
    metrics.up_down_markets = (
        UpDownMarketRow("up", 4, 2, 0.5, 0.03),
        UpDownMarketRow("down", 0, 0, None, None),
        UpDownMarketRow("all", 4, 2, 0.5, 0.03),
    )

    def window(years, index, offset):
        series = pd.Series(np.arange(len(index)) / 100 + offset, index=index)
        return RollingReturnWindow(
            years, 0.12 + offset, 0.23 + offset, -0.01 + offset, series
        )

    metrics.rolling_returns = tuple(
        window(y, idx[12 * y - 1 :], 0.0) for y in (1, 3, 5)
    )
    bm.rolling_returns = tuple(window(y, idx[8 + 12 * y - 1 :], 0.01) for y in (1, 3))
    report = _written_results(tmp_path, result, metrics, model)
    episodes = [
        dict(
            rank=1,
            start=dates[1].isoformat(),
            trough=dates[3].isoformat(),
            recovery=dates[5].isoformat(),
            depth=-0.3,
            length=3,
            recovery_periods=2,
            underwater=5,
        ),
        dict(
            rank=2,
            start=dates[-1].isoformat(),
            trough=dates[-1].isoformat(),
            recovery=None,
            depth=-0.1,
            length=1,
            recovery_periods=None,
            underwater=1,
        ),
    ]
    assert report["drawdowns"] == dict(
        model=episodes, bench=[episodes[1]] if compared else None
    )
    assert report["updown"] == (
        [asdict(r) for r in metrics.up_down_markets] if compared else None
    )
    rolling = report["rolling"]
    assert [w["years"] for w in rolling["windows"]] == [1, 3, 5]
    for summary in rolling["windows"]:
        assert summary["model"] == dict(average=0.12, high=0.23, low=-0.01)
        expected = None
        if compared and summary["years"] < 5:
            expected = dict(average=0.12 + 0.01, high=0.23 + 0.01, low=-0.01 + 0.01)
        assert summary["bench"] == expected
    assert [c["years"] for c in rolling["charts"]] == [3, 5]
    axis = [row["d"] for row in report["model"]["periods"]]
    for chart in rolling["charts"]:
        y = chart["years"]
        for side, windows in (
            ("model", metrics.rolling_returns),
            ("bench", bm.rolling_returns),
        ):
            w = next((w for w in windows if w.years == y), None)
            if w is None or (side == "bench" and not compared):
                assert chart[side] is None
            else:
                expected = [
                    [d.date().isoformat(), value] for d, value in w.series.items()
                ]
                assert chart[side] == expected
                start = 12 * y - 1 + (8 if side == "bench" else 0)
                assert [day for day, value in chart[side]] == axis[start:]


@pytest.mark.parametrize("frequency", ["ME", "W-FRI"])
def test_written_report_unset_figures(tmp_path, frequency):
    model = replace(_make_model(), trading_frequency=frequency)
    report = _written_results(tmp_path, _make_backtest_result(), _make_metrics(), model)
    assert report["drawdowns"] == {"model": [], "bench": []}
    assert report["rolling"] is None and report["updown"] is None


def _blend_cards(sleeves, **changes):
    blend = BlendSignals(
        date(2026, 11, 30),
        date(2026, 12, 31),
        date(2026, 12, 31),
        date(2027, 1, 31),
        False,
        False,
        date(2026, 11, 30),
        date(2026, 12, 15),
        tuple(sleeves),
    )
    return replace(blend, **changes)


def test_blend_table_order_links_and_messages():
    signal = _period_signal(holdings=(("A", 0.7), ("B", 0.3)))
    cases = [
        ("signal", signal, "offensive", "A 70% and B 30%"),
        ("fixed", None, None, "No signal: fixed holding"),
        ("tactical", None, None, "No signal view for this model"),
        ("signal", None, None, None),
        (
            "signal",
            replace(signal, awaiting=("A", "B"), stance=None),
            None,
            "Waiting for prices for A and B",
        ),
        ("signal", replace(signal, stance=None), None, None),
        ("signal", replace(signal, holdings=()), "offensive", "No eligible asset"),
    ]
    sleeves = [
        SleeveSignal(str(i), str(i), 10, kind, p, p)
        for i, (kind, p, _, _) in enumerate(cases)
    ]
    data = web._blend_signals(
        _blend_cards(sleeves),
        (Constituent("0", 10, "Signal / one"), Constituent("2", 10, "Weekly")),
    )
    for card, month in (("final", "November"), ("current", "December")):
        rows = data[card]["rows"]
        assert [r["name"] for r in rows] == [sleeve.name for sleeve in sleeves]
        assert all("title" not in row for row in rows)
        assert [(r["stance"], r["text"]) for r in rows] == [
            (stance, text or f"No signal for {month} 2026")
            for _, _, stance, text in cases
        ]
        assert [r["link"] for r in rows] == [
            web.report_file_name("Signal / one") + "#signals",
            None,
            "Weekly.html",
            None,
            None,
            None,
            None,
        ]
        assert data[card]["note"] == "Select a linked sleeve to open its report."
    assert data["final"]["title"] == "November 2026 signals for December 2026"
    assert data["final"]["sub"] == "Final. Prices through Nov 30, 2026."
    assert (
        data["current"]["title"] == "Current data (as of Dec 15, 2026) for January 2027"
    )
    assert data["current"]["sub"] == "Provisional until December 2026 is finished."
    blend = _blend_cards(sleeves[:2], final_through=None, current_through=None)
    data = web._blend_signals(blend, (Constituent("1", 10, "Fixed"),))
    assert [r["link"] for r in data["final"]["rows"]] == [None, "Fixed.html"]
    assert data["final"]["note"] == "Select a linked sleeve to open its report."
    assert data["final"]["sub"] == "Final."
    assert data["current"]["title"] == "Current data for January 2027"
    assert web._blend_signals(blend, ())["current"]["note"] is None


@pytest.mark.parametrize("upcoming", [True, False])
@pytest.mark.parametrize("waiting", [True, False])
def test_finished_blend_message(upcoming, waiting):
    sig = _period_signal(awaiting=("A",) if waiting else ())
    blend = _blend_cards(
        [SleeveSignal("a", "A", 100, "signal", sig, None)],
        is_finished=True,
        is_upcoming=upcoming,
    )
    card = web._blend_signals(blend, ())["current"]
    message = (
        "December 2026 has not started."
        if upcoming
        else "This run has no signal for December 2026."
    )
    assert card["message"] == message + (
        "" if waiting else " The November 2026 signals are the latest."
    )
    assert card["sub"] == (
        "Provisional until December 2026 is finished." if upcoming else ""
    )
    assert card["rows"] == [] and card["note"] is None
    assert card["title"] == "Current data for January 2027"


def _move(name, weight, held, target, execution="signal_close"):
    held, target = tuple(held.split()), tuple(target.split())
    return SleeveMove(name, weight, execution, held, target, held != target)


def _allocation(**changes):
    """The spec's worked example: A leaves VEU, B keeps VEU and SPY."""
    veu_moves = (("SPY", 0.512 / 0.610), ("VEU", 0.098 / 0.610))
    owners = (("A", 0.512 / 0.610), ("B", 0.098 / 0.610))
    card = BlendAllocation(
        balance_end=date(2026, 11, 30),
        target_end=date(2026, 12, 31),
        rebalance_due=False,
        prices_basis="shared",
        prices_through=date(2026, 11, 30),
        funds=(
            FundAllocation("SPY", 0.098, 0.60, True, (("SPY", 1.0),), ()),
            FundAllocation("VEU", 0.610, 0.10, True, veu_moves, owners),
            FundAllocation("TLT", 0.201, 0.20, True, (("TLT", 1.0),), ()),
            FundAllocation("DBC", None, 0.10, False, (("DBC", 1.0),), ()),
            FundAllocation("QQQ", 0.091, 0.0, True, (("DBC", 1.0),), ()),
        ),
        sleeves=(
            _move("A", 50, "VEU", "SPY"),
            _move("B", 20, "VEU SPY", "VEU SPY"),
            _move("C", 20, "TLT", "TLT"),
            _move("D", 10, "QQQ", "DBC"),
        ),
    )
    return replace(card, **changes)


def _calculator(card):
    sleeve = SleeveSignal("a", "A", 100, "signal", _period_signal(), None)
    blend = _blend_cards([sleeve], allocation=card, final_through=date(2026, 11, 27))
    return web._blend_signals(blend, ())["calculator"]


def test_calculator_payload_for_an_available_allocation():
    data = _calculator(_allocation())
    assert set(data) == {
        "title",
        "intro",
        "message",
        "rebalance",
        "rebalance_note",
        "balance_heading",
        "target_heading",
        "copy_title",
        "expected_note",
        "funds",
        "follow_notes",
        "rebalance_notes",
        "basis_notes",
    }
    assert data["title"] == "Allocation calculator for December 2026"
    # The card states its own price day, not the signal cards' final_through.
    assert data["intro"] == (
        "From the final November 2026 signals. The tactical sleeves' prices run "
        "through Nov 30, 2026. Type one account's balances at the end of "
        "November 2026. Nothing typed here is saved or added to the site."
    )
    assert data["message"] is None
    assert data["rebalance"] is False
    assert data["rebalance_note"] == (
        "December 2026 is not a rebalance month for this blend."
    )
    assert data["balance_heading"] == "Balance at end of November 2026"
    assert data["target_heading"] == "Target for December 2026"
    assert data["copy_title"] == "allocation for December 2026"
    assert data["expected_note"] == (
        "Expected %: where the blend itself stood at the end of November 2026, "
        "from its target weights at the last rebalance and each sleeve's returns "
        "since."
    )
    assert [f["name"] for f in data["funds"]] == ["SPY", "VEU", "TLT", "DBC", "QQQ"]
    assert [f["tag"] for f in data["funds"]] == [
        None,
        None,
        None,
        "new for December",
        "held in November only",
    ]
    assert [f["expected"] for f in data["funds"]] == [0.098, 0.610, 0.201, None, 0.091]
    assert [f["target"] for f in data["funds"]] == [0.60, 0.10, 0.20, 0.10, 0.0]
    # Shares reach the page unrounded.
    assert data["funds"][1]["moves"] == [
        ("SPY", 0.512 / 0.610),
        ("VEU", 0.098 / 0.610),
    ]
    assert data["follow_notes"] == [
        "Not rebalanced. The account keeps its own percentages. Only a sleeve "
        "whose holdings change trades, unless you change the cash target.",
        "A moves from VEU to SPY.",
        "D moves from QQQ to DBC.",
        "B and C keep their holdings.",
        "VEU was held by 2 sleeves. Its balance is counted as 83.9% A and 16.1% B, "
        "by the weights the sleeves had in the blend at the end of November 2026.",
    ]
    assert data["rebalance_notes"] == [
        "Rebalanced. The total, less cash, is split by the blend's target weights: "
        "A 50%, B 20%, C 20%, D 10%."
    ]
    assert data["basis_notes"] == [
        "B holds several funds, counted at the weights it chose for November 2026. "
        "Expected % and the split of a shared fund are estimates for the end of "
        "November 2026."
    ]


def test_calculator_rebalance_month_and_json_round_trip():
    data = _calculator(_allocation(rebalance_due=True))
    assert data["rebalance"] is True
    assert data["rebalance_note"] == (
        "December 2026 is a rebalance month for this blend."
    )
    assert json.loads(json.dumps(data))["funds"][1]["moves"] == [
        ["SPY", 0.512 / 0.610],
        ["VEU", 0.098 / 0.610],
    ]


@pytest.mark.parametrize(
    "basis, day, sentence",
    [
        (
            "shared",
            date(2026, 11, 27),
            " The tactical sleeves' prices run through Nov 27, 2026.",
        ),
        (
            "mixed",
            None,
            " A common price day is not available for the tactical sleeves.",
        ),
        ("none", None, ""),
    ],
)
def test_calculator_intro_follows_the_price_basis(basis, day, sentence):
    data = _calculator(_allocation(prices_basis=basis, prices_through=day))
    assert data["intro"] == (
        f"From the final November 2026 signals.{sentence} Type one account's "
        "balances at the end of November 2026. Nothing typed here is saved or "
        "added to the site."
    )


def test_calculator_follow_notes_by_sleeve_change():
    first = (
        "Not rebalanced. The account keeps its own percentages. Only a sleeve "
        "whose holdings change trades, unless you change the cash target."
    )
    one_fund = (FundAllocation("VEU", 1.0, 1.0, True, (("VEU", 1.0),), ()),)

    def notes(*sleeves):
        return _calculator(_allocation(funds=one_fund, sleeves=sleeves))["follow_notes"]

    assert notes(_move("A", 100, "VEU", "VEU")) == [first, "A keeps its holdings."]
    assert notes(_move("A", 60, "VEU", "VEU"), _move("B", 40, "VEU", "VEU")) == [
        first,
        "A and B keep their holdings.",
    ]
    assert notes(_move("A", 100, "VEU", "SPY")) == [first, "A moves from VEU to SPY."]
    assert notes(
        _move("A", 50, "VEU SPY", "TLT DBC"),
        _move("B", 30, "QQQ", "QQQ"),
        _move("C", 20, "QQQ", "BIL"),
    ) == [
        first,
        "A moves from VEU and SPY to TLT and DBC.",
        "C moves from QQQ to BIL.",
        "B keeps its holdings.",
    ]
    # Same funds, different weights: the sleeve changed without moving.
    reweighted = replace(_move("A", 100, "VEU SPY", "VEU SPY"), changed=True)
    assert notes(reweighted) == [first, "A changes its weights in VEU and SPY."]


def test_calculator_owners_sentence_lists_every_owner():
    owners = (("One", 0.4377), ("Two", 0.28115), ("Three", 0.28115))
    fund = FundAllocation(
        "PANW", 0.19, 0.10, True, (("PANW", 0.4377), ("BIL", 0.5623)), owners
    )
    data = _calculator(_allocation(funds=(fund,)))
    assert data["follow_notes"][-1] == (
        "PANW was held by 3 sleeves. Its balance is counted as 43.8% One, "
        "28.1% Two and 28.1% Three, by the weights the sleeves had in the blend "
        "at the end of November 2026."
    )


def test_calculator_basis_notes():
    def notes(*sleeves):
        return _calculator(_allocation(sleeves=sleeves))["basis_notes"]

    estimate = (
        "Expected % and the split of a shared fund are estimates for the end of "
        "November 2026."
    )
    late = (
        " trades at the next close, so its return for November 2026 can run to a "
        "close after the month ends. "
    )
    several = (
        " holds several funds, counted at the weights it chose for November 2026. "
    )
    assert notes(_move("A", 100, "VEU", "SPY")) == []
    assert notes(_move("A", 100, "VEU", "SPY", "next_close")) == ["A" + late + estimate]
    # A signal-close tactical sleeve beside a next-close buy-and-hold sleeve:
    # the buy-and-hold sleeve's execution must still reach the page.
    assert notes(
        _move("Tactical", 60, "VEU", "SPY"),
        _move("Held", 40, "BND", "BND", "next_close"),
    ) == ["Held" + late + estimate]
    assert notes(
        _move("A", 50, "VEU SPY", "VEU SPY", "next_close"),
        _move("B", 50, "TLT", "TLT"),
    ) == ["A" + late + estimate, "A" + several + estimate]


@pytest.mark.parametrize(
    "reason, fields, sentence",
    [
        ("unsupported_weights", {}, "This blend has a negative weight."),
        ("membership", {}, "This blend's weights follow a membership file."),
        (
            "no_weights",
            {"blocked_month": date(2026, 11, 30)},
            "The blend has no weights for November 2026.",
        ),
        (
            "no_schedule",
            {"blocked_month": date(2026, 12, 31)},
            "The blend has no rebalance schedule for December 2026.",
        ),
        ("no_run", {"blocked_sleeve": "TDM"}, "TDM was not run for this report."),
        (
            "nested_blend",
            {"blocked_sleeve": "Inner"},
            "Inner is a blend, and its holdings are not listed.",
        ),
        ("not_monthly", {"blocked_sleeve": "Weekly"}, "Weekly has no monthly signal."),
        (
            "waiting",
            {"blocked_sleeve": "TDM", "blocked_tickers": ("VEU", "SPY")},
            "TDM is waiting for prices for VEU and SPY.",
        ),
        (
            "no_signal",
            {"blocked_sleeve": "TDM", "blocked_month": date(2026, 10, 31)},
            "TDM has no signal for October 2026.",
        ),
        (
            "no_holding",
            {"blocked_sleeve": "TDM", "blocked_month": date(2026, 12, 31)},
            "TDM holds nothing in December 2026.",
        ),
    ],
)
def test_calculator_block_sentences(reason, fields, sentence):
    card = BlendAllocation(
        date(2026, 11, 30),
        date(2026, 12, 31),
        False,
        "none",
        None,
        (),
        (),
        blocked_reason=reason,
        **fields,
    )
    data = _calculator(card)
    assert data["message"] == f"No figures for December 2026. {sentence}"
    # A blocked card has nothing to type into, so the intro does not ask.
    assert data["intro"] == "From the final November 2026 signals."
    assert data["title"] == "Allocation calculator for December 2026"
    assert data["rebalance"] is False
    assert data["funds"] == []
    assert data["follow_notes"] == []
    assert data["rebalance_notes"] == []
    assert data["basis_notes"] == []


def test_blend_signals_without_an_allocation_have_no_calculator():
    assert _calculator(None) is None
