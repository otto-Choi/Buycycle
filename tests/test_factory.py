import sqlite3
from pathlib import Path

import pytest

from buycycle.config import BrokerKind, Settings, TradingMode
from buycycle.services.factory import SetupError, create_services


def settings(
    tmp_path: Path, trading_mode: TradingMode = "paper", broker: BrokerKind = "kis"
) -> Settings:
    return Settings(
        _env_file=None,
        database_path=tmp_path / "buycycle.db",
        backup_dir=tmp_path / "backup",
        trading_mode=trading_mode,
        broker=broker,
    )


def test_live_mode_refuses_the_fake_broker(tmp_path: Path) -> None:
    with pytest.raises(SetupError, match="모의투자에서만"):
        create_services(settings(tmp_path, trading_mode="live", broker="fake"))


def live_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("buycycle.config.KisLiveKeys.model_config", {"env_prefix": "KIS_LIVE_"})
    for name, value in (("APP_KEY", "k"), ("APP_SECRET", "s"), ("ACCOUNT_NO", "12345678")):
        monkeypatch.setenv(f"KIS_LIVE_{name}", value)


def test_live_mode_queries_only_until_live_orders_is_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    live_keys(monkeypatch)
    query_only = create_services(settings(tmp_path, trading_mode="live"))
    ordering = create_services(
        settings(tmp_path, trading_mode="live").model_copy(update={"live_orders": True})
    )

    assert (query_only.mode, query_only.alerts.orders_enabled) == ("live", False)
    assert ordering.alerts.orders_enabled is True


def test_missing_live_keys_explains_what_to_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("buycycle.config.KisLiveKeys.model_config", {"env_file": None})
    for name in ("APP_KEY", "APP_SECRET", "ACCOUNT_NO"):
        monkeypatch.delenv(f"KIS_LIVE_{name}", raising=False)

    with pytest.raises(SetupError, match="KIS_LIVE_APP_KEY"):
        create_services(settings(tmp_path, trading_mode="live"))


def test_missing_paper_keys_explains_what_to_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("buycycle.config.KisPaperKeys.model_config", {"env_file": None})
    for name in ("APP_KEY", "APP_SECRET", "ACCOUNT_NO"):
        monkeypatch.delenv(f"KIS_PAPER_{name}", raising=False)

    with pytest.raises(SetupError, match="KIS_PAPER_APP_KEY"):
        create_services(settings(tmp_path))


def test_fake_broker_runs_without_keys(tmp_path: Path) -> None:
    services = create_services(settings(tmp_path, broker="fake"))

    assert services.buy.quote("069500", 100_000).quantity == 10
    assert (tmp_path / "buycycle.db").exists()


def test_database_from_unknown_version_explains_what_to_do(tmp_path: Path) -> None:
    database = tmp_path / "buycycle.db"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        connection.execute("INSERT INTO alembic_version VALUES ('9999')")
    connection.close()

    with pytest.raises(SetupError, match=r"buycycle\.db는 이 코드가 모르는 DB 버전.*9999"):
        create_services(settings(tmp_path, broker="fake"))


def test_runner_starts_on_in_paper_and_off_in_live(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    live_keys(monkeypatch)
    paper = create_services(settings(tmp_path, broker="fake")).reservations
    live = create_services(settings(tmp_path, trading_mode="live")).reservations

    assert (paper.runner_enabled(), live.runner_enabled()) == (True, False)
    live.set_runner(True)
    assert (paper.runner_enabled(), live.runner_enabled()) == (True, True)
