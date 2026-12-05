from datetime import datetime
from pathlib import Path
from typing import Protocol

import requests

TELEGRAM_API_URL = "https://api.telegram.org"
REQUEST_TIMEOUT_SECONDS = 10
TELEGRAM_MAX_TEXT_LENGTH = 4096


class NotifyError(Exception):
    pass


class Notifier(Protocol):
    def send(self, text: str) -> None: ...


class TelegramNotifier:
    def __init__(
        self,
        bot_token: str,
        chat_id: str,
        session: requests.Session | None = None,
        base_url: str = TELEGRAM_API_URL,
    ) -> None:
        self._url = f"{base_url}/bot{bot_token}/sendMessage"
        self._chat_id = chat_id
        self._session = session or requests.Session()

    def send(self, text: str) -> None:
        for chunk in _chunks(text):
            try:
                response = self._session.post(
                    self._url,
                    json={"chat_id": self._chat_id, "text": chunk},
                    timeout=REQUEST_TIMEOUT_SECONDS,
                )
            except requests.RequestException as error:
                raise NotifyError(f"텔레그램 전송 실패: {type(error).__name__}") from error
            try:
                body = response.json()
            except ValueError:
                body = {}
            if response.status_code != 200 or not (isinstance(body, dict) and body.get("ok")):
                detail = body.get("description", "") if isinstance(body, dict) else ""
                raise NotifyError(f"텔레그램 전송 실패({response.status_code}): {detail}")


class Inbox(Protocol):
    def read(self) -> list[str]: ...


class TelegramInbox:
    def __init__(
        self,
        bot_token: str,
        chat_id: str,
        session: requests.Session | None = None,
        base_url: str = TELEGRAM_API_URL,
    ) -> None:
        self._url = f"{base_url}/bot{bot_token}/getUpdates"
        self._chat_id = chat_id
        self._session = session or requests.Session()

    def read(self) -> list[str]:
        updates = self._get_updates({"timeout": 0})
        ids = [i for u in updates if isinstance(i := u.get("update_id"), int)]
        if ids:
            # getUpdates는 offset보다 작은 update를 확인된 것으로 보고 다시 주지 않는다
            self._get_updates({"offset": max(ids) + 1, "timeout": 0})
        texts = []
        for update in updates:
            message = update.get("message")
            if not isinstance(message, dict):
                continue
            chat, text = message.get("chat"), message.get("text")
            if (
                isinstance(chat, dict)
                and str(chat.get("id")) == self._chat_id
                and isinstance(text, str)
            ):
                texts.append(text)
        return texts

    def _get_updates(self, params: dict[str, int]) -> list[dict[str, object]]:
        try:
            response = self._session.get(self._url, params=params, timeout=REQUEST_TIMEOUT_SECONDS)
            body = response.json()
        except (requests.RequestException, ValueError) as error:
            raise NotifyError(f"텔레그램 수신 실패: {type(error).__name__}") from error
        if response.status_code != 200 or not (isinstance(body, dict) and body.get("ok")):
            detail = body.get("description", "") if isinstance(body, dict) else ""
            raise NotifyError(f"텔레그램 수신 실패({response.status_code}): {detail}")
        result = body.get("result")
        return [u for u in result if isinstance(u, dict)] if isinstance(result, list) else []


class FileNotifier:
    def __init__(self, path: Path) -> None:
        self._path = path

    def send(self, text: str) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8") as file:
                file.write(f"--- {datetime.now().isoformat(timespec='seconds')}\n{text}\n")
        except OSError as error:
            raise NotifyError(f"알림 파일 기록 실패: {error}") from error


def _chunks(text: str) -> list[str]:
    chunks: list[str] = []
    current = ""
    pieces = (
        line[start : start + TELEGRAM_MAX_TEXT_LENGTH]
        for line in text.splitlines(keepends=True)
        for start in range(0, len(line), TELEGRAM_MAX_TEXT_LENGTH)
    )
    for piece in pieces:
        if current and len(current) + len(piece) > TELEGRAM_MAX_TEXT_LENGTH:
            chunks.append(current)
            current = ""
        current += piece
    return [*chunks, current] if current else chunks or [""]
