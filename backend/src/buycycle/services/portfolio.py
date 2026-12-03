from collections.abc import Mapping
from dataclasses import dataclass

from buycycle.core.broker.models import Broker, Holding, PriceUnavailableError
from buycycle.core.rebalance.plan import Plan, build_plan


@dataclass(frozen=True)
class Snapshot:
    targets: dict[str, int]
    holdings: dict[str, int]
    prices: dict[str, int]
    excluded: dict[str, str]
    off_target: tuple[Holding, ...]

    def plan(self, cash: int) -> Plan:
        return build_plan(self.targets, self.holdings, self.prices, cash)


def take_snapshot(broker: Broker, targets: Mapping[str, int]) -> Snapshot:
    held = broker.get_holdings()
    holdings = {h.stock_code: h.value for h in held if h.stock_code in targets}
    off_target = tuple(h for h in held if h.stock_code not in targets)
    prices: dict[str, int] = {}
    excluded: dict[str, str] = {}
    for code in sorted(targets):
        if targets[code] == 0:
            continue
        try:
            prices[code] = broker.get_price(code)
        except PriceUnavailableError as error:
            excluded[code] = str(error)
    return Snapshot(dict(targets), holdings, prices, excluded, off_target)
