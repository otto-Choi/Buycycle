from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from buycycle.core.db.engine import create_session_factory, upgrade_to_head


@pytest.fixture
def database_path(tmp_path: Path) -> Path:
    path = tmp_path / "buycycle.db"
    upgrade_to_head(path)
    return path


@pytest.fixture
def sessions(database_path: Path) -> sessionmaker[Session]:
    return create_session_factory(database_path)
