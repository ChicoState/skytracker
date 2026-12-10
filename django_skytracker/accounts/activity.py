from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import AccountActivity, User


HISTORY_LIMIT = 50
HISTORY_AGE = timedelta(days=90)


@transaction.atomic
def record_activity(user, action):
    if not User.objects.select_for_update().filter(pk=user.pk).exists():
        return
    activity = user.account_activity
    activity.create(action=action)
    activity.filter(created_at__lt=timezone.now() - HISTORY_AGE).delete()
    activity.filter(pk__in=activity.values("pk")[HISTORY_LIMIT:]).delete()


def record_login(sender, request, user, **kwargs):
    record_activity(user, AccountActivity.Action.LOGIN)
