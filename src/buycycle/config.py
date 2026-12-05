from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

TradingMode = Literal["paper", "live"]
BrokerKind = Literal["kis", "fake"]
NotifierKind = Literal["telegram", "file"]

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SETTINGS_ENV_FILE = PROJECT_ROOT / "config" / ".env"
PAPER_KEYS_ENV_FILE = PROJECT_ROOT / "config" / ".env.paper"
TARGETS_FILE = PROJECT_ROOT / "config" / "targets.csv"
HOLIDAYS_FILE = PROJECT_ROOT / "config" / "market-holidays.txt"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=SETTINGS_ENV_FILE, env_file_encoding="utf-8", extra="ignore"
    )

    trading_mode: TradingMode = "paper"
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
