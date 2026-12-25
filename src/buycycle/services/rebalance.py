import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime

from buycycle.config import TradingMode
from buycycle.core.broker.models import (
    Balance,
    Broker,
    BrokerError,
    Holding,
    PriceUnavailableError,
)
from buycycle.core.db.repository import OrderRepository
from buycycle.core.rebalance.quantity import (
    WEIGHT_SCALE,
    Position,
    RebalanceMode,
    buys_after_sells,
    rebalance,
)
from buycycle.services.orders import (
    Alerts,
    InsufficientCashError,
    NewOrder,
    OrderService,
    OrderStatus,
    OrderView,
    Side,
    TradeError,
    buyable_quantity,
    ensure_order_window,
    now_kst,
    orders_text,
    submit_order,
    view,
    waits_for_fill,
)

REBALANCE_MODE_LABELS = {
    RebalanceMode.BUY: "매수만",
    RebalanceMode.SELL: "매도만",
    RebalanceMode.BOTH: "매수+매도",
}
FILL_WAIT_SECONDS = 60
MISSED_STREAK_SHOWN = 2
SUGGEST_BOTH_GAP = 500
FILL_CHECK_INTERVAL_SECONDS = 3


@dataclass(frozen=True)
class RebalanceLine:
    stock_code: str
    name: str
    price: int
    held_quantity: int
    sellable_quantity: int
    target_weight: int
    weight_before: int
    sell_quantity: int
    buy_quantity: int
    weight_after: int


@dataclass(frozen=True)
class RebalancePlan:
    mode: RebalanceMode
    amount: int | None
    lines: tuple[RebalanceLine, ...]
    sell_amount: int
    buy_amount: int
    confirmation: str
    cash: int
    total_value: int
    excluded: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class WeightLine:
    stock_code: str
    name: str
    value: int
    weight: int
    target_weight: int


@dataclass(frozen=True)
class RebalanceResult:
    orders: tuple[OrderView, ...]
    note: str


@dataclass(frozen=True)
class PastBuy:
    trade_date: date
    codes: frozenset[str]


class RebalanceService:
    def __init__(
        self,
        broker: Broker,
        orders: OrderRepository,
        mode: TradingMode,
        alerts: Alerts,
        backup: Callable[[datetime], object],
        targets: Callable[[], Mapping[str, int]],
        now: Callable[[], datetime] = now_kst,
        sleep: Callable[[float], None] = time.sleep,
        targeted_since: Callable[[], Mapping[str, date]] = dict,
        names: Callable[[Iterable[str]], Mapping[str, str]] = lambda codes: {},
    ) -> None:
        self._broker = broker
        self._orders = orders
        self.mode = mode
        self._alerts = alerts
        self._backup = backup
        self._targets = targets
        self._targeted_since = targeted_since
        self._names = names
        self._now = now
        self._sleep = sleep
        self._fills = OrderService(broker, orders, mode, alerts, backup, now)

    def plan(self, mode: RebalanceMode, amount: int | None) -> RebalancePlan:
        return self._plan(mode, amount, self._targets())

    def _plan(
        self, mode: RebalanceMode, amount: int | None, all_targets: Mapping[str, int]
    ) -> RebalancePlan:
        balance, holdings, all_positions, excluded = self._positions(all_targets)
        checked = {code for code in all_targets if code not in holdings} | set(excluded)
        while True:
            targets, positions = _without(all_targets, all_positions, excluded)
            try:
                result = rebalance(mode, targets, positions, amount)
            except ValueError as error:
                raise TradeError(f"리밸런싱 계산 실패: {error}") from error
            traded = {c for c, q in [*result.sells.items(), *result.buys.items()] if q}
            unchecked = sorted(traded - checked)
            if not unchecked:
                break
            for code in unchecked:
                checked.add(code)
                reason = self._untradable(code)
                if reason:
                    excluded[code] = reason
        after = {
            code: p.quantity - result.sells.get(code, 0) + result.buys.get(code, 0)
            for code, p in positions.items()
        }
        total_before = sum(p.quantity * p.price for p in positions.values())
        total_after = sum(after[code] * p.price for code, p in positions.items())
        names = self._names(positions)
        lines = tuple(
            RebalanceLine(
                stock_code=code,
                name=names.get(code, code),
                price=p.price,
                held_quantity=p.quantity,
                sellable_quantity=p.sellable,
                target_weight=targets.get(code, 0),
                weight_before=_weight(p.quantity * p.price, total_before),
                sell_quantity=result.sells.get(code, 0),
                buy_quantity=result.buys.get(code, 0),
                weight_after=_weight(after[code] * p.price, total_after),
            )
            for code, p in sorted(positions.items())
        )
        confirmed = result.buys if mode is RebalanceMode.BUY else {}
        return RebalancePlan(
            mode,
            amount,
            lines,
            sum(line.sell_quantity * line.price for line in lines),
            sum(line.buy_quantity * line.price for line in lines),
            ",".join(
                [f"s{code}={qty}" for code, qty in sorted(result.sells.items())]
                + [f"b{code}={qty}" for code, qty in sorted(confirmed.items())]
            )
            or "none",
            balance.cash,
            balance.total_value,
            tuple(sorted(excluded.items())),
        )

    def weights(self, holdings: Sequence[Holding]) -> tuple[WeightLine, ...]:
        targets = self._targets()
        held = {h.stock_code: h for h in holdings}
        total = sum(h.value for h in holdings)
        names = self._names(set(held) | set(targets))
        return tuple(
            WeightLine(
                stock_code=code,
                name=names.get(code, code),
                value=held[code].value if code in held else 0,
                weight=_weight(held[code].value, total) if code in held else 0,
                target_weight=targets.get(code, 0),
            )
            for code in sorted(set(held) | set(targets))
        )

    def notify_plan(
        self,
        mode: RebalanceMode,
        amount: int | None,
        title: str,
        past_buys: Sequence[PastBuy] = (),
    ) -> RebalancePlan:
        plan = self.plan(mode, amount)
        missed = missed_text(plan, past_buys, self._targeted_since())
        text = plan_text(plan, title) + suggestion_text(plan) + missed
        self._alerts.send(text, plan.sell_amount + plan.buy_amount)
        return plan

    def place(
        self,
        mode: RebalanceMode,
        amount: int | None,
        confirmation: str,
        request_key: str,
        before_send: Callable[[], None] = lambda: None,
        title: str | None = None,
    ) -> RebalanceResult:
        done = self._orders.find_by_request_key_prefix(f"{request_key}:")
        if done:
            return RebalanceResult(tuple(view(r) for r in done), "이미 낸 주문입니다")
        now = self._now()
        ensure_order_window(now)
        all_targets = self._targets()
        plan = self._plan(mode, amount, all_targets)
        if not plan.sell_amount and not plan.buy_amount:
            raise TradeError("사거나 팔 종목이 없습니다")
        if plan.confirmation != confirmation:
            raise TradeError(
                "확인한 목록과 지금 잔고로 계산한 목록이 달라 주문하지 않았습니다. "
                f"목록을 다시 확인해 주세요 (확인: {confirmation}, 현재: {plan.confirmation})"
            )
        if mode is RebalanceMode.BUY:
            orderable = self._orderable_cash()
            if plan.buy_amount > orderable:
                raise InsufficientCashError(
                    f"예상 매수 금액 {plan.buy_amount:,}원이 "
                    f"주문가능금액 {orderable:,}원보다 큽니다"
                )
        self._alerts.before_order(
            plan_text(plan, f"{title or f'리밸런싱 {REBALANCE_MODE_LABELS[mode]}'} 직전"),
            plan.sell_amount + plan.buy_amount,
        )
        self._backup(now)
        sells = [
            self._submit(
                request_key,
                Side.SELL,
                line.stock_code,
                line.price,
                line.sell_quantity,
                before_send,
            )
            for line in plan.lines
            if line.sell_quantity
        ]
        if mode is RebalanceMode.SELL:
            return self._finish(sells, "")
        if mode is RebalanceMode.BUY:
            buys = {line.stock_code: (line.price, line.buy_quantity) for line in plan.lines}
            bought, cut = self._buy(request_key, buys, plan, before_send)
            return self._finish(sells + bought, cut)
        retry = "체결을 확인한 뒤 '매수만'으로 판 돈만큼 다시 실행해 주세요"
        try:
            sells = self._wait_for_fills(sells, before_send)
            if any(order.status != OrderStatus.FILLED for order in sells):
                return self._finish(
                    sells,
                    "매도가 모두 체결되지 않아 매수하지 않았습니다. 판 돈은 현금으로 남습니다. "
                    + retry,
                )
            buys = self._buys_after_sells(sells, plan, amount, all_targets)
        except TradeError as error:
            return self._finish(
                sells, f"{error}. 매수하지 않았습니다. 판 돈은 현금으로 남습니다. {retry}"
            )
        if buys:
            try:
                self._alerts.before_order(
                    "리밸런싱 매수 직전 (매도 체결 뒤 다시 계산)\n"
                    + "\n".join(
                        f"{code} {qty}주 시장가, 조회가 {price:,}원"
                        for code, (price, qty) in sorted(buys.items())
                    ),
                    sum(price * qty for price, qty in buys.values()),
                )
            except TradeError as error:
                return self._finish(sells, f"{error}. 판 돈은 현금으로 남습니다")
        bought, cut = self._buy(request_key, buys, plan, before_send)
        return self._finish(sells + bought, cut)

    def top_up(
        self, left: int, request_key: str, before_send: Callable[[], None]
    ) -> RebalanceResult | None:
        amount = min(left, self._orderable_cash())
        if amount <= 0:
            return None
        plan = self.plan(RebalanceMode.BUY, amount)
        if not plan.buy_amount:
            return None
        return self.place(
            RebalanceMode.BUY,
            amount,
            plan.confirmation,
            request_key,
            before_send,
            "남은 돈으로 추가 매수",
        )

    def _buys_after_sells(
        self,
        sells: list[OrderView],
        plan: RebalancePlan,
        amount: int | None,
        all_targets: Mapping[str, int],
    ) -> dict[str, tuple[int, int]]:
        _, _, all_positions, excluded = self._positions(all_targets)
        targets, positions = _without(all_targets, all_positions, dict(plan.excluded) | excluded)
        cash = sum(order.filled_amount for order in sells) + (amount or 0)
        cash = min(cash, self._orderable_cash())
        try:
            quantities = buys_after_sells(targets, positions, cash, {o.stock_code for o in sells})
        except ValueError as error:
            raise TradeError(f"매수 수량 계산 실패: {error}") from error
        return {code: (positions[code].price, qty) for code, qty in quantities.items() if qty}

    def _finish(self, orders: list[OrderView], note: str) -> RebalanceResult:
        self._alerts.after(orders_text("리밸런싱 결과", orders) + (f"\n{note}" if note else ""))
        return RebalanceResult(tuple(orders), note)

    def _buy(
        self,
        request_key: str,
        buys: Mapping[str, tuple[int, int]],
        plan: RebalancePlan,
        before_send: Callable[[], None],
    ) -> tuple[list[OrderView], str]:
        gaps = {line.stock_code: line.weight_before - line.target_weight for line in plan.lines}
        orders: list[OrderView] = []
        cuts: list[str] = []
        for code in sorted(buys, key=lambda c: (gaps.get(c, 0), c)):
            price, planned = buys[code]
            quantity = buyable_quantity(self._broker, code, planned)
            if quantity < planned:
                cuts.append(f"{code} {planned}주 → {quantity}주")
            if quantity:
                orders.append(
                    self._submit(request_key, Side.BUY, code, price, quantity, before_send)
                )
        if not cuts:
            return orders, ""
        return orders, f"주문가능 수량에 맞춰 줄임: {', '.join(cuts)}. 남은 돈은 현금으로 남습니다"

    def _submit(
        self,
        request_key: str,
        side: Side,
        code: str,
        price: int,
        quantity: int,
        before_send: Callable[[], None],
    ) -> OrderView:
        before_send()
        send = self._broker.sell_market if side is Side.SELL else self._broker.buy_market
        order = NewOrder(f"{request_key}:{side.value}:{code}", side, code, None, price, quantity)
        return submit_order(self._orders, self.mode, order, send, self._now)

    def _wait_for_fills(
        self, orders: list[OrderView], still_mine: Callable[[], None]
    ) -> list[OrderView]:
        for _ in range(FILL_WAIT_SECONDS // FILL_CHECK_INTERVAL_SECONDS):
            still_mine()
            orders = [
                self._fills.refresh_fill(o.id) if waits_for_fill(o.status) else o for o in orders
            ]
            if not any(waits_for_fill(o.status) for o in orders):
                break
            self._sleep(FILL_CHECK_INTERVAL_SECONDS)
        return orders

    def _positions(
        self, targets: Mapping[str, int]
    ) -> tuple[Balance, dict[str, Holding], dict[str, Position], dict[str, str]]:
        excluded: dict[str, str] = {}
        try:
            balance = self._broker.get_balance()
            holdings = {h.stock_code: h for h in balance.holdings}
            positions = {
                code: Position(h.quantity, h.price, h.sellable_quantity)
                for code, h in holdings.items()
            }
            for code in targets:
                if code not in positions or positions[code].price <= 0:
                    held = positions.get(code, Position(0, 0, 0))
                    try:
                        price = self._broker.get_price(code)
                    except PriceUnavailableError as error:
                        excluded[code] = str(error)
                        continue
                    positions[code] = Position(held.quantity, price, held.sellable)
        except BrokerError as error:
            raise TradeError(f"잔고·시세 조회 실패: {error}") from error
        return balance, holdings, positions, excluded

    def _untradable(self, code: str) -> str | None:
        try:
            self._broker.get_price(code)
        except PriceUnavailableError as error:
            return str(error)
        except BrokerError as error:
            raise TradeError(f"시세 조회 실패: {error}") from error
        return None

    def _orderable_cash(self) -> int:
        try:
            return self._broker.get_orderable_cash()
        except BrokerError as error:
            raise TradeError(f"주문가능금액 조회 실패: {error}") from error


def _without(
    targets: Mapping[str, int], positions: Mapping[str, Position], excluded: Mapping[str, str]
) -> tuple[dict[str, int], dict[str, Position]]:
    remaining = {code: w for code, w in targets.items() if code not in excluded}
    total = sum(remaining.values())
    if total <= 0:
        raise TradeError(f"사고팔 수 있는 목표 종목이 없습니다: {dict(excluded)}")
    weights = {code: w * WEIGHT_SCALE // total for code, w in remaining.items()}
    weights[max(sorted(remaining), key=remaining.__getitem__)] += WEIGHT_SCALE - sum(
        weights.values()
    )
    kept = {code: p for code, p in positions.items() if code not in excluded}
    return weights, kept


def plan_text(plan: RebalancePlan, title: str) -> str:
    stock_value = sum(line.held_quantity * line.price for line in plan.lines)
    lines = [
        f"{title} ({REBALANCE_MODE_LABELS[plan.mode]})",
        "",
        "💰 계좌",
        f"현금(D+2) {plan.cash:,}원",
        f"주식 평가 {stock_value:,}원 · 총평가 {plan.total_value:,}원",
        "",
        "📊 비중  지금 → 주문 뒤 (목표)",
    ]
    for line in sorted(plan.lines, key=lambda line: -line.weight_before):
        lines.append(
            f"{_label(line)}  {percent(line.weight_before)} → {percent(line.weight_after)} "
            f"({percent(line.target_weight)})"
        )
    lines += [f"⛔ 제외: {code} ({reason})" for code, reason in plan.excluded]
    for side, amount, trades in (
        ("매도", plan.sell_amount, [(line, line.sell_quantity) for line in plan.lines]),
        ("매수", plan.buy_amount, [(line, line.buy_quantity) for line in plan.lines]),
    ):
        if not amount:
            continue
        lines += ["", f"🛒 {side} {amount:,}원"]
        lines += [
            f"{_label(line)}  {qty}주 {qty * line.price:,}원 (현재가 {line.price:,}원)"
            for line, qty in trades
            if qty
        ]
    if not plan.sell_amount and not plan.buy_amount:
        lines += ["", "사거나 팔 종목이 없습니다."]
    if plan.mode is RebalanceMode.BOTH and plan.buy_amount:
        lines.append("매수 수량은 매도 체결 뒤 다시 계산합니다.")
    return "\n".join(lines)


def _both_suggestion(weights: Mapping[str, tuple[int, int]]) -> str | None:
    if not any(weight for weight, _ in weights.values()):
        return None
    far = [
        f"{label} {'+' if weight > target else ''}{percent(weight - target)}p"
        for label, (weight, target) in weights.items()
        if abs(weight - target) >= SUGGEST_BOTH_GAP
    ]
    if not far:
        return None
    return (
        f"목표 비중과 {percent(SUGGEST_BOTH_GAP)}p 이상 차이: {', '.join(far)}. "
        "매수+매도 리밸런싱을 고려해 주세요 "
        "(리밸런싱 화면의 매수+매도 또는 buycycle rebalance --mode both)"
    )


def weights_suggestion(weights: Sequence[WeightLine]) -> str | None:
    return _both_suggestion({_label(w): (w.weight, w.target_weight) for w in weights})


def suggestion_text(plan: RebalancePlan) -> str:
    if plan.mode is not RebalanceMode.BUY or not any(line.held_quantity for line in plan.lines):
        return ""
    after = _both_suggestion(
        {_label(line): (line.weight_after, line.target_weight) for line in plan.lines}
    )
    return f"\n⚖️ {after}" if after else ""


def missed_text(
    plan: RebalancePlan, past_buys: Sequence[PastBuy], targeted_since: Mapping[str, date]
) -> str:
    streaks = []
    for line in plan.lines:
        if line.buy_quantity:
            continue
        since = targeted_since.get(line.stock_code, date.min)
        count = 1
        for past in past_buys:
            if line.stock_code in past.codes or past.trade_date < since:
                break
            count += 1
        if count >= MISSED_STREAK_SHOWN:
            streaks.append(f"{_label(line)} {count}번째")
    return f"\n⏸ 연속 미매수: {', '.join(streaks)}" if streaks else ""


def _label(line: RebalanceLine | WeightLine) -> str:
    return line.stock_code if line.name == line.stock_code else f"{line.name}({line.stock_code})"


def percent(weight: int) -> str:
    return f"{weight / 100:.1f}%"


def _weight(value: int, total: int) -> int:
    return value * WEIGHT_SCALE // total if total else 0
