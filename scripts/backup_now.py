"""Create a timestamped backup and optionally copy it off this machine.

Usage:
    $env:PYTHONPATH="src"; .venv\\Scripts\\python.exe scripts\\backup_now.py

Optional:
    $env:BACKUP_DIR="E:\\FPSC-backups"   # external folder/volume to copy the zip to
    $env:BACKUP_KEEP="10"               # how many backup sets to keep on disk

Schedule it with Windows Task Scheduler (daily) for automatic off-container copies.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from fpsc import db
from fpsc.export import backup


def main() -> None:
    conn = db.connect()
    db.init_db(conn)
    try:
        archive = backup.create_backup_zip(conn)
    finally:
        conn.close()
    keep = int(os.environ.get("BACKUP_KEEP", "10") or "10")
    backup.prune_backups(keep)
    print(f"backup: {archive}", flush=True)

    external = os.environ.get("BACKUP_DIR", "").strip()
    if external:
        target = Path(external)
        target.mkdir(parents=True, exist_ok=True)
        shutil.copy2(archive, target / archive.name)
        print(f"copied: {target / archive.name}", flush=True)


if __name__ == "__main__":
    main()
