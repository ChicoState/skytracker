import secrets

from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from .activity import record_activity
from .models import AccountActivity, RecoveryCode, User


RECOVERY_CODE_COUNT = 10
RECOVERY_CODE_LENGTH = 12
INVALID_RECOVERY = "Recovery details were not valid."


@transaction.atomic
@sensitive_variables("raw_codes")
def issue_recovery_codes(user):
    User.objects.select_for_update().get(pk=user.pk)
    raw_codes = [secrets.token_urlsafe(RECOVERY_CODE_LENGTH) for _ in range(RECOVERY_CODE_COUNT)]
    RecoveryCode.objects.filter(user=user).delete()
    RecoveryCode.objects.bulk_create(
        [RecoveryCode(user=user, code_hash=make_password(code)) for code in raw_codes]
    )
    return raw_codes


@transaction.atomic
@sensitive_variables("submitted_code", "password_data")
def reset_with_code(email, submitted_code, password_data):
    user = User.objects.with_email(email).select_for_update().filter(is_active=True).first()
    available = list(user.recovery_codes.filter(used_at__isnull=True)) if user else []
    matched = None
    for code in available:
        if check_password(submitted_code, code.code_hash):
            matched = code
    # Do comparable work for unknown accounts and accounts with fewer remaining codes.
    for _ in range(RECOVERY_CODE_COUNT - len(available)):
        make_password(submitted_code)
    if matched is None:
        return None

    form = SetPasswordForm(user, password_data)
    if form.is_valid():
        matched.used_at = timezone.now()
        matched.save(update_fields=["used_at"])
        form.save()
        record_activity(user, AccountActivity.Action.PASSWORD_RECOVERY)
    return form
