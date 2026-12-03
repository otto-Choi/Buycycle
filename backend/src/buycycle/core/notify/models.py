from typing import Protocol


class Notifier(Protocol):
    def send(self, text: str) -> None: ...


class NotifyError(Exception):
    pass
