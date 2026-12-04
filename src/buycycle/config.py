from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

TradingMode = Literal["paper", "live"]
BrokerKind = Literal["kis", "fake"]

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SETTINGS_ENV_FILE = PROJECT_ROOT / "config" / ".env"
PAPER_KEYS_ENV_FILE = PROJECT_ROOT / "config" / ".env.paper"
TARGETS_FILE = PROJECT_ROOT / "config" / "targets.csv"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=SETTINGS_ENV_FILE, env_file_encoding="utf-8", extra="ignore"
    )

    trading_mode: TradingMode = "paper"
    broker: BrokerKind = "kis"
    database_path: Path = PROJECT_ROOT / "data" / "buycycle.db"
    backup_dir: Path = PROJECT_ROOT / "data" / "backup"
    targets_path: Path = TARGETS_FILE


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
