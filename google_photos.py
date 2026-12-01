"""Opt-in Google Places details and photo previews. No persisted provider content."""
import json
import math
import os
import re
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from research import _area_text, _map_url, _norm, _public_url
from scout.onboarding import KNOWN_CITIES, POSTCODE, site_identity

SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
MEDIA_BASE = "https://places.googleapis.com/v1/"
FIELDS = "places.id,places.displayName,places.formattedAddress,places.photos"
RATING_FIELDS = "places.id,places.displayName,places.formattedAddress,places.googleMapsUri,places.rating,places.attributions"
DETAIL_FIELDS = ("id", "displayName", "formattedAddress", "googleMapsUri", "primaryTypeDisplayName", "businessStatus",
                 "regularOpeningHours.weekdayDescriptions", "internationalPhoneNumber", "nationalPhoneNumber",
                 "rating", "userRatingCount", "priceLevel", "websiteUri", "attributions")
IMAGE_HOSTS = frozenset(f"lh{i}.googleusercontent.com" for i in range(3, 7))
MAP_HOSTS = frozenset(("www.google.com", "maps.google.com", "google.com", "www.google.com.kh", "maps.app.goo.gl"))
OPAQUE = r"[A-Za-z0-9_-]{4,512}"
PHOTO_RESOURCE = re.compile(rf"places/({OPAQUE})/photos/({OPAQUE})\Z")
MAX_RESPONSE = 512 * 1024

class PlacesError(Exception):
    pass

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def _text(value, maxlen):
    return value.strip()[:maxlen] if isinstance(value, str) else ""

def _url(value, hosts=None):
    if not isinstance(value, str) or len(value) > 8192 or re.search(r"[\x00-\x20\x7f\\]", value):
        return ""
    try:
        parsed = urlsplit(value)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or
                parsed.password is not None or parsed.port not in (None, 443)):
            return ""
        if hosts is not None and parsed.hostname not in hosts:
            return ""
        if hosts is None and "." not in parsed.hostname:
            return ""
        return value
    except ValueError:
        return ""

def _places_config():
    key = _text(os.environ.get("KAPPY_GOOGLE_PLACES_API_KEY"), 300)
    terms = _url(os.environ.get("KAPPY_GOOGLE_TERMS_URL"))
    privacy = _url(os.environ.get("KAPPY_GOOGLE_PRIVACY_URL"))
    if terms and privacy and re.fullmatch(r"[A-Za-z0-9_-]{16,300}", key):
        return key, terms, privacy
    return "", "", ""


def settings():
    key, terms, privacy = _places_config()
    on = os.environ.get("KAPPY_GOOGLE_PHOTOS", "").strip() == "1" and bool(key)
    return {"enabled": bool(on), **({"termsUrl":terms, "privacyUrl":privacy} if on else {})}


def rating_enabled():
    return os.environ.get("KAPPY_TELEGRAM_GOOGLE_RATINGS", "").strip() == "1" and bool(_places_config()[0])


def details_enabled():
    if os.environ.get("KAPPY_TELEGRAM_GOOGLE_DETAILS", "").strip() != "1":
        return False
    key, terms, privacy = _places_config()
    return bool(key and _public_url(terms) == terms and _public_url(privacy) == privacy)


def _request(url, key, payload=None, mask=None):
    headers = {"Accept": "application/json", "X-Goog-Api-Key":key}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    if mask:
        headers["X-Goog-FieldMask"] = mask
    request = Request(url, data=json.dumps(payload).encode("utf-8") if payload is not None else None,
                      headers=headers)
    # Request targets are hardcoded Google APIs, never URLs from venue or model input.
    try:
        with build_opener(NoRedirect).open(request, timeout=8) as response:
            raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise ValueError("oversized response")
        value = json.loads(raw.decode("utf-8"))
        if not isinstance(value, dict):
            raise ValueError("unexpected response")
        return value
    except HTTPError as exc:
        code = exc.code
        exc.close()
        if code in (401, 403):
            raise PlacesError("Google Maps did not authorize this request. Check your Places API settings.") from None
        if code == 429:
            raise PlacesError("Google Maps rate limit reached. Try again later.") from None
        raise PlacesError("Google Maps photos are unavailable right now.") from None
    except (URLError, OSError, ValueError, RecursionError):
        raise PlacesError("Google Maps photos are unavailable right now.") from None

def _name(text):
    clean = _norm(text)
    return " ".join(t for t in clean.split()
                    if t not in {"restaurant","cafe","café","phnom","penh","cambodia"})

def _address(text):
    raw = unicodedata.normalize("NFKC", text).casefold()
    forward = re.search(r"\b(?:street|st\.?|rue)\s*([0-9]{1,5}[a-z]?)\b", raw)
    backward = re.search(r"\b([0-9]{1,5}[a-z]?)\s+(?:street|st\.?|rue)\b", raw)
    primary = (forward or backward).group(1) if (forward or backward) else ""
    # Keep the compound part of a building number, e.g. 64ZB or 13Y.
    house = re.match(r"^\s*(?:#|no\.?\s*)?\s*([0-9]{1,5}[a-z]{0,3})(?=\s|,|$)", raw)
    if house and backward and not forward and house.start(1) == backward.start(1):
        house = None
    return primary, house.group(1) if house else ""

def _matching(place, name, address):
    if not _place_identity(place):
        return False
    dn = place.get("displayName")
    provider_name = _text(dn.get("text"), 200) if isinstance(dn, dict) else ""
    provider_address = _text(place.get("formattedAddress"), 350)
    if not _name(name) or _name(name) != _name(provider_name):
        return False
    a, b = _norm(address), _norm(provider_address)
    if not a or not b:
        return False
    if any(site_identity(address)) and site_identity(address) != site_identity(provider_address):
        return False
    # No matching on venue name, approximate coordinates, or a city by itself.
    street, house = _address(address)
    if a == b:
        # Matching neighborhood or street labels alone cannot identify a branch.
        return bool(house and re.search(
            r"\b(?:street|st|road|rd|rue|quay|boulevard|blvd|avenue|ave|lane|ln)\b|ផ្លូវ", a))
    pstreet, phouse = _address(provider_address)
    return bool(street and house and street == pstreet and house == phouse and
                "phnom penh" in a and "phnom penh" in b)


def _find_branch(name, address, key, fields, place_id="", *, pin=(), street_postcode=()):
    payload = {"textQuery":", ".join(filter(None, (name, address))),
               "languageCode":"en", "regionCode":"KH", "pageSize":8}
    if pin:
        payload["locationBias"] = {"circle": {"center": dict(zip(("latitude", "longitude"), pin)), "radius": 50}}
    response = _request(SEARCH_URL, key, payload, fields)
    found = response.get("places", [])
    if street_postcode:
        if response.get("nextPageToken") or not isinstance(found, list) or len(found) > payload["pageSize"]:
            return None
        return _match_street_postcode(found, name, street_postcode)
    matches = {}
    if isinstance(found, list):
        for place in found[:8]:
            if pin:
                matches_branch = (_place_identity(place)
                                  and _name(name) == _name(_label(place.get("displayName"), 200))
                                  and _matches_pin(place, pin))
                if matches_branch and address:
                    formatted = _detail_text(place.get("formattedAddress"), 350)
                    matches_branch = _address_agrees(place, name, address, formatted)
            else:
                matches_branch = _matching(place, name, address)
            if matches_branch and (not place_id or place["id"] == place_id):
                matches[place["id"]] = place
    return next(iter(matches.values())) if len(matches) == 1 else None


def _city_and_postcodes(address):
    cities = {_area_text(POSTCODE.sub("", part)) for part in address.split(",")}.intersection(KNOWN_CITIES)
    postcodes = {"".join(str(int(c)) for c in code) for code in POSTCODE.findall(address)}
    return cities, postcodes


def _match_street_postcode(places, name, scope):
    street, city, postcode = scope
    possible, verified = set(), {}
    for place in places:
        if not _place_identity(place):
            continue
        provider_name = _label(place.get("displayName"), 200)
        if _name(name) != _name(provider_name):
            continue
        formatted = _detail_text(place.get("formattedAddress"), 350)
        found_street, _ = _address(formatted)
        cities, postcodes = _city_and_postcodes(formatted)
        postal_address = place.get("postalAddress")
        if isinstance(postal_address, dict):
            structured = _text(postal_address.get("postalCode"), 20)
            if POSTCODE.fullmatch(structured):
                postcodes.add("".join(str(int(c)) for c in structured))
        if ((found_street and found_street != street) or (cities and city not in cities)
                or (postcodes and postcode not in postcodes)):
            continue
        possible.add(place["id"])
        if (found_street == street and cities == {city} and postcodes == {postcode}
                and _norm(name) == _norm(provider_name)):
            verified[place["id"]] = place
    return next(iter(verified.values())) if len(possible) == 1 and len(verified) == 1 else None


def _detail_text(value, limit):
    text = _text(value, limit)
    return " ".join("".join(c for c in text if not unicodedata.category(c).startswith("C") or c.isspace()).split())


def _label(data, limit):
    return _detail_text(data.get("text"), limit) if isinstance(data, dict) else ""


def _place_identity(place):
    return isinstance(place, dict) and isinstance(place.get("id"), str) and re.fullmatch(OPAQUE, place["id"])


def _valid_pin(pin):
    return (isinstance(pin, (tuple, list)) and len(pin) == 2
            and all(type(value) in (int, float) and abs(value) <= bound for value, bound in zip(pin, (90, 180))))


def _matches_pin(place, pin):
    location = place.get("location")
    if not isinstance(location, dict):
        return False
    found = (location.get("latitude"), location.get("longitude"))
    if not _valid_pin(found):
        return False
    latitude, longitude = pin
    east = (found[1] - longitude) * math.cos(math.radians(latitude))
    return math.hypot(found[0] - latitude, east) * 111_195 <= 15


def _address_agrees(place, name, address, formatted):
    if any(site_identity(address)) and site_identity(address) != site_identity(formatted):
        return False
    street, house = _address(address)
    provider_street, _ = _address(formatted)
    if street and house:
        return _matching(place, name, address)
    return not (street and provider_street and street != provider_street)


def details_for_branch(name, address="", *, place_id="", pin=(), allow_street_postcode=False):
    """Read one exact listing. Only verified Maps labels may opt into street/postcode matching."""
    if (not details_enabled() or not isinstance(place_id, str) or (place_id and not re.fullmatch(OPAQUE, place_id))
            or (pin and not _valid_pin(pin))):
        return None
    name, address = _detail_text(name, 200), _detail_text(address, 350)
    street, house = _address(address)
    street_postcode = ()
    if allow_street_postcode is True and street and not (place_id or pin or house):
        cities, postcodes = _city_and_postcodes(address)
        if len(cities) == len(postcodes) == 1:
            street_postcode = (street, next(iter(cities)), next(iter(postcodes)))
    if not place_id and (not _name(name) or not (pin or street and house or street_postcode)):
        return None
    fields = DETAIL_FIELDS + (("location",) if pin else ())
    key, terms, privacy = _places_config()
    try:
        if place_id:
            place = _request(MEDIA_BASE + "places/" + place_id + "?languageCode=en&regionCode=KH",
                             key, mask=",".join(fields))
            if not _place_identity(place) or place["id"] != place_id or (pin and not _matches_pin(place, pin)):
                return None
            if name and _name(name) != _name(_label(place.get("displayName"), 200)):
                return None
        else:
            mask = ",".join("places." + field for field in fields)
            if street_postcode:
                mask += ",places.postalAddress.postalCode,nextPageToken"
            place = _find_branch(name, address, key, mask, pin=pin, street_postcode=street_postcode)
    except PlacesError:
        return None
    if not place:
        return None
    label, formatted = _label(place.get("displayName"), 200), _detail_text(place.get("formattedAddress"), 350)
    if not label or not formatted or (address and not _address_agrees(place, name or label, address, formatted)):
        return None
    attributions = _provider_attributions(place.get("attributions", []))
    if attributions is None:
        return None
    maps_url = _url(place.get("googleMapsUri"), MAP_HOSTS)
    maps = urlsplit(maps_url)
    if maps.hostname not in ("maps.google.com", "maps.app.goo.gl") and not (
            maps.path == "/maps" or maps.path.startswith("/maps/")):
        maps_url = _map_url(label + ", " + formatted) + "&" + urlencode({"query_place_id": place["id"]})
    result = {"id": place["id"], "name": label, "address": formatted, "mapsUrl": maps_url,
              "attributions": attributions, "termsUrl": terms, "privacyUrl": privacy}
    opening = place.get("regularOpeningHours")
    weekdays = opening.get("weekdayDescriptions") if isinstance(opening, dict) else None
    if isinstance(weekdays, list) and 1 <= len(weekdays) <= 7:
        hours = [_detail_text(day, 180) for day in weekdays]
        if all(hours):
            result["hours"] = hours
    for field in ("internationalPhoneNumber", "nationalPhoneNumber"):
        phone = _detail_text(place.get(field), 40)
        if re.fullmatch(r"\+?[0-9 ().-]{5,32}", phone) and 5 <= sum(c.isdigit() for c in phone) <= 15:
            result["phone"] = phone
            break
    rating, count = place.get("rating"), place.get("userRatingCount")
    if type(rating) in (int, float) and 1 <= rating <= 5:
        result["rating"] = rating
        if type(count) is int and 0 <= count <= (2**31 - 1):
            result["ratingCount"] = count
    status, price = place.get("businessStatus"), place.get("priceLevel")
    if status in ("OPERATIONAL", "CLOSED_TEMPORARILY", "CLOSED_PERMANENTLY", "FUTURE_OPENING"):
        result["businessStatus"] = status
    if price in ("PRICE_LEVEL_FREE", "PRICE_LEVEL_INEXPENSIVE", "PRICE_LEVEL_MODERATE",
                 "PRICE_LEVEL_EXPENSIVE", "PRICE_LEVEL_VERY_EXPENSIVE"):
        result["priceLevel"] = price
    website = place.get("websiteUri")
    if _url(website) and _public_url(website) == website:
        result["website"] = website
    if category := _label(place.get("primaryTypeDisplayName"), 80):
        result["category"] = category
    return result


def _provider_attributions(data, name_limit=75):
    if not isinstance(data, list) or len(data) > 6:
        return None
    result = []
    for item in data:
        name = item.get("provider") if isinstance(item, dict) else None
        if not isinstance(name, str) or len(name.strip()) > name_limit or not (name := _detail_text(name, name_limit)):
            return None
        url = _url(item.get("providerUri"))
        result.append({"name": name, "url": url if _public_url(url) == url else ""})
    return result


def rating_for_branch(name, address, place_id=""):
    if not rating_enabled() or not re.search(r"\d", address):
        return None
    try:
        place = _find_branch(name, address, _places_config()[0], RATING_FIELDS, place_id)
    except PlacesError:
        return None
    rating = place.get("rating") if place else None
    if type(rating) not in (int, float) or not 1 <= rating <= 5:
        return None
    attributions = _provider_attributions(place.get("attributions", []), 100)
    if attributions is None:
        return None
    return {"rating": rating, "mapsUrl": _url(place.get("googleMapsUri"), MAP_HOSTS), "attributions": attributions}


def _attributions(data):
    if not isinstance(data, list):
        return None
    result = []
    for author in data:
        if not isinstance(author, dict):
            return None
        name = _text(author.get("displayName"), 300)
        if not name:
            return None
        result.append({"name":name, "url":_url(author.get("uri"), MAP_HOSTS),
                       "avatarUrl":_url(author.get("photoUri"), IMAGE_HOSTS)})
    return result

def photos_for_branch(name, address):
    cfg = settings()
    if not cfg["enabled"]:
        return {"status":"disabled","message":"Live previews are off. Open Google Maps to view this branch’s photos.","photos":[]}
    # Cheap local check prevents a broad or unaddressed branch search.
    if not re.search(r"\d", address):
        return {"status":"unverified","message":"An exact branch address is needed to verify Google Maps photos.","photos":[]}
    key = _places_config()[0]
    p = _find_branch(name, address, key, FIELDS)
    if p is None:
        return {"status":"unverified","photos":[],
                "message":"Google Maps did not return one exact branch for that name and address. Open Maps and check the location before using photos."}
    items = p.get("photos", [])
    output = []
    # Cap each click at one search and two media requests. Never return Google photo resource identifiers.
    for item in items[:2] if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        resource = item.get("name")
        parts = PHOTO_RESOURCE.fullmatch(resource) if isinstance(resource, str) else None
        source = _url(item.get("googleMapsUri"), MAP_HOSTS)
        authors = _attributions(item.get("authorAttributions", []))
        if not parts or parts.group(1) != p["id"] or not source or authors is None:
            continue
        query = urlencode({"maxWidthPx":720, "maxHeightPx":640, "skipHttpRedirect":"true"})
        try:
            info = _request(MEDIA_BASE + resource + "/media?" + query, key)
        except PlacesError:
            # Don't retry or request another image after a provider error.
            if output:
                break
            raise
        image = _url(info.get("photoUri"), IMAGE_HOSTS)
        if image and key not in image:
            output.append({"imageUrl":image, "sourceUrl":source, "authors":authors,
                           "reportUrl":_url(item.get("flagContentUri"), MAP_HOSTS)})
    if not output:
        return {"status":"empty","photos":[],"message":"No displayable Google Maps photos were available for this branch."}
    return {"status":"matched","photos":output,
            "message":"View only. Google Maps photos can be old or user-submitted and are not licensed for reuse here."}
