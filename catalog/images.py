from http.client import HTTPException
from io import BytesIO
import os
import ssl
import time
from types import SimpleNamespace
import unicodedata
from urllib.parse import unquote, urlencode, urlsplit

import research
from scout.onboarding import _contains, street_address
from scout.public_pages import PublicHTTPSConnection, _Page, discover, page_url, searx
from scout.research_service import limited
from scout.telegram_messages import plain

MAX_IMAGE = 4 * 1024 * 1024
LICENSES = {"cc0", "cc-by-4.0", "owner-permission", "owner-preview"}
COMMONS_LICENSES = {
    "https://creativecommons.org/publicdomain/zero/1.0": "cc0",
    "https://creativecommons.org/licenses/by/4.0": "cc-by-4.0",
}
LINK_ONLY = {"google", "googleusercontent", "gstatic", "goo.gl", "facebook.com", "fbcdn.net", "instagram.com",
             "cdninstagram.com", "tiktok.com", "tiktokcdn.com", "tripadvisor.com"}


def _attachment_url(value):
    if not isinstance(value, str) or len(value.strip()) > 2048 or any(
            unicodedata.category(char) in {"Cc", "Cs"} for char in value):
        raise ValueError("Use a permitted public HTTPS photo source.")
    url = research._public_url(value)
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    if (parsed.scheme != "https" or parsed.port not in (None, 443) or not host.isascii()
            or parsed.query or parsed.fragment
            or {"google", "googleusercontent", "gstatic"} & set(host.split("."))
            or any(host == domain or host.endswith("." + domain) for domain in LINK_ONLY)):
        raise ValueError("Use a permitted public HTTPS photo source.")
    return url


def _photo_links(source, image, permission, license_name):
    if license_name not in LICENSES:
        raise ValueError("Use cc0, cc-by-4.0, owner-permission or owner-preview with documented permission.")
    source, image = _attachment_url(source), _attachment_url(image)
    permission = _attachment_url(permission)
    if not license_name.startswith("owner-") and COMMONS_LICENSES.get(permission.rstrip("/")) != license_name:
        raise ValueError("Record the license's canonical URL.")
    return source, image, permission


def add_photo_reference(branch, source, image, credit, permission, license_name):
    from .models import PhotoReference
    from .service import clean

    source, image, permission = _photo_links(source, image, permission, license_name)
    return PhotoReference.objects.update_or_create(branch=branch, image_url=image, defaults={
        "source_url": source, "credit": clean(credit, 200), "permission_url": permission, "license": license_name,
        "active": True,
    })


def image_links(query):
    endpoint = research._provider_url(os.environ.get("KAPPY_SEARCH_URL", ""))
    joiner = "&" if urlsplit(endpoint).query else "?"
    response = research._request_json(endpoint + joiner + urlencode({
        "q": query, "format": "json", "categories": "images", "language": "all",
    }))
    candidates = response.get("results")
    if not isinstance(candidates, list):
        raise research.ProviderError("Image search did not return usable results.")
    links = {}
    for item in candidates[:30]:
        if isinstance(item, dict):
            url = research._public_url(item.get("url"))
            if url and len(url.encode("utf-16-le")) <= 1200:
                links.setdefault(url, research._trim(item.get("title"), 100) or "Photo source")
        if len(links) == 5:
            break
    return links


def _metadata(info, name, marker):
    if not isinstance(info, dict) or info.get("mime") not in ("image/jpeg", "image/png", "image/webp"):
        return None
    data = info.get("extmetadata")
    if not isinstance(data, dict):
        return None

    def value(key):
        entry = data.get(key)
        return research._trim(entry.get("value"), 4500) if isinstance(entry, dict) else ""

    if value("Restrictions") or value("Permission"):
        return None
    description = _Page()
    description.feed(value("ImageDescription"))
    body = "".join(description.parts)
    if not (_contains(body, name) and street_address(body) == marker):
        return None
    license_url = value("LicenseUrl").rstrip("/")
    license_name = COMMONS_LICENSES.get(license_url)
    if not license_name:
        return None
    author = _Page()
    author.feed(value("Attribution") or value("Artist"))
    credit = plain("".join(author.parts), 200)
    if not credit:
        return None
    try:
        source_url = _attachment_url(info.get("descriptionurl"))
        image_url = _attachment_url(info.get("url"))
    except ValueError:
        return None
    if (urlsplit(source_url).hostname != "commons.wikimedia.org"
            or urlsplit(image_url).hostname != "upload.wikimedia.org"):
        return None
    return SimpleNamespace(pk=None, source_url=source_url, image_url=image_url, credit=credit,
                           permission_url=license_url, license=license_name)


def find_images(query, name):
    """Search public leads and deliver only a branch-specific photo with verified license metadata."""
    if not (marker := street_address(query)) or not (research._value("KAPPY_AGENT_REACH_BIN")
                                                     or research._value("KAPPY_SEARCH_URL")):
        return None
    deadline = time.monotonic() + 16
    search = query + " storefront photos"
    try:
        leads = discover(search, min(deadline, time.monotonic() + 5))
    except PermissionError:
        return None
    leads += searx(search, min(deadline, time.monotonic() + 4), images=True)
    titles = []
    for raw in leads:
        parsed = urlsplit(page_url(raw))
        if parsed.hostname == "commons.wikimedia.org" and parsed.path.startswith("/wiki/File:"):
            titles.append(unquote(parsed.path.split("/wiki/", 1)[1]))
    params = {"action": "query", "format": "json", "prop": "imageinfo", "iiprop": "url|mime|extmetadata",
              "iiextmetadatafilter": "ImageDescription|Artist|Attribution|LicenseUrl|Restrictions|Permission"}
    if titles:
        params["titles"] = "|".join(sorted(set(titles))[:5])
    else:
        params.update(generator="search", gsrsearch=f'"{name}" "{marker[1]}"', gsrnamespace=6, gsrlimit=5)
    try:
        response = research._request_json("https://commons.wikimedia.org/w/api.php?" + urlencode(params),
                                          timeout=max(0.05, min(deadline - time.monotonic(), 6)))
    except research.ProviderError:
        return None
    result = response.get("query")
    pages = result.get("pages") if isinstance(result, dict) else None
    for page in list(pages.values())[:5] if isinstance(pages, dict) else ():
        infos = page.get("imageinfo") if isinstance(page, dict) else None
        if isinstance(infos, list) and infos and (photo := _metadata(infos[0], name, marker)):
            return photo
    return None


def approval_matches(references, photo):
    # A reviewer can change the rights or attribution while the image downloads.
    return references.filter(pk=photo.pk, active=True, branch__closed=False, credit=photo.credit,
                             license=photo.license, image_url=photo.image_url, source_url=photo.source_url,
                             permission_url=photo.permission_url).exists()


def result_photos(user, venue, branch=None):
    """Load up to three approved branch photos without storing their bytes."""
    if limited(f"catalog-images:{user.pk}", 8) or limited("catalog-images-global", 40, 3600):
        return []
    references = []
    if branch is not None:
        if branch.closed:
            return []
        references = list(branch.photo_refs.filter(active=True, branch__closed=False).order_by("pk")[:5])
    if not references:
        name = venue["name"]
        address = venue.get("branchAddress") or venue.get("address", "")
        if photo := find_images(f"{name}, {address}", name):
            references = [photo]

    prepared = []
    for photo in references:
        credit = plain(photo.credit, 200)
        if not credit:
            continue
        try:
            source, image, permission = _photo_links(photo.source_url, photo.image_url, photo.permission_url, photo.license)
        except ValueError:
            continue
        if limited(f"catalog-photos:{user.pk}", 5) or limited("catalog-photos-global", 30, 3600):
            break
        try:
            content = fetch_photo(image)
        except ValueError:
            continue
        prepared.append((photo, {"content": content, "credit": credit, "license": photo.license,
                                 "source_url": source, "permission_url": permission}))
        if len(prepared) == 3:
            break

    if branch is not None:
        if not type(branch).objects.filter(pk=branch.pk, closed=False).exists():
            return []
        prepared = [(photo, result) for photo, result in prepared if not photo.pk or approval_matches(branch.photo_refs, photo)]
    return [result for _, result in prepared]


def fetch_photo(url):
    try:
        from PIL import Image, ImageOps
    except ImportError:
        raise ValueError("Photo processing is unavailable on this worker.") from None

    parsed = urlsplit(_attachment_url(url))
    connection = PublicHTTPSConnection(parsed.hostname, timeout=5, context=ssl.create_default_context())
    try:
        connection.request("GET", parsed.path or "/", headers={"Accept": "image/jpeg, image/png, image/webp"})
        with connection.getresponse() as response:
            if response.status != 200 or response.headers.get_content_type() not in {
                    "image/jpeg", "image/png", "image/webp"}:
                raise ValueError("The source did not return a usable photo.")
            raw = response.read(MAX_IMAGE + 1)
        if not raw or len(raw) > MAX_IMAGE:
            raise ValueError("The photo exceeds the size limit.")
        with Image.open(BytesIO(raw), formats=["JPEG", "PNG", "WEBP"]) as photo:
            width, height = photo.size
            if width * height > 16_000_000 or max(width, height) / min(width, height) > 20:
                raise ValueError("The photo dimensions are unsupported.")
            photo = ImageOps.exif_transpose(photo).convert("RGB")
            photo.thumbnail((1920, 1920))
            result = BytesIO()
            photo.save(result, format="JPEG", quality=85)
            return result.getvalue()
    except (OSError, HTTPException, Image.DecompressionBombError):
        raise ValueError("The photo source could not be read.") from None
    finally:
        connection.close()
