import os
from pathlib import Path
import secrets
import stat
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

from server import normalized_origin

BASE_DIR = Path(__file__).resolve().parent.parent
STATE = Path(os.getenv("KAPPY_STATE_DIR", str(Path.home() / ".local/state/kappy-scout"))).resolve()
if STATE == BASE_DIR or BASE_DIR in STATE.parents:
    raise ValueError("KAPPY_STATE_DIR must be outside the source directory")
STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
if STATE.stat().st_uid != os.getuid() or STATE.stat().st_mode & 0o077:
    raise ValueError("KAPPY_STATE_DIR must be owned by this user and mode 0700")
secret_file = STATE / "secret-key"
if not secret_file.exists():
    # Web and Telegram can start together. Publish only a completely written key.
    with NamedTemporaryFile(mode="w", dir=STATE) as secret:
        secret.write(secrets.token_urlsafe(64))
        secret.flush()
        os.fsync(secret.fileno())
        try:
            os.link(secret.name, secret_file)
        except FileExistsError:
            pass
if (secret_file.is_symlink() or not stat.S_ISREG(secret_file.stat().st_mode)
        or secret_file.stat().st_uid != os.getuid() or secret_file.stat().st_mode & 0o077):
    raise ValueError("The secret key must be a private regular file")
SECRET_KEY = secret_file.read_text().strip()
if len(SECRET_KEY) < 64:
    raise ValueError("The secret key is incomplete")
database_file = STATE / "pilot.sqlite3"
try:
    database_info = database_file.lstat()
except FileNotFoundError:
    pass
else:
    if (not stat.S_ISREG(database_info.st_mode) or database_info.st_uid != os.getuid()
            or database_info.st_mode & 0o077):
        raise ValueError("The pilot database must be a private regular file")
DEBUG = False
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]
PUBLIC_ORIGIN = os.getenv("KAPPY_PUBLIC_ORIGIN", "").strip()
if PUBLIC_ORIGIN:
    if normalized_origin(PUBLIC_ORIGIN)[0] != "https":
        raise ValueError("KAPPY_PUBLIC_ORIGIN must be an exact HTTPS origin")
    ALLOWED_HOSTS.append(urlsplit(PUBLIC_ORIGIN).hostname)
CSRF_TRUSTED_ORIGINS = [PUBLIC_ORIGIN] if PUBLIC_ORIGIN else []
SECURE_SSL_REDIRECT = bool(PUBLIC_ORIGIN)
SECURE_SSL_HOST = urlsplit(PUBLIC_ORIGIN).netloc if PUBLIC_ORIGIN else None
SECURE_HSTS_SECONDS = 300 if PUBLIC_ORIGIN else 0
ROOT_URLCONF = "scout.urls"
INSTALLED_APPS = ["django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions", "scout"]
MIDDLEWARE = [
    "scout.middleware.BoundaryMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "scout.middleware.AccessMiddleware",
]
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": STATE / "pilot.sqlite3",
                         "OPTIONS": {"timeout": 20}}}
CATALOG_ENABLED = bool(os.getenv("KAPPY_CATALOG_DB_NAME"))
DATABASE_ROUTERS = ["catalog.router.CatalogRouter"]
if CATALOG_ENABLED:
    INSTALLED_APPS += ["django.contrib.postgres", "catalog"]
    DATABASES["catalog"] = {
        "ENGINE": "django.db.backends.postgresql",
        **{key: os.getenv(f"KAPPY_CATALOG_DB_{key}", "") for key in ("NAME", "HOST", "PORT", "USER", "PASSWORD")},
        "OPTIONS": {"connect_timeout": 3},
    }
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates",
              "DIRS": [BASE_DIR / "scout/templates"], "APP_DIRS": True,
              "OPTIONS": {"context_processors": ["django.template.context_processors.request",
                                                   "django.contrib.auth.context_processors.auth"]}}]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
SESSION_ENGINE = "django.contrib.sessions.backends.db"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Strict"
SESSION_COOKIE_AGE = 8 * 3600
SESSION_COOKIE_SECURE = bool(PUBLIC_ORIGIN) or os.getenv("KAPPY_HTTPS") == "1"
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
CSRF_COOKIE_SAMESITE = "Strict"
CSRF_FAILURE_VIEW = "scout.views.csrf_failure"
DATA_UPLOAD_MAX_MEMORY_SIZE = 32768
FILE_UPLOAD_MAX_MEMORY_SIZE = 0
USE_TZ = True
TIME_ZONE = "Asia/Phnom_Penh"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LOGGING = {"version": 1, "disable_existing_loggers": False,
           "handlers": {"discard": {"class": "logging.NullHandler"}},
           "loggers": {"django": {"handlers": ["discard"], "propagate": False}}}
