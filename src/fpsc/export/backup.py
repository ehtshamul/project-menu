"""Timestamped local backup of the database and configuration."""

from __future__ import annotations

import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

from fpsc import config, db


def create_backup(conn=None, *, destination: Path | None = None) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    root = destination or config.project_path("data", "backups")
    dest = root / f"backup-{stamp}"
    dest.mkdir(parents=True, exist_ok=True)

    source = conn or db.connect()
    try:
        target = sqlite3.connect(dest / "fpsc.db")
        try:
            source.backup(target)
        finally:
            target.close()
    finally:
        if conn is None:
            source.close()

    for path in config.CONFIG_DIR.glob("*"):
        if path.is_file():
            shutil.copy2(path, dest / path.name)
    return dest
