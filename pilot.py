import os
import fcntl
import re
from urllib.parse import urlsplit

os.umask(0o077)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "scout.settings")

from django.core.wsgi import get_wsgi_application
from waitress import serve

def validate_provider_config():
    endpoint = os.getenv("KAPPY_MODEL_URL", "").strip()
    if not endpoint:
        return
    cap = os.getenv("KAPPY_MODEL_MAX_CALLS", "")
    if not os.getenv("KAPPY_MODEL_NAME", "").strip() or not re.fullmatch(r"[0-9]{1,6}", cap) or int(cap) < 1:
        raise ValueError("A configured model needs its exact approved model ID and a positive KAPPY_MODEL_MAX_CALLS cap")
    import research
    parsed = urlsplit(research._provider_url(endpoint))
    if parsed.query or (parsed.scheme != "https" and parsed.hostname not in {"127.0.0.1", "localhost", "::1"}):
        raise ValueError("A remote model endpoint must use HTTPS without query credentials")


def run(port=None):
    validate_provider_config()
    from django.conf import settings
    lock = (settings.STATE / "pilot.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    serve(get_wsgi_application(), host="127.0.0.1", port=port if port is not None else int(os.getenv("KAPPY_PORT", "8765")),
          threads=4, max_request_body_size=32768, connection_limit=24,
          trusted_proxy="127.0.0.1" if settings.PUBLIC_ORIGIN else None,
          trusted_proxy_headers={"x-forwarded-proto"} if settings.PUBLIC_ORIGIN else set(),
          channel_timeout=30, expose_tracebacks=False)


if __name__ == "__main__":
    run()
