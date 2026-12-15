"""Load application-level operational configuration from ``tassall.toml``."""

from __future__ import annotations

import logging
import tomllib
from datetime import datetime
from pathlib import Path
from typing import Any

from tassall.contracts import AppConfig, PublishConfig

logger = logging.getLogger(__name__)


class AppConfigError(ValueError):
    """Raised when a present ``tassall.toml`` is malformed or wrongly typed."""


_DEFAULTS = AppConfig(
    output_dir=Path("output"),
    cache_dir=Path(".tassall_cache"),
    data_dir=Path("data"),
    config_dir=Path("configs"),
    cache_max_age_hours=12,
    default_log_level="quiet",
    timestamp_format="%Y%m%dT%H%M%S",
    batch_workers=None,
    publish=PublishConfig(),
)

_KNOWN_KEYS: dict[str, frozenset[str]] = {
    "paths": frozenset(
        {
            "output_dir",
            "cache_dir",
            "data_dir",
            "config_dir",
        }
    ),
    "cache": frozenset({"max_age_hours"}),
    "logging": frozenset({"default_level"}),
    "output": frozenset({"timestamp_format"}),
    "batch": frozenset({"workers"}),
    "publish": frozenset({"dir", "pages", "set", "trading"}),
}

_TIMESTAMP_PROBE = datetime(2001, 12, 31, 23, 59, 59)
_FILENAME_ILLEGAL = set('<>:"/\\|?*') | {chr(c) for c in range(32)}


def _table(data: dict[str, Any], section: str, config_path: Path) -> dict[str, Any]:
    value = data.get(section, {})
    if type(value) is not dict:
        raise AppConfigError(f"{config_path}: [{section}] must be a TOML table")
    return value


def _path_value(
    table: dict[str, Any],
    key: str,
    fallback: Path,
    config_path: Path,
) -> Path:
    if key not in table:
        return fallback
    value = table[key]
    if type(value) is not str or not value.strip():
        raise AppConfigError(f"{config_path}: paths.{key} must be a non-empty string")
    return Path(value)


def _warn_unknown(data: dict[str, Any], config_path: Path) -> None:
    for section, value in data.items():
        if section not in _KNOWN_KEYS:
            logger.warning("%s: unknown section [%s] ignored", config_path, section)
            continue
        if type(value) is not dict:
            continue  # _table() raises the typed error after warnings are collected.
        for key in value:
            if key not in _KNOWN_KEYS[section]:
                logger.warning(
                    "%s: unknown key %s.%s ignored",
                    config_path,
                    section,
                    key,
                )


def _publish_config(data: dict[str, Any], path: Path) -> PublishConfig:
    table = _table(data, "publish", path)

    def optional_path(key: str) -> Path | None:
        if key not in table:
            return None
        value = table[key]
        if not isinstance(value, str) or not value.strip():
            raise AppConfigError(f"{path}: publish.{key} must be a non-empty string")
        return Path(value)

    def strings(key: str) -> tuple[str, ...]:
        value = table.get(key, [])
        if not isinstance(value, list) or not all(
            isinstance(item, str) and item.strip() for item in value
        ):
            raise AppConfigError(
                f"{path}: publish.{key} must be a list of non-empty strings"
            )
        return tuple(value)

    trading = strings("trading")
    if len(set(trading)) != len(trading):
        raise AppConfigError(f"{path}: publish.trading contains a duplicate name")
    return PublishConfig(
        optional_path("dir"), strings("set"), optional_path("pages"), trading
    )


def _batch_workers(table: dict[str, Any], config_path: Path) -> int | None:
    """Parse optional batch workers using the app-config range convention."""
    value = table.get("workers", _DEFAULTS.batch_workers)
    if value is None:
        return None
    if type(value) is not int:
        raise AppConfigError(f"{config_path}: batch.workers must be an integer")
    if value <= 0:
        logger.warning(
            "%s: batch.workers must be positive; using automatic worker count",
            config_path,
        )
        return None
    return value


def _timestamp_format(table: dict[str, Any], config_path: Path) -> str:
    """Return a probe-validated output timestamp format."""
    value = table.get("timestamp_format", _DEFAULTS.timestamp_format)
    if type(value) is not str:
        raise AppConfigError(f"{config_path}: output.timestamp_format must be a string")
    try:
        rendered = _TIMESTAMP_PROBE.strftime(value)
    except ValueError:
        rendered = ""
    if not rendered.strip() or any(c in _FILENAME_ILLEGAL for c in rendered):
        logger.warning(
            "%s: output.timestamp_format %r does not render to a usable "
            "filename component; using default %s",
            config_path,
            value,
            _DEFAULTS.timestamp_format,
        )
        return _DEFAULTS.timestamp_format
    return value


def load_app_config(path: Path | None = None) -> AppConfig:
    """
    Load ``tassall.toml`` and overlay present keys onto loader defaults.

    With no explicit path, discovery is limited to ``Path("tassall.toml")``
    in the process CWD. A missing file is valid and returns ``_DEFAULTS``.
    Relative configured paths remain relative to the process CWD.
    """
    config_path = Path("tassall.toml") if path is None else Path(path)
    if not config_path.exists():
        return _DEFAULTS

    try:
        with config_path.open("rb") as handle:
            data = tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        raise AppConfigError(f"{config_path}: invalid TOML: {exc}") from exc
    except OSError as exc:
        raise AppConfigError(f"{config_path}: cannot be read: {exc}") from exc

    _warn_unknown(data, config_path)
    paths = _table(data, "paths", config_path)
    cache = _table(data, "cache", config_path)
    logging_config = _table(data, "logging", config_path)
    output = _table(data, "output", config_path)
    batch = _table(data, "batch", config_path)

    max_age = cache.get("max_age_hours", _DEFAULTS.cache_max_age_hours)
    if type(max_age) is not int:
        raise AppConfigError(f"{config_path}: cache.max_age_hours must be an integer")
    if max_age <= 0:
        logger.warning(
            "%s: cache.max_age_hours must be positive; using default %d",
            config_path,
            _DEFAULTS.cache_max_age_hours,
        )
        max_age = _DEFAULTS.cache_max_age_hours

    default_level = logging_config.get(
        "default_level",
        _DEFAULTS.default_log_level,
    )
    if type(default_level) is not str:
        raise AppConfigError(f"{config_path}: logging.default_level must be a string")
    if default_level not in {"quiet", "info", "debug"}:
        logger.warning(
            "%s: logging.default_level must be quiet, info, or debug; using default %s",
            config_path,
            _DEFAULTS.default_log_level,
        )
        default_level = _DEFAULTS.default_log_level

    return AppConfig(
        output_dir=_path_value(
            paths,
            "output_dir",
            _DEFAULTS.output_dir,
            config_path,
        ),
        cache_dir=_path_value(paths, "cache_dir", _DEFAULTS.cache_dir, config_path),
        data_dir=_path_value(
            paths,
            "data_dir",
            _DEFAULTS.data_dir,
            config_path,
        ),
        config_dir=_path_value(
            paths,
            "config_dir",
            _DEFAULTS.config_dir,
            config_path,
        ),
        cache_max_age_hours=max_age,
        default_log_level=default_level,
        timestamp_format=_timestamp_format(output, config_path),
        batch_workers=_batch_workers(batch, config_path),
        publish=_publish_config(data, config_path),
    )
