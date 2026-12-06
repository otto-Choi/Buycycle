import pytest

from buycycle.config import Settings


def test_trading_mode_defaults_to_paper(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TRADING_MODE", raising=False)

    assert Settings(_env_file=None).trading_mode == "paper"


def test_live_mode_keeps_its_own_database_and_backups(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_PATH", raising=False)
    monkeypatch.delenv("BACKUP_DIR", raising=False)
    paper = Settings(_env_file=None, trading_mode="paper")
    live = Settings(_env_file=None, trading_mode="live")

    assert (live.database_path.name, live.backup_dir.name) == ("buycycle-live.db", "backup-live")
    assert live.database_path != paper.database_path
    assert live.live_orders is False
