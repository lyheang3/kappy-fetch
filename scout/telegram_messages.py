"""Plain-text Telegram input and onboarding replies."""
import re
import time
import unicodedata
from http.client import HTTPException
from urllib.parse import urljoin, urlsplit

import research
from .onboarding import EMPTY, FULL, GROUPS, INFO, UNREADABLE_MAP
from .public_pages import PublicHTTPSConnection, page_url, social_profile

HELP = (
    "Send a venue name in Khmer or English, or a full Google Maps link. "
    "For a batch, put one venue on each line.\n\n"
    "Example\n/research WILD Phnom Penh\n\n"
    "Research defaults to Phnom Penh. For another city, put /near and the city on the first line, "
    "then the venue on the next line."
)

LINK = re.compile(r"(?i)(?:\b[a-z][a-z\d+.-]*://|\bwww\.)[^\s<>]+|"
                  r"(?<![@\w.])(?:[a-z0-9-]+\.)+(?:[a-z]{2,63})(?:/[^\s<>]*)?\b")
CLOCK = r"(?:(?:[01]?\d|2[0-3])[:h][0-5]\d(?:\s*[ap]\.?m\.?)?|(?:0?[1-9]|1[0-2])\s*[ap]\.?m\.?|noon|midnight)"
OPEN_WINDOW = re.compile(rf"(?<!\d){CLOCK}\s*(?:[–—-]|\bto\b|ដល់)\s*(?:{CLOCK}|24:00)(?!\d)|\b24\s*(?:hours|/\s*7)\b",
                         re.I)
KHMER_DIGITS = str.maketrans("០១២៣៤៥៦៧៨៩", "0123456789")
SOURCED = {"official", "reported", "public"}
MAPS_STATUS = {
    "OPERATIONAL": "Operational",
    "CLOSED_TEMPORARILY": "Temporarily closed",
    "CLOSED_PERMANENTLY": "Permanently closed",
    "FUTURE_OPENING": "Opening in the future",
}
MAPS_PRICES = {
    "PRICE_LEVEL_FREE": "Free",
    "PRICE_LEVEL_INEXPENSIVE": "Inexpensive",
    "PRICE_LEVEL_MODERATE": "Moderate",
    "PRICE_LEVEL_EXPENSIVE": "Expensive",
    "PRICE_LEVEL_VERY_EXPENSIVE": "Very expensive",
}


def plain(value, limit=210):
    value = "".join(char for char in unicodedata.normalize("NFKC", str(value))
                    if unicodedata.category(char) not in {"Cf", "Cs"})
    return " ".join(LINK.sub("", value).split())[:limit].strip()


def parse_message(text):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Send a venue name or a full Google Maps link.")
    text = text.strip()
    locality = "Phnom Penh"
    if text.startswith("/"):
        command, *args = text.split(maxsplit=1)
        if command in ("/help", "/start"):
            return [], locality
        if command == "/near":
            header, _, venues = text.partition("\n")
            locality = header[len("/near"):].strip()
            if not locality or not venues.strip():
                raise ValueError("Put /near and the city on the first line, then a venue on the next line.")
            text = venues
        elif command == "/research":
            if not args:
                raise ValueError("After /research, enter a venue name or a full Google Maps link.")
            text = args[0]
        else:
            raise ValueError("Use /research with a venue name, or /help for an example.")
    return [line.strip() for line in text.split("\n") if line.strip()], locality


def expand_maps_share(value):
    """Follow a few public Google short-link redirects without reading Maps content."""
    if research.parse_input(value)[0] != "short":
        return value
    target = value if "://" in value else "https://" + value
    deadline = time.monotonic() + 5
    for _ in range(3):
        public = research._public_url(target)
        parts = urlsplit(public)
        timeout = deadline - time.monotonic()
        if (parts.scheme != "https" or parts.port not in (None, 443) or
                parts.hostname not in research.SHORT_HOSTS or timeout <= 0
                or parts.hostname == "goo.gl" and not parts.path.startswith("/maps/")):
            break
        connection = PublicHTTPSConnection(parts.hostname, timeout=timeout)
        try:
            path = parts.path + ("?" + parts.query if parts.query else "")
            connection.request("GET", path, headers={"User-Agent": "KAPPY-Prospecting/0.1"})
            with connection.getresponse() as response:
                if response.status not in {301, 302, 303, 307, 308} or not (location := response.getheader("Location")):
                    break
            target = urljoin(public, location)
            kind, _ = research.parse_input(target)
            if research._public_url(target) and (
                    kind == "maps" or kind == "short" and urlsplit(target).hostname in research.MAP_HOSTS):
                return target
        except (OSError, HTTPException, ValueError):
            break
        finally:
            connection.close()
    return value


def display_venue(venue, selection):
    """Select supported values and keep source strings out of all Telegram payloads."""
    rows = []
    for group in selection.fields:
        for key in GROUPS[group][1]:
            label = research.FIELDS[key]
            matches = [field for field in venue["fields"] if field["label"] == label
                       and field["status"] in SOURCED and plain(field["value"])]
            cap = 4 if selection.detailed else 1
            rows.extend({**field, "value": plain(field["value"]), "sourceUrl": ""} for field in matches[:cap])
    contacts = []
    if "contact" in selection.fields:
        for row in venue["contacts"][:6 if selection.detailed else 2]:
            if plain(row["value"]):
                contacts.append({**row, "value": plain(row["value"]), "name": plain(row["name"]),
                                 "role": plain(row["role"]), "channel": plain(row["channel"]), "sourceUrl": ""})
    return {**venue, "name": plain(venue["name"]), "address": plain(venue["address"]) if "address" in selection.fields else "",
            "fields": rows, "contacts": contacts, "sources": [], "photos": [], "website": "", "mapsUrl": ""}


def venue_reply(venue, mode):
    details = [venue["address"], *(f"{row['label']} · {row['value']}" for row in venue["fields"]),
               *(f"{row['role']} · {' '.join(filter(None, (row['name'], row['value'])))}" for row in venue["contacts"])]
    details = list(filter(None, details))
    if not details:
        return EMPTY
    heading = [venue["name"]]
    if mode == "demo":
        heading.append("Demo record")
    return "\n".join([*heading, *details])[:1980]


def compact_venue(venue, locality, mode, rating=None, selection=FULL):
    name = plain(venue["name"], 110)
    lines = [f"☕ {name}"]
    if mode == "demo":
        lines.append("Demo record")
    if "address" in selection.fields and (address := plain(venue["address"])):
        lines.append(f"📍 {address}")
    if "hours" in selection.fields:
        for field in venue["fields"]:
            if field["label"] != research.FIELDS["regular_hours"] or field["status"] != "official":
                continue
            hours = plain(field["value"], 160)
            if OPEN_WINDOW.search(hours.translate(KHMER_DIGITS)):
                lines.append(f"Walk-in · {hours}")
                break
    value = (rating or {}).get("rating")
    if type(value) in (int, float) and 1 <= value <= 5:
        providers = [plain(source["name"], 100) for source in rating.get("attributions", [])]
        if all(providers):
            lines.extend(("", f"⭐ {value:g} · Google Maps" + (f" · {', '.join(providers)}" if providers else "")))
    return "\n".join(lines)


def _contact_parts(venue, selection):
    if "contact" not in selection.fields:
        return [], []
    contacts = {}
    for row in venue["contacts"]:
        channel = row["channel"]
        if channel not in ("Business phone", "Business email") or not page_url(row.get("sourceUrl")):
            continue
        value = plain(row["value"], 105)
        if value:
            label = "Email" if channel == "Business email" else (plain(row["role"], 38) or "Phone")
            contacts.setdefault(value, f"{label} · {value}")
    profiles = dict(profile for row in venue.get("socialProfiles", ()) if (profile := social_profile(row.get("url"))))
    return list(contacts.values())[:4 if selection.detailed else 2], [
        {"text": label, "url": url} for label, url in profiles.items()
    ]


def _menu_parts(venue, selection):
    if "menu" not in selection.fields:
        return [], []
    labels = {research.FIELDS[field] for field in GROUPS["menu"][1]}
    fields = [field for field in venue["fields"] if field["label"] in labels
              and field["status"] in SOURCED and plain(field["value"])]
    source = next((url for field in fields if (url := page_url(field.get("sourceUrl")))), "")
    lines = list(dict.fromkeys(plain(field["value"], 160) for field in fields))
    return lines[:4 if selection.detailed else 2], ([{"text": "Menu source", "url": source}] if source else [])


def _venue_detail_rows(venue, selection, *, exclude=()):
    rows = []
    category = plain(venue.get("category") or "", 70)
    if category and category.casefold() != "venue":
        rows.append(category)
    excluded = {research.FIELDS[key] for key in (*GROUPS["menu"][1], "regular_hours", *exclude)}
    for field in display_venue(venue, selection)["fields"]:
        if field["label"] not in excluded:
            qualifier = " (reported)" if field["status"] == "reported" else ""
            rows.append(f"{field['label']}{qualifier} · {plain(field['value'], 125)}")
    return rows[:8 if selection.detailed else 5]


def _bounded_lines(lines, remaining):
    result = []
    for line in lines:
        length = len(line.encode("utf-16-le")) // 2 + 1
        if length <= remaining:
            result.append(line)
            remaining -= length
    return result


def card_details(venue, selection=FULL):
    """Show known independent evidence in the main reply and label its links."""
    contacts, links = _contact_parts(venue, selection)
    menu, menu_links = _menu_parts(venue, selection)
    website = page_url(venue.get("website"))
    links.extend(menu_links)
    if "menu" in selection.fields and not menu_links and website:
        source = next((url for item in venue.get("sources", ())
                       if "menu" in research._norm(item.get("title") or "").split()
                       and (url := page_url(item.get("url")))
                       and research._trusted_domain(url) == research._trusted_domain(website)), "")
        if source:
            links.append({"text": "Open venue menu", "url": source})
    if "contact" in selection.fields and website:
        links.append({"text": "Venue website", "url": website})
    details = _venue_detail_rows(venue, selection, exclude=("partner", "pets", "smoking"))
    rows = [*details, *contacts, *(f"Menu · {item}" for item in menu)]
    return _bounded_lines(rows, 950), links


def maps_details(place, selection=FULL, *, include_identity=True):
    """Keep Places fields and their attribution together in the displayed message."""
    rows, links = [], []
    if include_identity and (name := plain(place.get("name") or "", 110)):
        rows.append(name)
    if "address" in selection.fields and include_identity and (address := plain(place.get("address") or "", 210)):
        rows.append(f"📍 {address}")
    if "contact" in selection.fields:
        if phone := plain(place.get("phone") or "", 35):
            rows.append(f"Phone · {phone}")
        if website := page_url(place.get("website")):
            links.append({"text": "Website from Google Maps", "url": website})
    if status := MAPS_STATUS.get(place.get("businessStatus")):
        rows.append(f"Status · {status}")
    if category := plain(place.get("category") or "", 70):
        rows.append(category)
    if price := MAPS_PRICES.get(place.get("priceLevel")):
        rows.append(f"Price · {price}")
    rating = place.get("rating")
    if type(rating) in (int, float) and 1 <= rating <= 5:
        count = place.get("ratingCount")
        count_text = f" ({count:,} ratings)" if type(count) is int and count > 0 else ""
        rows.append(f"⭐ {rating:g}{count_text}")
    if "hours" in selection.fields:
        hours = [label for value in place.get("hours", ())[:7] if (label := plain(value, 96))]
        if hours:
            rows.extend(["Regular hours", *hours])
    if not rows and not links:
        return [], []
    providers = []
    for row in place.get("attributions", ()):
        supplied = row.get("name") or ""
        name = supplied if re.fullmatch(r"[\w-]+\.[a-zA-Z]{2,8}", supplied) else plain(supplied, 75)
        if name:
            providers.append(name)
            if url := page_url(row.get("url")):
                links.append({"text": name, "url": url})
    lines = ["Google Maps", *_bounded_lines(rows, 1200)]
    if providers:
        lines.append(f"Data providers · {', '.join(dict.fromkeys(providers))}")
    for label, key in (("Terms", "termsUrl"), ("Privacy", "privacyUrl")):
        if url := page_url(place.get(key)):
            links.append({"text": label, "url": url})
    return lines, links


def format_result(result, locality="Phnom Penh", selection=INFO):
    replies = []
    for row in result["results"]:
        status = row["status"]
        if status == "matched":
            replies.append(venue_reply(display_venue(row["venue"], selection), result["mode"]))
        elif status == "ambiguous":
            prefix = "/research " if locality == "Phnom Penh" else f"/near {plain(locality, 120)}\n"
            options = [prefix + plain(item["name"] + ", " + item["address"], 250) for item in row["candidates"][:6]]
            replies.append("Choose the exact branch.\n" + "\n".join(options))
        else:
            kind = research.parse_input(row.get("input", ""))[0]
            replies.append(UNREADABLE_MAP if kind in {"short", "unsupported"} else EMPTY)
    return replies
