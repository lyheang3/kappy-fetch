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


def detail_reply(venue, section, selection=FULL):
    name = plain(venue["name"], 110)
    if section == "contacts":
        if "contact" not in selection.fields:
            return "No verified business contacts.", []
        cap = 6 if selection.detailed else 2
        phones = dict.fromkeys(f"{plain(row['role'])} · {plain(row['value'])}"
                              for row in venue["contacts"] if row["channel"] == "Business phone")
        social = []
        for row in venue.get("socialProfiles", ()):
            if profile := social_profile(row.get("url")):
                button = {"text": profile[0], "url": profile[1]}
                if button not in social:
                    social.append(button)
        if phones or social:
            return "\n".join([f"Contacts · {name}", *list(phones)[:cap]]), [social] if social else []
        return "No verified business contacts.", []
    if section == "menu":
        if "menu" not in selection.fields:
            return "No verified menu found.", []
        labels = {research.FIELDS[field] for field in GROUPS["menu"][1]}
        fields = [field for field in venue["fields"] if field["label"] in labels
                  and field["status"] in SOURCED and plain(field["value"])]
        if fields:
            lines = list(dict.fromkeys(plain(field["value"], 190) for field in fields))
            source = next((url for field in fields if (url := page_url(field.get("sourceUrl")))), "")
            return "\n".join([f"Menu · {name}", *lines[:4 if selection.detailed else 2]]), (
                [[{"text": "Menu source", "url": source}]] if source else [])
        return "No verified menu found.", []
    if section == "details":
        rows = []
        category = plain(venue.get("category") or "", 70)
        if category and category.casefold() != "venue":
            rows.append(category)
        hours = research.FIELDS["regular_hours"]
        for field in display_venue(venue, selection)["fields"]:
            label = field["label"]
            if label == hours or label in {research.FIELDS[key] for key in GROUPS["menu"][1]}:
                continue
            rows.append(f"{label} · {field['value']}")
        if rows:
            return "\n".join([f"Details · {name}", *rows[:8]]), []
        return "No other verified details found.", []
    raise ValueError("Unknown venue detail section.")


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
