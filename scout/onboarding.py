"""Telegram venue research using readable pages and verified branch evidence."""
from dataclasses import dataclass
import logging
import re
import time
from urllib.parse import parse_qs, unquote, urlencode, urlsplit

import research
from . import public_pages

LOG = logging.getLogger(__name__)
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
                              r"(\d+[a-z]{0,3})\s*,?\s*(?:street|st|road|rd|ផ្លូវ)\.?\s*(\d+[a-z]?)\b", re.I)
NUMBERED_STREET = re.compile(r"(?<!\w)(?:street|st|road|rd|ផ្លូវ)\.?\s*(\d+[a-z]?)\b", re.I)
POSTCODE = re.compile(r"(?<!\w)\d{6}(?!\w)")
PIN = re.compile(r"(?<![\d.])(-?\d{1,2}\.\d{5,})\s*,\s*(-?\d{1,3}\.\d{5,})(?![\d.])")
SHARED = re.compile(r"(?:\ball (?:our )?(?:locations|branches|stores)\b|"
                    r"\b(?:menu|prices) (?:is |are )?available at every (?:location|branch|store)\b)", re.I)
MAP_PIN = re.compile(r"!3d(-?\d{1,2}\.\d+)!4d(-?\d{1,3}\.\d+)")
SOCIAL_LINE = re.compile(r"^(?:Facebook|Instagram):[ \t]+(https://\S+)[ \t]*$", re.I | re.M)
PLACE_WORD = re.compile(r"\b(?:street|st|rue|road|rd|avenue|ave|boulevard|quay|mall|market|hotel|tower|building)\b|ផ្លូវ|អគារ")
STREET_WORD = re.compile(r"\b(?:street|st|rue|road|rd|avenue|ave|boulevard)\b")
BUILDING_WORD = re.compile(r"\b(?:mall|market|hotel|tower|building)\b|អគារ")
UNIT_WORD = re.compile(r"\b(?:unit|suite|shop|lot)\s+([a-z]*\d\w*|[a-z])\b")
KNOWN_CITIES = ("phnom penh", "siem reap", "battambang")
PLACE_ID = re.compile(r"[A-Za-z0-9_-]{5,255}")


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


def _address_number(number):
    return "".join(str(int(char)) if char.isdecimal() else char.lower() for char in number)


def street_address(value):
    marker = NUMBERED_ADDRESS.search(value)
    return tuple(map(_address_number, marker.groups())) if marker else ()


def _street_qualifier_matches(requested, street, address, marker):
    if not marker or marker[1] != _address_number(street[1]):
        return False
    # Maps may supply a postcode even when an independent branch page omits it.
    expected_codes = {_address_number(code) for code in POSTCODE.findall(requested)}
    actual_codes = {_address_number(code) for code in POSTCODE.findall(address)}
    if expected_codes and actual_codes and expected_codes.isdisjoint(actual_codes):
        return False
    areas = requested[:street.start()] + "," + requested[street.end():]
    return research._locality_matches(POSTCODE.sub("", areas), address, "")


def _pin(value):
    match = PIN.search(value)
    if match and abs(float(match[1])) <= 90 and abs(float(match[2])) <= 180:
        return tuple(round(float(token), 5) for token in match.groups())
    return ()


def _maps_listing(value):
    if research.parse_input(value)[0] != "maps":
        return None
    return urlsplit(research._public_url(value if "://" in value else "https://" + value))


def maps_pin(value):
    """Read coordinates attached to a listing, rather than its map viewport."""
    listing = _maps_listing(value)
    match = MAP_PIN.search(unquote(listing.path)) if listing else None
    return _pin(",".join(match.groups())) if match else ()


def _maps_place_id(listing):
    if listing:
        value = (parse_qs(listing.query, max_num_fields=40).get("query_place_id") or [""])[0]
        if PLACE_ID.fullmatch(value):
            return value
    return ""


def _named_site(address):
    first = research._norm(address.split(",", 1)[0])
    if PLACE_WORD.search(first):
        return "".join(STREET_WORD.sub("", first).split())
    return ""


def site_identity(address):
    """Ground an explicitly named building or unit at a shared street address."""
    segments = [research._norm(part) for part in NUMBERED_ADDRESS.sub("", address).split(",")]
    building = next((part for part in segments if BUILDING_WORD.search(part)), "")
    unit = UNIT_WORD.search(" ".join(segments))
    return building.replace(" ", ""), unit[1] if unit else ""


def _different_site(left, right):
    return any(a and b and a != b for a, b in zip(left, right))


def _city(address):
    return next((city for city in KNOWN_CITIES if _contains(research._area_text(address), city)), "")


def _contains(text, phrase):
    phrase = research._norm(phrase)
    return bool(phrase) and f" {phrase} " in f" {research._norm(text)} "


def _branch_blocks(body, venue_name, address, pin, quote="", *, alternatives=()):
    marker = street_address(address)
    blocks = body.splitlines() or [body]
    street_markers = {street_address(match[0]) for match in NUMBERED_ADDRESS.finditer(body)}
    pins = {_pin(match[0]) for match in PIN.finditer(body)} - {()}
    site = site_identity(address)
    if not (_contains(body, venue_name) and (_contains(body, address)
            or marker and marker in street_markers and (not any(site) or site_identity(body) == site)
            or pin and pin in pins)):
        return []
    visible_alternatives = [other for other in alternatives if _contains(body, other)]
    if len(street_markers) < 2 and len(pins) < 2 and not visible_alternatives:
        return [body]
    # On location lists, require the quote itself to carry the branch marker.
    shared_marker = any(marker and street_address(other) == marker for other in visible_alternatives)

    def identifies(block):
        return (_contains(block, address) or pin and _pin(block) == pin
                or marker and street_address(block) == marker and not shared_marker)

    if quote and not identifies(quote):
        return []
    return [line for line in blocks if identifies(line)]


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


def _evidence_groups(model, docs, query, locality, selection, map_pin, *, place_id=""):
    groups = []
    explicit = street_address(query)
    requested_address = query.partition(",")[2].strip()
    requested_site = site_identity(requested_address)
    requested_street = NUMBERED_STREET.search(requested_address) if not explicit else None
    address_key = research._area_text(research._address_key(requested_address)) if "," in requested_address else ""
    alternatives = set()
    for item in model["candidates"][:24]:
        if not isinstance(item, dict):
            continue
        name = research._trim(item.get("name"), 110)
        address = research._trim(item.get("address"), 200)
        src = _source(item, docs)
        if not (src and research._name_matches(query, name) and research._locality_matches(locality, address, "")
                and _contains(src["snippet"], name) and _contains(src["snippet"], address)):
            continue
        marker = street_address(address)
        site = _named_site(address)
        site_key = site_identity(address)
        city = _city(address)
        pin = _pin(research._trim(item.get("pin")))
        if pin and not any(_pin(match[0]) == pin for match in PIN.finditer(src["snippet"])):
            pin = ()
        location_blocks = _branch_blocks(src["snippet"], name, address, pin)
        if not any(_contains(block, name) and _contains(block, address) for block in location_blocks):
            continue
        if place_id and not any(_has_place_id(block, place_id) for block in location_blocks):
            continue
        alternatives.add(address)
        if map_pin and pin != map_pin:
            continue
        if not map_pin and explicit and explicit != marker:
            continue
        if not map_pin and any(a and a != b for a, b in zip(requested_site, site_key)):
            continue
        if not map_pin and requested_street and not _street_qualifier_matches(
                requested_address, requested_street, address, marker):
            continue
        if (address_key and not map_pin and not explicit and not requested_street
                and not _contains(research._area_text(research._address_key(address)), address_key)):
            continue
        comparable_address = address
        if explicit and (numbered := NUMBERED_ADDRESS.search(address)):
            comparable_address = address[numbered.start():]
        if not map_pin and not research._address_matches(query, comparable_address, name):
            continue
        if not (marker or pin or site):
            continue
        group = next((row for row in groups if research._norm(row["name"]) == research._norm(name)
                      and (not city or not row["city"] or city == row["city"])
                      and site_key == row["site_key"]
                      and (not marker or not row["marker"] or marker == row["marker"])
                      and (not pin or not row["pin"] or pin == row["pin"])
                      and ((marker and marker == row["marker"]) or (pin and pin == row["pin"])
                           or research._address_key(address) == research._address_key(row["address"]))), None)
        if group is None:
            group = {"name": name, "address": address, "addresses": set(), "marker": marker, "pin": pin,
                     "site": site, "site_key": site_key, "city": city, "primary": item,
                     "pages": [], "claims": [], "contacts": []}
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

    # A second neighborhood alone cannot create a branch. Ambiguous pins at the same address
    # also have no safe choice to show.
    if not all(_distinct_branch(left, right) for index, left in enumerate(groups) for right in groups[index + 1:]):
        return []

    venues = []
    official = research._official_domains()
    for group in groups:
        primary = group["primary"]
        other_addresses = alternatives - group["addresses"]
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
                if host in pinned_domains and host in official and _contains(body, name):
                    return source
                return None
            if key in ("regular_hours", "kitchen_hours", "pickup_hours", "delivery_hours") and SHARED.search(quote):
                if not (_contains(quote, address) or group["marker"] and street_address(quote) == group["marker"]
                        or group["pin"] and _pin(quote) == group["pin"]):
                    return None
            if "channel" in item and host not in official:
                # Newly discovered businesses need independent corroboration for public business contacts.
                value = research._trim(item.get("value"), 100)
                if item.get("channel") != "business_phone" or not value or not any(
                        research._trusted_domain(page["url"]) != host
                        and any(research._public_contact_context({"title": "", "snippet": block}, value)
                                for block in _branch_blocks(page["snippet"], name, address, group["pin"],
                                                            alternatives=other_addresses))
                        for page in documents.values()):
                    return None
            return source if any(research._verbatim({"title": "", "snippet": block}, quote)
                                 for block in _branch_blocks(body, name, address, group["pin"], quote,
                                                             alternatives=other_addresses)) else None

        claims = [item for item in group["claims"] if isinstance(item.get("field"), str)
                  and item["field"] in selection.claims]
        claims.sort(key=lambda item: research._trusted_domain((_source(item, docs) or {}).get("url", "")) not in official)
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
            if (not any(group["site_key"]) and len({research._norm(address) for address in group["addresses"]}) > 1
                    and not any(other is not group and other["marker"] == group["marker"] for other in groups)):
                if physical := NUMBERED_ADDRESS.search(venue["address"]):
                    venue["address"] = f"{physical[0]}, {locality}"
                elif group["pin"]:
                    venue["address"] = f"{group['pin'][0]}, {group['pin'][1]} · {locality}"
                venue["mapsUrl"] = research._map_url(f"{venue['name']}, {venue['address']}")
            venues.append(venue)
    return venues


def _distinct_branch(left, right):
    if research._address_key(left["address"]) == research._address_key(right["address"]):
        return False
    if left["pin"] and left["pin"] == right["pin"]:
        return False
    if _different_site(left["site_key"], right["site_key"]):
        return True
    if left["city"] and right["city"] and left["city"] != right["city"]:
        return True
    if left["marker"] and right["marker"]:
        return left["marker"] != right["marker"]
    if left["pin"] and right["pin"]:
        return True
    return bool(left["site"] and right["site"] and left["site"] != right["site"])


def _has_place_id(text, place_id):
    return bool(re.search(r"(?<![\w-])" + re.escape(place_id) + r"(?![\w-])", text))


def photo_branches(original, locality):
    """Ground photos-only requests without a model or a guessed address."""
    kind, name = research.parse_input(original)
    if kind not in {"name", "maps"} or provider_mode() != "live":
        return []
    parsed = _maps_listing(original)
    pin, place_id = maps_pin(original), _maps_place_id(parsed)
    requested_marker = street_address(name)
    requested_address = name.partition(",")[2]
    requested_site = site_identity(requested_address)
    requested_street = NUMBERED_STREET.search(requested_address) if not requested_marker else None
    street_hint = requested_street[0] if requested_street else ""
    name = name.partition(",")[0].strip()
    if not name:
        return []
    deadline = time.monotonic() + 10
    query = " ".join(value for value in (name, street_hint, locality, "address") if value)
    try:
        leads = public_pages.discover(query, min(deadline, time.monotonic() + 4))
        if not leads:
            leads = public_pages.searx(query, min(deadline, time.monotonic() + 4), fail_fast=True)
    except (PermissionError, research.ProviderError):
        LOG.info("photo_branch_search_unavailable")
        return []
    branches, checked, blocked_hosts = {}, set(), set()
    for raw in leads:
        if len(checked) >= 3 or time.monotonic() >= deadline:
            break
        url = public_pages.page_url(raw)
        host = research._trusted_domain(url)
        if not url or url in checked or host in blocked_hosts:
            continue
        checked.add(url)
        try:
            body = public_pages.read(url, min(deadline, time.monotonic() + 4))
        except public_pages.ReachDenied as exc:
            if str(exc) in {"RATE_LIMITED", "BUSY"}:
                break
            blocked_hosts.add(host)
            continue
        lines = body.splitlines()
        address_lines = sum(bool(NUMBERED_ADDRESS.search(line)) for line in lines)
        for index, line in enumerate(lines):
            match = NUMBERED_ADDRESS.search(line)
            if not match:
                continue
            address = line[match.start():].strip()
            site_labels = [part.strip() for part in line[:match.start()].split(",") if any(site_identity(part))]
            if site_labels:
                address = ", ".join([*site_labels, address])
            if len(address) > 200 or not research._locality_matches(locality, address, ""):
                continue
            context = line if address_lines > 1 else "\n".join(lines[max(0, index - 1):index + 2])
            marker = street_address(address)
            site = site_identity(address)
            if (requested_marker and marker != requested_marker or not _contains(context, name)
                    or any(a and a != b for a, b in zip(requested_site, site))):
                continue
            if requested_street and not _street_qualifier_matches(requested_address, requested_street, address, marker):
                continue
            if pin and pin not in {_pin(value[0]) for value in PIN.finditer(context)}:
                continue
            if place_id and not _has_place_id(context, place_id):
                continue
            _, domains = branches.setdefault((marker, _city(address), site), ({"name": name, "address": address}, set()))
            domains.add(host)
    official = research._official_domains() - {"kappy-app.com"}
    grounded = [venue for venue, domains in branches.values() if domains & official or len(domains) > 1]
    result = [venue for venue in grounded if not any(
        street_address(venue["address"]) == street_address(other["address"])
        and _city(venue["address"]) == _city(other["address"]) and not _different_site(
            site_identity(venue["address"]), site_identity(other["address"]))
        for other in grounded if other is not venue)]
    LOG.info("photo_branch_evidence reads=%d candidates=%d matches=%d", len(checked), len(branches), len(result))
    return result


def _missing_groups(venue, selection):
    from .telegram_messages import KHMER_DIGITS, OPEN_WINDOW

    labels = {row["label"] for row in venue["fields"]}
    available = {
        "hours": any(row["label"] == research.FIELDS["regular_hours"] and row["status"] == "official"
                     and OPEN_WINDOW.search(row["value"].translate(KHMER_DIGITS)) for row in venue["fields"]),
        "menu": any(research.FIELDS[key] in labels for key in GROUPS["menu"][1]),
        "contact": bool(venue["contacts"] or venue.get("socialProfiles")),
    }
    missing = [group for group in selection.fields if group in available and not available[group]]
    if "amenities" in selection.fields and not any(group in available for group in selection.fields):
        if not any(research.FIELDS[key] in labels for key in GROUPS["amenities"][1]):
            missing.append("amenities")
    return missing


def extraction_policy(selection):
    return research.MACHINE_PROMPT.replace("public search snippets", "public page text") + (
        "\nOptional pin: copy literal latitude,longitude from the page if it shows the exact branch. "
        "Use one candidate with all supporting claims across pages when the physical address or pin agrees. "
        "For pages with several locations, include the exact branch marker in each evidence quote. "
        "Quote explicit all-location wording for a shared menu or prices, and explicitly tie hours to the exact branch. "
        "Never use chain-wide hours as defaults. "
        f"Only extract these claim keys: {', '.join(sorted(selection.claims)) or 'none'}. "
        f"Business contacts requested: {'yes' if 'contact' in selection.fields else 'no'}. Omit photos."
    )


def _live(original, query, locality, selection, *, progress=None, paused):
    start = time.monotonic()
    try:
        seconds = max(15, min(90, int(research._value("KAPPY_ONBOARDING_SECONDS") or "55")))
    except ValueError:
        seconds = 55
    deadline = start + seconds
    parsed = _maps_listing(original)
    pin = maps_pin(original)
    place_id = _maps_place_id(parsed)
    model_name = research._value("KAPPY_MODEL_NAME")
    if not model_name or not research._value("KAPPY_MODEL_URL") or "model" in paused:
        LOG.info("venue_lookup_model_unavailable")
        return {"input": original, "status": "unverified"}
    search_query = query
    name, _, address = query.partition(",")
    if parsed and NUMBERED_STREET.search(address) and not street_address(address):
        # Public listings often omit the Maps postcode. Only relax the discovery terms.
        search_query = f"{name}, {POSTCODE.sub('', address).strip(' ,')}"
    if locality and not _contains(research._area_text(search_query), research._area_text(locality)):
        search_query = f"{search_query} {locality}"
    policy = extraction_policy(selection)
    documents, checked, venues, last_count = [], set(), [], 0
    candidates = []
    for index in range(2):
        read_until = min(deadline - 3, start + seconds * (0.44 if index == 0 else 0.82))
        if time.monotonic() >= read_until or {"reach-search", "reach-read"} & paused:
            LOG.info("venue_lookup_pass_skipped pass=%d", index + 1)
            break
        variant = search_query
        if index:
            if progress:
                progress()
            if venues:
                venue = venues[0]
                address = venue["branchAddress"]
                if not any(site_identity(address)) and (physical := NUMBERED_ADDRESS.search(address)):
                    address = physical[0]
                topics = " ".join(GROUPS[group][0] for group in _missing_groups(venue, selection))
                variant = f"{venue['name']} {address} {locality} {topics}".strip()
            else:
                variant += " address location"
                if place_id:
                    variant += f" {place_id}"
        try:
            leads = public_pages.discover(variant, read_until)
        except PermissionError:
            paused.add("reach-search")
            LOG.info("venue_discovery_denied provider=agent_reach")
            break
        LOG.info("venue_discovery_completed provider=agent_reach pass=%d leads=%d", index + 1, len(leads))
        if (index or not leads) and "searx" not in paused:
            try:
                extra = public_pages.searx(variant, read_until, fail_fast=True)
                LOG.info("venue_discovery_completed provider=searx pass=%d leads=%d", index + 1, len(extra))
                leads = leads[:1] + extra[:2] + leads[1:] + extra[2:]
            except research.ProviderError:
                paused.add("searx")
                LOG.info("venue_discovery_unavailable provider=searx")
        pass_reads = 0
        for raw in leads:
            if pass_reads >= 3 or time.monotonic() >= read_until:
                break
            url = public_pages.page_url(raw)
            host = research._trusted_domain(url)
            if not url or url in checked or host in paused:
                continue
            checked.add(url)
            pass_reads += 1
            try:
                body = public_pages.read(url, min(read_until, time.monotonic() + 8))
            except public_pages.ReachDenied as exc:
                LOG.info("venue_page_denied pass=%d", index + 1)
                if str(exc) in {"RATE_LIMITED", "BUSY"}:
                    paused.add("reach-read")
                    break
                paused.add(host)
                continue
            if len(body) >= 100 and not any(item["snippet"] == body and research._trusted_domain(item["url"]) == host
                                            for item in documents):
                documents.append({"id": len(documents) + 1, "title": "", "url": url, "snippet": body})
        LOG.info("venue_pages_completed pass=%d attempted=%d readable=%d", index + 1, pass_reads,
                 len(documents) - last_count)
        if len(documents) == last_count or time.monotonic() >= deadline:
            if "reach-read" in paused:
                break
            continue
        last_count = len(documents)
        try:
            model = research._ask_model(query, locality, documents, model_name, "", policy=policy,
                                        timeout=min(14, max(0.05, deadline - time.monotonic())))
        except research.ModelOutputError:
            LOG.info("venue_extraction_invalid pass=%d", index + 1)
            continue
        except research.ProviderError:
            paused.add("model")
            LOG.info("venue_extraction_unavailable pass=%d", index + 1)
            break
        if model:
            candidates.extend(model["candidates"][:12])
            venues = _evidence_groups({"candidates": candidates}, {item["id"]: item for item in documents},
                                      query, locality, selection, pin, place_id=place_id)
        LOG.info("venue_extraction_completed pass=%d candidates=%d matches=%d", index + 1,
                 len(candidates), len(venues))
        if "reach-read" in paused or len(venues) > 1 or venues and not _missing_groups(venues[0], selection):
            break
    if len(venues) > 1:
        LOG.info("venue_lookup_ambiguous matches=%d", len(venues))
        return {"input": original, "status": "ambiguous",
                "candidates": [research._candidate(venue["name"], venue["address"]) for venue in venues]}
    if venues:
        if pin and venues[0]["branchPin"] == pin and parsed.path.startswith("/maps/place/"):
            venues[0]["mapsUrl"] = parsed._replace(query="", fragment="").geturl()
        elif place_id:
            venues[0]["mapsUrl"] += "&" + urlencode({"query_place_id": place_id})
        LOG.info("venue_lookup_matched fields=%d contacts=%d", len(venues[0]["fields"]),
                 len(venues[0]["contacts"]) + len(venues[0].get("socialProfiles", [])))
        return {"input": original, "status": "matched", "venue": venues[0]}
    LOG.info("venue_lookup_unverified pages=%d candidates=%d", len(documents), len(candidates))
    return {"input": original, "status": "unverified"}


def provider_mode():
    return "live" if research._value("KAPPY_AGENT_REACH_BIN") or research._value("KAPPY_SEARCH_URL") else "demo"


def run(inputs, locality, selection, *, progress=None):
    if provider_mode() == "demo":
        return research.research(inputs, locality)
    results = []
    paused = set()
    for original in inputs:
        kind, query = research.parse_input(original)
        if kind in {"short", "unsupported"}:
            results.append({"input": original, "status": "unverified", "message": UNREADABLE_MAP})
        else:
            results.append(_live(original, research._trim(query, research.MAX_QUERY), locality, selection,
                                 progress=progress, paused=paused))
    return {"mode": "live", "results": results}
