"""Tests for CLI Excel auto-open policy and Orchestrator wiring."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from tassall.presentation import cli as cli_module
from tassall.presentation.cli import _auto_open_per_model


def _args(
    models: list[str],
    *,
    all_flag: bool = False,
    sweep: list[str] | None = None,
) -> argparse.Namespace:
    return argparse.Namespace(models=models, all=all_flag, sweep=sweep or [])


def _resolved(count: int) -> list[tuple[Path, str]]:
    return [(Path(f"model_{index}.ini"), f"MODEL_{index}") for index in range(count)]


class TestAutoOpenPerModel:
    def test_one_named_model_opens(self):
        assert _auto_open_per_model(_args(["TDM"]), _resolved(1)) is True

    def test_several_named_models_open(self):
        assert _auto_open_per_model(_args(["TDM", "ADM", "XDM"]), _resolved(3)) is True

    def test_explicit_file_section_opens(self):
        assert _auto_open_per_model(_args(["tdm.ini:TDM"]), _resolved(1)) is True

    def test_all_suppresses(self):
        assert _auto_open_per_model(_args([], all_flag=True), _resolved(3)) is False

    def test_sweep_suppresses_even_with_one_resolved_model(self):
        args = _args(["TDM"], sweep=["lbp_lengths=[1-12]"])
        assert _auto_open_per_model(args, _resolved(1)) is False

    def test_single_section_whole_file_suppresses(self):
        assert _auto_open_per_model(_args(["tdm.ini"]), _resolved(1)) is False

    def test_multi_section_whole_file_suppresses(self):
        assert _auto_open_per_model(_args(["tdm.ini"]), _resolved(3)) is False

    def test_named_model_mixed_with_whole_file_suppresses(self):
        args = _args(["TDM", "adm.ini"])
        assert _auto_open_per_model(args, _resolved(2)) is False

    def test_ambiguous_bare_name_suppresses(self):
        assert _auto_open_per_model(_args(["FOO"]), _resolved(2)) is False


@pytest.mark.parametrize(
    ("target_args", "expected_open_per_model"),
    [
        (["SOLO"], True),
        (["--all"], False),
    ],
)
def test_main_passes_auto_open_policy_to_run_batch(
    monkeypatch,
    tmp_path,
    target_args: list[str],
    expected_open_per_model: bool,
):
    (tmp_path / "solo.ini").write_text(
        "[SOLO]\nstrategy: ASSET\ndescription: solo\ntickers: SPY\n",
        encoding="utf-8",
    )
    orchestrator = MagicMock()
    orchestrator.run_batch.return_value = []
    monkeypatch.setattr(cli_module, "Orchestrator", lambda **kwargs: orchestrator)
    monkeypatch.setattr(
        sys,
        "argv",
        ["tassall", *target_args, "--config-dir", str(tmp_path)],
    )

    cli_module.main()

    kwargs = orchestrator.run_batch.call_args.kwargs
    assert kwargs["open_per_model"] is expected_open_per_model
    assert kwargs["open_summary"] is True
