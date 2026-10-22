"""PostgreSQL backups taken by the app itself (plan §7.7).

The nightly backup is ``scripts\\backup_db.ps1`` under Task Scheduler. A
research run also takes one before it starts, so a crashed run or a bad
migration can never cost results that were already recorded. Those pre-run
dumps live in their own folder, which the nightly rotation never prunes.
"""

from __future__ import annotations

import os
import re
import subprocess
from datetime import datetime
from pathlib import Path

from django.conf import settings

PRE_RUN_FOLDER = "pre-run"
TIMEOUT_SECONDS = 3600


class BackupError(RuntimeError):
    """pg_dump could not write a complete backup."""


def _pg_dump() -> str:
    folder = str(getattr(settings, "PG_BIN", "") or "")
    executable = "pg_dump.exe" if os.name == "nt" else "pg_dump"
    return str(Path(folder) / executable) if folder else executable


def backup_database(label: str) -> Path:
    """Write a custom-format pg_dump of the app's database and return its path."""
    database = settings.DATABASES["default"]
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", label).strip("-")[:80] or "run"
    folder = Path(settings.DATA_DIR) / "backups" / PRE_RUN_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    # Local time, like the nightly script's file names.
    target = folder / f"{database['NAME']}_{datetime.now():%Y%m%d_%H%M%S}_{slug}.dump"
    command = [
        _pg_dump(),
        "--format=custom",
        "--no-owner",
        "--host",
        str(database.get("HOST") or "localhost"),
        "--port",
        str(database.get("PORT") or 5432),
        "--username",
        str(database["USER"]),
        "--file",
        str(target),
        str(database["NAME"]),
    ]
    # The password never appears on the command line, where other processes could read it.
    environment = {**os.environ, "PGPASSWORD": str(database.get("PASSWORD") or "")}
    try:
        result = subprocess.run(
            command, env=environment, capture_output=True, text=True, timeout=TIMEOUT_SECONDS, check=False
        )
    except (OSError, subprocess.SubprocessError) as exc:
        target.unlink(missing_ok=True)
        raise BackupError(f"pg_dump could not run ({command[0]}): {exc}") from exc
    if result.returncode != 0 or not target.exists() or target.stat().st_size == 0:
        target.unlink(missing_ok=True)
        lines = (result.stderr or "").strip().splitlines()
        raise BackupError(f"pg_dump failed (exit {result.returncode}): {lines[-1] if lines else 'no output'}")
    return target
