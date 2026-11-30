"""Telegram venue research using readable pages and verified branch evidence."""
from dataclasses import dataclass
import re
import time
from urllib.parse import unquote, urlsplit

import research
from . import public_pages

GROUPS = {
    "address": ("Address", ()),
    "hours": ("Hours", ("regular_hours", "kitchen_hours", "pickup_hours", "delivery_hours")),
    "menu": ("Menu and prices", ("menu_items", "price_examples")),
    "contact": ("Business contact", ()),
    "images": ("Images", ()),
    "amenities": ("Amenities", ("outdoor", "accessibility", "booking", "pets", "smoking")),
}
EMPTY = "I couldn’t confirm the requested venue details."
UNREADABLE_MAP = "Send the venue name or a full Google Maps link that includes its name."
NUMBERED_ADDRESS = re.compile(r"(?<![\w.])(?:#|no\.?\s+|house\s+|ផ្ទះ(?:លេខ)?\s*)?"
                              r"(\d+[a-z]?)\s*,?\s*(?:street|st|road|rd|ផ្លូវ)\.?\s*(\d+[a-z]?)\b", re.I)
PIN = re.compile(r"(?<![\d.])(-?\d{1,2}\.\d{5,})\s*,\s*(-?\d{1,3}\.\d{5,})(?![\d.])")
SHARED = re.compile(r"(?:\ball (?:our )?(?:locations|branches|stores)\b|"
                    r"\b(?:menu|prices) (?:is |are )?available at every (?:location|branch|store)\b)", re.I)
MAP_PIN = re.compile(r"!3d(-?\d{1,2}\.\d+)!4d(-?\d{1,3}\.\d+)")
SOCIAL_LINE = re.compile(r"^(?:Facebook|Instagram):[ \t]+(https://\S+)[ \t]*$", re.I | re.M)


@dataclass(frozen=True)
class Selection:
    fields: tuple
    detailed: bool = False

    @property
    def claims(self):
        return {key for group in self.fields for key in GROUPS[group][1]}


INFO = Selection(tuple(key for key in GROUPS if key != "images"))
FULL = Selection(tuple(GROUPS))
IMAGES = Selection(("images",))


def street_address(value):
    marker = NUMBERED_ADDRESS.search(value)
    return tuple(number.lower() for number in marker.groups()) if marker else ()


def _pin(value):
    match = PIN.search(value)
    if match and abs(float(match[1])) <= 90 and abs(float(match[2])) <= 180:
        return tuple(round(float(token), 5) for token in match.groups())
    return ()


def _contains(text, phrase):
    phrase = research._norm(phrase)
    return bool(phrase) and f" {phrase} " in f" {research._norm(text)} "


def _branch_blocks(body, venue_name, address, pin, quote=""):
    marker = street_address(address)
    blocks = body.splitlines() or [body]
    street_markers = {street_address(match[0]) for match in NUMBERED_ADDRESS.finditer(body)}
    pins = {_pin(match[0]) for match in PIN.finditer(body)} - {()}
    if not (_contains(body, venue_name) and (_contains(body, address)
            or marker and marker in street_markers or pin and pin in pins)):
        return []
    if len(street_markers) < 2 and len(pins) < 2:
        return [body]
    # On location lists, require the quote itself to carry the branch marker.
    if quote and not (marker and street_address(quote) == marker or pin and _pin(quote) == pin
                      or _contains(quote, address)):
        return []
    return [line for line in blocks if _contains(line, address) or marker and street_address(line) == marker
            or pin and _pin(line) == pin]


def _name_matches(query, name):
    generic = {"cafe", "coffee", "restaurant", "shop", "bar", "tea", "the", "specialty"}
    if research._parts(name) - generic and _contains(query, name):
        return True
    brand = re.split(r",|\s+phnom penh\b|\s+ភ្នំពេញ", query, maxsplit=1, flags=re.I)[0]
    tokens = research._parts(brand)
    return bool(tokens - generic and len(research._norm(brand)) >= 2 and _contains(name, brand))


def _source(item, docs):
    identifier = item.get("source_id")
    if isinstance(identifier, str) and re.fullmatch(r"[1-9][0-9]?", identifier):
        identifier = int(identifier)
    return docs.get(identifier) if type(identifier) is int else None


def _business_profiles(venue, group):
    venue_key = "".join(research._norm(venue["name"]).split())
    if len(venue_key) < 4:
        return []
    profiles = {}
    official = research._official_domains() - {"kappy-app.com"}
    for source in group["pages"]:
        if research._trusted_domain(source["url"]) not in official:
            continue
        for match in SOCIAL_LINE.finditer(source["snippet"]):
            profile = public_pages.social_profile(match[1])
            if not profile or not _branch_blocks(source["snippet"], venue["name"], group["address"], group["pin"], match[0]):
                continue
            label, url = profile
            handle = "".join(research._norm(urlsplit(url).path).split())
            if handle in {venue_key, venue_key + "phnompenh", venue_key + "cambodia"}:
                profiles.setdefault(label, {"label": label, "url": url, "sourceUrl": source["url"]})
    return list(profiles.values())


def _evidence_groups(model, docs, query, locality, selection, map_pin):
    groups = []
    explicit = street_address(query)
    for item in model["candidates"][:24]:
        if not isinstance(item, dict):
            continue
        name = research._trim(item.get("name"), 110)
        address = research._trim(item.get("address"), 200)
        src = _source(item, docs)
        if not (src and _name_matches(query, name) and research._locality_matches(locality, address, name)
                and _contains(src["snippet"], name) and _contains(src["snippet"], address)):
            continue
        marker = street_address(address)
        pin = _pin(research._trim(item.get("pin")))
        if pin and not any(_pin(match[0]) == pin for match in PIN.finditer(src["snippet"])):
            pin = ()
        location_blocks = _branch_blocks(src["snippet"], name, address, pin)
        if not any(_contains(block, name) and _contains(block, address) for block in location_blocks):
            continue
        if explicit and explicit != marker or map_pin and pin and map_pin != pin:
            continue
        if not explicit and not map_pin and not research._address_matches(query, address, name):
            continue
        group = next((row for row in groups if research._norm(row["name"]) == research._norm(name)
                      and (not marker or not row["marker"] or marker == row["marker"])
                      and (not pin or not row["pin"] or pin == row["pin"])
                      and ((marker and marker == row["marker"]) or (pin and pin == row["pin"])
                           or research._norm(address) == research._norm(row["address"]))), None)
        if group is None:
            group = {"name": name, "address": address, "addresses": set(), "marker": marker, "pin": pin,
                     "primary": item, "pages": [], "claims": [], "contacts": []}
            groups.append(group)
        group["marker"] = group["marker"] or marker
        group["pin"] = group["pin"] or pin
        group["addresses"].add(address)
        group["pages"].append(src)
        for kind in ("claims", "contacts"):
            values = item.get(kind)
            if isinstance(values, list):
                for value in values[:18]:
                    if isinstance(value, dict) and value not in group[kind]:
                        group[kind].append(value)

    credible = [group for group in groups if group["marker"] or group["pin"]]
    if explicit or map_pin:
        groups = [group for group in groups
                  if (not explicit or group["marker"] == explicit)
                  and (not map_pin or not group["pin"] or group["pin"] == map_pin)]
        if map_pin and not explicit:
            groups = [group for group in groups if group["pin"] == map_pin]
    if len(groups) > 1:
        # A second neighborhood or an uncorroborated address cannot create a branch.
        groups = credible if not (explicit or map_pin) else [group for group in groups if group in credible]
        if len(groups) > 1 and not all(
                (left["marker"] and right["marker"] and left["marker"] != right["marker"]
                 and not (left["pin"] and left["pin"] == right["pin"]))
                or (left["pin"] and right["pin"] and left["pin"] != right["pin"]
                    and (not left["marker"] or not right["marker"] or left["marker"] != right["marker"]))
                for index, left in enumerate(groups) for right in groups[index + 1:]):
            return []

    venues = []
    for group in groups:
        primary = group["primary"]
        pinned_domains = {research._trusted_domain(page["url"]) for page in group["pages"]}

        def source_for(item, documents, name, address):
            source = _source(item, documents)
            if item is candidate:
                return source
            if not source:
                return None
            quote = research._trim(item.get("quote"), 520)
            body = source["snippet"]
            key = item.get("field")
            host = research._trusted_domain(source["url"])
            if key in ("menu_items", "price_examples") and SHARED.search(quote):
                if host in pinned_domains and host in research._official_domains() and _contains(body, name):
                    return source
                return None
            if key in ("regular_hours", "kitchen_hours", "pickup_hours", "delivery_hours") and SHARED.search(quote):
                if not (_contains(quote, address) or group["marker"] and street_address(quote) == group["marker"]
                        or group["pin"] and _pin(quote) == group["pin"]):
                    return None
            if "channel" in item and host not in research._official_domains():
                # Newly discovered businesses need independent corroboration for public business contacts.
                value = research._trim(item.get("value"), 100)
                if item.get("channel") != "business_phone" or not value or not any(
                        research._trusted_domain(page["url"]) != host
                        and _contains(page["snippet"], value)
                        and _branch_blocks(page["snippet"], name, address, group["pin"], value)
                        for page in documents.values()):
                    return None
            return source if any(research._verbatim({"title": "", "snippet": block}, quote)
                                 for block in _branch_blocks(body, name, address, group["pin"], quote)) else None

        claims = [item for item in group["claims"] if isinstance(item.get("field"), str)
                  and item["field"] in selection.claims]
        contacts = group["contacts"] if "contact" in selection.fields else []
        candidate = {**primary, "claims": claims, "contacts": contacts, "photos": []}
        venue = research._validated_venue(candidate, docs, query, locality, evidence=source_for)
        if venue:
            venue["fields"] = [value for value in venue["fields"] if value["status"] in {"official", "reported"}]
            # Retain the checked values and citations internally. Telegram selects display fields separately.
            venue["branchPin"] = group["pin"]
            venue["branchAddress"] = venue["address"]
            if "contact" in selection.fields:
                venue["socialProfiles"] = _business_profiles(venue, group)
            if len({research._norm(address) for address in group["addresses"]}) > 1:
                if physical := NUMBERED_ADDRESS.search(venue["address"]):
                    venue["address"] = f"{physical[0]}, {locality}"
                elif group["pin"]:
                    venue["address"] = f"{group['pin'][0]}, {group['pin'][1]} · {locality}"
                venue["mapsUrl"] = research._map_url(f"{venue['name']}, {venue['address']}")
            venues.append(venue)
    return venues


def _complete(venue, selection):
    labels = {row["label"] for row in venue["fields"]}
    if "hours" in selection.fields and research.FIELDS["regular_hours"] not in labels:
        return False
    if "menu" in selection.fields and not all(research.FIELDS[key] in labels for key in GROUPS["menu"][1]):
        return False
    return all(
        bool(venue["contacts"] or venue.get("socialProfiles")) if group == "contact"
        else any(research.FIELDS[key] in labels for key in GROUPS[group][1])
        for group in selection.fields if group not in {"address", "images"}
    )


def _live(original, query, locality, selection):
    start = time.monotonic()
    try:
        seconds = max(15, min(90, int(research._value("KAPPY_ONBOARDING_SECONDS") or "55")))
    except ValueError:
        seconds = 55
    deadline = start + seconds
    map_match = MAP_PIN.search(unquote(original)) if research.parse_input(original)[0] == "maps" else None
    pin = _pin(",".join(map_match.groups())) if map_match else ()
    model_name = research._value("KAPPY_MODEL_NAME")
    if not model_name or not research._value("KAPPY_MODEL_URL"):
        return {"input": original, "status": "unverified"}
    labels = ", ".join(research.FIELDS[key] for key in sorted(selection.claims))
    variants = [f"{query} {locality}", f"{query} {locality} ភ្នំពេញ ហាងកាហ្វេ"]
    if labels:
        variants[1] += " " + " ".join(GROUPS[group][0] for group in selection.fields if group not in {"address", "images"})
    policy = research.MACHINE_PROMPT.replace("public search snippets", "public page text") + (
        "\nOptional pin: copy literal latitude,longitude from the page if it shows the exact branch. "
        "Use one candidate with all supporting claims across pages when the physical address or pin agrees. "
        "For pages with several locations, include the exact branch marker in each evidence quote. "
        "Quote explicit all-location wording for a shared menu or prices, and explicitly tie hours to the exact branch. "
        "Never use chain-wide hours as defaults. "
        f"Only extract these claim keys: {', '.join(sorted(selection.claims)) or 'none'}. "
        f"Business contacts requested: {'yes' if 'contact' in selection.fields else 'no'}. Omit photos."
    )
    documents, checked, venues, last_count = [], set(), [], 0
    candidates, blocked_hosts = [], set()
    reach_denied = False
    reader_paused = False
    for index, variant in enumerate(variants):
        read_until = min(deadline - 3, start + seconds * (0.44 if index == 0 else 0.82))
        try:
            leads = [] if reach_denied else public_pages.discover(variant, read_until)
        except PermissionError:
            reach_denied = True
            leads = []
        fallback = not reach_denied and (index or not leads)
        if fallback:
            extra = public_pages.searx(variant, read_until)
            leads = leads[:1] + extra[:2] + leads[1:] + extra[2:]
        pass_reads = 0
        for raw in leads:
            if pass_reads >= 3 or time.monotonic() >= read_until:
                break
            url = public_pages.page_url(raw)
            host = urlsplit(url).hostname
            if not url or url in checked or host in blocked_hosts:
                continue
            checked.add(url)
            pass_reads += 1
            try:
                body = public_pages.read(url, min(read_until, time.monotonic() + 8))
            except public_pages.ReachDenied as exc:
                if str(exc) in {"RATE_LIMITED", "BUSY"}:
                    reader_paused = True
                    break
                blocked_hosts.add(host)
                continue
            if len(body) >= 100:
                documents.append({"id": len(documents) + 1, "title": "", "url": url, "snippet": body})
        if len(documents) == last_count or time.monotonic() >= deadline:
            if reader_paused:
                break
            continue
        last_count = len(documents)
        try:
            model = research._ask_model(query, locality, documents, model_name, "", policy=policy,
                                        timeout=min(14, max(0.05, deadline - time.monotonic())))
        except research.ModelOutputError:
            continue
        except research.ProviderError:
            break
        if model:
            candidates.extend(model["candidates"][:12])
            venues = _evidence_groups({"candidates": candidates}, {item["id"]: item for item in documents},
                                      query, locality, selection, pin)
        if reader_paused or venues and all(_complete(venue, selection) for venue in venues):
            break
    if len(venues) > 1:
        return {"input": original, "status": "ambiguous",
                "candidates": [research._candidate(venue["name"], venue["address"]) for venue in venues]}
    if venues:
        return {"input": original, "status": "matched", "venue": venues[0]}
    return {"input": original, "status": "unverified"}


def provider_mode():
    return "live" if research._value("KAPPY_AGENT_REACH_BIN") or research._value("KAPPY_SEARCH_URL") else "demo"


def run(inputs, locality, selection):
    if provider_mode() == "demo":
        return research.research(inputs, locality)
    results = []
    for original in inputs:
        kind, query = research.parse_input(original)
        if kind in {"short", "unsupported"}:
            results.append({"input": original, "status": "unverified", "message": UNREADABLE_MAP})
        else:
            results.append(_live(original, research._trim(query, research.MAX_QUERY), locality, selection))
    return {"mode": "live", "results": results}
