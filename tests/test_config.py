"""Tests for application-level ``tassall.toml`` loading."""

from __future__ import annotations

import logging
import tomllib
from pathlib import Path

import pytest

from tassall.config import _DEFAULTS, AppConfigError, load_app_config


def _write_toml(path: Path, content: str) -> Path:
    path.write_text(content, encoding="utf-8")
    return path


class TestLoadAppConfig:
    def test_absent_file_returns_defaults(self, tmp_path):
        assert load_app_config(tmp_path / "missing.toml") == _DEFAULTS

    def test_full_file_reads_all_fields(self, tmp_path):
        path = _write_toml(
            tmp_path / "app.toml",
            """
[paths]
output_dir = "custom/output"
cache_dir = "custom/cache"
data_dir = "custom/data"
config_dir = "custom/configs"

[cache]
max_age_hours = 48

[logging]
default_level = "debug"

[output]
timestamp_format = "%Y%m%d_%H%M%S"

[batch]
workers = 4
""",
        )

        config = load_app_config(path)

        assert config.output_dir == Path("custom/output")
        assert config.cache_dir == Path("custom/cache")
        assert config.data_dir == Path("custom/data")
        assert config.config_dir == Path("custom/configs")
        assert config.cache_max_age_hours == 48
        assert config.default_log_level == "debug"
        assert config.timestamp_format == "%Y%m%d_%H%M%S"
        assert config.batch_workers == 4

    def test_partial_file_overlays_defaults(self, tmp_path):
        path = _write_toml(
            tmp_path / "app.toml",
            '[paths]\noutput_dir = "elsewhere"\n',
        )

        config = load_app_config(path)

        assert config.output_dir == Path("elsewhere")
        assert config.cache_dir == _DEFAULTS.cache_dir
        assert config.cache_max_age_hours == _DEFAULTS.cache_max_age_hours
        assert config.default_log_level == _DEFAULTS.default_log_level
        assert config.timestamp_format == "%Y%m%dT%H%M%S"
        assert config.batch_workers is None

    def test_explicit_timestamp_format_is_honored(self, tmp_path):
        path = _write_toml(
            tmp_path / "app.toml",
            '[output]\ntimestamp_format = "%Y%m%d_%H%M%S"\n',
        )

        assert load_app_config(path).timestamp_format == "%Y%m%d_%H%M%S"

    def test_non_string_timestamp_format_names_field(self, tmp_path):
        path = _write_toml(
            tmp_path / "app.toml",
            "[output]\ntimestamp_format = 123\n",
        )

        with pytest.raises(AppConfigError, match="output.timestamp_format"):
            load_app_config(path)

    def test_timestamp_format_value_error_warns_and_defaults(
        self, tmp_path, monkeypatch, caplog
    ):
        class RaisingProbe:
            @staticmethod
            def strftime(value: str) -> str:
                raise ValueError(value)

        path = _write_toml(
            tmp_path / "app.toml",
            '[output]\ntimestamp_format = "%Y%m%d"\n',
        )
        monkeypatch.setattr("tassall.config._TIMESTAMP_PROBE", RaisingProbe())

        with caplog.at_level(logging.WARNING, logger="tassall.config"):
            config = load_app_config(path)

        assert config.timestamp_format == _DEFAULTS.timestamp_format
        assert "does not render to a usable filename component" in caplog.text

    @pytest.mark.parametrize("value", ["", "   "])
    def test_empty_timestamp_format_warns_and_defaults(self, tmp_path, caplog, value):
        path = _write_toml(
            tmp_path / "app.toml",
            f'[output]\ntimestamp_format = "{value}"\n',
        )

        with caplog.at_level(logging.WARNING, logger="tassall.config"):
            config = load_app_config(path)

        assert config.timestamp_format == _DEFAULTS.timestamp_format
        assert "does not render to a usable filename component" in caplog.text

    def test_filename_illegal_timestamp_format_warns_and_defaults(
        self, tmp_path, caplog
    ):
        path = _write_toml(
            tmp_path / "app.toml",
            '[output]\ntimestamp_format = "%H:%M"\n',
        )

        with caplog.at_level(logging.WARNING, logger="tassall.config"):
            config = load_app_config(path)

        assert config.timestamp_format == _DEFAULTS.timestamp_format
        assert "does not render to a usable filename component" in caplog.text

    def test_output_unknown_key_warns_without_unknown_section(self, tmp_path, caplog):
        path = _write_toml(
            tmp_path / "app.toml",
            '[output]\ntimestamp_format = "%Y%m%d"\nfuture_key = true\n',
        )

        config = load_app_config(path)

        assert config.timestamp_format == "%Y%m%d"
        assert "unknown key output.future_key" in caplog.text
        assert "unknown section [output]" not in caplog.text

    def test_unknown_key_and_section_warn_without_failing(self, tmp_path, caplog):
        path = _write_toml(
            tmp_path / "app.toml",
            """
[paths]
output_dir = "elsewhere"
ouput_dir = "typo"

[batch]
workerz = 3

[future]
enabled = true
""",
        )

        with caplog.at_level(logging.WARNING, logger="tassall.config"):
            config = load_app_config(path)

        assert config.output_dir == Path("elsewhere")
        assert "unknown key paths.ouput_dir" in caplog.text
        assert "unknown key batch.workerz" in caplog.text
        assert "unknown section [future]" in caplog.text

    @pytest.mark.parametrize(
        "content",
        [
            "[paths",
            'paths = "not-a-table"',
            "[paths]\noutput_dir = 3\n",
            '[paths]\noutput_dir = ""\n',
            '[paths]\noutput_dir = "   "\n',
            "[cache]\nmax_age_hours = true\n",
            '[cache]\nmax_age_hours = "12"\n',
            "[cache]\nmax_age_hours = 12.5\n",
            "[logging]\ndefault_level = 3\n",
            'output = "not-a-table"',
            '[batch]\nworkers = "4"\n',
            "[batch]\nworkers = true\n",
        ],
    )
    def test_malformed_or_wrongly_typed_file_raises(self, tmp_path, content):
        path = _write_toml(tmp_path / "app.toml", content)
        with pytest.raises(AppConfigError):
            load_app_config(path)

    @pytest.mark.parametrize(
        ("content", "field", "expected", "warning"),
        [
            (
                "[cache]\nmax_age_hours = 0\n",
                "cache_max_age_hours",
                _DEFAULTS.cache_max_age_hours,
                "must be positive",
            ),
            (
                "[cache]\nmax_age_hours = -1\n",
                "cache_max_age_hours",
                _DEFAULTS.cache_max_age_hours,
                "must be positive",
            ),
            (
                '[logging]\ndefault_level = "loud"\n',
                "default_log_level",
                _DEFAULTS.default_log_level,
                "must be quiet, info, or debug",
            ),
            (
                "[batch]\nworkers = 0\n",
                "batch_workers",
                None,
                "must be positive",
            ),
            (
                "[batch]\nworkers = -1\n",
                "batch_workers",
                None,
                "must be positive",
            ),
        ],
    )
    def test_out_of_range_warns_and_falls_back(
        self,
        tmp_path,
        caplog,
        content,
        field,
        expected,
        warning,
    ):
        path = _write_toml(tmp_path / "app.toml", content)
        with caplog.at_level(logging.WARNING, logger="tassall.config"):
            config = load_app_config(path)
        assert getattr(config, field) == expected
        assert warning in caplog.text

    def test_result_types(self, tmp_path):
        config = load_app_config(tmp_path / "missing.toml")
        assert isinstance(config.cache_max_age_hours, int)
        for field in (
            "output_dir",
            "cache_dir",
            "data_dir",
            "config_dir",
        ):
            assert isinstance(getattr(config, field), Path)

    def test_removed_source_path_keys_warn_and_ignore(self, tmp_path, caplog):
        # #246 migration promise: stale pv_dir/lzp_dir entries in an existing
        # tassall.toml load fine - warned as unknown keys and ignored.
        path = _write_toml(
            tmp_path / "app.toml",
            '[paths]\noutput_dir = "kept"\npv_dir = "stale/pv"\nlzp_dir = "stale/lzp"\n',
        )

        config = load_app_config(path)

        assert config.output_dir == Path("kept")
        assert not hasattr(config, "pv_dir")
        assert not hasattr(config, "lzp_dir")
        assert "pv_dir" in caplog.text
        assert "lzp_dir" in caplog.text

    def test_renamed_data_dir_key_warns_and_ignores(self, tmp_path, caplog):
        # #251 migration promise: a stale custom_data_dir (renamed to
        # data_dir) is warned as unknown and ignored; data_dir falls back to
        # its default.
        path = _write_toml(
            tmp_path / "app.toml",
            '[paths]\ncustom_data_dir = "stale/custom"\n',
        )

        config = load_app_config(path)

        assert not hasattr(config, "custom_data_dir")
        assert config.data_dir == Path("data")
        assert "custom_data_dir" in caplog.text

    def test_removed_private_dir_key_warns_and_ignores(self, tmp_path, caplog):
        # #252 migration promise: a stale private_dir is warned as unknown and
        # ignored after the dedicated model root is removed.
        path = _write_toml(
            tmp_path / "app.toml",
            '[paths]\nprivate_dir = "stale/private"\n',
        )

        config = load_app_config(path)

        assert not hasattr(config, "private_dir")
        assert "unknown key paths.private_dir" in caplog.text

    def test_default_discovery_reads_cwd_only(self, tmp_path, monkeypatch):
        _write_toml(
            tmp_path / "tassall.toml",
            '[paths]\noutput_dir = "from-cwd"\n',
        )
        monkeypatch.chdir(tmp_path)
        assert load_app_config().output_dir == Path("from-cwd")

    def test_explicit_path_is_honored(self, tmp_path, monkeypatch):
        config_path = _write_toml(
            tmp_path / "named.toml",
            '[paths]\ncache_dir = "explicit-cache"\n',
        )
        monkeypatch.chdir(tmp_path.parent)
        assert load_app_config(config_path).cache_dir == Path("explicit-cache")


def test_committed_toml_has_exact_app_config_defaults():
    config_path = Path(__file__).resolve().parents[1] / "tassall.toml"
    with config_path.open("rb") as handle:
        raw = tomllib.load(handle)

    assert raw == {
        "paths": {
            "output_dir": "output",
            "cache_dir": ".tassall_cache",
            "config_dir": "configs",
            "data_dir": "data",
        },
        "cache": {"max_age_hours": 12},
        "logging": {"default_level": "quiet"},
        "output": {"timestamp_format": "%Y%m%dT%H%M%S"},
    }


def test_publish_table(tmp_path, caplog):
    from tassall.contracts import PublishConfig

    assert load_app_config(tmp_path / "absent").publish == PublishConfig()
    path = _write_toml(
        tmp_path / "config.toml",
        """
[publish]
dir = "site-copy"
pages = "pages"
set = ["bad override"]
trading = ["Core"]
future = true
""",
    )
    assert load_app_config(path).publish == PublishConfig(
        Path("site-copy"), ("bad override",), Path("pages"), ("Core",)
    )
    assert "unknown key publish.future" in caplog.text


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("dir", "42"),
        ("pages", '""'),
        ("trading", '"Core"'),
        ("set", "[1]"),
        ("trading", '["A", "A"]'),
        ("set", '[" "]'),
    ],
)
def test_invalid_publish_value(tmp_path, key, value):
    path = _write_toml(tmp_path / "config.toml", f"[publish]\n{key} = {value}")
    with pytest.raises(AppConfigError, match=f"publish[.]{key}"):
        load_app_config(path)
