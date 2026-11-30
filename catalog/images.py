from http.client import HTTPException, HTTPSConnection
from io import BytesIO
import ipaddress
import os
import socket
import ssl
from urllib.parse import urlencode, urlsplit

import research
from .models import PhotoReference
from .service import clean

MAX_IMAGE = 4 * 1024 * 1024
LICENSES = {"cc0", "cc-by-4.0", "owner-permission"}
LINK_ONLY = {"google", "googleusercontent", "gstatic", "goo.gl", "facebook.com", "fbcdn.net", "instagram.com",
             "cdninstagram.com", "tiktok.com", "tiktokcdn.com", "tripadvisor.com"}


def _attachment_url(value):
    url = research._public_url(clean(value, 2048))
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    if (parsed.scheme != "https" or parsed.port not in (None, 443) or not host.isascii()
            or parsed.query or parsed.fragment
            or {"google", "googleusercontent", "gstatic"} & set(host.split("."))
            or any(host == domain or host.endswith("." + domain) for domain in LINK_ONLY)):
        raise ValueError("Use a permitted public HTTPS photo source.")
    return url


def add_photo_reference(branch, source, image, credit, permission, license_name):
    if license_name not in LICENSES:
        raise ValueError("Use cc0, cc-by-4.0 or documented owner-permission.")
    source, image = _attachment_url(source), _attachment_url(image)
    permission = _attachment_url(permission)
    if license_name != "owner-permission":
        path = "/publicdomain/zero/1.0" if license_name == "cc0" else "/licenses/by/4.0"
        if permission.rstrip("/") != "https://creativecommons.org" + path:
            raise ValueError("Record the license's canonical URL.")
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


class PublicHTTPSConnection(HTTPSConnection):
    def connect(self):
        addresses = {result[4][0] for result in socket.getaddrinfo(self.host, self.port, type=socket.SOCK_STREAM)}
        if not addresses or any(not addr.is_global or addr.is_multicast or addr.is_reserved or addr.is_site_local
                                for addr in map(ipaddress.ip_address, addresses)):
            raise ValueError("The photo host does not resolve exclusively to public addresses.")
        address = min(addresses, key=lambda item: (":" in item, item))
        sock = socket.create_connection((address, self.port), self.timeout)
        try:
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except BaseException:
            sock.close()
            raise


def fetch_photo(url):
    from PIL import Image, ImageOps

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
