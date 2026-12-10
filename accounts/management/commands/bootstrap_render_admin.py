"""Create only the first administrator from an owner-generated verifier."""
import os
import re

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import identify_hasher
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import connection, transaction


class Command(BaseCommand):
    help = "Create the first Madaar Render platform administrator without accepting plaintext."

    def handle(self, **options):
        if settings.SETTINGS_MODULE != "config.settings.render" or os.getenv("RENDER") != "true":
            raise CommandError("First-admin bootstrap requires the Madaar Render runtime.")
        email = os.environ.get("MADAAR_BOOTSTRAP_ADMIN_EMAIL", "").strip().casefold()
        verifier = os.environ.get("MADAAR_BOOTSTRAP_ADMIN_VERIFIER", "")
        try:
            validate_email(email)
            if len(email) > 254 or not re.fullmatch(r"pbkdf2_sha256\$[1-9][0-9]{5,6}\$[A-Za-z0-9]{22,64}\$[A-Za-z0-9+/]{43}=", verifier):
                raise ValueError
            hasher = identify_hasher(verifier)
            if not hasher.iterations <= hasher.decode(verifier)["iterations"] <= 3_000_000:
                raise ValueError
        except (ValidationError, ValueError):
            raise CommandError("First-admin bootstrap configuration is invalid.") from None

        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", [7475345611323])
            user = get_user_model()
            admins = user.objects.filter(is_superuser=True)
            if admins.exists():
                if admins.filter(email=email, is_active=True, is_staff=True).exists():
                    self.stdout.write("Madaar administrator already configured; no change.")
                    return
                raise CommandError("A platform administrator already exists; no change.")
            if user.objects.filter(email__iexact=email).exists():
                raise CommandError("The selected email already belongs to an account; no change.")
            user(email=email, password=verifier, is_active=True, is_staff=True, is_superuser=True).save()
        self.stdout.write("First Madaar administrator created.")
