from collections import OrderedDict
import re
import secrets
import time
from urllib.parse import parse_qs, urlsplit

from django.db import DatabaseError
from django.db.models import Exists, OuterRef

import research
from scout.models import Access
from scout.research_service import limited, run_research
from scout.onboarding import EMPTY, FULL, GROUPS, IMAGES, INFO, Selection, street_address
from scout.telegram_messages import HELP, display_venue, format_result, plain, venue_reply
from scout.telegram_transport import TelegramError
from server import RequestProblem
from .export import brief_csv
from .images import fetch_photo, find_images
from .models import Branch, ImportBatch, Lead, PhotoReference
from .service import PLACE_ID, address_key, clean, key, name_key, search

TTL = 15 * 60
PROMPT = "Send a venue name or full Google Maps link."
NO_PHOTO = "I couldn’t confirm a photo for this branch."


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
            token = secrets.token_urlsafe(16)
            self._remember(self.choices, token, owner, action, data, 256)
            keyboard.append([{"text": label[:80], "callback_data": "v:" + token}])
        return keyboard

    def handle(self, user, chat_id, generation, text, callback=None):
        owner = (user.pk, chat_id, generation)

        def send(message, options=()):
            if self.active(user, generation):
                self.client.send(chat_id, message, self._buttons(owner, options) if options else None)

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
                self.client.answer(callback_id, "" if action else "Selection expired. Send /start to try again.")
                if action == "prompt":
                    self._prompt(owner, *data, send)
                elif action == "custom":
                    self._take(self.prompts, chat_id, owner)
                    self._custom(owner, Selection(()), send)
                elif action == "custom-choice":
                    _, choice = data
                    selection = current[3]
                    if choice == "cancel":
                        self.custom.pop(owner, None)
                        send("Custom research cancelled.")
                    elif choice == "run" and selection.fields:
                        self.custom.pop(owner, None)
                        self._prompt(owner, selection, "", send)
                    elif choice in ("concise", "detailed"):
                        self._custom(owner, Selection(selection.fields, choice == "detailed"), send)
                    elif choice in GROUPS:
                        fields = set(selection.fields) ^ {choice}
                        self._custom(owner, Selection(tuple(key for key in GROUPS if key in fields), selection.detailed), send)
                elif action == "batches":
                    self._batches(send)
                elif action == "branch":
                    self._branch(user, *data, send, attach)
                elif action == "web":
                    query, selection = data
                    if selection.fields == IMAGES.fields:
                        _, hint = research.parse_input(query)
                        self._images(user, hint, None, send, attach)
                    else:
                        self._research(user, query, None, selection, send, attach)
                elif action == "photo":
                    photo = PhotoReference.objects.filter(pk=data[0], active=True, branch__closed=False).first()
                    if photo:
                        self._photo(user, photo, send, attach)
                    else:
                        send("This photo is no longer approved for delivery.")
                return True

            parts = text.strip().split(maxsplit=1)
            command = parts[0] if parts else ""
            if command in {"/start", "/help", "/search", "/info", "/images", "/maps", "/batches", "/custom", "/cancel"}:
                self._take(self.prompts, chat_id, owner)
                self.custom.pop(owner, None)
                for token in [token for token, entry in self.choices.items() if entry[1] == owner]:
                    self.choices.pop(token)
                if command in {"/start", "/help"}:
                    send(HELP + "\n\nUse /search for Full, /info for Information only, /images for Image only, "
                         "or /custom to choose fields.",
                         [("Search venues · Full", "prompt", (FULL, "")), ("Information only", "prompt", (INFO, "")),
                          ("Image only", "prompt", (IMAGES, "")), ("Custom", "custom", ()),
                          ("Browse batches", "batches", ())])
                elif command == "/batches":
                    self._batches(send)
                elif command == "/custom":
                    self._custom(owner, Selection(()), send)
                elif command == "/cancel":
                    send("Research selection cleared.")
                else:
                    mode = {"/images": IMAGES, "/info": INFO}.get(command, FULL)
                    if len(parts) == 1:
                        self._prompt(owner, mode, "", send)
                    else:
                        self._query(user, parts[1], mode, "", send)
                return True
            if not command.startswith("/"):
                pending = self.prompts.get(chat_id)
                mode, data = self._take(self.prompts, chat_id, owner)
                if mode:
                    self._query(user, text, mode, data[0], send)
                    return True
                if pending and pending[1] == owner:
                    send("Selection expired. Send /start to try again.")
                    return True
                if (draft := self.custom.get(owner)) and draft[0] > time.monotonic():
                    send("Tap Run to apply your custom selection.")
                    return True
            return False
        except RequestProblem as exc:
            send(exc.message)
        except DatabaseError:
            send("The catalog is unavailable. You can still use /research with a name or full Maps link.")
        except (ValueError, research.ProviderError):
            send("Could not complete this catalog request. Check the name, full Maps link or filters, then try again.")
        return True

    def _custom(self, owner, selection, send):
        revision = secrets.token_urlsafe(12)
        self.custom.pop(owner, None)
        self._remember(self.custom, owner, owner, revision, selection, 64)
        labels = ", ".join(GROUPS[key][0] for key in selection.fields) or "No fields selected"
        detail = "Detailed" if selection.detailed else "Concise"
        options = [(f"{'✓' if key in selection.fields else '+'} {label}", "custom-choice", (revision, key))
                   for key, (label, _) in GROUPS.items()]
        options.extend((name, "custom-choice", (revision, name.lower())) for name in ("Concise", "Detailed"))
        if selection.fields:
            options.append(("Run", "custom-choice", (revision, "run")))
        options.append(("Cancel", "custom-choice", (revision, "cancel")))
        send(f"Custom research\n{labels}\n{detail}", options)

    def _prompt(self, owner, mode, batch, send):
        self._remember(self.prompts, owner[1], owner, mode, (batch,), 128)
        send(f"Batch: {batch}\n{PROMPT}" if batch else PROMPT)

    def _batches(self, send):
        verified = Lead.objects.filter(batch=OuterRef("pk"), review="verified", branch__closed=False)
        batches = list(ImportBatch.objects.filter(Exists(verified)).order_by("-acquired_on", "key")[:8])
        send("Choose a batch, then search by name." if batches else "No reviewed batches yet. Use /search to search the web.",
             [(f"{item.district} · {item.key}", "prompt", (FULL, item.key)) for item in batches])

    def _query(self, user, value, mode, batch, send):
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
        query = clean(query, 2048)
        kind, hint = research.parse_input(query)
        candidates = []
        place_id = ""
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
        if not candidates:
            if kind == "unsupported" or kind == "short" and not hint:
                send("Send a venue name and street, or a full Maps link with a venue name.",
                     [("Try again", "prompt", (mode, batch))])
                return
            candidates = search(hint[:150], district=district, batch=batch)
        actions = [(f"{plain(row.name, 42)} · {plain(row.address, 33)}",
                    "branch", (row.pk, mode)) for row in candidates]
        actions.append(("Search the web", "web", (query, mode)))
        actions.extend([("Try again", "prompt", (mode, batch)), ("Paste Maps link", "prompt", (mode, batch))])
        summary = ("Choose a venue by name and address." if len(candidates) > 1 else
                   "One verified catalog match." if candidates else "No verified catalog match in these filters.")
        send(summary + (f" Batch: {batch}." if batch else ""), actions)

    def _branch(self, user, branch_id, mode, send, attach):
        branch = Branch.objects.filter(pk=branch_id, closed=False).first()
        if not branch:
            send("This branch is no longer available. Start a new search.")
            return
        query = f"{branch.name}, {branch.address}"
        if mode.fields == IMAGES.fields:
            self._images(user, query, branch, send, attach)
        else:
            self._research(user, query, branch, mode, send, attach)

    def _research(self, user, query, branch, requested, send, attach):
        result = run_research(user, [query], "Phnom Penh", selection=requested)
        row = result["results"][0]
        if row["status"] == "ambiguous":
            send("Several branches match. Select an exact address.",
                 [(f"{plain(item['name'], 42)} · {plain(item['address'], 33)}", "web", (item["query"], requested))
                  for item in row["candidates"][:8]])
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
        return bool(expected and (incoming == expected or marker and marker == street_address(venue["address"]))
                    and (venue["id"] == branch.key or name == branch.name_key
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
                     {"text": "Permission" if preview else "License", "url": photo.permission_url}]]
        try:
            content = fetch_photo(photo.image_url)
            if photo.pk and not PhotoReference.objects.filter(pk=photo.pk, active=True, branch__closed=False).exists():
                send("This photo is no longer approved for delivery.")
                return
            attach("photo", content, caption, keyboard=keyboard)
        except (ValueError, TelegramError) as exc:
            if isinstance(exc, TelegramError) and exc.status != 400:
                raise
            send("The photo could not be downloaded or delivered.")
