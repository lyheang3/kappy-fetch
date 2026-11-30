import fcntl
from pathlib import Path
import shutil
import sqlite3

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.contrib.sessions.models import Session


class Command(BaseCommand):
    help = "Back up to a new private directory; --restore restores offline and revokes all sessions."

    def add_arguments(self, parser):
        parser.add_argument("directory")
        parser.add_argument("--restore", action="store_true")

    def handle(self, directory, restore, **options):
        folder = Path(directory).expanduser().resolve()
        if folder == settings.BASE_DIR or settings.BASE_DIR in folder.parents:
            raise CommandError("Backups must be outside the source directory.")
        database = settings.STATE / "pilot.sqlite3"
        if not restore:
            folder.mkdir(mode=0o700, parents=True, exist_ok=False)
            with sqlite3.connect(database) as source, sqlite3.connect(folder / "pilot.sqlite3") as target:
                source.backup(target)
            shutil.copyfile(settings.STATE / "secret-key", folder / "secret-key")
        else:
            if folder.stat().st_mode & 0o077:
                raise CommandError("Backup directory must have mode 0700.")
            source_path = folder / "pilot.sqlite3"
            key_path = folder / "secret-key"
            if not source_path.is_file() or not key_path.is_file():
                raise CommandError("Backup is incomplete.")
            if any(path.is_symlink() or path.stat().st_mode & 0o077 for path in (source_path, key_path)):
                raise CommandError("Backup files must be private regular files.")
            if len(key_path.read_text().strip()) < 64:
                raise CommandError("Backup server key is incomplete.")
            with (settings.STATE / "pilot.lock").open("a") as lock, (settings.STATE / "telegram.lock").open("a") as bot_lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    fcntl.flock(bot_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise CommandError("Stop the pilot service and Telegram worker before restoring.") from None
                with sqlite3.connect(f"file:{source_path}?mode=ro", uri=True) as source:
                    if source.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                        raise CommandError("Backup failed its integrity check.")
                    source.execute("SELECT id FROM scout_access LIMIT 1")
                    with sqlite3.connect(database) as target:
                        source.backup(target)
                shutil.copyfile(key_path, settings.STATE / "secret-key")
                Session.objects.all().delete()
        self.stdout.write("Restore complete; all sessions revoked." if restore else "Private backup complete.")
