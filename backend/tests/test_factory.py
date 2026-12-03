from pathlib import Path

import pytest

from buycycle.config import Settings
from buycycle.services.factory import SetupError, create_buy_service


def settings(tmp_path: Path, **overrides: str) -> Settings:
    values: dict[str, object] = {"notifier": "file", **overrides}
    return Settings(
        _env_file=None,
        database_path=tmp_path / "buycycle.db",
        backup_dir=tmp_path / "backup",
        output_dir=tmp_path / "output",
        extra_holidays_file=tmp_path / "none.txt",
        **values,  # type: ignore[arg-type]  # 테스트마다 다른 설정 필드를 넘긴다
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


def test_missing_telegram_settings_explains_what_to_set(tmp_path: Path) -> None:
    with pytest.raises(SetupError, match="TELEGRAM_BOT_TOKEN"):
        create_buy_service(settings(tmp_path, broker="fake", notifier="telegram"))
