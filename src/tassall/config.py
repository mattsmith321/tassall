"""Load application-level operational configuration from ``tassall.toml``."""

from __future__ import annotations

import logging
import tomllib
from pathlib import Path
from typing import Any

from tassall.contracts import AppConfig

logger = logging.getLogger(__name__)


class AppConfigError(ValueError):
    """Raised when a present ``tassall.toml`` is malformed or wrongly typed."""


_DEFAULTS = AppConfig(
    output_dir=Path("output"),
    cache_dir=Path(".tassall_cache"),
    pv_dir=Path("data/custom/PV"),
    lzp_dir=Path("data/custom/LZP"),
    custom_data_dir=Path("custom_data"),
    config_dir=Path("configs"),
    private_dir=Path("configs/private"),
    cache_max_age_hours=12,
    default_log_level="quiet",
    batch_workers=None,
)

_KNOWN_KEYS: dict[str, frozenset[str]] = {
    "paths": frozenset(
        {
            "output_dir",
            "cache_dir",
            "pv_dir",
            "lzp_dir",
            "custom_data_dir",
            "config_dir",
            "private_dir",
        }
    ),
    "cache": frozenset({"max_age_hours"}),
    "logging": frozenset({"default_level"}),
    "batch": frozenset({"workers"}),
}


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
        pv_dir=_path_value(paths, "pv_dir", _DEFAULTS.pv_dir, config_path),
        lzp_dir=_path_value(paths, "lzp_dir", _DEFAULTS.lzp_dir, config_path),
        custom_data_dir=_path_value(
            paths,
            "custom_data_dir",
            _DEFAULTS.custom_data_dir,
            config_path,
        ),
        config_dir=_path_value(
            paths,
            "config_dir",
            _DEFAULTS.config_dir,
            config_path,
        ),
        private_dir=_path_value(
            paths,
            "private_dir",
            _DEFAULTS.private_dir,
            config_path,
        ),
        cache_max_age_hours=max_age,
        default_log_level=default_level,
        batch_workers=_batch_workers(batch, config_path),
    )
