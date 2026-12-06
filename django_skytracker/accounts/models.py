from django.contrib.auth.models import AbstractUser
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .managers import UserManager


def validate_birth_date(value):
    if value > timezone.localdate():
        raise ValidationError("Birth date cannot be in the future.")


def validate_timezone(value):
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValidationError("Use an IANA timezone, such as America/Los_Angeles.")


class User(AbstractUser):
    class Theme(models.TextChoices):
        SYSTEM = "system", "System"
        LIGHT = "light", "Light"
        DARK = "dark", "Dark"

    username = None
    email = models.EmailField("email address", unique=True)
    zip_code = models.CharField(max_length=10)
    birth_date = models.DateField(validators=[validate_birth_date])
    timezone = models.CharField(max_length=63, default="UTC", validators=[validate_timezone])
    email_notifications = models.BooleanField(default=False)
    theme = models.CharField(max_length=6, choices=Theme.choices, default=Theme.SYSTEM)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["zip_code", "birth_date"]

    objects = UserManager()

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("email"), name="accounts_user_email_ci_unique"),
        ]

    def __str__(self):
        return self.email


class AuthAttempt(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    count = models.PositiveSmallIntegerField(default=0)
    expires_at = models.DateTimeField(db_index=True)


class AccountActivity(models.Model):
    class Action(models.TextChoices):
        LOGIN = "login", "Signed in"
        PASSWORD_CHANGE = "password_change", "Changed password"
        PASSWORD_RECOVERY = "password_recovery", "Recovered account password"
        RECOVERY_CODES = "recovery_codes", "Generated recovery codes"
        PROFILE_CHANGE = "profile_change", "Updated account profile"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="account_activity")
    action = models.CharField(max_length=20, choices=Action.choices)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ("-created_at", "-pk")


class SecurityQuestionAnswer(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="security_answers")
    question_key = models.CharField(max_length=40)
    answer_hash = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("user", "question_key"),
                name="accounts_security_answer_user_question_unique",
            ),
        ]


class RecoveryCode(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="recovery_codes")
    code_hash = models.CharField(max_length=128)
    used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class SavedEvent(models.Model):
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="saved_events",
    )
    event_id = models.CharField(max_length=100)
    label = models.CharField(max_length=200, blank=True)
    title = models.CharField(max_length=200, blank=True)
    start_time_utc = models.DateTimeField(null=True, blank=True)
    end_time_utc = models.DateTimeField(null=True, blank=True)
    timezone = models.CharField(max_length=63, blank=True)
    location_label = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=("owner", "event_id"),
                name="accounts_saved_event_owner_event_unique",
            ),
        ]

    def __str__(self):
        return self.label or self.event_id


class Location(models.Model):
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="locations",
    )
    label = models.CharField(max_length=120)
    latitude = models.DecimalField(max_digits=8, decimal_places=5,
                                   validators=[MinValueValidator(-90), MaxValueValidator(90)])
    longitude = models.DecimalField(max_digits=8, decimal_places=5,
                                    validators=[MinValueValidator(-180), MaxValueValidator(180)])
    elevation_meters = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    timezone = models.CharField(max_length=63, default="UTC", validators=[validate_timezone])
    source = models.CharField(max_length=40, default="manual")
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("label", "created_at")
        constraints = [
            models.UniqueConstraint(fields=("owner", "label"), name="accounts_location_owner_label_unique"),
            models.UniqueConstraint(
                fields=("owner",), condition=models.Q(is_default=True), name="accounts_location_owner_default_unique",
            ),
        ]

    def __str__(self):
        return self.label
