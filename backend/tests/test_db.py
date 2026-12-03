from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import inspect
from sqlalchemy.orm import Session, sessionmaker

from buycycle.core.broker.models import CachedToken
from buycycle.core.db.repository import DbTokenStore


def test_migration_creates_tables(sessions: sessionmaker[Session]) -> None:
    with sessions() as session:
        tables = set(inspect(session.get_bind()).get_table_names())

    assert {"kis_tokens", "buy_orders"} <= tables


def test_upgrade_is_idempotent(database_path: Path) -> None:
    from buycycle.core.db.engine import upgrade_to_head

    upgrade_to_head(database_path)


def test_token_store_round_trip_keeps_time_zone(sessions: sessionmaker[Session]) -> None:
    store = DbTokenStore(sessions)
    expires_at = datetime(2026, 12, 4, 4, 0, tzinfo=UTC)

    store.save("paper", CachedToken("first", expires_at))
    store.save("paper", CachedToken("second", expires_at))

    assert store.load("paper") == CachedToken("second", expires_at)
    assert store.load("live") is None
