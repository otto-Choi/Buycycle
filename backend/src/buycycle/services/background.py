import subprocess
import sys
from pathlib import Path


def start_background_run(log_path: Path) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    with log_path.open("a", encoding="utf-8") as log:
        subprocess.Popen(
            [sys.executable, "-m", "buycycle.jobs.cli", "run"],
            stdout=log,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            creationflags=flags,
            start_new_session=sys.platform != "win32",
        )
