from contextlib import closing, contextmanager
import fcntl
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection


@contextmanager
def pilot_snapshot(path):
    if not path.is_file():
        raise CommandError("The pilot database is missing.")
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as source:
            tables = {row[0] for row in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            required = {"django_migrations", *connection.introspection.django_table_names()}
            if not required <= tables:
                raise CommandError("The database is missing pilot tables.")
            if source.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise CommandError("Database integrity check failed.")
            yield source
    except sqlite3.DatabaseError as error:
        raise CommandError("Could not read or copy the pilot database.") from error


class Command(BaseCommand):
    help = "Back up to a new private directory; --restore restores offline and revokes all sessions."

    def add_arguments(self, parser):
        parser.add_argument("directory")
        parser.add_argument("--restore", action="store_true")

    def handle(self, directory, restore, **options):
        folder = Path(directory).expanduser().resolve()
        if folder == settings.BASE_DIR or settings.BASE_DIR in folder.parents:
            raise CommandError("Backups must be outside the source directory.")
        if folder == settings.STATE:
            raise CommandError("Choose a backup directory separate from pilot state.")
        database = settings.STATE / "pilot.sqlite3"
        if not restore:
            with pilot_snapshot(database) as source:
                folder.mkdir(mode=0o700, parents=True, exist_ok=False)
                with closing(sqlite3.connect(folder / "pilot.sqlite3")) as target:
                    source.backup(target)
                shutil.copyfile(settings.STATE / "secret-key", folder / "secret-key")
        else:
            if not folder.is_dir() or folder.stat().st_mode & 0o077:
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
                # Prepare the key and revoke restored sessions before replacing any live data.
                with pilot_snapshot(source_path) as source, TemporaryDirectory(dir=settings.STATE) as temporary:
                    staged = Path(temporary)
                    shutil.copyfile(key_path, staged / "secret-key")
                    with closing(sqlite3.connect(staged / "restore.sqlite3")) as snapshot:
                        source.backup(snapshot)
                        snapshot.execute("DELETE FROM django_session")
                        snapshot.commit()
                        with closing(sqlite3.connect(database)) as target:
                            snapshot.backup(target)
                    (staged / "secret-key").replace(settings.STATE / "secret-key")
        self.stdout.write("Restore complete; all sessions revoked." if restore else "Private backup complete.")
