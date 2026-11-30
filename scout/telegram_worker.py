"""Outbound Telegram worker. The cursor is claimed before any billable lookup."""
from datetime import timedelta
import json
import math
import os
import time

from django.contrib.auth.models import User
from django.conf import settings
from django.db import close_old_connections

from server import RequestProblem
from .models import Access
from .onboarding import INFO
from .research_service import run_research
from .telegram_messages import HELP, format_result, parse_message
from .telegram_transport import TelegramError

UPDATE_LIFETIME = timedelta(days=1).total_seconds()


def member_bindings(raw):
    message = "Set KAPPY_TELEGRAM_MEMBERS to a JSON object mapping Telegram user IDs to Scout account IDs."
    def unique_keys(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError(message)
        return result

    try:
        bindings = json.loads(raw, object_pairs_hook=unique_keys)
    except (ValueError, TypeError):
        raise ValueError(message) from None
    if not isinstance(bindings, dict) or not bindings:
        raise ValueError(message)
    members = {}
    for key, value in bindings.items():
        if (not key.isascii() or not key.isdecimal() or key.startswith("0") or len(key) > 16
                or not 0 < int(key) < 2**52 or type(value) is not int or not 0 < value < 2**63):
            raise ValueError(message)
        if value in members.values():
            raise ValueError("Each Scout account must be linked to one Telegram user.")
        members[int(key)] = value
    return members


def dispatch(update, members, send, catalog=None):
    callback = update.get("callback_query") if catalog else None
    message = callback.get("message") if isinstance(callback, dict) else update.get("message")
    if not isinstance(message, dict) or "business_connection_id" in message or "sender_chat" in message:
        return
    chat = message.get("chat")
    sender = callback.get("from") if isinstance(callback, dict) else message.get("from")
    text = callback.get("data") if isinstance(callback, dict) else message.get("text")
    if not isinstance(chat, dict) or not isinstance(sender, dict) or not isinstance(text, str):
        return
    uid = sender.get("id")
    if (chat.get("type") != "private" or sender.get("is_bot") is not False
            or type(uid) is not int or type(chat.get("id")) is not int or chat["id"] != uid or uid not in members):
        return
    user = User.objects.filter(pk=members[uid], is_active=True, access__state="active").select_related("access").first()
    if user is None:
        return
    generation = user.access.generation
    if catalog and catalog.handle(user, uid, generation, text, callback):
        return
    try:
        inputs, locality = parse_message(text)
    except ValueError as exc:
        replies = [str(exc)]
    else:
        try:
            replies = format_result(run_research(user, inputs, locality, selection=INFO), locality) if inputs else [HELP]
        except RequestProblem as exc:
            replies = [exc.message]
    for index, reply in enumerate(replies):
        if index:
            time.sleep(1)  # Space multipart replies in the same private chat.
        if not Access.objects.filter(user=user, user__is_active=True, state="active", generation=generation).exists():
            return
        send(uid, reply)


def poll(client, members, state):
    catalog = None
    if settings.CATALOG_ENABLED:
        from catalog.bot import CatalogChat
        catalog = CatalogChat(client)
    cursor = state / f"telegram-{client.bot_id}.cursor"
    offset, claimed_at = None, 0.0
    if cursor.exists():
        try:
            last = json.loads(cursor.read_text())
            offset, claimed_at = last["next"], last["at"]
            if (type(offset) is not int or offset < 1 or type(claimed_at) not in (int, float)
                    or not 0 < claimed_at < math.inf):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            raise TelegramError("Invalid Telegram cursor. Inspect the private state before restarting.") from None
    while True:
        close_old_connections()
        # Telegram can reset the ID sequence after an idle week; pending updates expire within a day.
        if time.time() - claimed_at >= UPDATE_LIFETIME:
            offset = None
        updates = client.updates(offset, buttons=True) if catalog else client.updates(offset)
        for update in updates:
            update_id = update.get("update_id") if isinstance(update, dict) else None
            if type(update_id) is not int or update_id < 0:
                raise TelegramError("Telegram returned an invalid update identifier.")
            if offset is not None and update_id < offset:
                continue
            offset, claimed_at = update_id + 1, time.time()
            temporary = cursor.with_suffix(".next")
            with temporary.open("w") as file:
                json.dump({"next": offset, "at": claimed_at}, file)
                file.flush()
                os.fsync(file.fileno())
            temporary.replace(cursor)
            if catalog:
                dispatch(update, members, client.send, catalog)
            else:
                dispatch(update, members, client.send)
