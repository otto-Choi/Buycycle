from pathlib import Path
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

TradingMode = Literal["paper", "live"]
BrokerKind = Literal["kis", "fake"]
NotifierKind = Literal["telegram", "file"]

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SETTINGS_ENV_FILE = PROJECT_ROOT / "config" / ".env"
PAPER_KEYS_ENV_FILE = PROJECT_ROOT / "config" / ".env.paper"
LIVE_KEYS_ENV_FILE = PROJECT_ROOT / "config" / ".env.live"
LIVE_DATABASE_FILE = PROJECT_ROOT / "data" / "buycycle-live.db"
LIVE_BACKUP_DIR = PROJECT_ROOT / "data" / "backup-live"
TARGETS_FILE = PROJECT_ROOT / "config" / "targets.csv"
HOLIDAYS_FILE = PROJECT_ROOT / "config" / "market-holidays.txt"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=SETTINGS_ENV_FILE, env_file_encoding="utf-8", extra="ignore"
    )

    trading_mode: TradingMode = "paper"
    live_orders: bool = False
    broker: BrokerKind = "kis"
    notifier: NotifierKind = "telegram"
    telegram_bot_token: SecretStr | None = None
    telegram_chat_id: str | None = None
    notifications_path: Path = PROJECT_ROOT / "data" / "logs" / "notifications.log"
    monthly_amount: int = Field(default=1_500_000, ge=0)
    max_single_run_amount: int = Field(default=5_000_000, gt=0)
    log_path: Path = PROJECT_ROOT / "data" / "logs" / "buycycle.log"
    database_path: Path = PROJECT_ROOT / "data" / "buycycle.db"
    backup_dir: Path = PROJECT_ROOT / "data" / "backup"
    targets_path: Path = TARGETS_FILE
    fake_holdings: dict[str, int] = {}

    @model_validator(mode="after")
    def _live_has_its_own_files(self) -> Self:
        if self.trading_mode == "live":
            if "database_path" not in self.model_fields_set:
                self.database_path = LIVE_DATABASE_FILE
            if "backup_dir" not in self.model_fields_set:
                self.backup_dir = LIVE_BACKUP_DIR
        return self


class KisPaperKeys(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="KIS_PAPER_",
        env_file=PAPER_KEYS_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_key: SecretStr
    app_secret: SecretStr
    account_no: str
    account_product_code: str = "01"


class KisLiveKeys(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="KIS_LIVE_",
        env_file=LIVE_KEYS_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_key: SecretStr
    app_secret: SecretStr
    account_no: str
    account_product_code: str = "01"
