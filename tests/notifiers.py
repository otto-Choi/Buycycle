from buycycle.services.orders import Alerts


class ListNotifier:
    def __init__(self) -> None:
        self.sent: list[str] = []

    def send(self, text: str) -> None:
        self.sent.append(text)


def list_alerts() -> tuple[Alerts, ListNotifier]:
    notifier = ListNotifier()
    return Alerts(notifier, "paper", 5_000_000), notifier
