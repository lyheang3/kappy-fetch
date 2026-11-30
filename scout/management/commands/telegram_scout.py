import fcntl
import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

import research
from server import RequestProblem, _validate_request
from scout.models import Access
from scout.onboarding import provider_mode
from scout.telegram_messages import HELP, format_result, parse_message
from scout.telegram_transport import TelegramClient, TelegramError
from scout.telegram_worker import member_bindings, poll


class Command(BaseCommand):
    help = "Preview a fixture reply locally or run the private Telegram polling worker."

    def add_arguments(self, parser):
        mode = parser.add_mutually_exclusive_group(required=True)
        mode.add_argument("--preview", metavar="TEXT", help="Render a local demo reply without contacting Telegram.")
        mode.add_argument("--poll", action="store_true", help="Start the configured outbound worker.")

    def handle(self, preview, **options):
        try:
            if preview is not None:
                if research.config()["mode"] != "demo":
                    raise CommandError("Preview uses fixtures. Run with KAPPY_SEARCH_URL unset.")
                inputs, locality = parse_message(preview)
                if not inputs:
                    self.stdout.write(HELP)
                    return
                inputs, locality = _validate_request({"inputs": inputs, "locality": locality}, research.MAX_BATCH)
                for reply in format_result(research.research(inputs, locality), locality):
                    self.stdout.write(reply)
                return
            members = member_bindings(os.getenv("KAPPY_TELEGRAM_MEMBERS", ""))
            client = TelegramClient(os.getenv("KAPPY_TELEGRAM_BOT_TOKEN", ""))
            research.validate_provider_config()
            with (settings.STATE / "telegram.lock").open("a") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise CommandError("Another Telegram worker or pilot restore holds the state lock.") from None
                try:
                    has_member = Access.objects.filter(
                        user_id__in=members.values(), user__is_active=True, state="active",
                    ).exists()
                except DatabaseError:
                    raise CommandError("Cannot read Scout membership. Check the state directory and database migrations.") from None
                if not has_member:
                    raise CommandError("Link at least one approved, active Scout member before polling.")
                self.stdout.write(f"Starting Telegram polling in {provider_mode()} mode.")
                try:
                    poll(client, members, settings.STATE)
                except KeyboardInterrupt:
                    self.stdout.write("Telegram polling stopped.")
        except RequestProblem as exc:
            raise CommandError(exc.message) from None
        except (ValueError, research.ProviderError, TelegramError) as exc:
            raise CommandError(str(exc)) from None
