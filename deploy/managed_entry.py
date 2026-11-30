#!/usr/bin/env python3
"""Stable managed entry point; start a release only after read-only schema checks."""
import os
from pathlib import Path
import socket
import stat
import subprocess
import sys


def notify_ready():
    destination = os.getenv("NOTIFY_SOCKET", "")
    if not destination or destination[0] not in "/@":
        raise RuntimeError("The managed Telegram unit requires systemd readiness notifications.")
    if destination.startswith("@"):
        destination = "\0" + destination[1:]
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as client:
        client.sendto(b"READY=1\nSTATUS=Telegram polling received a valid response", destination)


def private_existing_state():
    root = Path(os.getenv("KAPPY_STATE_DIR", str(Path.home() / ".local/state/kappy-scout")))
    if not root.is_absolute() or root.resolve() != root:
        return False
    for path, kind in [(root, stat.S_ISDIR), (root / "secret-key", stat.S_ISREG),
                       (root / "pilot.sqlite3", stat.S_ISREG)]:
        info = path.lstat()
        if not kind(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            return False
    return True


def preflight(release):
    if not private_existing_state():
        return False
    # The auto-deployer never runs an applying migration or changes dependencies.
    databases = ["default"]
    if os.getenv("KAPPY_CATALOG_DB_NAME"):
        host = Path(os.getenv("KAPPY_CATALOG_DB_HOST", ""))
        if not host.is_absolute() or not host.is_dir():
            return False
        databases.append("catalog")
    for database in databases:
        result = subprocess.run([sys.executable, str(release / "manage.py"), "migrate",
                                 "--check", "--noinput", "--database", database],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=20)
        if result.returncode:
            return False
    return True


def telegram():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "scout.settings")
    import django
    django.setup()
    from django.core.management import call_command
    from scout.management.commands import telegram_scout
    original = telegram_scout.TelegramClient

    class ReadinessClient(original):
        _ready = False

        def updates(self, *args, **kwargs):
            values = super().updates(*args, **kwargs)
            if not self._ready:
                notify_ready()
                self._ready = True
            return values

    # Instrument the existing worker's normal first poll. No extra Telegram API
    # call, no synthetic message, and no polling from the controller process.
    telegram_scout.TelegramClient = ReadinessClient
    call_command("telegram_scout", poll=True)


def main(argv=None):
    os.umask(0o077)
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    sys.dont_write_bytecode = True
    args = sys.argv[1:] if argv is None else argv
    if args not in (["preflight"], ["telegram"], ["web"]):
        return 2
    release = Path.cwd().resolve()
    expected = Path.home() / ".local/share/kappy-scout-cd"
    if ((expected / "current").resolve() != release or release.parent != expected / "releases"
            or Path(__file__).resolve().parent != expected / "control"):
        print("Use the installed managed unit and active release pointer.", file=sys.stderr)
        return 1
    sys.path.insert(0, str(release))
    try:
        if args == ["preflight"]:
            if not preflight(release):
                print("Read-only database checks did not pass; manual review required.", file=sys.stderr)
                return 1
        elif args == ["web"]:
            import pilot
            pilot.run()
        else:
            telegram()
    except (KeyboardInterrupt, SystemExit):
        raise
    except Exception:
        print("Managed service failed a startup or runtime check. No provider details logged.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
