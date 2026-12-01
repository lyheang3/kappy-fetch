"""Outbound HTTPS calls for one explicitly configured Merchant Scout bot."""
import json
import re
import secrets
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import Request, build_opener

from research import NoRedirect


MAX_ATTACHMENT = 4 * 1024 * 1024


class TelegramError(RuntimeError):
    """A diagnostic safe to display to the operator."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def _api_error(code):
    message = {
        400: "Telegram could not accept this request.",
        401: "Telegram rejected the bot token. Check the server configuration.",
        403: "Telegram denied this bot access to the chat or operation.",
        409: "Telegram reported a polling conflict. Check for another worker or a webhook.",
        429: "Telegram rate-limited the bot. Wait before restarting the worker.",
    }
    status = code if type(code) is int else None
    return TelegramError(message.get(status, "Telegram rejected the request. Check the bot configuration and service status."), status)


def _private_chat(chat_id):
    return type(chat_id) is int and 0 < chat_id < (1 << 52)


def _message_id(result):
    return result.get("message_id") if isinstance(result, dict) and type(result.get("message_id")) is int else None


def _validate_text(text):
    if not isinstance(text, str) or not 1 <= len(text) <= 4096 or not text.strip():
        raise TelegramError("The reply must contain between 1 and 4096 Telegram text units.")
    try:
        if len(text.encode("utf-16-le")) > 8192:
            raise TelegramError("The reply exceeds the Telegram text limit.")
    except UnicodeEncodeError:
        raise TelegramError("The reply contains invalid Unicode text.") from None


def _valid_attachment(content, caption, parse_mode):
    if (not isinstance(content, bytes) or not 1 <= len(content) <= MAX_ATTACHMENT
            or not isinstance(caption, str) or parse_mode not in (None, "HTML")):
        return False
    try:
        # Telegram counts visible text after parsing, while markup can contain long link targets.
        return len(caption.encode("utf-16-le")) <= (8192 if parse_mode else 2048)
    except UnicodeEncodeError:
        return False


class TelegramClient:
    def __init__(self, token):
        if not isinstance(token, str) or not re.fullmatch(r"[1-9][0-9]{0,15}:[A-Za-z0-9_-]{20,128}", token):
            raise TelegramError("Configure a valid Telegram bot token on the server.")
        self.bot_id = int(token.split(":", 1)[0])
        self._endpoint = "https://api.telegram.org/bot" + token
        self._opener = build_opener(NoRedirect())

    def _post(self, method, payload, timeout, attachments=()):
        content_type = "application/json"
        data = json.dumps(payload).encode()
        if attachments:
            boundary = secrets.token_hex(24)
            parts = []
            for key, value in payload.items():
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n'.encode())
                parts.append((value if isinstance(value, str) else json.dumps(value)).encode() + b"\r\n")
            for field, filename, media_type, content in attachments:
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
                             f'Content-Type: {media_type}\r\n\r\n'.encode() + content + b"\r\n")
            data = b"".join(parts) + f"--{boundary}--\r\n".encode()
            content_type = f"multipart/form-data; boundary={boundary}"
        request = Request(self._endpoint + "/" + method, data=data,
                          headers={"Content-Type": content_type, "Accept": "application/json"})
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

    def updates(self, offset, *, buttons=False):
        payload = {"allowed_updates": ["message"], "limit": 1, "timeout": 25}
        if buttons:
            payload["allowed_updates"].append("callback_query")
        if offset is not None:
            if type(offset) is not int or offset < 0:
                raise TelegramError("A nonnegative integer polling offset is required.")
            payload["offset"] = offset
        result = self._post("getUpdates", payload, timeout=35)
        if not isinstance(result, list) or any(not isinstance(update, dict) or
                type(update.get("update_id")) is not int or update["update_id"] < 0 for update in result):
            raise TelegramError("Telegram returned an invalid update list.")
        return result

    def send(self, chat_id, text, keyboard=None):
        if not _private_chat(chat_id):
            raise TelegramError("A numeric private chat ID is required.")
        _validate_text(text)
        payload = {"chat_id": chat_id, "text": text, "protect_content": True,
                   "link_preview_options": {"is_disabled": True}}
        if keyboard:
            payload["reply_markup"] = {"inline_keyboard": keyboard}
        result = self._post("sendMessage", payload, timeout=15)
        if (message_id := _message_id(result)) is None:
            raise TelegramError("Telegram did not confirm message delivery.")
        return message_id

    def edit_text(self, chat_id, message_id, text):
        if not _private_chat(chat_id) or type(message_id) is not int or message_id < 1:
            raise TelegramError("A private chat and message are required to edit text.")
        _validate_text(text)
        result = self._post("editMessageText", {
            "chat_id": chat_id, "message_id": message_id, "text": text,
            "link_preview_options": {"is_disabled": True},
        }, timeout=8)
        if _message_id(result) != message_id:
            raise TelegramError("Telegram did not confirm the text change.")

    def delete_message(self, chat_id, message_id):
        if not _private_chat(chat_id) or type(message_id) is not int or message_id < 1:
            raise TelegramError("A private chat and message are required for deletion.")
        result = self._post("deleteMessage", {"chat_id": chat_id, "message_id": message_id}, timeout=8)
        if result is not True:
            raise TelegramError("Telegram did not confirm message deletion.")

    def edit_keyboard(self, chat_id, message_id, keyboard):
        if not _private_chat(chat_id) or type(message_id) is not int or message_id < 1:
            raise TelegramError("A private chat and message are required to change the buttons.")
        result = self._post("editMessageReplyMarkup", {
            "chat_id": chat_id, "message_id": message_id, "reply_markup": {"inline_keyboard": keyboard},
        }, timeout=15)
        if _message_id(result) != message_id:
            raise TelegramError("Telegram did not confirm the button change.")

    def answer(self, callback_id, text=""):
        if not isinstance(callback_id, str) or not 1 <= len(callback_id) <= 128:
            raise TelegramError("Invalid Telegram selection.")
        try:
            result = self._post("answerCallbackQuery", {"callback_query_id": callback_id, "text": text}, timeout=8)
        except TelegramError as exc:
            if exc.status == 400:
                return
            raise
        if result is not True:
            raise TelegramError("Telegram did not acknowledge the selection.")

    def attach(self, chat_id, kind, content, caption="", *, keyboard=None, parse_mode=None):
        types = {"document": ("sendDocument", "venue-brief.csv", "text/csv"),
                 "photo": ("sendPhoto", "storefront.jpg", "image/jpeg")}
        if not _private_chat(chat_id) or kind not in types or not _valid_attachment(content, caption, parse_mode):
            raise TelegramError("The attachment is invalid or too large.")
        method, filename, media_type = types[kind]
        payload = {"chat_id": chat_id, "caption": caption, "protect_content": True}
        if parse_mode:
            payload["parse_mode"] = parse_mode
        if keyboard:
            payload["reply_markup"] = {"inline_keyboard": keyboard}
        result = self._post(method, payload,
                            timeout=20, attachments=[(kind, filename, media_type, content)])
        if _message_id(result) is None:
            raise TelegramError("Telegram did not confirm attachment delivery.")

    def album(self, chat_id, photos):
        if (not _private_chat(chat_id) or not isinstance(photos, (list, tuple)) or not 2 <= len(photos) <= 3
                or any(not isinstance(photo, (tuple, list)) or len(photo) != 2
                       or not _valid_attachment(*photo, "HTML") for photo in photos)):
            raise TelegramError("An album requires two or three valid photos for a private chat.")
        media = []
        attachments = []
        for number, (content, caption) in enumerate(photos, 1):
            field = f"photo{number}"
            media.append({"type": "photo", "media": f"attach://{field}", "caption": caption, "parse_mode": "HTML"})
            attachments.append((field, f"{field}.jpg", "image/jpeg", content))
        result = self._post("sendMediaGroup", {"chat_id": chat_id, "media": media, "protect_content": True},
                            timeout=30, attachments=attachments)
        if not isinstance(result, list) or len(result) != len(photos) or any(_message_id(item) is None for item in result):
            raise TelegramError("Telegram did not confirm album delivery.")
