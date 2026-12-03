import pytest
from pydantic import ValidationError

from buycycle.config import Settings


def test_trading_mode_defaults_to_paper(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TRADING_MODE", raising=False)

    assert Settings().trading_mode == "paper"


def test_trading_mode_rejects_unknown_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRADING_MODE", "real")

    with pytest.raises(ValidationError):
        Settings()
