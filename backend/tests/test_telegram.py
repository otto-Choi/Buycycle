import json

import pytest
import responses

from buycycle.core.notify.log import FileNotifier
from buycycle.core.notify.models import NotifyError
from buycycle.core.notify.telegram import MAX_MESSAGE_LENGTH, TELEGRAM_API_URL, TelegramNotifier

SEND_URL = f"{TELEGRAM_API_URL}/botTOKEN/sendMessage"


@responses.activate
def test_sends_text_to_chat() -> None:
    responses.post(SEND_URL, json={"ok": True})

    TelegramNotifier("TOKEN", "42").send("[모의투자] 안녕")

    assert json.loads(responses.calls[0].request.body or b"") == {
        "chat_id": "42",
        "text": "[모의투자] 안녕",
    }


@responses.activate
def test_failure_raises_notify_error_without_token() -> None:
    responses.post(SEND_URL, status=401, json={"ok": False, "description": "Unauthorized"})

    with pytest.raises(NotifyError, match="Unauthorized") as caught:
        TelegramNotifier("TOKEN", "42").send("hi")

    assert "TOKEN" not in str(caught.value)


@responses.activate
def test_long_text_is_split_by_lines() -> None:
    responses.post(SEND_URL, json={"ok": True})
    line = "가" * 1000 + "\n"

    TelegramNotifier("TOKEN", "42").send(line * 9)

    bodies = [json.loads(call.request.body or b"")["text"] for call in responses.calls]
    assert len(bodies) == 3
    assert all(len(body) <= MAX_MESSAGE_LENGTH for body in bodies)
    assert "".join(bodies) == line * 9


def test_file_notifier_appends(tmp_path: object) -> None:
    from datetime import datetime
    from pathlib import Path

    path = Path(str(tmp_path)) / "out" / "notifications.log"
    notifier = FileNotifier(path, lambda: datetime(2026, 12, 3, 10, 0))

    notifier.send("첫째")
    notifier.send("둘째")

    text = path.read_text(encoding="utf-8")
    assert "첫째" in text and "둘째" in text
