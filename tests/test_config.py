import pytest

from buycycle.config import Settings


def test_trading_mode_defaults_to_paper(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TRADING_MODE", raising=False)

    assert Settings(_env_file=None).trading_mode == "paper"
