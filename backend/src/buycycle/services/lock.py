import os
import time
from pathlib import Path
from types import TracebackType

STALE_AFTER_SECONDS = 3 * 60 * 60


class LockBusyError(Exception):
    pass


class RunLock:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._held = False

    def __enter__(self) -> "RunLock":
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._remove_if_stale()
        try:
            descriptor = os.open(self._path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError as error:
            raise LockBusyError("다른 실행이 진행 중입니다") from error
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            file.write(f"{os.getpid()} {time.time():.0f}\n")
        self._held = True
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self._held:
            self._path.unlink(missing_ok=True)
            self._held = False

    def _remove_if_stale(self) -> None:
        try:
            age = time.time() - self._path.stat().st_mtime
        except FileNotFoundError:
            return
        if age > STALE_AFTER_SECONDS:
            self._path.unlink(missing_ok=True)
