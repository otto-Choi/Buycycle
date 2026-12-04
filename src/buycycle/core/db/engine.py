from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.util.exc import CommandError
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


class UnknownDatabaseVersionError(Exception):
    pass


def sqlite_url(database_path: Path) -> str:
    return f"sqlite:///{database_path.resolve().as_posix()}"


def upgrade_to_head(database_path: Path) -> None:
    database_path.parent.mkdir(parents=True, exist_ok=True)
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.set_main_option("sqlalchemy.url", sqlite_url(database_path))
    try:
        command.upgrade(config, "head")
    except CommandError as error:
        raise UnknownDatabaseVersionError(str(error)) from error


def create_session_factory(database_path: Path) -> sessionmaker[Session]:
    engine: Engine = create_engine(sqlite_url(database_path))
    return sessionmaker(engine, expire_on_commit=False)
