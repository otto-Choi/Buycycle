from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from buycycle.core.db.engine import create_session_factory, upgrade_to_head


@pytest.fixture(autouse=True)
def notifications_to_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "notifications.log"
    monkeypatch.setenv("NOTIFIER", "file")
    monkeypatch.setenv("NOTIFICATIONS_PATH", str(path))
    monkeypatch.setenv("LOG_PATH", str(tmp_path / "buycycle.log"))
    return path


@pytest.fixture
def database_path(tmp_path: Path) -> Path:
    path = tmp_path / "buycycle.db"
    upgrade_to_head(path)
    return path


@pytest.fixture
def sessions(database_path: Path) -> sessionmaker[Session]:
    return create_session_factory(database_path)
