import requests

from buycycle.core.notify.models import NotifyError

TELEGRAM_API_URL = "https://api.telegram.org"
REQUEST_TIMEOUT_SECONDS = 10
# 텔레그램 sendMessage의 text 최대 길이
MAX_MESSAGE_LENGTH = 4096


class TelegramNotifier:
    def __init__(
        self,
        bot_token: str,
        chat_id: str,
        session: requests.Session | None = None,
        base_url: str = TELEGRAM_API_URL,
    ) -> None:
        self._bot_token = bot_token
        self._chat_id = chat_id
        self._session = session or requests.Session()
        self._base_url = base_url

    def send(self, text: str) -> None:
        for chunk in _chunks(text):
            self._send_one(chunk)

    def _send_one(self, text: str) -> None:
        url = f"{self._base_url}/bot{self._bot_token}/sendMessage"
        try:
            response = self._session.post(
                url,
                json={"chat_id": self._chat_id, "text": text},
                timeout=REQUEST_TIMEOUT_SECONDS,
            )
        except requests.RequestException as error:
            raise NotifyError(f"텔레그램 전송 실패: {type(error).__name__}") from error
        try:
            body = response.json()
        except ValueError:
            body = {}
        if response.status_code != 200 or not (isinstance(body, dict) and body.get("ok")):
            description = body.get("description", "") if isinstance(body, dict) else ""
            raise NotifyError(f"텔레그램 전송 실패({response.status_code}): {description}")


def _chunks(text: str) -> list[str]:
    if len(text) <= MAX_MESSAGE_LENGTH:
        return [text]
    chunks: list[str] = []
    current = ""
    for line in text.splitlines(keepends=True):
        if len(current) + len(line) > MAX_MESSAGE_LENGTH and current:
            chunks.append(current)
            current = ""
        current += line[:MAX_MESSAGE_LENGTH]
    if current:
        chunks.append(current)
    return chunks
