from datetime import datetime

import pytest

from buycycle.config import TradingMode
from buycycle.core.broker.fake import FakeBroker
from buycycle.core.calendar import KrxCalendar
from buycycle.core.notify.models import NotifyError
from buycycle.services.liquidation import LiquidationError, LiquidationService
from buycycle.services.trading_hours import KST

OPEN = datetime(2026, 12, 4, 10, 0, tzinfo=KST)


class Notifier:
    def __init__(self, fail: bool = False) -> None:
        self.messages: list[str] = []
        self.fail = fail

    def send(self, text: str) -> None:
        if self.fail:
            raise NotifyError("x")
        self.messages.append(text)


def service(
    broker: FakeBroker, notifier: Notifier, mode: TradingMode = "paper", now: datetime = OPEN
) -> LiquidationService:
    return LiquidationService(
        broker,
        notifier,
        KrxCalendar(),
        mode,
        lambda moment: None,
        lambda: now,
    )


def broker() -> FakeBroker:
    return FakeBroker(
        prices={"069500": 30_000, "360750": 20_000}, holdings={"069500": 3, "360750": 2}
    )


def test_preview_lists_holdings_without_ordering() -> None:
    fake = broker()

    lines = service(fake, Notifier()).preview()

    assert [(line.stock_code, line.quantity) for line in lines] == [("069500", 3), ("360750", 2)]
    assert fake.sells == []


def test_sell_all_after_confirmation() -> None:
    fake = broker()
    notifier = Notifier()

    results = service(fake, notifier).sell_all({"069500": 3, "360750": 2})

    assert all(result.order_no for result in results)
    assert fake.sells == [("069500", 3), ("360750", 2)]
    assert notifier.messages[0].startswith("[모의투자] 곧 전량 매도합니다")


def test_changed_holdings_block_sell() -> None:
    fake = broker()

    with pytest.raises(LiquidationError, match="바뀌어"):
        service(fake, Notifier()).sell_all({"069500": 3})

    assert fake.sells == []


@pytest.mark.parametrize(
    ("mode", "now", "fail", "message"),
    [
        ("live", OPEN, False, "모의투자"),
        ("paper", datetime(2026, 12, 4, 16, 0, tzinfo=KST), False, "9시 30분"),
        ("paper", OPEN, True, "알림"),
    ],
)
def test_sell_all_refusals(mode: TradingMode, now: datetime, fail: bool, message: str) -> None:
    fake = broker()

    with pytest.raises(LiquidationError, match=message):
        service(fake, Notifier(fail), mode, now).sell_all({"069500": 3, "360750": 2})

    assert fake.sells == []
