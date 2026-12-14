"""Structured application logging suitable for local logs and CloudWatch."""

import logging
import sys


def configure_logging() -> None:
    """Configure concise, timestamped logs once per process."""

    root = logging.getLogger()
    if root.handlers:
        return
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%SZ",
        stream=sys.stdout,
    )


def get_logger(name: str) -> logging.Logger:
    """Return a named logger for structured local/CloudWatch-compatible output."""

    return logging.getLogger(name)
