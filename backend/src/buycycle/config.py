from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

TradingMode = Literal["paper", "live"]
BrokerKind = Literal["kis", "fake"]
NotifierKind = Literal["telegram", "file"]

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SETTINGS_ENV_FILE = PROJECT_ROOT / ".env"
PAPER_KEYS_ENV_FILE = PROJECT_ROOT / ".env.paper"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=SETTINGS_ENV_FILE, env_file_encoding="utf-8", extra="ignore"
    )

    trading_mode: TradingMode = "paper"
    broker: BrokerKind = "kis"
    notifier: NotifierKind = "telegram"
    telegram_bot_token: SecretStr | None = None
    telegram_chat_id: str | None = None

    monthly_amount: int = Field(default=1_500_000, gt=0)
    max_single_run_amount: int = Field(default=5_000_000, gt=0)
    pre_order_wait_minutes: int = Field(default=10, ge=0)
    fill_check_interval_seconds: int = Field(default=30, gt=0)
    fill_timeout_minutes: int = Field(default=5, gt=0)
    max_reorders: int = Field(default=2, ge=0)

    database_path: Path = PROJECT_ROOT / "data" / "buycycle.db"
    backup_dir: Path = PROJECT_ROOT / "data" / "backup"
    output_dir: Path = PROJECT_ROOT / "output"
    targets_csv: Path = PROJECT_ROOT / "input" / "targets.csv"
    extra_holidays_file: Path = PROJECT_ROOT / "input" / "market-holidays.txt"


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
