"""Outbound HTTPS calls for one explicitly configured Merchant Scout bot."""
import json
import re
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import Request, build_opener

from research import NoRedirect


class TelegramError(RuntimeError):
    """A diagnostic safe to display to the operator."""


def _api_error(code):
    if code == 401:
        return TelegramError("Telegram rejected the bot token. Check the server configuration.")
    if code == 403:
        return TelegramError("Telegram denied this bot access to the chat or operation.")
    if code == 409:
        return TelegramError("Telegram reported a polling conflict. Check for another worker or a webhook.")
    if code == 429:
        return TelegramError("Telegram rate-limited the bot. Wait before restarting the worker.")
    return TelegramError("Telegram rejected the request. Check the bot configuration and service status.")


class TelegramClient:
    def __init__(self, token):
        if not isinstance(token, str) or not re.fullmatch(r"[1-9][0-9]{0,15}:[A-Za-z0-9_-]{20,128}", token):
            raise TelegramError("Configure a valid Telegram bot token on the server.")
        self.bot_id = int(token.split(":", 1)[0])
        self._endpoint = "https://api.telegram.org/bot" + token
        self._opener = build_opener(NoRedirect())

    def _post(self, method, payload, timeout):
        request = Request(self._endpoint + "/" + method, data=json.dumps(payload).encode(),
                          headers={"Content-Type": "application/json", "Accept": "application/json"})
        limit = 1024 * 1024
        try:
            with self._opener.open(request, timeout=timeout) as reply:
                raw = reply.read(limit + 1)
        except HTTPError as exc:
            exc.close()
            raise _api_error(exc.code) from None
        except (OSError, HTTPException):
            raise TelegramError("Telegram connection failed or timed out. Check connectivity before restarting.") from None
        if len(raw) > limit:
            raise TelegramError("Telegram response exceeded the size limit.")
        try:
            body = json.loads(raw)
        except (ValueError, RecursionError):
            raise TelegramError("Telegram returned an unreadable response.") from None
        if not isinstance(body, dict):
            raise TelegramError("Telegram returned an unexpected response.")
        if body.get("ok") is not True:
            raise _api_error(body.get("error_code"))
        return body.get("result")

    def updates(self, offset):
        payload = {"allowed_updates": ["message"], "limit": 1, "timeout": 25}
        if offset is not None:
            if type(offset) is not int or offset < 0:
                raise TelegramError("A nonnegative integer polling offset is required.")
            payload["offset"] = offset
        result = self._post("getUpdates", payload, timeout=35)
        if not isinstance(result, list) or any(not isinstance(update, dict) or
                type(update.get("update_id")) is not int or update["update_id"] < 0 for update in result):
            raise TelegramError("Telegram returned an invalid update list.")
        return result

    def send(self, chat_id, text):
        if type(chat_id) is not int or not 0 < chat_id < (1 << 52):
            raise TelegramError("A numeric private chat ID is required.")
        if not isinstance(text, str) or not 1 <= len(text) <= 4096 or not text.strip():
            raise TelegramError("The reply must contain between 1 and 4096 Telegram text units.")
        try:
            if len(text.encode("utf-16-le")) > 8192:
                raise TelegramError("The reply exceeds the Telegram text limit.")
        except UnicodeEncodeError:
            raise TelegramError("The reply contains invalid Unicode text.") from None
        result = self._post("sendMessage", {"chat_id": chat_id, "text": text, "protect_content": True,
                            "link_preview_options": {"is_disabled": True}}, timeout=15)
        if not isinstance(result, dict) or type(result.get("message_id")) is not int:
            raise TelegramError("Telegram did not confirm message delivery.")
