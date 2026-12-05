from datetime import date, datetime
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from buycycle.core.broker.fake import FakeBroker
from buycycle.core.db.models import TargetSetRow
from buycycle.core.db.repository import OrderRepository, TargetRepository
from buycycle.core.rebalance.quantity import RebalanceMode
from buycycle.services.orders import TradeError
from buycycle.services.rebalance import RebalanceService
from buycycle.services.targets import TargetService, TargetWeight
from buycycle.services.trading_hours import KST
from notifiers import list_alerts

MARKET_OPEN = datetime(2026, 12, 4, 10, 0, tzinfo=KST)
CSV_TARGETS = [TargetWeight("069500", 6000), TargetWeight("360750", 4000)]


@pytest.fixture
def csv_path(tmp_path: Path) -> Path:
    path = tmp_path / "targets.csv"
    path.write_text("﻿종목코드,비중\n360750,4000\n069500,6000\n", encoding="utf-8")
    return path


def make_targets(sessions: sessionmaker[Session], csv_path: Path) -> TargetService:
    return TargetService(TargetRepository(sessions), csv_path, now=lambda: MARKET_OPEN)


def test_first_read_imports_the_csv_then_the_db_is_the_source(
    sessions: sessionmaker[Session], csv_path: Path
) -> None:
    assert make_targets(sessions, csv_path).weights() == CSV_TARGETS

    csv_path.write_text("종목코드,비중\n411060,10000\n", encoding="utf-8")
    assert make_targets(sessions, csv_path).weights() == CSV_TARGETS
    csv_path.unlink()
    assert make_targets(sessions, csv_path).weights() == CSV_TARGETS


def test_replace_saves_a_new_set_and_keeps_the_old_one(
    sessions: sessionmaker[Session], csv_path: Path
) -> None:
    targets = make_targets(sessions, csv_path)
    targets.current()

    saved = targets.replace(
        [TargetWeight("360750", 2500), TargetWeight("069500", 3000), TargetWeight("411060", 4500)]
    )

    expected = [
        TargetWeight("069500", 3000),
        TargetWeight("360750", 2500),
        TargetWeight("411060", 4500),
    ]
    assert saved == expected
    assert make_targets(sessions, csv_path).weights() == expected
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(TargetSetRow)) == 2


@pytest.mark.parametrize(
    ("weights", "message"),
    [
        ([("069500", 6000)], r"비중 합계가 100%\(10000\)가 아닙니다 \(6000\)"),
        ([], "비중 합계가"),
        ([("069500", 6000), ("069500", 4000)], "069500가 두 번 있습니다"),
        ([("69500", 10000)], "종목코드는 6자리로"),
        ([("069500", 10000), ("360750", 0)], "360750의 비중은 0보다 커야 합니다"),
    ],
)
def test_invalid_set_is_refused_and_the_old_one_stays(
    sessions: sessionmaker[Session],
    csv_path: Path,
    weights: list[tuple[str, int]],
    message: str,
) -> None:
    targets = make_targets(sessions, csv_path)

    with pytest.raises(TradeError, match=message):
        targets.replace([TargetWeight(code, weight) for code, weight in weights])
    assert targets.weights() == CSV_TARGETS


@pytest.mark.parametrize(
    ("csv_text", "message"),
    [
        (None, "목표 비중이 없습니다. 화면 '목표 비중'이나 buycycle set-targets"),
        ("종목코드,비중\n069500,6000\n", "targets.csv: 비중 합계가"),
        ("종목코드,비중\n069500,60%\n", "targets.csv: 비중은 만분율 정수로"),
    ],
)
def test_bad_or_missing_csv_with_an_empty_db_explains_what_to_do(
    sessions: sessionmaker[Session], csv_path: Path, csv_text: str | None, message: str
) -> None:
    if csv_text is None:
        csv_path.unlink()
    else:
        csv_path.write_text(csv_text, encoding="utf-8")

    with pytest.raises(TradeError, match=message):
        make_targets(sessions, csv_path).current()


def test_next_rebalance_plan_uses_the_replaced_weights(
    sessions: sessionmaker[Session], csv_path: Path
) -> None:
    targets = make_targets(sessions, csv_path)
    service = RebalanceService(
        FakeBroker(holdings={"069500": 80}),
        OrderRepository(sessions),
        "paper",
        list_alerts()[0],
        lambda moment: None,
        targets.current,
        now=lambda: MARKET_OPEN,
        sleep=lambda seconds: None,
    )
    before = service.plan(RebalanceMode.BUY, 1_000_000)

    targets.replace([TargetWeight("069500", 9000), TargetWeight("360750", 1000)])
    after = service.plan(RebalanceMode.BUY, 1_000_000)

    assert before.confirmation == "b069500=28,b360750=72"
    assert [(line.stock_code, line.target_weight) for line in after.lines] == [
        ("069500", 9000),
        ("360750", 1000),
    ]
    assert after.confirmation == "b069500=82,b360750=18"


def test_targeted_since_names_stocks_added_after_the_first_set(
    sessions: sessionmaker[Session], csv_path: Path
) -> None:
    repository = TargetRepository(sessions)
    targets = TargetService(repository, csv_path)
    assert targets.targeted_since() == {}
    repository.save({"069500": 6000, "360750": 4000}, datetime(2026, 11, 1, 9, tzinfo=KST))
    repository.save({"069500": 10000}, datetime(2026, 11, 20, 9, tzinfo=KST))
    repository.save(
        {"069500": 5000, "360750": 3000, "411060": 2000}, datetime(2026, 12, 3, 23, tzinfo=KST)
    )

    assert targets.targeted_since() == {"360750": date(2026, 12, 3), "411060": date(2026, 12, 3)}


def test_code_with_a_trailing_newline_is_refused(
    sessions: sessionmaker[Session], csv_path: Path
) -> None:
    with pytest.raises(TradeError, match="6자리"):
        make_targets(sessions, csv_path).replace([TargetWeight("069500\n", 10000)])
