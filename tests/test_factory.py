import sqlite3
from pathlib import Path

import pytest

from buycycle.config import Settings
from buycycle.services.factory import SetupError, create_buy_service


def settings(tmp_path: Path, **overrides: str) -> Settings:
    return Settings(
        _env_file=None,
        database_path=tmp_path / "buycycle.db",
        backup_dir=tmp_path / "backup",
        **overrides,  # type: ignore[arg-type]  # 테스트마다 다른 설정 필드를 넘긴다
    )


def test_live_mode_is_refused(tmp_path: Path) -> None:
    with pytest.raises(SetupError, match="실전"):
        create_buy_service(settings(tmp_path, trading_mode="live", broker="fake"))


def test_missing_paper_keys_explains_what_to_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("buycycle.config.KisPaperKeys.model_config", {"env_file": None})
    for name in ("APP_KEY", "APP_SECRET", "ACCOUNT_NO"):
        monkeypatch.delenv(f"KIS_PAPER_{name}", raising=False)

    with pytest.raises(SetupError, match="KIS_PAPER_APP_KEY"):
        create_buy_service(settings(tmp_path))


def test_fake_broker_runs_without_keys(tmp_path: Path) -> None:
    service = create_buy_service(settings(tmp_path, broker="fake"))

    assert service.quote("069500", 100_000).quantity == 10
    assert (tmp_path / "buycycle.db").exists()


def test_database_from_unknown_version_explains_what_to_do(tmp_path: Path) -> None:
    database = tmp_path / "buycycle.db"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        connection.execute("INSERT INTO alembic_version VALUES ('0004')")
    connection.close()

    with pytest.raises(SetupError, match=r"buycycle\.db는 이 코드가 모르는 DB 버전.*0004"):
        create_buy_service(settings(tmp_path, broker="fake"))
