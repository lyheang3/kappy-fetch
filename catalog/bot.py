from collections import OrderedDict
from dataclasses import dataclass
from html import escape
import logging
import re
import secrets
import time
from urllib.parse import parse_qs, urlencode, urlsplit

from django.apps import apps
from django.conf import settings
from django.db import DatabaseError
from django.db.models import Exists, OuterRef

import google_photos
import research
from scout.models import Access
from scout.research_service import limited, run_research
from scout.onboarding import (
    EMPTY, FULL, GROUPS, IMAGES, INFO, Selection, maps_pin, photo_branches, site_identity, street_address,
)
from scout.telegram_messages import (
    compact_venue, detail_reply, display_venue, expand_maps_share, format_result, parse_message, plain, venue_reply,
)
from scout.telegram_transport import TelegramError
from server import RequestProblem, _validate_request
from .export import brief_csv
from .images import approval_matches, fetch_photo, find_images, result_photos

if apps.is_installed("catalog"):
    from .models import Branch, ImportBatch, Lead, PhotoReference
    from .service import PLACE_ID, address_key, clean, key, name_key, search

TTL = 15 * 60
PROMPT = "Type a venue name or paste a Google Maps link."
HOME = "Send a venue name or paste a Google Maps link."
NO_PHOTO = "No verified photo found for this branch."
FIND = ("🔎 Research a venue", "find", ())
MAPS = ("📍 Paste a Maps link", "maps", ())
PHOTOS = ("📷 Get photos", "get-photos", ())
BACK = ("Back", "home", ())
CANCEL = ("Cancel", "cancel", ())
EXPIRED = "That button expired."
LOGGER = logging.getLogger(__name__)


@dataclass
class ResultCard:
    venue: dict
    selection: Selection
    maps_url: str
    photo_source: str = ""
    message_id: int | None = None
    detail_id: int | None = None


class CatalogChat:
    def __init__(self, client):
        self.client = client
        self.choices = OrderedDict()
        self.prompts = OrderedDict()
        self.custom = OrderedDict()

    @staticmethod
    def active(user, generation):
        return Access.objects.filter(user=user, user__is_active=True, state="active", generation=generation).exists()

    def _remember(self, state, identifier, owner, action, data, cap):
        current = time.monotonic()
        while state and (next(iter(state.values()))[0] <= current or len(state) >= cap):
            state.popitem(last=False)
        state[identifier] = (current + TTL, owner, action, data)

    def _take(self, state, identifier, owner):
        entry = state.get(identifier)
        if entry and entry[1] == owner:
            state.pop(identifier)
            if entry[0] > time.monotonic():
                return entry[2], entry[3]
        return "", ()

    def _buttons(self, owner, options):
        keyboard = []
        for label, action, data in options:
            if action == "url":
                keyboard.append([{"text": label, "url": data}])
                continue
            token = secrets.token_urlsafe(16)
            self._remember(self.choices, token, owner, action, data, 256)
            button = {"text": label[:80], "callback_data": "v:" + token}
            if label == "Cancel" or action == "find":
                button["style"] = "danger" if label == "Cancel" else "primary"
            keyboard.append([button])
        return keyboard

    def _discard_choices(self, owner, group=None):
        for token in [token for token, (_, member, _, data) in self.choices.items()
                      if member == owner and (group is None or any(item is group for item in data))]:
            self.choices.pop(token)

    def _reset(self, owner):
        self._take(self.prompts, owner[1], owner)
        self.custom.pop(owner, None)
        self._discard_choices(owner)

    def _home(self, send, message=HOME):
        send(message, [FIND, MAPS, PHOTOS])

    def _modes(self, send):
        options = [(label, "prompt", (mode, "", True)) for label, mode in (
            ("Full", FULL), ("Information only", INFO), ("Image only", IMAGES),
        )]
        options.append(("Custom", "custom", (Selection(()), True)))
        if settings.CATALOG_ENABLED:
            options.append(("Browse batches", "batches", (True,)))
        send("Choose a research mode.", [*options, ("Back", "find", ()), CANCEL])

    def handle(self, user, chat_id, generation, text, callback=None):
        owner = (user.pk, chat_id, generation)
        status_id = None
        updated_status = False

        def send(message, options=()):
            if self.active(user, generation):
                return self.client.send(chat_id, message, self._buttons(owner, options) if options else None)

        def progress(second=False):
            nonlocal status_id, updated_status
            if second:
                if status_id and not updated_status and self.active(user, generation):
                    updated_status = True
                    try:
                        self.client.edit_text(chat_id, status_id, "Checking another source…")
                    except TelegramError:
                        pass  # A status update does not determine the research outcome.
            elif status_id is None:
                status_id = send("Searching…")

        def send_media(photos):
            if self.active(user, generation):
                if len(photos) == 1:
                    content, caption = photos[0]
                    self.client.attach(chat_id, "photo", content, caption, parse_mode="HTML")
                elif photos:
                    self.client.album(chat_id, photos)
                if photos:
                    time.sleep(1)  # Give Telegram space before sending the result keyboard.
                return True
            return False

        def edit_keyboard(message_id, options=()):
            if self.active(user, generation):
                self.client.edit_keyboard(chat_id, message_id, self._buttons(owner, options))

        def attach(kind, content, caption="", keyboard=None):
            if self.active(user, generation):
                if keyboard:
                    self.client.attach(chat_id, kind, content, caption, keyboard=keyboard)
                else:
                    self.client.attach(chat_id, kind, content, caption)

        try:
            if callback is not None:
                callback_id = callback.get("id")
                if not isinstance(callback_id, str) or not 1 <= len(callback_id) <= 128:
                    return True
                action, data = self._take(self.choices, text.removeprefix("v:"), owner) if text.startswith("v:") else ("", ())
                if not self.active(user, generation):
                    return True
                if action == "custom-choice":
                    current = self.custom.get(owner)
                    if not current or current[0] <= time.monotonic() or current[2] != data[0]:
                        action = ""
                self.client.answer(callback_id, "" if action else EXPIRED)
                if action and not self.active(user, generation):
                    return True
                if not action:
                    self._home(send, EXPIRED)
                elif action in ("home", "cancel", "find", "maps", "get-photos", "modes", "prompt", "custom", "batches"):
                    self._reset(owner)
                    if action == "home":
                        self._home(send)
                    elif action == "cancel":
                        self._home(send, "Search cancelled.")
                    elif action == "find":
                        self._prompt(owner, FULL, "", send, compact=True)
                    elif action == "maps":
                        self._prompt(owner, FULL, "", send, compact=True, instruction="Paste a Google Maps link.")
                    elif action == "get-photos":
                        self._prompt(owner, IMAGES, "", send, compact=True)
                    elif action == "modes":
                        self._modes(send)
                    elif action == "prompt":
                        mode, batch, *compact = data
                        back = ("Back", "batches", (True,)) if batch else ("Back", "modes", ())
                        self._prompt(owner, mode, batch, send, compact=bool(compact and compact[0]), back=back)
                    elif action == "custom":
                        self._custom(owner, data[0] if data else Selection(()), send, compact=bool(data and data[1]))
                    elif settings.CATALOG_ENABLED:
                        self._batches(send, compact=bool(data))
                elif action == "custom-choice":
                    _, choice = data
                    selection, compact = current[3]
                    self._discard_choices(owner)
                    if choice == "cancel":
                        self.custom.pop(owner, None)
                        self._home(send, "Custom research cancelled.")
                    elif choice == "run" and selection.fields:
                        self.custom.pop(owner, None)
                        self._prompt(owner, selection, "", send, compact=compact,
                                     back=("Back", "custom", (selection, compact)))
                    elif choice in ("concise", "detailed"):
                        self._custom(owner, Selection(selection.fields, choice == "detailed"), send, compact=compact)
                    elif choice in GROUPS:
                        fields = set(selection.fields) ^ {choice}
                        self._custom(owner, Selection(tuple(key for key in GROUPS if key in fields), selection.detailed),
                                     send, compact=compact)
                elif action == "branch":
                    branch_id, selection, *compact = data
                    if compact:
                        self._discard_choices(owner, compact[0])
                    self._branch(user, branch_id, selection, send, attach, send_media if compact else None,
                                 progress=progress if compact else None)
                elif action == "web":
                    query, selection, *compact = data
                    if compact:
                        self._discard_choices(owner, compact[1])
                        self._compact_research(user, [query], selection, None, send, send_media, compact[0], progress=progress)
                    elif selection.fields == IMAGES.fields:
                        _, hint = research.parse_input(query)
                        self._images(user, hint, None, send, attach)
                    else:
                        self._research(user, query, None, selection, send, attach)
                elif action == "photos-branch":
                    venue, group = data
                    self._discard_choices(owner, group)
                    progress()
                    self._send_photo_result(user, venue, None, send, send_media)
                elif action.startswith("card-"):
                    self._card_action(owner, action, data[0], callback, send, edit_keyboard)
                elif action == "photo" and settings.CATALOG_ENABLED:
                    photo = PhotoReference.objects.filter(pk=data[0], active=True, branch__closed=False).first()
                    if photo:
                        self._photo(user, photo, send, attach)
                    else:
                        send("This photo is no longer approved for delivery.")
                return True

            parts = text.strip().split(maxsplit=1)
            command = parts[0] if parts else ""
            if command in {"/start", "/help", "/search", "/info", "/images", "/maps", "/batches", "/custom", "/cancel"}:
                self._reset(owner)
                if command in {"/start", "/help"}:
                    self._home(send)
                elif command == "/batches":
                    if settings.CATALOG_ENABLED:
                        self._batches(send)
                    else:
                        self._home(send, "No reviewed batches are available.")
                elif command == "/custom":
                    self._custom(owner, Selection(()), send)
                elif command == "/cancel":
                    self._home(send, "Research selection cleared.")
                else:
                    mode = {"/images": IMAGES, "/info": INFO}.get(command, FULL)
                    if len(parts) == 1:
                        self._prompt(owner, mode, "", send)
                    else:
                        self._query(user, parts[1], mode, "", send, attach=attach, send_media=send_media)
                return True
            if not command.startswith("/"):
                pending = self.prompts.get(chat_id)
                mode, data = self._take(self.prompts, chat_id, owner)
                if not mode and pending and pending[1] == owner:
                    self._home(send, EXPIRED)
                    return True
                if not mode and (draft := self.custom.get(owner)) and draft[0] > time.monotonic():
                    send("Tap Run to apply your custom selection.")
                    return True
                if not mode and not text.strip():
                    self._home(send, HOME)
                    return True
                batch, compact = data if mode else ("", True)
                if compact:
                    inputs, locality = parse_message(text)
                    inputs, locality = _validate_request({"inputs": inputs, "locality": locality}, research.MAX_BATCH)
                    if batch and len(inputs) > 1:
                        self._prompt(owner, mode, batch, send, compact=True)
                        return True
                    if mode:
                        self._reset(owner)
                    if len(inputs) > 1:
                        if any("|" in value for value in inputs):
                            raise ValueError("Catalog filters apply to a single venue search.")
                        self._compact_research(user, inputs, mode or FULL, None, send, send_media, locality,
                                               progress=progress)
                    else:
                        self._query(user, inputs[0], mode or FULL, batch, send, attach=attach, send_media=send_media,
                                    compact=True, progress=progress, locality=locality)
                else:
                    self._reset(owner)
                    self._query(user, text, mode, batch, send, attach=attach, send_media=send_media)
                return True
            return False
        except RequestProblem as exc:
            self._home(send, exc.message)
        except DatabaseError:
            self._home(send, "The catalog is unavailable. Try again shortly.")
        except (ValueError, research.ProviderError):
            self._home(send, "Check the venue name or Maps link, then try again.")
        finally:
            if status_id:
                try:
                    self.client.delete_message(chat_id, status_id)
                except TelegramError:
                    pass  # Cleanup must not resend or rerun the lookup.
        return True

    def _custom(self, owner, selection, send, *, compact=False):
        revision = secrets.token_urlsafe(12)
        self.custom.pop(owner, None)
        self._remember(self.custom, owner, owner, revision, (selection, compact), 64)
        labels = ", ".join(GROUPS[key][0] for key in selection.fields) or "No fields selected"
        detail = "Detailed" if selection.detailed else "Concise"
        options = [(f"{'✓' if key in selection.fields else '+'} {label}", "custom-choice", (revision, key))
                   for key, (label, _) in GROUPS.items()]
        options.extend((name, "custom-choice", (revision, name.lower())) for name in ("Concise", "Detailed"))
        if selection.fields:
            options.append(("Run", "custom-choice", (revision, "run")))
        options.extend([("Back", "modes", ()), ("Cancel", "custom-choice", (revision, "cancel"))])
        send(f"Custom research\n{labels}\n{detail}", options)

    def _prompt(self, owner, mode, batch, send, *, compact=False, back=BACK, instruction=PROMPT):
        self._remember(self.prompts, owner[1], owner, mode, (batch, compact), 128)
        options = [("Research modes", "modes", ())] if compact and mode == FULL and not batch and back == BACK else []
        options.extend([back, CANCEL])
        send(f"Batch: {batch}\n{instruction}" if batch else instruction, options)

    def _batches(self, send, *, compact=False):
        verified = Lead.objects.filter(batch=OuterRef("pk"), review="verified", branch__closed=False)
        batches = list(ImportBatch.objects.filter(Exists(verified)).order_by("-acquired_on", "key")[:8])
        send("Choose a batch, then search by name." if batches else "No reviewed batches yet.",
             [(f"{item.district} · {item.key}", "prompt", (FULL, item.key, compact)) for item in batches]
             + [("Back", "modes", ()) if compact else BACK, CANCEL])

    def _query(self, user, value, mode, batch, send, *, attach=None, send_media=None, compact=False,
               progress=None, locality="Phnom Penh"):
        if not settings.CATALOG_ENABLED:
            if compact and "|" in value:
                self._home(send, "Catalog filters are unavailable. Send the venue without a filter to search public sources.")
                return
            if compact or mode.fields == IMAGES.fields:
                self._compact_research(user, [self._resolve_share(user, value)], mode, None, send, send_media, locality,
                                       progress=progress)
            else:
                self._research(user, value, None, mode, send, attach)
            return
        if limited(f"catalog-search:{user.pk}", 20):
            raise RequestProblem(429, "Catalog search limit reached. Try again shortly.")
        query, *filters = value.strip().split("|", 2)
        filters_by_name = {}
        for field in filters:
            label, separator, filter_value = field.strip().partition("=")
            if not separator or label not in {"batch", "district"} or label in filters_by_name:
                raise ValueError("Invalid catalog filter.")
            filters_by_name[label] = key(filter_value.strip(), 80 if label == "district" else 100)
        district = filters_by_name.get("district", "")
        batch = filters_by_name.get("batch", batch)
        query = self._resolve_share(user, clean(query, 2048))
        kind, hint = research.parse_input(query)
        candidates = []
        place_id = ""
        exact_listing = False
        pin = maps_pin(query)
        if kind in {"maps", "short"}:
            parsed = urlsplit(query if "://" in query else "https://" + query)
            if parsed.hostname in research.MAP_HOSTS and (parsed.path.startswith("/maps") or parsed.hostname.startswith("maps.google.")):
                params = parse_qs(parsed.query, max_num_fields=40)
                place_id = (params.get("query_place_id") or [""])[0]
                if PLACE_ID.fullmatch(place_id):
                    found = Branch.objects.filter(place_id=place_id, closed=False)
                    if district:
                        found = found.filter(district=district)
                    if batch:
                        found = found.filter(leads__batch__key=batch, leads__review="verified")
                    candidates = list(found.distinct()[:1])
                    exact_listing = bool(candidates)
        if not candidates:
            if kind == "unsupported" or kind == "short" and not hint:
                send("Send a venue name and street, or a full Maps link with a venue name.",
                     [("Try again", "prompt", (mode, batch, compact)), BACK, CANCEL])
                return
            if not pin and not place_id:
                name, separator, address = hint.partition(",")
                marker = street_address(address) if separator else ()
                lookup = name if marker else hint
                candidates = search(lookup[:150], district=district, batch=batch)
                if compact:
                    normalized = name_key(lookup)
                    candidates = [row for row in candidates if
                                  (row.rank < 2 or row.name_key.startswith(normalized + " ")
                                   or row.brand and row.brand.name_key == normalized)
                                  and (not marker or street_address(row.address) == marker
                                       and research._address_matches(address, row.address, row.name))]
        if compact and len(candidates) == 1:
            candidate = candidates[0]
            self._branch(user, candidate.pk, mode, send, attach, send_media, progress=progress, locality=locality,
                         listing=query if exact_listing and pin and kind == "maps" else None)
            return
        if compact and not candidates and not (batch or district):
            self._compact_research(user, [query], mode, None, send, send_media, locality, progress=progress)
            return
        group = object()
        actions = [(f"{plain(row.name, 36)} · {plain(row.address, 41)}",
                    "branch", (row.pk, mode, group) if compact else (row.pk, mode)) for row in candidates]
        public_label = "Search outside these filters" if batch or district else "Search public sources"
        if batch or district or not compact:
            actions.append((public_label, "web", (query, mode, locality, group) if compact else (query, mode)))
        actions.extend([BACK, CANCEL])
        summary = ("Choose a venue by name and address." if candidates else
                   "No verified catalog match in these filters." if batch or district else "No verified catalog match.")
        send(summary + (f" Batch: {batch}." if batch else ""), actions)

    @staticmethod
    def _resolve_share(user, value):
        if research.parse_input(value)[0] != "short":
            return value
        parsed = urlsplit(value if "://" in value else "https://" + value)
        if parsed.hostname not in research.SHORT_HOSTS:
            return value
        if limited(f"maps-share:{user.pk}", 10) or limited("maps-share-global", 40, 3600):
            raise RequestProblem(429, "Share-link limit reached. Send the venue name or a full Maps link.")
        return expand_maps_share(value)

    def _branch(self, user, branch_id, mode, send, attach, send_media=None, *, progress=None,
                locality="Phnom Penh", listing=None):
        branch = Branch.objects.filter(pk=branch_id, closed=False).first()
        if not branch:
            self._home(send, "This branch is no longer available.")
            return
        query = f"{branch.name}, {branch.address}"
        if send_media is not None:
            self._compact_research(user, [listing or query], mode, branch, send, send_media, locality, progress=progress)
        elif mode.fields == IMAGES.fields:
            self._images(user, query, branch, send, attach)
        else:
            self._research(user, query, branch, mode, send, attach)

    def _compact_research(self, user, inputs, requested, branch, send, send_media, locality="Phnom Penh", *, progress=None):
        inputs, locality = _validate_request({"inputs": inputs, "locality": locality}, research.MAX_BATCH)
        if len(inputs) == 1 and not branch and research.parse_input(inputs[0])[0] in ("unsupported", "short"):
            self._home(send, "Send a venue name or a full Google Maps link that includes its name.")
            return
        if progress:
            progress()
        if requested.fields == IMAGES.fields:
            for index, query in enumerate(inputs):
                if index:
                    time.sleep(1)
                if branch and not maps_pin(query):
                    venues = [{"name": branch.name, "address": branch.address}]
                elif limited(f"photo-identity:{user.pk}", 8) or limited("photo-identity-global", 40, 3600):
                    send("Image search limit reached. Try again later.", [FIND])
                    return
                else:
                    venues = photo_branches(query, locality)
                    if branch:
                        venues = [venue for venue in venues if self._same_branch(branch, venue)]
                if len(venues) > 1:
                    group = object()
                    send("Choose the exact venue address.", [
                        (f"{plain(row['name'], 35)} · {plain(row['address'], 42)}", "photos-branch", (row, group))
                        for row in venues[:8]
                    ] + [BACK, CANCEL])
                elif venues:
                    self._send_photo_result(user, venues[0], branch, send, send_media)
                elif branch or street_address(research.parse_input(query)[1]):
                    send(NO_PHOTO, [FIND])
                else:
                    send("I couldn’t verify the branch. Send its name and street address.", [FIND])
            return
        result = run_research(user, inputs, locality, selection=requested,
                              **({"progress": lambda: progress(True)} if progress else {}))
        if branch and not Branch.objects.filter(pk=branch.pk, closed=False).exists():
            self._home(send, "This branch is no longer available.")
            return
        for index, row in enumerate(result["results"]):
            if index:
                time.sleep(1)
            if row["status"] == "ambiguous":
                group = object()
                choices = [(f"{plain(item['name'], 35)} · {plain(item['address'], 42)}",
                            "web", (item["query"], requested, locality, group)) for item in row["candidates"][:8]]
                send("Several branches match. Choose an address.", [*choices, BACK, CANCEL])
            elif row["status"] != "matched":
                if branch and not maps_pin(row.get("input") or inputs[0]):
                    venue = {"name": branch.name, "address": branch.address, "category": branch.category,
                             "fields": [], "contacts": []}
                    self._result_card(user, venue, locality, result["mode"], requested, branch, send, send_media)
                else:
                    self._home(send, format_result({**result, "results": [row]}, locality, requested)[0])
            elif branch and not self._same_branch(branch, row["venue"]):
                self._home(send, "Research matched a different branch. Try the exact Maps link.")
            else:
                self._result_card(user, row["venue"], locality, result["mode"], requested, branch, send, send_media)

    def _send_photo_result(self, user, venue, branch, send, send_media):
        sources = self._photos(user, venue, branch, send_media)
        if not sources:
            send(NO_PHOTO if sources is not None else "I couldn’t send the verified photos. Try again later.", [FIND])

    @staticmethod
    def _photos(user, venue, branch, send_media):
        try:
            photos = result_photos(user, venue, branch)
            media = []
            for photo in photos:
                preview = photo["license"] == "owner-preview"
                scope = " · Preview only" if preview else ""
                label = "Permission" if photo["license"].startswith("owner-") else "License"
                caption = (
                    f'Photo by {escape(photo["credit"])}{scope} · Resized\n'
                    f'<a href="{escape(photo["source_url"])}">Source</a> · '
                    f'<a href="{escape(photo["permission_url"])}">{label}</a>'
                )
                media.append((photo["content"], caption))
            if media and not send_media(media):
                return None
            return {photo["source_url"] for photo in photos}
        except (ValueError, DatabaseError, research.ProviderError, TelegramError) as exc:
            if isinstance(exc, TelegramError) and exc.status in {401, 403, 409, 429}:
                raise
            LOGGER.warning("Result photo preparation or delivery failed (%s).", type(exc).__name__)
            return None

    def _result_card(self, user, venue, locality, mode, selection, branch, send, send_media):
        address = venue["address"]
        place_id = branch.place_id if branch else ""
        maps_url = research._map_url(f"{venue['name']}, {address}")
        if place_id:
            maps_url += "&" + urlencode({"query_place_id": place_id})
        elif (verified_url := research._public_url(venue.get("mapsUrl"))) and research.parse_input(verified_url)[0] == "maps":
            maps_url = verified_url
        rating = None
        if (mode == "live" and google_photos.rating_enabled()
                and not limited(f"photos:{user.pk}", 5) and not limited("photos-global", 20, 3600)):
            rating = google_photos.rating_for_branch(venue["name"], venue.get("branchAddress") or address, place_id)
            if rating and rating["mapsUrl"]:
                maps_url = rating["mapsUrl"]
        last_sources = (self._photos(user, venue, branch, send_media) or set()) if "images" in selection.fields else set()
        photo_source = next((url for item in venue.get("photos", ())
                             if (url := research._public_url(item.get("sourceUrl")))
                             and url.startswith("https://") and url not in last_sources), "")
        card = ResultCard(venue, selection, maps_url, photo_source)
        card.message_id = send(compact_venue(venue, locality, mode, rating=rating, selection=selection),
                               self._card_options(card))

    @staticmethod
    def _card_options(card, expanded=False):
        options = [("Open Google Maps", "url", card.maps_url)]
        if expanded:
            options += [("Contacts", "card-contacts", (card,)), ("Menu", "card-menu", (card,)),
                        ("Other details", "card-details", (card,)),
                        ("Back", "card-close", (card,))]
        else:
            options.append(("More", "card-open", (card,)))
        options.append(FIND)
        if card.photo_source:
            options.append(("Photo source", "url", card.photo_source))
        return options

    def _card_action(self, owner, action, card, callback, send, edit_keyboard):
        expected = card.detail_id if action == "card-back" else card.message_id
        if not expected or callback["message"].get("message_id") != expected:
            self._home(send, EXPIRED)
            return
        self._discard_choices(owner, card)
        try:
            if action in ("card-contacts", "card-menu", "card-details"):
                message, keyboard = detail_reply(card.venue, action.removeprefix("card-"), card.selection)
                edit_keyboard(card.message_id, [("Open Google Maps", "url", card.maps_url)])
                detail_links = [(button["text"], "url", button["url"]) for row in keyboard for button in row]
                card.detail_id = send(message, [*detail_links, ("Back", "card-back", (card,))])
            else:
                if action == "card-back":
                    edit_keyboard(card.detail_id)
                edit_keyboard(card.message_id, self._card_options(card, expanded=action != "card-close"))
        except TelegramError as exc:
            if exc.status != 400:
                raise
            self._home(send, EXPIRED)

    def _research(self, user, query, branch, requested, send, attach):
        result = run_research(user, [query], "Phnom Penh", selection=requested)
        row = result["results"][0]
        if row["status"] == "ambiguous":
            send("Several branches match. Select an exact address.",
                 [(f"{plain(item['name'], 42)} · {plain(item['address'], 33)}", "web", (item["query"], requested))
                  for item in row["candidates"][:8]] + [BACK, CANCEL])
        elif row["status"] != "matched":
            if "images" in requested.fields and branch:
                self._images(user, query, branch, send, attach, empty=EMPTY)
            else:
                send(format_result(result, selection=requested)[0])
        elif not branch:
            venue = row["venue"]
            self._deliver(user, venue, result["mode"], None, requested, send, attach)
        elif self._same_branch(branch, row["venue"]):
            self._deliver(user, row["venue"], result["mode"], branch.pk, requested, send, attach)
        else:
            send("The research returned a different branch. No brief was exported. Try its exact Maps link.",
                 [("Try again", "prompt", (requested, ""))])

    @staticmethod
    def _same_branch(branch, venue):
        suffixes = ["phnom penh", "cambodia", name_key(branch.district)]
        if branch.district == "boeung-keng-kang":
            suffixes += ["bkk1", "bkk 1", "bkk2", "bkk 2", "bkk3", "bkk 3"]
        city_tail = r" phnom penh(?: \d{5,6})?(?: cambodia)?$"
        incoming = re.sub(city_tail, "", address_key(venue.get("branchAddress") or venue["address"]))
        expected = re.sub(city_tail, "", branch.address_key)
        while True:
            matching = next((tail for tail in suffixes if incoming.endswith(" " + tail) and
                             not expected.endswith(" " + tail)), None)
            if not matching:
                break
            incoming = incoming[:-(len(matching) + 1)]
        name = name_key(venue["name"])
        marker = street_address(branch.address)
        evidence_address = venue.get("branchAddress") or venue["address"]
        same_site = site_identity(branch.address) == site_identity(evidence_address)
        return bool(expected and (incoming == expected or same_site and marker and marker == street_address(evidence_address))
                    and (venue.get("id") == branch.key or name == branch.name_key
                    or branch.aliases.filter(name_key=name).exists()))

    def _deliver(self, user, venue, mode, branch_id, requested, send, attach):
        branch = Branch.objects.filter(pk=branch_id, closed=False).first() if branch_id else None
        if branch_id and not branch:
            send("This branch is no longer available. Start a new search.")
            return
        display = display_venue(venue, requested)
        reply = venue_reply(display, mode)
        if reply != EMPTY:
            send(reply)
            if "images" in requested.fields:
                if branch:
                    display["id"] = branch.key
                attach("document", brief_csv(display, mode), "Venue brief")
        if "images" in requested.fields:
            self._images(user, f"{venue['name']}, {venue['address']}", branch, send, attach,
                         empty=EMPTY if reply == EMPTY else "")
        elif reply == EMPTY:
            send(reply)

    def _images(self, user, query, branch, send, attach, empty=NO_PHOTO):
        if limited(f"catalog-images:{user.pk}", 8) or limited("catalog-images-global", 40, 3600):
            send("Image search limit reached. Try again later.")
            return
        references = list(branch.photo_refs.filter(active=True).order_by("pk")[:5]) if branch else []
        if references and empty == NO_PHOTO:
            send("Choose a photo.", [
                (f"{'Preview only' if photo.license == 'owner-preview' else 'Reuse-cleared photo'} {index}",
                 "photo", (photo.pk,)) for index, photo in enumerate(references, 1)
            ])
        elif references:
            self._photo(user, references[0], send, attach)
        else:
            photo = find_images(query, branch.name if branch else query.split(",", 1)[0])
            if photo:
                self._photo(user, photo, send, attach)
            elif empty:
                send(empty)

    def _photo(self, user, photo, send, attach):
        if limited(f"catalog-photos:{user.pk}", 5) or limited("catalog-photos-global", 30, 3600):
            raise RequestProblem(429, "Photo delivery limit reached. Try again later.")
        credit = plain(photo.credit)
        if not credit:
            send("I couldn’t confirm usable photo attribution.")
            return
        preview = photo.license == "owner-preview"
        scope = "In-chat preview only" if preview else "Cleared for KAPPY reuse"
        caption = f"{scope}\n{credit} · {photo.license}\nResized for Telegram"
        keyboard = [[{"text": "Photo credit", "url": photo.source_url},
                     {"text": "Permission" if photo.license.startswith("owner-") else "License", "url": photo.permission_url}]]
        try:
            content = fetch_photo(photo.image_url)
            if photo.pk and not approval_matches(PhotoReference.objects, photo):
                send("This photo is no longer approved for delivery.")
                return
            attach("photo", content, caption, keyboard=keyboard)
        except (ValueError, TelegramError) as exc:
            if isinstance(exc, TelegramError) and exc.status != 400:
                raise
            send("The photo could not be downloaded or delivered.")
