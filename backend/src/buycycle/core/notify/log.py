from collections.abc import Callable
from datetime import datetime
from pathlib import Path


class FileNotifier:
    def __init__(self, path: Path, now: Callable[[], datetime]) -> None:
        self._path = path
        self._now = now

    def send(self, text: str) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("a", encoding="utf-8") as file:
            file.write(f"--- {self._now().isoformat(timespec='seconds')}\n{text}\n")
