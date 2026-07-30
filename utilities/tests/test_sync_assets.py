from __future__ import annotations

import importlib.util
import re
import sys
import textwrap
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).parents[1] / "sync_assets.py"
SPEC = importlib.util.spec_from_file_location("sync_assets", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
sync_assets = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = sync_assets
SPEC.loader.exec_module(sync_assets)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).strip() + "\n", encoding="utf-8")


def _config_tree(tmp_path: Path) -> tuple[Path, Path]:
    config_dir = tmp_path / "configs"
    assets_file = config_dir / "assets.ini"
    _write(
        config_dir / "defaults.ini",
        """
        [DEFAULT]
        source: Tiingo
        risk_free_ticker: RISKFREE
        benchmark_ticker: SPY
        """,
    )
    _write(
        assets_file,
        """
        [DEFAULT]
        strategy: ASSET
        description: Generic asset

        ; header comment stays put

        [SPY]
        tickers: SPY
        custom: preserved
        """,
    )
    return config_dir, assets_file


def test_collects_all_fields_but_not_backfill_components(tmp_path: Path) -> None:
    config_dir, assets_file = _config_tree(tmp_path)
    _write(
        config_dir / "models.ini",
        """
        [MODEL]
        tickers: VTI
        possession_tickers: VEA
        offensive_tickers: QQQ>^NDX>LZP|QQQ
        defensive_tickers: BND
        risk_free_ticker: BIL>FRED|DTB3
        benchmark_ticker: YF|SPY
        """,
    )
    _write(
        config_dir / "backfills.ini",
        """
        [BACKFILLS]
        GLD = GLD>GC=F>LZP|GLD
        SCZ = SCZ>LZP|MCSI-EAFE>VINEX
        """,
    )

    occurrences = sync_assets.collect_occurrences(config_dir, assets_file)

    assert sync_assets.ordinary_tickers(occurrences) == {
        "BIL",
        "BND",
        "QQQ",
        "SPY",
        "VEA",
        "VTI",
    }


def test_resolves_model_source_and_excludes_private_tree(tmp_path: Path) -> None:
    config_dir, assets_file = _config_tree(tmp_path)
    _write(
        config_dir / "models.ini",
        """
        [PV-MODEL]
        source: PV
        offensive_tickers: LOCALONLY
        defensive_tickers: YF|PUBLIC

        [PUBLIC-MODEL]
        source: Tiingo
        offensive_tickers: ORDINARY
        """,
    )
    _write(
        config_dir / "private" / "secret.ini",
        """
        [SECRET]
        source: Tiingo
        tickers: SECRET
        """,
    )

    used = sync_assets.ordinary_tickers(
        sync_assets.collect_occurrences(config_dir, assets_file)
    )

    assert "LOCALONLY" not in used
    assert "SECRET" not in used
    assert {"ORDINARY", "PUBLIC"} <= used


def test_dry_run_is_read_only_and_comparison_is_case_insensitive(
    tmp_path: Path,
    capsys,
) -> None:
    config_dir, assets_file = _config_tree(tmp_path)
    _write(
        config_dir / "test" / "model.ini",
        """
        [MODEL]
        tickers: spy AGG
        """,
    )
    before = assets_file.read_bytes()

    missing = sync_assets.run(config_dir, assets_file, write=False)

    assert missing == ["AGG"]
    assert assets_file.read_bytes() == before
    output = capsys.readouterr().out
    assert "Missing from assets.ini (1):\nAGG\n" in output
    assert "Only in assets.ini (0):\n(none)\n" in output
    assert "Tracked in assets.ini and used in model configs (1):\nSPY\n" in output


def test_write_sorts_preserves_and_is_idempotent(tmp_path: Path) -> None:
    config_dir, assets_file = _config_tree(tmp_path)
    _write(
        config_dir / "models.ini",
        """
        [MODEL]
        tickers: VTI AGG
        """,
    )

    missing = sync_assets.run(config_dir, assets_file, write=True)
    first_write = assets_file.read_text(encoding="utf-8")
    second_missing = sync_assets.run(config_dir, assets_file, write=True)
    second_write = assets_file.read_text(encoding="utf-8")

    assert missing == ["AGG", "VTI"]
    assert second_missing == []
    assert first_write == second_write
    assert (
        first_write.index("[AGG]")
        < first_write.index("[SPY]")
        < first_write.index("[VTI]")
    )
    assert "; header comment stays put" in first_write
    assert "custom: preserved" in first_write


# ---------------------------------------------------------------------------
# Exclusion rules
# ---------------------------------------------------------------------------


def test_cash_asset_is_eligible_and_synthetic_placeholders_are_excluded(
    tmp_path: Path,
) -> None:
    config_dir, assets_file = _config_tree(tmp_path)
    _write(
        config_dir / "models.ini",
        """
        [MODEL]
        source: YF
        tickers: CASH CASHX RISKFREE VTI
        """,
    )
    used = sync_assets.ordinary_tickers(
        sync_assets.collect_occurrences(config_dir, assets_file)
    )
    assert "CASH" in used
    assert "CASHX" not in used
    assert "RISKFREE" not in used
    assert "VTI" in used


def test_empty_backfill_tail_tolerated(tmp_path: Path) -> None:
    """'AGG>' is explicit backfill suppression — the empty tail is skipped."""
    config_dir, assets_file = _config_tree(tmp_path)
    _write(
        config_dir / "models.ini",
        """
        [MODEL]
        source: YF
        tickers: AGG>
        """,
    )
    used = sync_assets.ordinary_tickers(
        sync_assets.collect_occurrences(config_dir, assets_file)
    )
    assert "AGG" in used


def test_inline_backfill_tickers_are_not_inventoried(tmp_path: Path) -> None:
    config_dir, assets_file = _config_tree(tmp_path)
    _write(
        config_dir / "models.ini",
        "[MODEL]\nsource: YF\ntickers: SPY>VFINX>VGTSX\n",
    )

    used = sync_assets.ordinary_tickers(
        sync_assets.collect_occurrences(config_dir, assets_file)
    )

    assert "SPY" in used
    assert "VFINX" not in used
    assert "VGTSX" not in used


def test_backfills_ini_is_excluded_from_inventory(tmp_path: Path) -> None:
    config_dir, assets_file = _config_tree(tmp_path)
    _write(
        config_dir / "backfills.ini",
        "[BACKFILLS]\nAGG = AGG>VBMFX\n",
    )

    used = sync_assets.ordinary_tickers(
        sync_assets.collect_occurrences(config_dir, assets_file)
    )

    assert "AGG" not in used
    assert "VBMFX" not in used


def test_riskfree_ini_is_excluded_from_inventory(tmp_path: Path) -> None:
    config_dir, assets_file = _config_tree(tmp_path)
    _write(
        config_dir / "riskfree.ini",
        "[RISK_FREE]\nTIINGO = BIL>FRED|DTB3\n",
    )

    used = sync_assets.ordinary_tickers(
        sync_assets.collect_occurrences(config_dir, assets_file)
    )

    assert "BIL" not in used


def test_global_default_source_governs_unsourced_sections(tmp_path: Path) -> None:
    """A section with no source anywhere in its own file resolves through the
    global defaults.ini source — mirroring ModelStore's layered read. With a
    non-public global default, unprefixed tickers must be excluded."""
    config_dir = tmp_path / "configs"
    assets_file = config_dir / "assets.ini"
    _write(config_dir / "defaults.ini", "[DEFAULT]\nsource: PV\n")
    _write(assets_file, "[SPY]\ntickers: SPY\n")
    _write(
        config_dir / "models.ini",
        """
        [NO-SOURCE]
        tickers: HIDDEN

        [EXPLICIT]
        source: YF
        tickers: VISIBLE
        """,
    )
    used = sync_assets.ordinary_tickers(
        sync_assets.collect_occurrences(config_dir, assets_file)
    )
    assert "HIDDEN" not in used
    assert "VISIBLE" in used


# ---------------------------------------------------------------------------
# Error paths
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("field", ["tickers", "benchmark_ticker", "ticker"])
def test_bare_ticker_without_resolved_source_raises(
    tmp_path: Path,
    field: str,
) -> None:
    config_dir = tmp_path / "configs"
    assets_file = config_dir / "assets.ini"
    _write(config_dir / "models.ini", f"[MODEL]\n{field}: SPY\n")

    with pytest.raises(sync_assets.SyncAssetsError) as exc_info:
        sync_assets.collect_occurrences(config_dir, assets_file)

    assert str(exc_info.value) == (
        "Ticker token 'SPY' has no explicit source and no non-empty source "
        "resolves from the section, file-local [DEFAULT], or defaults.ini"
    )


def test_source_less_defaults_with_bare_ticker_field_raises(tmp_path: Path) -> None:
    config_dir = tmp_path / "configs"
    assets_file = config_dir / "assets.ini"
    _write(
        config_dir / "defaults.ini",
        """
        [DEFAULT]
        benchmark_ticker: SPY
        """,
    )

    with pytest.raises(
        sync_assets.SyncAssetsError,
        match="no explicit source and no non-empty source resolves",
    ):
        sync_assets.collect_occurrences(config_dir, assets_file)


def test_blank_section_source_does_not_fall_through_to_global(
    tmp_path: Path,
) -> None:
    config_dir = tmp_path / "configs"
    assets_file = config_dir / "assets.ini"
    _write(config_dir / "defaults.ini", "[DEFAULT]\nsource: Tiingo\n")
    _write(
        config_dir / "models.ini",
        """
        [MODEL]
        source:
        tickers: SPY
        """,
    )

    with pytest.raises(
        sync_assets.SyncAssetsError,
        match="no explicit source and no non-empty source resolves",
    ):
        sync_assets.collect_occurrences(config_dir, assets_file)


def test_fully_sourced_tokens_do_not_require_a_default_source(
    tmp_path: Path,
) -> None:
    config_dir = tmp_path / "configs"
    assets_file = config_dir / "assets.ini"
    _write(
        config_dir / "models.ini",
        """
        [DEFAULT]
        description: No ticker fields or source

        [MODEL]
        tickers: YF|SPY PV|FOO
        """,
    )

    used = sync_assets.ordinary_tickers(
        sync_assets.collect_occurrences(config_dir, assets_file)
    )

    assert "SPY" in used
    assert "FOO" not in used


def test_empty_source_token_raises(tmp_path: Path) -> None:
    config_dir, assets_file = _config_tree(tmp_path)
    _write(config_dir / "models.ini", "[M]\ntickers: |SPY\n")
    with pytest.raises(sync_assets.SyncAssetsError, match="empty source"):
        sync_assets.collect_occurrences(config_dir, assets_file)


def test_empty_ticker_token_raises(tmp_path: Path) -> None:
    config_dir, assets_file = _config_tree(tmp_path)
    _write(config_dir / "models.ini", "[M]\ntickers: YF|\n")
    with pytest.raises(sync_assets.SyncAssetsError, match="empty ticker"):
        sync_assets.collect_occurrences(config_dir, assets_file)


def test_malformed_ini_raises(tmp_path: Path) -> None:
    config_dir, assets_file = _config_tree(tmp_path)
    (config_dir / "broken.ini").write_text(
        "orphan value without a section header\n", encoding="utf-8"
    )
    with pytest.raises(sync_assets.SyncAssetsError, match="Could not parse"):
        sync_assets.collect_occurrences(config_dir, assets_file)


def test_missing_config_dir_raises(tmp_path: Path) -> None:
    with pytest.raises(sync_assets.SyncAssetsError, match="does not exist"):
        sync_assets.collect_occurrences(tmp_path / "nope", tmp_path / "assets.ini")


def test_missing_assets_file_raises(tmp_path: Path) -> None:
    with pytest.raises(sync_assets.SyncAssetsError, match="does not exist"):
        sync_assets.read_asset_sections(tmp_path / "nope.ini")


def test_main_returns_1_and_prints_error(tmp_path: Path, capsys) -> None:
    exit_code = sync_assets.main(
        [
            "--config-dir",
            str(tmp_path / "nope"),
            "--assets-file",
            str(tmp_path / "a.ini"),
        ]
    )
    assert exit_code == 1
    assert "error:" in capsys.readouterr().err


def test_main_returns_0_on_success(tmp_path: Path) -> None:
    config_dir, assets_file = _config_tree(tmp_path)
    exit_code = sync_assets.main(
        ["--config-dir", str(config_dir), "--assets-file", str(assets_file)]
    )
    assert exit_code == 0


# ---------------------------------------------------------------------------
# Write-mode file preservation
# ---------------------------------------------------------------------------


def test_crlf_line_endings_preserved(tmp_path: Path) -> None:
    """The real assets.ini is CRLF — a write must not introduce bare LFs."""
    config_dir = tmp_path / "configs"
    assets_file = config_dir / "assets.ini"
    assets_file.parent.mkdir(parents=True)
    assets_file.write_text(
        "[DEFAULT]\r\nstrategy: ASSET\r\n\r\n[SPY]\r\ntickers: SPY\r\n",
        encoding="utf-8",
        newline="",
    )
    _write(config_dir / "models.ini", "[M]\nsource: YF\ntickers: AGG\n")

    sync_assets.run(config_dir, assets_file, write=True)

    content = assets_file.read_bytes().decode("utf-8")
    assert "[AGG]" in content
    assert re.search(r"(?<!\r)\n", content) is None, "bare LF introduced into CRLF file"


def test_write_to_assets_file_without_sections(tmp_path: Path) -> None:
    """An assets file holding only [DEFAULT]/header content gains its first
    asset sections below the preserved prefix."""
    config_dir = tmp_path / "configs"
    assets_file = config_dir / "assets.ini"
    _write(assets_file, "[DEFAULT]\nstrategy: ASSET\ndescription: Generic\n")
    _write(config_dir / "models.ini", "[M]\nsource: YF\ntickers: AGG\n")

    sync_assets.run(config_dir, assets_file, write=True)

    content = assets_file.read_text(encoding="utf-8")
    assert content.index("[DEFAULT]") < content.index("[AGG]")
    assert "ticker: AGG" in content


def test_bom_preserved_on_write(tmp_path: Path) -> None:
    config_dir = tmp_path / "configs"
    assets_file = config_dir / "assets.ini"
    assets_file.parent.mkdir(parents=True)
    assets_file.write_text("[SPY]\ntickers: SPY\n", encoding="utf-8-sig")
    _write(config_dir / "models.ini", "[M]\nsource: YF\ntickers: AGG\n")

    sync_assets.run(config_dir, assets_file, write=True)

    assert assets_file.read_bytes().startswith(b"\xef\xbb\xbf")
    assert "AGG" in sync_assets.read_asset_sections(assets_file)


# ---------------------------------------------------------------------------
# Singular 'ticker:' field (ASSET-only INI alias, 2026-07-19)
# ---------------------------------------------------------------------------


def test_singular_ticker_field_is_inventoried(tmp_path: Path) -> None:
    """assets.ini sections now use 'ticker:' — the inventory scan must see
    the singular field wherever it appears in the config tree."""
    config_dir, assets_file = _config_tree(tmp_path)
    _write(
        config_dir / "models.ini",
        "[MODEL]\nsource: YF\nticker: GSG\n",
    )
    used = sync_assets.ordinary_tickers(
        sync_assets.collect_occurrences(config_dir, assets_file)
    )
    assert "GSG" in used


def test_write_mode_emits_singular_ticker_sections(tmp_path: Path) -> None:
    """New sections are written with the singular idiom: [SYM] + ticker: SYM."""
    config_dir, assets_file = _config_tree(tmp_path)
    _write(config_dir / "models.ini", "[M]\nsource: YF\ntickers: AGG\n")

    sync_assets.run(config_dir, assets_file, write=True)

    content = assets_file.read_text(encoding="utf-8")
    assert "[AGG]\nticker: AGG" in content
