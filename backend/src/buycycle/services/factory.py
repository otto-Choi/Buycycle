import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy.orm import Session, sessionmaker

from buycycle.config import PAPER_KEYS_ENV_FILE, KisPaperKeys, Settings
from buycycle.core.broker.fake import FakeBroker
from buycycle.core.broker.kis import KisAccount, KisPaperClient
from buycycle.core.broker.models import Broker
from buycycle.core.calendar import CalendarError, KrxCalendar, load_extra_closed_days
from buycycle.core.db.engine import create_session_factory, upgrade_to_head
from buycycle.core.db.repository import BuyOrderRepository, DbTokenStore
from buycycle.core.db.runs import RunRepository
from buycycle.core.db.targets import TargetRepository
from buycycle.core.notify.log import FileNotifier
from buycycle.core.notify.models import Notifier
from buycycle.core.notify.telegram import TelegramNotifier
from buycycle.services.backup import backup_database
from buycycle.services.buy import BuyService
from buycycle.services.liquidation import LiquidationService
from buycycle.services.lock import RunLock
from buycycle.services.rebalance import RebalanceService
from buycycle.services.runs import RunPolicy, RunService
from buycycle.services.targets import TargetService
from buycycle.services.trading_hours import KST


class SetupError(Exception):
    pass


@dataclass(frozen=True)
class Components:
    settings: Settings
    sessions: sessionmaker[Session]
    broker: Broker
    calendar: KrxCalendar
    notifier: Notifier

    def backup(self, now: datetime) -> None:
        backup_database(self.settings.database_path, self.settings.backup_dir, now.date())


def _now_kst() -> datetime:
    return datetime.now(KST)


def build_components(settings: Settings | None = None) -> Components:
    settings = settings or Settings()
    if settings.trading_mode != "paper":
        raise SetupError("실전 주문은 아직 지원하지 않습니다. TRADING_MODE=paper로 실행해 주세요")

    notifier = _notifier(settings)
    try:
        calendar = KrxCalendar(load_extra_closed_days(settings.extra_holidays_file))
    except CalendarError as error:
        raise SetupError(str(error)) from error

    upgrade_to_head(settings.database_path)
    sessions = create_session_factory(settings.database_path)

    broker: Broker
    if settings.broker == "fake":
        broker = FakeBroker()
    else:
        broker = KisPaperClient(_load_paper_account(), DbTokenStore(sessions))
    return Components(settings, sessions, broker, calendar, notifier)


def create_buy_service(settings: Settings | None = None) -> BuyService:
    parts = build_components(settings)
    return BuyService(
        parts.broker,
        BuyOrderRepository(parts.sessions),
        parts.settings.trading_mode,
        parts.backup,
        parts.calendar,
        parts.notifier,
    )


def create_run_service(parts: Components | None = None) -> RunService:
    parts = parts or build_components()
    settings = parts.settings
    policy = RunPolicy(
        monthly_amount=settings.monthly_amount,
        max_single_run_amount=settings.max_single_run_amount,
        pre_order_wait=timedelta(minutes=settings.pre_order_wait_minutes),
        fill_check_interval=timedelta(seconds=settings.fill_check_interval_seconds),
        fill_timeout=timedelta(minutes=settings.fill_timeout_minutes),
        max_reorders=settings.max_reorders,
    )
    return RunService(
        broker=parts.broker,
        runs=RunRepository(parts.sessions),
        targets=TargetRepository(parts.sessions),
        calendar=parts.calendar,
        notifier=parts.notifier,
        mode=settings.trading_mode,
        policy=policy,
        backup=parts.backup,
        summary_dir=settings.output_dir / "runs",
        sleep=time.sleep,
    )


def create_target_service(parts: Components | None = None) -> TargetService:
    parts = parts or build_components()
    return TargetService(TargetRepository(parts.sessions), parts.settings.targets_csv)


@dataclass(frozen=True)
class AppServices:
    mode: str
    buy: BuyService
    runs: RunService
    targets: TargetService
    background_log: Path


def create_app_services(settings: Settings | None = None) -> AppServices:
    parts = build_components(settings)
    return AppServices(
        mode=parts.settings.trading_mode,
        buy=BuyService(
            parts.broker,
            BuyOrderRepository(parts.sessions),
            parts.settings.trading_mode,
            parts.backup,
            parts.calendar,
            parts.notifier,
        ),
        runs=create_run_service(parts),
        targets=create_target_service(parts),
        background_log=parts.settings.output_dir / "background-run.log",
    )


def create_liquidation_service(parts: Components) -> LiquidationService:
    return LiquidationService(
        parts.broker,
        parts.notifier,
        parts.calendar,
        parts.settings.trading_mode,
        parts.backup,
        _now_kst,
    )


def create_rebalance_service(parts: Components) -> RebalanceService:
    return RebalanceService(
        broker=parts.broker,
        runs=RunRepository(parts.sessions),
        run_service=create_run_service(parts),
        calendar=parts.calendar,
        notifier=parts.notifier,
        mode=parts.settings.trading_mode,
        backup=parts.backup,
        now=_now_kst,
        sleep=time.sleep,
    )


def run_lock(parts: Components) -> RunLock:
    return RunLock(parts.settings.database_path.parent / "run.lock")


def _notifier(settings: Settings) -> Notifier:
    if settings.notifier == "file":
        return FileNotifier(settings.output_dir / "notifications.log", _now_kst)
    if settings.telegram_bot_token is None or not settings.telegram_chat_id:
        raise SetupError(
            "텔레그램 설정이 없습니다. .env에 TELEGRAM_BOT_TOKEN과 TELEGRAM_CHAT_ID를 적어 주세요. "
            "텔레그램 없이 확인하려면 .env에 NOTIFIER=file을 적으면 알림이 "
            "output/notifications.log에 기록됩니다"
        )
    return TelegramNotifier(
        settings.telegram_bot_token.get_secret_value(), settings.telegram_chat_id
    )


def _load_paper_account() -> KisAccount:
    try:
        keys = KisPaperKeys()
    except ValidationError as error:
        missing = ", ".join(f"KIS_PAPER_{str(e['loc'][0]).upper()}" for e in error.errors())
        raise SetupError(
            f"모의투자 키가 없습니다. {PAPER_KEYS_ENV_FILE}에 {missing}를 적어 주세요. "
            "키 없이 화면만 확인하려면 .env에 BROKER=fake를 적어 주세요"
        ) from error
    return KisAccount(
        app_key=keys.app_key.get_secret_value(),
        app_secret=keys.app_secret.get_secret_value(),
        account_no=keys.account_no,
        account_product_code=keys.account_product_code,
    )
