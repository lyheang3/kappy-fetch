"""Baseline HTTP adapter for tests; CLI starts the authenticated loopback pilot."""
import argparse
import ipaddress
import json
import os
from pathlib import Path
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

import google_photos


PUBLIC = Path(__file__).resolve().parent / "public"
DEFAULT_PORT = 8765
MAX_BODY = 32 * 1024
MAX_RESPONSE = 2 * 1024 * 1024
MAX_ASSET = 4 * 1024 * 1024
MAX_INPUT = 2048
MAX_LOCALITY = 120
MAX_BATCH = 20
STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".webmanifest": "application/manifest+json",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
}
PUBLIC_ASSETS = (
    "styles.css", "account.css", "account.js", "favicon.svg", "manifest.webmanifest",
    "pwa.js", "sw.js", "icon-192.png", "icon-512.png", "street-scene.webp",
)
SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'none'; "
        "script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "font-src 'self'; connect-src 'self'; manifest-src 'self'; worker-src 'self'; base-uri 'none'; "
        "form-action 'self'; frame-ancestors 'none'; object-src 'none'"
    ),
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


class RequestProblem(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


def normalized_origin(origin):
    """Return (scheme, canonical HTTP authority) for an exact origin."""
    if not isinstance(origin, str) or not origin or len(origin) > 300:
        raise ValueError("invalid origin")
    if not re.fullmatch(r"[\x21-\x7e]+", origin):
        raise ValueError("invalid origin")
    parts = urlsplit(origin)
    if (parts.scheme not in {"http", "https"} or not parts.hostname or parts.path
            or parts.query or parts.fragment or parts.username is not None
            or parts.password is not None or "%" in parts.netloc or "\\" in parts.netloc):
        raise ValueError("expected an exact http(s) origin with no trailing slash")
    host = parts.hostname.lower()
    if ":" in host:
        if ipaddress.ip_address(host).version != 6:
            raise ValueError("invalid host")
        host = f"[{host}]"
    elif not re.fullmatch(r"[a-z0-9][a-z0-9.-]*", host):
        raise ValueError("invalid host")
    port = parts.port
    if port == 0:
        raise ValueError("invalid origin port")
    default = 80 if parts.scheme == "http" else 443
    return parts.scheme, host if port in (None, default) else f"{host}:{port}"


def _validate_request(payload, limit):
    if not isinstance(payload, dict) or set(payload) - {"inputs", "locality"}:
        raise RequestProblem(400, "Expected an object with inputs and optional locality.")
    inputs = payload.get("inputs")
    if not isinstance(inputs, list) or not 1 <= len(inputs) <= limit:
        raise RequestProblem(400, f"Submit between 1 and {limit} venue names or Maps links.")
    if any(not isinstance(item, str) or not item.strip() or len(item) > MAX_INPUT
           or any(ord(char) < 32 or ord(char) == 127 or 0xD800 <= ord(char) <= 0xDFFF for char in item)
           for item in inputs):
        raise RequestProblem(400, f"Each input must be one line of at most {MAX_INPUT} characters.")
    locality = payload.get("locality", "")
    if (not isinstance(locality, str) or len(locality) > MAX_LOCALITY
            or any(ord(char) < 32 or ord(char) == 127 or 0xD800 <= ord(char) <= 0xDFFF for char in locality)):
        raise RequestProblem(400, f"Locality must be one line of at most {MAX_LOCALITY} characters.")
    return [item.strip() for item in inputs], locality.strip() or "Phnom Penh"


def _safe_config(engine):
    raw = engine.config()
    mode = raw["mode"]
    limit = raw["maxBatch"]
    if mode not in {"demo", "live"} or type(limit) is not int or limit < 1:
        raise ValueError("invalid research config")
    return {"mode": mode, "modelEnabled": bool(raw["modelEnabled"]), "maxBatch": min(limit, MAX_BATCH)}


class ProspectingServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 24

    def __init__(self, port, engine, allowed_origins=(), static_dir=PUBLIC):
        self.static_dir = Path(static_dir).resolve()
        self.engine = engine
        self.research_slots = threading.BoundedSemaphore(2)
        self.photo_slot = threading.BoundedSemaphore(1)
        self._connections = threading.BoundedSemaphore(24)
        trusted = {normalized_origin(item) for item in allowed_origins}
        if any(scheme != "https" for scheme, _ in trusted):
            raise ValueError("trusted proxy origins must use HTTPS")
        super().__init__(("127.0.0.1", port), ProspectingHandler)
        self.origins = trusted | {normalized_origin(f"http://{host}:{self.server_port}")
                                  for host in ("localhost", "127.0.0.1")}
        self.hosts = {authority for _, authority in self.origins}

    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(10)
        return sock, address

    def process_request(self, request, client_address):
        if not self._connections.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._connections.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._connections.release()

    def handle_error(self, request, client_address):
        # Avoid leaking query text, provider details, or environment secrets.
        return


class ProspectingHandler(BaseHTTPRequestHandler):
    server_version = "KAPPY"
    sys_version = ""

    def log_message(self, format, *args):
        return

    def _reply(self, status, body, content_type):
        self.close_connection = True
        self.send_response(status)
        for key, value in SECURITY_HEADERS.items():
            if key == "Content-Security-Policy" and google_photos.settings()["enabled"]:
                hosts = " ".join("https://" + h for h in sorted(google_photos.IMAGE_HOSTS))
                value = value.replace("img-src 'self' data:;", "img-src 'self' data: " + hosts + ";")
            self.send_header(key, value)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                pass

    def _json(self, status, value):
        body = json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode("utf-8")
        if len(body) > MAX_RESPONSE:
            raise RequestProblem(502, "The result is too large. Try a smaller batch.")
        self._reply(status, body, "application/json; charset=utf-8")

    def send_error(self, code, message=None, explain=None):
        # Do not use the base handler's HTML error, which can echo request data.
        self._json(code, {"error": "The request could not be handled."})

    def _host(self):
        hosts = self.headers.get_all("Host", [])
        if (len(hosts) != 1 or len(hosts[0]) > 300
                or not re.fullmatch(r"[A-Za-z0-9.\-:\[\]]+", hosts[0])):
            raise RequestProblem(403, "This host is not allowed.")
        # Use the raw authority so default HTTPS or HTTP ports can also be accepted.
        raw = hosts[0]
        for scheme in ("http", "https"):
            try:
                _, authority = normalized_origin(f"{scheme}://{raw}")
            except ValueError:
                continue
            if (scheme, authority) in self.server.origins:
                return raw
        raise RequestProblem(403, "This host is not allowed.")

    def _same_origin(self, host):
        origins = self.headers.get_all("Origin", [])
        fetch_sites = self.headers.get_all("Sec-Fetch-Site", [])
        if (len(origins) > 1 or len(fetch_sites) > 1
                or (fetch_sites and fetch_sites[0] not in ("same-origin", "none"))):
            raise RequestProblem(403, "Cross-origin requests are not allowed.")
        if origins:
            try:
                origin = normalized_origin(origins[0])
                same_host = normalized_origin(f"{origin[0]}://{host}")
            except ValueError:
                raise RequestProblem(403, "Cross-origin requests are not allowed.") from None
            if origin != same_host or origin not in self.server.origins:
                raise RequestProblem(403, "Cross-origin requests are not allowed.")

    def _path(self):
        if not self.path.startswith("/") or self.path.startswith("//"):
            raise RequestProblem(404, "Not found.")
        try:
            path = unquote(urlsplit(self.path).path, errors="strict")
        except (ValueError, UnicodeDecodeError):
            raise RequestProblem(404, "Not found.") from None
        if "\\" in path or any(ord(c) < 32 or ord(c) == 127 for c in path):
            raise RequestProblem(404, "Not found.")
        return path

    def _read_body(self):
        lengths = self.headers.get_all("Content-Length", [])
        types = self.headers.get_all("Content-Type", [])
        if self.headers.get_all("Transfer-Encoding"):
            raise RequestProblem(400, "Send a JSON body with a Content-Length.")
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,10}", lengths[0]):
            raise RequestProblem(411, "A valid Content-Length is required.")
        length = int(lengths[0])
        if length > MAX_BODY:
            raise RequestProblem(413, "The submitted batch is too large.")
        if len(types) != 1 or self.headers.get_content_type() != "application/json":
            raise RequestProblem(415, "Use application/json.")
        try:
            data = self.rfile.read(length)
        except TimeoutError:
            raise RequestProblem(408, "Timed out while reading the batch.") from None
        if len(data) != length:
            raise RequestProblem(400, "The JSON body is incomplete.")
        try:
            return json.loads(data.decode("utf-8"))
        except (ValueError, RecursionError):
            raise RequestProblem(400, "The body must be valid UTF-8 JSON.") from None

    def _static(self, path):
        pieces = ["index.html"] if path == "/" else path[1:].split("/")
        if any(not piece or piece.startswith(".") for piece in pieces):
            raise RequestProblem(404, "Not found.")
        target = self.server.static_dir.joinpath(*pieces).resolve()
        root = self.server.static_dir
        content_type = STATIC_TYPES.get(target.suffix.lower())
        if root not in target.parents or not content_type or not target.is_file():
            raise RequestProblem(404, "Not found.")
        with target.open("rb") as asset:
            body = asset.read(MAX_ASSET + 1)
        if len(body) > MAX_ASSET:
            raise RequestProblem(404, "Not found.")
        self._reply(200, body, content_type)

    def _dispatch(self, method):
        host = self._host()
        path = self._path()
        if method == "POST":
            self._same_origin(host)
            if path == "/api/google-photos":
                payload = self._read_body()
                if not isinstance(payload, dict) or set(payload) != {"name", "address"}:
                    raise RequestProblem(400, "Provide the exact venue name and address.")
                name, address = _validate_request({"inputs":[payload["name"],payload["address"]]}, 2)[0]
                if len(name) > 160 or len(address) > 300:
                    raise RequestProblem(400, "The venue name or address is too long.")
                if not self.server.photo_slot.acquire(blocking=False):
                    raise RequestProblem(503, "A photo lookup is already running. Try again shortly.")
                try:
                    try:
                        result = google_photos.photos_for_branch(name, address)
                    except google_photos.PlacesError as exc:
                        raise RequestProblem(502, str(exc)) from None
                    self._json(200, result)
                finally:
                    self.server.photo_slot.release()
                return
            if path != "/api/research":
                raise RequestProblem(404, "Not found.")
            cfg = _safe_config(self.server.engine)
            inputs, locality = _validate_request(self._read_body(), cfg["maxBatch"])
            if not self.server.research_slots.acquire(blocking=False):
                raise RequestProblem(503, "Research is busy. Try again when another batch finishes.")
            try:
                result = self.server.engine.research(inputs, locality)
                if (not isinstance(result, dict) or result.get("mode") not in ("demo", "live")
                        or not isinstance(result.get("results"), list)
                        or len(result["results"]) != len(inputs)):
                    raise RequestProblem(502, "Research returned an invalid result. Try again.")
                self._json(200, result)
            finally:
                self.server.research_slots.release()
        elif path == "/api/config":
            cfg = _safe_config(self.server.engine)
            photo_cfg = google_photos.settings()
            if photo_cfg["enabled"]:
                cfg["googlePhotos"] = photo_cfg
            self._json(200, cfg)
        elif path == "/api/research":
            raise RequestProblem(405, "Use POST for venue research.")
        elif path.startswith("/api/"):
            raise RequestProblem(404, "Not found.")
        else:
            self._static(path)

    def _handle(self, method):
        try:
            self._dispatch(method)
        except RequestProblem as exc:
            self._json(exc.status, {"error": exc.message})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            return
        except Exception:
            self._json(500, {"error": "An internal error occurred. Check the local setup or try again."})

    def do_GET(self):
        self._handle("GET")

    def do_HEAD(self):
        self._handle("HEAD")

    def do_POST(self):
        self._handle("POST")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run KAPPY Merchant Prospecting on localhost.")
    parser.add_argument("--port", type=int, default=os.getenv("KAPPY_PORT", str(DEFAULT_PORT)))
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("port must be between 0 and 65535")
    if os.getenv("KAPPY_TRUSTED_ORIGINS", "").strip():
        parser.error("This pilot accepts loopback only. Publication is a separate approved stage.")
    try:
        from pilot import run
        run(args.port)
    except KeyboardInterrupt:
        return 0
    except (ImportError, OSError, ValueError):
        parser.exit(1, "Could not start KAPPY. Check pinned packages, migrations, private state permissions and port.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
