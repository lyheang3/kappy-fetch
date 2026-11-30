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
from scout.telegram_messages import HELP, format_result
from scout.telegram_transport import TelegramError
from server import RequestProblem
from .export import brief_csv
from .images import fetch_photo, image_links
from .models import Branch, ImportBatch, Lead, PhotoReference
from .service import PLACE_ID, address_key, clean, key, name_key, search

TTL = 15 * 60
PROMPT = "Send a venue name or full Maps link. Optional filters: name | district=boeung-keng-kang | batch=batch-key."


class CatalogChat:
    def __init__(self, client):
        self.client = client
        self.choices = OrderedDict()
        self.prompts = OrderedDict()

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

        def attach(kind, content, caption=""):
            if self.active(user, generation):
                self.client.attach(chat_id, kind, content, caption)

        try:
            if callback is not None:
                callback_id = callback.get("id")
                if not isinstance(callback_id, str) or not 1 <= len(callback_id) <= 128:
                    return True
                action, data = self._take(self.choices, text.removeprefix("v:"), owner) if text.startswith("v:") else ("", ())
                if not self.active(user, generation):
                    return True
                self.client.answer(callback_id, "" if action else "Selection expired. Send /search or /images.")
                if action == "prompt":
                    self._prompt(owner, *data, send)
                elif action == "batches":
                    self._batches(send)
                elif action == "branch":
                    self._branch(user, *data, send, attach)
                elif action == "web":
                    self._research(user, data[0], None, data[1], send, attach)
                elif action == "confirmed":
                    self._deliver(user, *data, send, attach)
                elif action == "photo":
                    photo = PhotoReference.objects.filter(pk=data[0], active=True, branch__closed=False).first()
                    if photo:
                        self._photo(user, photo, send, attach)
                return True

            parts = text.strip().split(maxsplit=1)
            command = parts[0] if parts else ""
            if command in {"/start", "/help", "/search", "/info", "/images", "/maps", "/batches"}:
                self._take(self.prompts, chat_id, owner)
                if command in {"/start", "/help"}:
                    send(HELP + "\n\nUse /search for a venue brief, /info for text only, /images for photos, "
                         "or /batches to choose an import.",
                         [("Search venues", "prompt", ("search", "")), ("Information only", "prompt", ("info", "")),
                          ("Find photos", "prompt", ("images", "")),
                          ("Browse batches", "batches", ())])
                elif command == "/batches":
                    self._batches(send)
                else:
                    mode = {"/images": "images", "/info": "info"}.get(command, "search")
                    if len(parts) == 1:
                        self._prompt(owner, mode, "", send)
                    else:
                        self._query(user, parts[1], mode, "", send)
                return True
            if not command.startswith("/"):
                mode, data = self._take(self.prompts, chat_id, owner)
                if mode:
                    self._query(user, text, mode, data[0], send)
                    return True
            return False
        except RequestProblem as exc:
            send(exc.message)
        except DatabaseError:
            send("The catalog is unavailable. You can still use /research with a name or full Maps link.")
        except (ValueError, research.ProviderError):
            send("Could not complete this catalog request. Check the name, full Maps link or filters, then try again.")
        return True

    def _prompt(self, owner, mode, batch, send):
        self._remember(self.prompts, owner[1], owner, mode, (batch,), 128)
        send(f"Batch: {batch}\n{PROMPT}" if batch else PROMPT)

    def _batches(self, send):
        verified = Lead.objects.filter(batch=OuterRef("pk"), review="verified", branch__closed=False)
        batches = list(ImportBatch.objects.filter(Exists(verified)).order_by("-acquired_on", "key")[:8])
        send("Choose a batch, then search by name." if batches else "No reviewed batches yet. Use /search to search the web.",
             [(f"{item.district} · {item.key}", "prompt", ("search", item.key)) for item in batches])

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
        actions = [(f"{row.name[:42]} · {row.address[:33]}",
                    "branch", (row.pk, mode)) for row in candidates]
        if mode != "images":
            actions.append(("Search the web", "web", (query, mode)))
        actions.extend([("Try again", "prompt", (mode, batch)), ("Paste Maps link", "prompt", (mode, batch))])
        if mode == "images" and not candidates:
            self._images(user, hint, None, send)
        send(("Confirm the exact branch by name and address. Refine the name or filter if needed."
              if candidates else "No verified catalog match in these filters.") + (f" Batch: {batch}." if batch else ""), actions)

    def _branch(self, user, branch_id, mode, send, attach):
        branch = Branch.objects.filter(pk=branch_id, closed=False).first()
        if not branch:
            send("This branch is no longer available. Start a new search.")
            return
        query = f"{branch.name}, {branch.address}"
        if mode == "images":
            self._images(user, query, branch, send)
        else:
            self._research(user, query, branch, mode, send, attach)

    def _research(self, user, query, branch, requested, send, attach):
        result = run_research(user, [query], "Phnom Penh", independent_sources=True)
        row = result["results"][0]
        if row["status"] == "ambiguous":
            send("Several branches match. Select an exact address.",
                 [(f"{item['name'][:42]} · {item['address'][:33]}", "web", (item["query"], requested))
                  for item in row["candidates"][:8]])
        elif row["status"] != "matched":
            for text in format_result(result):
                send(text)
        elif not branch:
            venue = row["venue"]
            send(f"Confirm this branch.\n{venue['name']}\n{venue['address']}",
                 [("Confirm branch", "confirmed", (self._export_venue(venue), result["mode"], None, requested)),
                  ("Try again", "prompt", (requested, ""))])
        elif self._same_branch(branch, row["venue"]):
            self._deliver(user, self._export_venue(row["venue"]), result["mode"], branch.pk, requested, send, attach)
        else:
            send("The research returned a different branch. No brief was exported. Try its exact Maps link.",
                 [("Try again", "prompt", (requested, ""))])

    @staticmethod
    def _same_branch(branch, venue):
        suffixes = ["phnom penh", "cambodia", name_key(branch.district)]
        if branch.district == "boeung-keng-kang":
            suffixes += ["bkk1", "bkk 1", "bkk2", "bkk 2", "bkk3", "bkk 3"]
        city_tail = r" phnom penh(?: \d{5,6})?(?: cambodia)?$"
        incoming = re.sub(city_tail, "", address_key(venue["address"]))
        expected = re.sub(city_tail, "", branch.address_key)
        while True:
            matching = next((tail for tail in suffixes if incoming.endswith(" " + tail) and
                             not expected.endswith(" " + tail)), None)
            if not matching:
                break
            incoming = incoming[:-(len(matching) + 1)]
        name = name_key(venue["name"])
        return bool(expected and incoming == expected and (venue["id"] == branch.key or name == branch.name_key
                    or branch.aliases.filter(name_key=name).exists()))

    @staticmethod
    def _export_venue(venue):
        fields = ("name", "address", "id", "checkedAt", "fields", "contacts", "sources", "category", "summary", "website")
        return {field: venue[field] for field in fields}

    def _deliver(self, user, venue, mode, branch_id, requested, send, attach):
        branch = Branch.objects.filter(pk=branch_id, closed=False).first() if branch_id else None
        if branch_id and not branch:
            send("This branch is no longer available. Start a new search.")
            return
        if branch:
            venue = {**venue, "id": branch.key, "sources": [*venue["sources"], {
                "title": "Catalog branch verification" + (" · © OpenStreetMap contributors"
                            if urlsplit(branch.source_url).hostname == "www.openstreetmap.org" else ""),
                "url": branch.source_url,
            }]}
        if requested == "info":
            for text in format_result({"mode": mode, "results": [{"status": "matched", "venue": {**venue, "photos": []}}]}):
                send(text)
            return
        send(f"{venue['name']}\n{venue['address']}\n{mode.title()} · Checked {venue['checkedAt']}")
        attach("document", brief_csv(venue, mode), "Sourced venue brief")
        photo = branch.photo_refs.filter(active=True).order_by("pk").first() if branch else None
        if photo:
            try:
                self._photo(user, photo, send, attach)
            except RequestProblem as exc:
                send(exc.message)
        else:
            self._images(user, f"{venue['name']}, {venue['address']}", branch, send)

    def _images(self, user, query, branch, send):
        if limited(f"catalog-images:{user.pk}", 8) or limited("catalog-images-global", 40, 3600):
            send("Image search limit reached. Try again later.")
            return
        references = list(branch.photo_refs.filter(active=True).order_by("pk")[:5]) if branch else []
        try:
            links = image_links(f"{query} Phnom Penh storefront")
        except research.ProviderError:
            links = {}
        entries = [f"{title}\n{url}" for url, title in links.items()]
        if not entries:
            entries = ["Open venue photos on Google Maps\n" + research._map_url(f"{query}, Phnom Penh")]
        send("Photo sources · check the branch and reuse rights\n\n" + "\n\n".join(entries),
             [(f"Send approved photo {index}", "photo", (photo.pk,)) for index, photo in enumerate(references, 1)])

    def _photo(self, user, photo, send, attach):
        if limited(f"catalog-photos:{user.pk}", 5) or limited("catalog-photos-global", 30, 3600):
            raise RequestProblem(429, "Photo delivery limit reached. Try again later.")
        caption = f"{photo.credit} · {photo.license}"
        credit = f"{caption}\n{photo.source_url}\nPermission: {photo.permission_url}"
        fits = len(credit.encode("utf-16-le")) <= 2048
        try:
            content = fetch_photo(photo.image_url)
            if not PhotoReference.objects.filter(pk=photo.pk, active=True, branch__closed=False).exists():
                send("This photo is no longer approved for delivery.")
                return
            attach("photo", content, credit if fits else caption)
        except (ValueError, TelegramError) as exc:
            if isinstance(exc, TelegramError) and exc.status != 400:
                raise
            send("The photo could not be downloaded or delivered.\n" + (credit if fits else caption))
        else:
            if fits:
                return
        if not fits:
            send(f"Photo source\n{photo.source_url}")
            send(f"Reuse permission\n{photo.permission_url}")
