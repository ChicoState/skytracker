from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.activity import HISTORY_AGE
from accounts.models import AccountActivity, AuthAttempt


class Command(BaseCommand):
    help = "Remove expired authentication counters and account activity."

    def handle(self, *args, **options):
        now = timezone.now()
        expired = AuthAttempt.objects.filter(expires_at__lte=now)
        with transaction.atomic():
            # Reservations lock IP and account rows together. Skip busy rows during cleanup.
            attempts, _ = expired.filter(pk__in=expired.select_for_update(skip_locked=True).values("pk")).delete()
        events, _ = AccountActivity.objects.filter(created_at__lt=now - HISTORY_AGE).delete()
        self.stdout.write(f"Removed {attempts} authentication counters and {events} account activity entries.")
