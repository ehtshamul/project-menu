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

    vector_store = config.project_path("data", "vector_store")
    if vector_store.exists():
        shutil.copytree(vector_store, dest / "vector_store")
    return dest


def restore_backup(source: Path, *, restore_config: bool = False) -> Path:
    """Restore the database and vector store from a backup folder.

    The current state is backed up first, so a wrong choice is reversible.
    Returns the path of that safety backup.
    """
    source = Path(source)
    if not (source / "fpsc.db").exists():
        raise FileNotFoundError(f"No fpsc.db in backup folder: {source}")
    safety = create_backup()
    target_db = config.data_path("db_path")
    for suffix in ("", "-wal", "-shm"):
        path = target_db.with_name(target_db.name + suffix)
        if path.exists():
            path.unlink()
    shutil.copy2(source / "fpsc.db", target_db)

    vector_source = source / "vector_store"
    if vector_source.exists():
        vector_target = config.project_path("data", "vector_store")
        if vector_target.exists():
            shutil.rmtree(vector_target)
        shutil.copytree(vector_source, vector_target)

    if restore_config:
        for path in source.glob("*.*"):
            if path.suffix in {".json", ".yaml", ".toml"}:
                shutil.copy2(path, config.CONFIG_DIR / path.name)
    return safety
