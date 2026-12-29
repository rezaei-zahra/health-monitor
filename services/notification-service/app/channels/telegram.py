"""Send a message to a Telegram chat through the Bot API."""

import httpx

from app.channels.base import SendError
from app.config import TelegramSettings
from app.messages import Message

# Telegram says "your request is wrong" with these. Sending the same thing again will not help.
_PERMANENT = {400, 401, 403, 404}


class TelegramChannel:
    name = "telegram"

    def __init__(
        self,
        settings: TelegramSettings,
        timeout: float = 10.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._settings = settings
        # follow_redirects=False: an answer that redirects is not the Telegram we expect, and
        # following it would send the bot token (it is part of the address) somewhere else.
        self._client = httpx.Client(
            timeout=timeout,
            follow_redirects=False,
            transport=transport,
            trust_env=False,
        )

    def send(self, message: Message) -> None:
        # The bot token is part of this address. It must never go into a log or an error.
        url = f"{self._settings.api_url}/bot{self._settings.token}/sendMessage"
        body = {
            "chat_id": self._settings.chat_id,
            "text": message.text,
            "disable_web_page_preview": True,
        }
        try:
            response = self._client.post(url, json=body)
        except httpx.HTTPError as exc:
            # Only the kind of problem: the text of the exception can contain the address.
            raise SendError(f"telegram is not reachable ({type(exc).__name__})") from None
        answer = self._json(response)
        if response.status_code == 200 and answer.get("ok") is True:
            return
        description = str(answer.get("description", "no description"))[:200]
        raise SendError(
            f"telegram answered {response.status_code}: {description}",
            permanent=response.status_code in _PERMANENT,
        )

    @staticmethod
    def _json(response: httpx.Response) -> dict:
        try:
            data = response.json()
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}
