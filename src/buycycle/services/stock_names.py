from collections.abc import Iterable

from buycycle.core.broker.models import Broker, BrokerError
from buycycle.core.db.repository import AccountSnapshotRepository


class StockNameService:
    def __init__(self, broker: Broker, snapshots: AccountSnapshotRepository) -> None:
        self._broker = broker
        self._snapshots = snapshots
        self._listed: dict[str, str] | None = None

    def names(self, codes: Iterable[str]) -> dict[str, str]:
        wanted = sorted(set(codes))
        known = self._snapshots.names()
        if any(code not in known for code in wanted):
            known = {**self._listed_names(), **known}
        return {code: known.get(code, code) for code in wanted}

    def _listed_names(self) -> dict[str, str]:
        if self._listed is None:
            try:
                self._listed = self._broker.stock_names()
            except BrokerError:
                return {}
        return self._listed
