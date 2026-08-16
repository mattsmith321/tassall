"""Shared logging configuration for parent and spawned worker processes."""

from __future__ import annotations

import logging

LOG_FORMAT = "%(asctime)s %(levelname)-8s %(name)s - %(message)s"
LOG_DATEFMT = "%H:%M:%S"


def configure_logging(level: int) -> None:
    """Configure the process root logger with TASSALL's standard format."""
    logging.basicConfig(level=level, format=LOG_FORMAT, datefmt=LOG_DATEFMT)
