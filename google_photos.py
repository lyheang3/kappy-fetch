"""Opt-in, per-view Google Places photo retrieval. No persisted provider content."""
import json
import os
import re
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from research import _norm

SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
MEDIA_BASE = "https://places.googleapis.com/v1/"
FIELDS = "places.id,places.displayName,places.formattedAddress,places.photos"
RATING_FIELDS = "places.id,places.displayName,places.formattedAddress,places.googleMapsUri,places.rating,places.attributions"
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
    if not isinstance(place, dict) or not re.fullmatch(OPAQUE, _text(place.get("id"), 512)):
        return False
    dn = place.get("displayName")
    provider_name = _text(dn.get("text"), 200) if isinstance(dn, dict) else ""
    provider_address = _text(place.get("formattedAddress"), 350)
    if not _name(name) or _name(name) != _name(provider_name):
        return False
    a, b = _norm(address), _norm(provider_address)
    if not a or not b:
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


def _find_branch(name, address, key, fields, place_id=""):
    payload = {"textQuery":name + ", " + address, "languageCode":"en", "regionCode":"KH", "pageSize":8}
    found = _request(SEARCH_URL, key, payload, fields).get("places", [])
    matches = {}
    if isinstance(found, list):
        for place in found[:8]:
            if _matching(place, name, address) and (not place_id or place["id"] == place_id):
                matches[place["id"]] = place
    return next(iter(matches.values())) if len(matches) == 1 else None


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
    fields = place.get("attributions", [])
    if not isinstance(fields, list) or len(fields) > 6:
        return None
    attributions = []
    for item in fields:
        name = item.get("provider") if isinstance(item, dict) else None
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 100:
            return None
        attributions.append({"name": name.strip(), "url": _url(item.get("providerUri"))})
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
