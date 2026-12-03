from collections.abc import Callable

from buycycle.core.broker.models import Broker, BrokerError
from buycycle.core.notify.models import Notifier, NotifyError
from buycycle.services.messages import compose, won

SAMPLE_STOCK_CODE = "069500"


def check_connections(
    broker: Broker, notifier: Notifier, mode: str, targets: dict[str, int]
) -> tuple[bool, list[str]]:
    code = min(targets) if targets else SAMPLE_STOCK_CODE
    results: list[tuple[bool, str]] = []

    def step(label: str, action: Callable[[], str]) -> None:
        try:
            results.append((True, f"[성공] {label}: {action()}"))
        except (BrokerError, NotifyError) as error:
            results.append((False, f"[실패] {label}: {error}"))

    price = 0

    def quote() -> str:
        nonlocal price
        price = broker.get_price(code)
        return f"{code} 현재가 {won(price)} (접근 토큰 발급·재사용 포함)"

    def holdings() -> str:
        held = broker.get_holdings()
        total = sum(h.value for h in held)
        return f"보유 {len(held)}종목, 평가금액 {won(total)}"

    def cash() -> str:
        return f"주문가능금액 {won(broker.get_orderable_cash(code, price or 1))}"

    def notify() -> str:
        notifier.send(compose(mode, "연결 확인", ["Buycycle 알림 연결 확인 메시지입니다."]))
        return "테스트 알림을 보냈습니다"

    step("시세 조회", quote)
    step("잔고 조회", holdings)
    step("주문가능금액 조회", cash)
    step("알림 전송", notify)
    return all(ok for ok, _ in results), [line for _, line in results]
