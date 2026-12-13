"""Shared logging configuration: errors go to data/app.log for both UIs."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from fpsc import config


def configure_logging() -> None:
    log_file = config.project_path("data", "app.log")
    log_file.parent.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    if any(isinstance(handler, RotatingFileHandler) for handler in root.handlers):
        return
    handler = RotatingFileHandler(log_file, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root.addHandler(handler)
    if root.level > logging.INFO or root.level == logging.NOTSET:
        root.setLevel(logging.INFO)
