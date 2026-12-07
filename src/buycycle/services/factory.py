from dataclasses import dataclass
from datetime import datetime

from pydantic import ValidationError

from buycycle.config import (
    LIVE_KEYS_ENV_FILE,
    PAPER_KEYS_ENV_FILE,
    SETTINGS_ENV_FILE,
    KisLiveKeys,
    KisPaperKeys,
    Settings,
)
from buycycle.core.broker.fake import FakeBroker
from buycycle.core.broker.kis import LIVE, PAPER, KisAccount, KisClient
from buycycle.core.broker.models import Broker
from buycycle.core.db.engine import (
    UnknownDatabaseVersionError,
    create_session_factory,
    upgrade_to_head,
)
from buycycle.core.db.repository import (
    AccountSnapshotRepository,
    CarryRepository,
    DbTokenStore,
    OrderRepository,
    ReservationRepository,
    RunnerSwitchRepository,
    TargetRepository,
)
from buycycle.core.notify import FileNotifier, Notifier, TelegramInbox, TelegramNotifier
from buycycle.services.account import AccountService
from buycycle.services.backup import backup_database
from buycycle.services.buy import BuyService
from buycycle.services.orders import Alerts, OrderService
from buycycle.services.performance import PerformanceService
from buycycle.services.rebalance import RebalanceService
from buycycle.services.reservations import ReservationService
from buycycle.services.sell import SellService
from buycycle.services.stock_names import StockNameService
from buycycle.services.targets import TargetService
from buycycle.services.trading_hours import KST, following_trading_day, trading_day


class SetupError(Exception):
    pass


@dataclass(frozen=True)
class Services:
    mode: str
    account: AccountService
    buy: BuyService
    sell: SellService
    rebalance: RebalanceService
    reservations: ReservationService
    orders: OrderService
    alerts: Alerts
    performance: PerformanceService
    targets: TargetService
    stock_names: StockNameService


def create_services(settings: Settings | None = None) -> Services:
    settings = settings or Settings()
    live = settings.trading_mode == "live"
    if live and settings.broker == "fake":
        raise SetupError(
            "가짜 증권사(BROKER=fake)는 모의투자에서만 씁니다. TRADING_MODE=paper로 실행해 주세요"
        )
    orders_enabled = not live or settings.live_orders

    try:
        upgrade_to_head(settings.database_path)
    except UnknownDatabaseVersionError as error:
        raise SetupError(
            f"{settings.database_path}는 이 코드가 모르는 DB 버전입니다 ({error}). "
            "다른 경로에 새 DB를 만들지 말고, 이 파일을 지우거나 옮길지 사용자에게 확인한 뒤 "
            "같은 경로에서 다시 실행해 새로 만드세요"
        ) from error
    sessions = create_session_factory(settings.database_path)

    broker: Broker
    if settings.broker == "fake":
        broker = FakeBroker(
            holdings=dict(settings.fake_holdings), today=lambda: datetime.now(KST).date()
        )
    elif live:
        broker = KisClient(
            _load_live_account(),
            DbTokenStore(sessions),
            environment=LIVE,
            orders_enabled=orders_enabled,
        )
    else:
        broker = KisClient(_load_paper_account(), DbTokenStore(sessions), environment=PAPER)

    def backup(now: datetime) -> None:
        backup_database(settings.database_path, settings.backup_dir, now.date())

    orders = OrderRepository(sessions)
    mode = settings.trading_mode
    alerts = Alerts(_notifier(settings), mode, settings.max_single_run_amount, orders_enabled)
    targets = TargetService(TargetRepository(sessions), settings.targets_path)
    snapshots = AccountSnapshotRepository(sessions)
    stock_names = StockNameService(broker, snapshots)
    rebalance = RebalanceService(
        broker,
        orders,
        mode,
        alerts,
        backup,
        targets.current,
        targeted_since=targets.targeted_since,
        names=stock_names.names,
    )
    order_service = OrderService(broker, orders, mode, alerts, backup)
    return Services(
        mode=mode,
        account=AccountService(broker, snapshots),
        buy=BuyService(broker, orders, mode, alerts, backup),
        sell=SellService(broker, orders, mode, alerts, backup),
        rebalance=rebalance,
        reservations=ReservationService(
            rebalance,
            order_service,
            ReservationRepository(sessions),
            CarryRepository(sessions),
            RunnerSwitchRepository(sessions, default=mode == "paper"),
            alerts,
            trading_day,
            following_trading_day,
            monthly_amount=settings.monthly_amount,
            inbox=_inbox(settings),
        ),
        orders=order_service,
        alerts=alerts,
        performance=PerformanceService(broker, orders, lambda: datetime.now(KST).date()),
        targets=targets,
        stock_names=stock_names,
    )


def _notifier(settings: Settings) -> Notifier:
    if settings.notifier == "file":
        return FileNotifier(settings.notifications_path)
    if settings.telegram_bot_token is None or not settings.telegram_chat_id:
        raise SetupError(
            f"텔레그램 키가 없습니다. {SETTINGS_ENV_FILE}에 TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID를 "
            "적어 주세요. 텔레그램 없이 쓰려면 NOTIFIER=file을 적어 주세요"
        )
    return TelegramNotifier(
        settings.telegram_bot_token.get_secret_value(), settings.telegram_chat_id
    )


def _inbox(settings: Settings) -> TelegramInbox | None:
    if settings.notifier == "file" or settings.telegram_bot_token is None:
        return None
    return TelegramInbox(
        settings.telegram_bot_token.get_secret_value(), settings.telegram_chat_id or ""
    )


def _load_paper_account() -> KisAccount:
    try:
        keys = KisPaperKeys()
    except ValidationError as error:
        missing = ", ".join(f"KIS_PAPER_{str(e['loc'][0]).upper()}" for e in error.errors())
        raise SetupError(
            f"모의투자 키가 없습니다. {PAPER_KEYS_ENV_FILE}에 {missing}를 적어 주세요. "
            f"키 없이 화면만 확인하려면 {SETTINGS_ENV_FILE}에 BROKER=fake를 적어 주세요"
        ) from error
    return _account(keys)


def _load_live_account() -> KisAccount:
    try:
        keys = KisLiveKeys()
    except ValidationError as error:
        missing = ", ".join(f"KIS_LIVE_{str(e['loc'][0]).upper()}" for e in error.errors())
        raise SetupError(
            f"실전투자 키가 없습니다. {LIVE_KEYS_ENV_FILE}에 {missing}를 적어 주세요. "
            f"모의투자로 돌아가려면 {SETTINGS_ENV_FILE}에서 TRADING_MODE=live를 지우세요"
        ) from error
    return _account(keys)


def _account(keys: KisPaperKeys | KisLiveKeys) -> KisAccount:
    return KisAccount(
        app_key=keys.app_key.get_secret_value(),
        app_secret=keys.app_secret.get_secret_value(),
        account_no=keys.account_no,
        account_product_code=keys.account_product_code,
    )
