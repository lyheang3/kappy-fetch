"""Bounded public page access for Telegram evidence collection."""
from html.parser import HTMLParser
from http.client import HTTPException, HTTPSConnection
import ipaddress
import json
import logging
import os
from pathlib import Path
import re
from selectors import DefaultSelector, EVENT_READ
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import research

LOG = logging.getLogger(__name__)
DENIED = {"PLATFORM_BLOCKED", "RATE_LIMITED", "NEED_LOGIN", "BUSY"}
MAX_OUTPUT = 160_000
PAGE_TEXT = 8500
DIRECT_DENIED = "\0denied"
PROFILE_HOSTS = {"facebook.com": "Facebook", "instagram.com": "Instagram"}


class ReachDenied(PermissionError):
    pass


def page_url(raw):
    url = research._public_url(raw)
    if not url or research.is_maps_source(url):
        return ""
    parts = urlsplit(url)
    host = parts.hostname.rstrip(".")
    if (parts.scheme != "https" or parts.port not in (None, 443)
            or not re.fullmatch(r"[a-z0-9.-]+\.[a-z][a-z0-9-]+", host)):
        return ""
    try:
        query = [(key, value) for key, value in parse_qsl(parts.query, max_num_fields=30)
                 if not key.lower().startswith("utm_") and key.lower() not in {"fbclid", "gclid"}]
    except ValueError:
        return ""
    return urlunsplit(("https", host, parts.path or "/", urlencode(sorted(query)), ""))


def ranked_pages(leads, checked, blocked_hosts):
    """Try different sources before spending the read budget on one host again."""
    first, remaining, seen = {}, [], set(checked)
    for raw in leads:
        url = page_url(raw)
        host = research._trusted_domain(url)
        if not url or url in seen or host in blocked_hosts:
            continue
        seen.add(url)
        if host in first:
            remaining.append((url, host))
        else:
            first[host] = (url, host)
    return [*first.values(), *remaining]


def social_profile(raw):
    parts = urlsplit(page_url(raw))
    host = (parts.hostname or "").removeprefix("www.")
    path = parts.path.strip("/")
    if (host in PROFILE_HOSTS and not parts.query and re.fullmatch(r"/[A-Za-z0-9_.-]{2,80}/?", parts.path)
            and path.lower() not in {"share", "sharer.php", "profile.php", "login", "accounts", "explore", "privacy"}):
        return PROFILE_HOSTS[host], f"https://www.{host}/{path}"
    return None


def _public_addresses(host, port):
    addresses = {row[4][0] for row in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    if not addresses or any(not ip.is_global or ip.is_multicast or ip.is_reserved or getattr(ip, "is_site_local", False)
                            for ip in map(ipaddress.ip_address, addresses)):
        raise ValueError("Expected a public host.")
    return addresses


class PublicHTTPSConnection(HTTPSConnection):
    def connect(self):
        addresses = _public_addresses(self.host, self.port)
        address = min(addresses, key=lambda item: (":" in item, item))
        sock = socket.create_connection((address, self.port), self.timeout)
        try:
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except BaseException:
            sock.close()
            raise


class _Page(HTMLParser):
    hidden = {"head", "script", "style", "template", "noscript", "svg"}
    blocks = {"p", "div", "section", "li", "h1", "h2", "h3", "h4", "tr", "br", "footer", "header", "td"}

    def __init__(self, *, include_profiles=False):
        super().__init__()
        self.skipped = []
        self.parts = []
        self.include_profiles = include_profiles

    def handle_starttag(self, tag, attrs):
        if tag in self.hidden:
            self.skipped.append(tag)
        if tag in self.blocks and not self.skipped:
            self.parts.append("\n")
        if tag == "a" and self.include_profiles and not self.skipped:
            if profile := social_profile(dict(attrs).get("href")):
                self.parts.append(f"\n{profile[0]}: {profile[1]}\n")

    def handle_endtag(self, tag):
        if self.skipped and self.skipped[-1] == tag:
            self.skipped.pop()
        if tag in self.blocks and not self.skipped:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skipped:
            self.parts.append(data)


def _text(body):
    return "\n".join(line for raw in body.splitlines() if (line := " ".join(raw.split())))[:PAGE_TEXT]


def _direct(url):
    parts = urlsplit(page_url(url))
    if not parts.hostname:
        return ""
    connection = PublicHTTPSConnection(parts.hostname, timeout=4)
    try:
        target = parts.path + ("?" + parts.query if parts.query else "")
        connection.request("GET", target, headers={"Accept": "text/html, text/plain", "User-Agent": "KAPPY Scout/1.0"})
        with connection.getresponse() as response:
            if response.status in {401, 402, 403, 429, 451}:
                return DIRECT_DENIED
            kind = response.headers.get_content_type()
            if response.status != 200 or kind not in {"text/html", "text/plain", "application/xhtml+xml"}:
                return ""
            body = response.read(256_000).decode(response.headers.get_content_charset() or "utf-8", "replace")
        if kind != "text/plain":
            page = _Page(include_profiles=True)
            page.feed(body)
            body = "".join(page.parts)
        return _text(body)
    except (OSError, HTTPException, ValueError, LookupError):
        return ""
    finally:
        connection.close()


def _invoke(command, deadline):
    timeout = min(8, deadline - time.monotonic())
    if timeout <= 0:
        return b""
    end = time.monotonic() + timeout
    root = Path(__file__).resolve().parent.parent
    with TemporaryDirectory(prefix="kappy-public-") as home:
        try:
            process = subprocess.Popen(command, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                       stdin=subprocess.DEVNULL, start_new_session=True,
                                       env={"HOME": home, "PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8"})
        except OSError:
            return b""
        with process.stdout as pipe, DefaultSelector() as selector:
            try:
                selector.register(pipe, EVENT_READ)
                buffer = bytearray()
                while len(buffer) <= MAX_OUTPUT and selector.select(max(0, end - time.monotonic())):
                    chunk = os.read(pipe.fileno(), 16_384)
                    if not chunk:
                        process.wait(timeout=max(0, end - time.monotonic()))
                        return bytes(buffer)
                    buffer.extend(chunk)
                    if time.monotonic() >= end:
                        break
            except (OSError, subprocess.TimeoutExpired):
                pass
            finally:
                if process.returncode is None:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    process.wait()
    return b""


def _reach(action, value, deadline):
    binary = os.environ.get("KAPPY_AGENT_REACH_BIN", "")
    if not os.path.isabs(binary):
        return []
    if action == "read":
        command = [sys.executable, "-m", "scout.public_pages", value, binary]
    else:
        command = [binary, "web", "search", value, "--limit", "6", "--backend", "exa"]
    try:
        result = json.loads(_invoke(command, deadline))
        if not isinstance(result, dict):
            return []
        error = result.get("error")
        code = error.get("code") if isinstance(error, dict) else None
        if isinstance(code, str) and code in DENIED:
            raise ReachDenied(code)
        if result.get("ok") is True and isinstance(result.get("items"), list):
            return [item for item in result["items"][:6] if isinstance(item, dict)]
    except (ValueError, UnicodeError):
        pass
    return []


def discover(query, deadline):
    return [item.get("url") for item in _reach("search", query, deadline)]


def searx(query, deadline, *, images=False, fail_fast=False):
    endpoint = os.environ.get("KAPPY_SEARCH_URL")
    budget = deadline - time.monotonic()
    if not endpoint or budget <= 0:
        return []
    params = {"q": query, "format": "json", "language": "all"}
    if images:
        params["categories"] = "images"
    try:
        response = research._request_json(research._provider_url(endpoint) + ("&" if urlsplit(endpoint).query else "?")
                                          + urlencode(params), timeout=min(budget, 7))
    except research.ProviderError:
        if fail_fast:
            raise
        return []
    rows = response.get("results")
    return [item.get("url") for item in rows[:12] if isinstance(item, dict)] if isinstance(rows, list) else []


def read(url, deadline):
    def link_text(match):
        label, target = match.groups()
        profile = social_profile(target)
        return f"{label}\n{profile[0]}: {profile[1]}\n" if profile else label

    for item in _reach("read", url, deadline):
        body = item.get("text")
        if (page_url(item.get("url")) == url and isinstance(body, str)
                and "Warning: This page maybe not yet fully loaded" not in body and len(body) >= 100):
            body = re.sub(r"!\[[^\]\n]*\]\([^\n)]*\)", "", body)
            body = re.sub(r"\[([^\]\n]+)\]\((https?://[^\n)]*)\)", link_text, body)
            body = _text(body)
            LOG.info("public_page_read provider=agent_reach characters=%d", len(body))
            return body
    body = _invoke([sys.executable, "-m", "scout.public_pages", url], deadline).decode("utf-8", "replace")
    if body == DIRECT_DENIED:
        LOG.info("public_page_read_denied provider=direct")
        raise ReachDenied("PLATFORM_BLOCKED")
    LOG.info("public_page_read provider=direct characters=%d", len(body))
    return body


if __name__ == "__main__":
    url = page_url(sys.argv[1])
    if url:
        if len(sys.argv) == 3:
            try:
                _public_addresses(urlsplit(url).hostname, 443)
            except (OSError, ValueError):
                sys.exit(1)
            binary = sys.argv[2]
            os.execv(binary, [binary, "web", "read", url, "--backend", "jina"])
        print(_direct(url), end="")
