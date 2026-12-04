import sqlite3
from datetime import date
from pathlib import Path


def backup_database(database_path: Path, backup_dir: Path, today: date) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / f"buycycle-{today:%Y%m%d}.db"
    source = sqlite3.connect(database_path)
    destination = sqlite3.connect(target)
    try:
        with destination:
            source.backup(destination)
    finally:
        destination.close()
        source.close()
    return target
