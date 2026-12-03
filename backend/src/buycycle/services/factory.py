from datetime import datetime

from pydantic import ValidationError

from buycycle.config import PAPER_KEYS_ENV_FILE, KisPaperKeys, Settings
from buycycle.core.broker.fake import FakeBroker
from buycycle.core.broker.kis import KisAccount, KisPaperClient
from buycycle.core.broker.models import Broker
from buycycle.core.db.engine import create_session_factory, upgrade_to_head
from buycycle.core.db.repository import BuyOrderRepository, DbTokenStore
from buycycle.services.backup import backup_database
from buycycle.services.buy import BuyService


class SetupError(Exception):
    pass


def create_buy_service(settings: Settings | None = None) -> BuyService:
    settings = settings or Settings()
    if settings.trading_mode != "paper":
        raise SetupError("실전 주문은 아직 지원하지 않습니다. TRADING_MODE=paper로 실행해 주세요")

    upgrade_to_head(settings.database_path)
    sessions = create_session_factory(settings.database_path)

    broker: Broker
    if settings.broker == "fake":
        broker = FakeBroker()
    else:
        broker = KisPaperClient(_load_paper_account(), DbTokenStore(sessions))

    def backup(now: datetime) -> None:
        backup_database(settings.database_path, settings.backup_dir, now.date())

    return BuyService(broker, BuyOrderRepository(sessions), settings.trading_mode, backup)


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
