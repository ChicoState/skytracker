from datetime import timedelta
from ipaddress import ip_address

from asgiref.sync import sync_to_async
from django.conf import settings
from django.contrib.auth.backends import ModelBackend
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .models import AuthAttempt, User


WINDOW = timedelta(minutes=15)


def client_address(request):
    address = request.META.get("REMOTE_ADDR")
    if address in settings.ACCOUNTS_TRUSTED_PROXY_IPS:
        address = request.META.get("HTTP_X_REAL_IP") or address
    try:
        return str(ip_address(address))
    except ValueError:
        return "unknown"


def account_identifier(email):
    email = email.strip()
    if len(email) > 254 or "\x00" in email:
        return ""
    # Use the persisted identifier when database and Python casing rules differ.
    stored_email = User.objects.with_email(email).values_list("email", flat=True).first()
    return (stored_email or email).casefold()


def reserve_attempt(request, purpose, identifier, account_limit=5, ip_limit=30):
    """Reserve a slot before verification so simultaneous requests share one budget."""
    address = client_address(request)
    slots = []
    with transaction.atomic():
        # Always acquire the IP row first. A blocked IP cannot create more account rows.
        for kind, value, limit in (
            ("ip", address, ip_limit),
            ("account", identifier, account_limit),
        ):
            key = salted_hmac(f"accounts.{purpose}.{kind}", value, algorithm="sha256").hexdigest()
            row, _ = AuthAttempt.objects.select_for_update().get_or_create(
                pk=key, defaults={"expires_at": timezone.now() + WINDOW}
            )
            now = timezone.now()
            if row.expires_at <= now:
                row.count = 0
                row.expires_at = now + WINDOW
            if row.count >= limit:
                return None
            row.count += 1
            row.save(update_fields=["count", "expires_at"])
            slots.append((key, row.expires_at))
    return slots


def release_attempt(slots):
    for key, expires_at in slots:
        AuthAttempt.objects.filter(pk=key, expires_at=expires_at, count__gt=0).update(count=F("count") - 1)


class ThrottledModelBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        identifier = username or kwargs.get("email")
        if identifier is None or password is None:
            return None
        slots = None
        if request is not None:
            slots = reserve_attempt(request, "login", account_identifier(identifier))
            if slots is None:
                request.login_throttled = True
                return None
        with transaction.atomic():
            # A successful check may upgrade the hash. Serialize that write with password resets.
            user = User.objects.with_email(identifier).select_for_update().first()
            if user is None:
                User().set_password(password)
                return None
            if not user.check_password(password) or not self.user_can_authenticate(user):
                return None
        if slots:
            release_attempt(slots)
        return user

    async def aauthenticate(self, request, username=None, password=None, **kwargs):
        return await sync_to_async(self.authenticate)(request, username, password, **kwargs)
