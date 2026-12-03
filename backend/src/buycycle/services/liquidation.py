import contextlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from buycycle.config import TradingMode
from buycycle.core.broker.models import Broker, BrokerError
from buycycle.core.calendar import MarketCalendar
from buycycle.core.notify.models import Notifier, NotifyError
from buycycle.services.messages import compose, won
from buycycle.services.trading_hours import is_order_window


class LiquidationError(Exception):
    pass


@dataclass(frozen=True)
class SellLine:
    stock_code: str
    quantity: int
    value: int
    order_no: str | None = None
    error: str | None = None


class LiquidationService:
    def __init__(
        self,
        broker: Broker,
        notifier: Notifier,
        calendar: MarketCalendar,
        mode: TradingMode,
        backup: Callable[[datetime], object],
        now: Callable[[], datetime],
    ) -> None:
        self._broker = broker
        self._notifier = notifier
        self._calendar = calendar
        self._mode = mode
        self._backup = backup
        self._now = now

    def preview(self) -> list[SellLine]:
        self._require_paper()
        try:
            holdings = self._broker.get_holdings()
        except BrokerError as error:
            raise LiquidationError(f"잔고 조회 실패: {error}") from error
        return [
            SellLine(h.stock_code, h.sellable_quantity, h.value)
            for h in holdings
            if h.sellable_quantity > 0
        ]

    def sell_all(self, expected: dict[str, int]) -> list[SellLine]:
        self._require_paper()
        now = self._now()
        if not is_order_window(now, self._calendar):
            raise LiquidationError("매도는 영업일 9시 30분부터 15시까지만 낼 수 있습니다")
        lines = self.preview()
        current = {line.stock_code: line.quantity for line in lines}
        if current != expected:
            raise LiquidationError(
                "확인하신 뒤 보유 수량이 바뀌어 매도하지 않았습니다. 목록을 다시 확인해 주세요"
            )
        if not lines:
            return []
        body = [f"- {line.stock_code} {line.quantity}주 (평가 {won(line.value)})" for line in lines]
        try:
            self._notifier.send(compose(self._mode, "곧 전량 매도합니다", [*body, "시장가 매도"]))
        except NotifyError as error:
            raise LiquidationError(f"알림을 보내지 못해 매도하지 않았습니다: {error}") from error
        self._backup(now)
        results = []
        for line in lines:
            try:
                ack = self._broker.sell_market(line.stock_code, line.quantity)
            except BrokerError as error:
                results.append(
                    SellLine(line.stock_code, line.quantity, line.value, error=str(error))
                )
            else:
                results.append(
                    SellLine(line.stock_code, line.quantity, line.value, order_no=ack.order_no)
                )
        summary = [
            f"- {r.stock_code} {r.quantity}주: "
            + (f"접수 (주문번호 {r.order_no})" if r.order_no else f"실패 ({r.error})")
            for r in results
        ]
        with contextlib.suppress(NotifyError):
            self._notifier.send(compose(self._mode, "전량 매도 주문 결과", summary))
        return results

    def wait_until_sold(
        self, codes: set[str], sleep: Callable[[float], None], attempts: int, interval: float
    ) -> bool:
        for _ in range(attempts):
            try:
                remaining = {h.stock_code for h in self._broker.get_holdings() if h.quantity > 0}
            except BrokerError:
                remaining = codes
            if not remaining & codes:
                return True
            sleep(interval)
        return False

    def orderable_cash(self, stock_code: str) -> int:
        try:
            price = self._broker.get_price(stock_code)
            return self._broker.get_orderable_cash(stock_code, price)
        except BrokerError as error:
            raise LiquidationError(f"주문가능금액 조회 실패: {error}") from error

    def notify(self, title: str, lines: list[str]) -> None:
        with contextlib.suppress(NotifyError):
            self._notifier.send(compose(self._mode, title, lines))

    def _require_paper(self) -> None:
        if self._mode != "paper":
            raise LiquidationError("전량 매도는 모의투자에서만 쓸 수 있습니다")
