from getpass import getpass

from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import transaction

from scout.models import Access, Audit


class Command(BaseCommand):
    help = "Create the first admin locally, once. Password is read privately from the terminal."

    def handle(self, **options):
        if User.objects.exists():
            raise CommandError("Bootstrap is closed: accounts already exist.")
        email = input("Admin email: ").strip().lower()
        password = getpass("New password: ")
        if password != getpass("Repeat password: "):
            raise CommandError("Passwords do not match.")
        user = User(username=email, email=email, is_staff=True, is_active=True)
        try:
            validate_email(email)
            user.full_clean(exclude=["password"])
            validate_password(password, user)
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages)) from None
        with transaction.atomic():
            Audit.objects.create(action="bootstrap")
            if User.objects.exists():
                raise CommandError("Bootstrap is closed: accounts already exist.")
            user.set_password(password)
            user.save()
            Access.objects.create(user=user, state="active")
        self.stdout.write("Admin created. Sign in at http://127.0.0.1:8765/login")
