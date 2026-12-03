from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

TradingMode = Literal["paper", "live"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    trading_mode: TradingMode = "paper"
