"""Exercise publish through its normal argument parser and the batch boundary."""

import ast
import re
import sys
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest

from tassall.config import load_app_config
from tassall.contracts import PublishConfig
from tassall.presentation import cli, web
from tests.presentation.test_excel import _make_summary_record


@pytest.fixture
def publish_cli(tmp_path, monkeypatch):
    configs = tmp_path / "catalog"
    configs.mkdir()
    (configs / "models.ini").write_text(
        "[One]\nstrategy: ASSET\nticker: CASH\ndescription: One\n"
    )
    settings = replace(
        load_app_config(),
        config_dir=configs,
        output_dir=tmp_path / "output",
        publish=PublishConfig(destination=tmp_path / "published"),
    )
    orch = Mock()
    orch.run_batch.return_value = [_make_summary_record("One")]
    opener = Mock()
    monkeypatch.setattr(cli, "_open_file", opener)
    monkeypatch.setattr(cli, "_create_orchestrator", lambda args, app: orch)

    def invoke(*args, app=settings):
        monkeypatch.setattr(cli, "load_app_config", lambda: app)
        monkeypatch.setattr(sys, "argv", ["tassall", *args])
        cli.main()

    return invoke, settings, orch, opener


@pytest.mark.parametrize(
    "flags, key",
    [
        (["One"], "positional"),
        (["--sweep", "start_balance={1,2}"], "--sweep"),
        (["--set", "start_balance=1"], "[publish] set"),
        (["--verify"], "--verify"),
        (["--with-excluded"], "--with-excluded"),
    ],
)
def test_conflict(publish_cli, flags, key, capsys):
    invoke, _, orch, _ = publish_cli
    with pytest.raises(SystemExit) as error:
        invoke("--publish", *flags)
    assert error.value.code == 2 and key in capsys.readouterr().err
    orch.run_batch.assert_not_called()


@pytest.mark.parametrize(
    ("hour", "minute", "clock"),
    [
        (7, 16, "7:16 AM"),
        (15, 5, "3:05 PM"),
        (0, 0, "12:00 AM"),
        (12, 30, "12:30 PM"),
    ],
)
def test_site_run_label_carries_start_time_and_zone(hour, minute, clock):
    zone = timezone(timedelta(hours=-6), "Central Standard Time")
    started = datetime(2026, 12, 7, hour, minute, 59, tzinfo=zone)

    assert cli._site_run_label(started) == (
        f"December 7, 2026 at {clock} Central Standard Time"
    )


def test_dry_run_and_clean_publish(publish_cli, capsys):
    invoke, app, orch, opener = publish_cli
    invoke(
        "--publish",
        "--all",
        "--dry-run",
        "--force-refresh",
        "--workers",
        "2",
        "--debug",
    )
    assert "1 run(s)" in capsys.readouterr().out
    orch.run_batch.assert_not_called()
    opener.assert_not_called()
    assert not app.output_dir.exists() and not app.publish.destination.exists()
    invoke(
        "--publish",
        "--excel-summary",
        "--excel-results",
        "--excel-results-with-assets",
        "--excel-dump",
        "--info",
        "--config-dir",
        str(app.config_dir),
    )
    args = orch.run_batch.call_args.kwargs
    # Publish never opens Excel, even with --excel-summary (#364).
    assert not args["open_per_model"] and not args["open_summary"]
    assert (
        args["excel_assets"]
        and args["excel_dump"]
        and args["excel_summary"]
        and args["excel_results"]
    )
    assert args["runs"][0].display_name == "One"
    # The run label carries the start time and the zone name (#363).
    assert re.fullmatch(
        r"[A-Z][a-z]+ \d{1,2}, \d{4} at \d{1,2}:\d{2} [AP]M \S.*",
        args["site"].run_label,
    )
    assert (app.publish.destination / "index.html").is_file()
    # A clean publish opens the destination copy, not the local build (#364).
    opener.assert_called_once_with(app.publish.destination / "index.html")


@pytest.mark.parametrize("failed", [False, True])
def test_local_only_publish_opens_local_build_unless_a_model_failed(
    publish_cli, failed
):
    invoke, app, orch, opener = publish_cli
    orch.run_batch.return_value = [_make_summary_record("One", failed=failed)]
    local = replace(app, publish=PublishConfig())
    if failed:
        with pytest.raises(SystemExit) as error:
            invoke("--publish", app=local)
        assert error.value.code == 1
        opener.assert_not_called()
    else:
        invoke("--publish", app=local)
        opener.assert_called_once_with(app.output_dir / "site" / "index.html")
    assert (app.output_dir / "site" / "index.html").is_file()
    assert not app.publish.destination.exists()


def test_model_failure_and_ordinary_mode(publish_cli, capsys):
    invoke, app, orch, opener = publish_cli
    orch.run_batch.return_value = [_make_summary_record("One", failed=True)]
    with pytest.raises(SystemExit) as error:
        invoke("--publish")
    assert error.value.code == 1 and "1 failed: One" in capsys.readouterr().out
    assert not app.publish.destination.exists()
    assert (app.output_dir / "site" / "models" / "One.html").is_file()
    opener.assert_not_called()
    other = replace(
        app,
        output_dir=app.output_dir / "ordinary",
        publish=PublishConfig(set_overrides=("invalid",)),
    )
    invoke("One", app=other)
    assert "site" not in orch.run_batch.call_args.kwargs
    assert not other.output_dir.exists()


@pytest.mark.parametrize(
    "issue",
    [
        "empty",
        "invalid",
        "forbidden",
        "forbidden-family",
        "trading",
        "overlap",
        "unowned",
        "no-pages",
        "bad-name",
    ],
)
def test_preflight_stops_before_batch(publish_cli, issue, capsys):
    invoke, app, orch, opener = publish_cli
    opts = app.publish
    if issue == "empty":
        (app.config_dir / "models.ini").unlink()
    elif issue == "invalid":
        opts = replace(opts, set_overrides=("bogus",))
    elif issue == "forbidden-family":
        opts = replace(opts, set_overrides=("family=b",))
    elif issue == "forbidden":
        opts = replace(opts, set_overrides=("warmup_days=5",))
    elif issue == "trading":
        opts = replace(opts, trading=("unknown",))
    elif issue == "overlap":
        opts = replace(opts, destination=app.output_dir)
    elif issue == "unowned":
        opts.destination.mkdir()
        (opts.destination / "foreign").touch()
    elif issue == "no-pages":
        opts = replace(opts, pages_dir=app.config_dir / "absent")
    else:
        (app.config_dir / "models.ini").write_text(
            "[CON]\nstrategy: ASSET\nticker: CASH\n"
        )
    with pytest.raises(SystemExit) as error:
        invoke("--publish", app=replace(app, publish=opts))
    assert error.value.code == 2
    if issue == "forbidden":
        assert "[publish] set cannot override warmup_days" in capsys.readouterr().err
    if issue == "forbidden-family":
        assert "[publish] set cannot override family" in capsys.readouterr().err
    orch.run_batch.assert_not_called()
    opener.assert_not_called()
    assert not app.output_dir.exists()


@pytest.mark.parametrize("field", ["key", "name", "unknown", "title"])
def test_publish_identity_and_unknown_overrides(publish_cli, capsys, field):
    invoke, app, orch, _ = publish_cli
    opts = replace(app.publish, set_overrides=(f"{field}=X",))
    with pytest.raises(SystemExit) as error:
        invoke("--publish", app=replace(app, publish=opts))
    assert error.value.code == 2
    message = capsys.readouterr().err
    if field in {"unknown", "title"}:
        assert f"Unknown Model field: '{field}'" in message
        valid = ast.literal_eval(message.split("Valid fields: ")[1])
        assert {"key", "name"} <= set(valid) and "title" not in valid
    else:
        assert f"[publish] set cannot override {field}" in message
    orch.run_batch.assert_not_called()


@pytest.mark.parametrize("failure", ["marker", "mid-copy", "root"])
def test_copy_outcome_and_retry(publish_cli, monkeypatch, capsys, failure):
    invoke, app, _, opener = publish_cli
    dest = app.publish.destination
    with monkeypatch.context() as m:
        if failure == "marker":
            establish = web._establish_marker

            def marker(path):
                if path == dest:
                    raise PermissionError("marker denied")
                establish(path)

            m.setattr(web, "_establish_marker", marker)
        elif failure == "root":
            check = web.check_roots

            def recheck(build, destination, pages):
                if (build / "index.html").exists():
                    raise ValueError("folder changed")
                check(build, destination, pages)

            m.setattr(web, "check_roots", recheck)
        else:
            copy = web.shutil.copyfile

            def interrupted(src, target):
                if target.name == "site.js":
                    raise OSError("interrupted")
                return copy(src, target)

            m.setattr(web.shutil, "copyfile", interrupted)
        with pytest.raises(SystemExit) as error:
            invoke("--publish")
    assert error.value.code == 1
    lines = capsys.readouterr().out.splitlines()
    if failure == "mid-copy":
        assert (
            f"Site NOT fully published: copying to {dest} failed (interrupted)."
            in lines
        )
        assert (dest / web._MARKER).exists()
        assert (
            "The local site is complete. Run publish again to finish the copy." in lines
        )
    else:
        reason = "marker denied" if failure == "marker" else "folder changed"
        assert f"Site NOT published: {reason}" in lines
        assert not (dest / "index.html").exists()
    assert (app.output_dir / "site" / "index.html").exists()
    opener.assert_not_called()
    invoke("--publish")
    assert (dest / "index.html").is_file()
    opener.assert_called_once_with(dest / "index.html")


def test_real_load_failure_uses_section(publish_cli, monkeypatch):
    from tassall.orchestrator import Orchestrator

    invoke, app, _, _ = publish_cli
    (app.config_dir / "models.ini").write_text("[Broken]\nstrategy: UNKNOWN\n")
    monkeypatch.setattr(
        cli,
        "_create_orchestrator",
        lambda args, app: Orchestrator(config_dir=app.config_dir),
    )
    with pytest.raises(SystemExit) as error:
        invoke("--publish", "--workers", "1")
    assert error.value.code == 1
    assert (app.output_dir / "site" / "models" / "Broken.html").is_file()


@pytest.mark.parametrize("change", ["root", "nested", "add", "remove", "marker"])
def test_changed_input_stops_cli_before_run(publish_cli, monkeypatch, change):
    from tests.presentation.test_web import link_directory

    invoke, app, orch, opener = publish_cli
    pages = app.config_dir.parent / "pages"
    pages.mkdir()
    (pages / "faq.html").touch()
    build = app.output_dir / "site"
    destination = app.publish.destination
    target = pages.parent / "external"
    target.mkdir()
    (target / "witness").touch()
    if change == "root":
        (pages / "faq.html").unlink()
        pages.rmdir()
        link_directory(pages, target)
        monkeypatch.setattr(
            web, "_walk_pages", lambda *args: pytest.fail("linked root walked")
        )
    elif change == "marker":
        establish = web._establish_marker

        def collide(path):
            (path / web._MARKER).mkdir(parents=True)
            (path / "sentinel").touch()
            establish(path)

        monkeypatch.setattr(web, "_establish_marker", collide)
    else:
        prepare = web.prepare_build

        def change_pages(*args):
            prepare(*args)
            if change == "add":
                (pages / "INDEX.HTML").touch()
            elif change == "remove":
                (pages / "faq.html").unlink()
            else:
                link_directory(pages / "nested", target)

        monkeypatch.setattr(web, "prepare_build", change_pages)
    with pytest.raises(SystemExit):
        invoke(
            "--publish", app=replace(app, publish=replace(app.publish, pages_dir=pages))
        )
    orch.run_batch.assert_not_called()
    opener.assert_not_called()
    assert not destination.exists() and not (build / "nested" / "witness").exists()
    if change == "marker":
        assert (build / "sentinel").exists() and not (build / "models").exists()


@pytest.fixture
def csv_configs(tmp_path):
    configs = tmp_path / "configs"
    configs.mkdir()
    defaults = (
        "[DEFAULT]\nsource: CSV\nnum_assets: 1\nstart_balance: 1000\ntrading_frequency: ME\ntrade_execution: signal_close\nstart_date: 2020-01-01\nend_date: 2021-12-31\n"
        "benchmark_ticker: CSV|CASH\nrisk_free_ticker: CSV|CASH\ninflation_ticker: CSV|CASH\n"
    )
    (configs / "defaults.ini").write_text(defaults)
    return configs


def test_csv_blends_link_and_pin_distinct_sections(tmp_path, monkeypatch, csv_configs):
    from tassall.contracts import RunSpec
    from tassall.orchestrator import Orchestrator
    from tests.presentation.test_web import read_page

    configs = csv_configs
    asset = "\nstrategy: ASSET\ndescription: Cash\nticker: CASH\n"
    (configs / "sleeves.ini").write_text("[Straße]" + asset + "[Strasse]" + asset)
    (configs / "single.ini").write_text("[Solo]" + asset)
    (configs / "private.ini").write_text("[Private]" + asset + "status: excluded\n")
    catalog = {
        "Left": "straße",
        "Right": "strasse",
        "File": "single.ini",
        "Unlisted": "Private",
    }
    (configs / "blends.ini").write_text(
        "".join(
            f"[{name}]\nstrategy: PORTFOLIO\ndescription: Blend\ntickers: MODEL|{ref}\nportfolio_weights: 100\n"
            for name, ref in catalog.items()
        )
    )
    app = replace(
        load_app_config(),
        config_dir=configs,
        cache_dir=tmp_path / "cache",
        output_dir=tmp_path / "output",
        publish=PublishConfig(trading=tuple(catalog)),
    )
    monkeypatch.setattr(cli, "load_app_config", lambda: app)
    monkeypatch.setattr(cli, "_open_file", lambda path: None)
    monkeypatch.setattr(sys, "argv", ["tassall", "--publish", "--workers", "2"])
    cli.main()
    site = app.output_dir / "site"
    rows = read_page(site / "index.html")["models"]
    assert {r["name"]: r["tag"] for r in rows} == {
        "Left": "Trading",
        "Straße": "Sleeve of Left, 100%",
        "Right": "Trading",
        "Strasse": "Sleeve of Right, 100%",
        "File": "Trading",
        "Solo": "Sleeve of File, 100%",
        "Unlisted": "Trading",
    }
    assert all("pin" not in r for r in rows)
    for name, expected in zip(
        catalog, ["Stra-e.html", "Strasse.html", "Solo.html", None], strict=True
    ):
        (part,) = read_page(site / "models" / (name + ".html"))["parts"]
        assert part["name"] == catalog[name] and part["link"] == expected
        if expected:
            assert (site / "models" / expected).is_file()
    ordinary = Orchestrator(config_dir=configs, cache_dir=app.cache_dir).run_batch(
        [RunSpec("Left")]
    )
    assert (
        not ordinary[0].failed
        and not ordinary[0].constituents
        and not ordinary[0].report_file
    )


def test_csv_publish_display_family(tmp_path, monkeypatch, csv_configs):
    from tests.presentation.test_web import read_page

    asset = "\nstrategy: ASSET\ndescription: Cash\nticker: CASH\n"
    (csv_configs / "group.ini").write_text(
        "[DEFAULT]\nfamily: Core\n[Inherited]"
        + asset
        + "[Changed]"
        + asset
        + "family: Other\n"
        + "[Cleared]"
        + asset
        + "family:\n"
    )
    (csv_configs / "solo.ini").write_text("[Solo]" + asset)
    app = replace(
        load_app_config(),
        config_dir=csv_configs,
        output_dir=tmp_path / "output",
        cache_dir=tmp_path / "cache",
        publish=PublishConfig(),
    )
    monkeypatch.setattr(cli, "load_app_config", lambda: app)
    monkeypatch.setattr(cli, "_open_file", lambda path: None)
    monkeypatch.setattr(sys, "argv", ["tassall", "--publish", "--workers", "2"])
    cli.main()
    rows = read_page(app.output_dir / "site" / "index.html")["models"]
    assert {r["name"]: r["family"] for r in rows} == {
        "Inherited": "Core",
        "Changed": "Other",
        "Cleared": "",
        "Solo": "",
    }
    assert all("notes" not in row for row in rows)
