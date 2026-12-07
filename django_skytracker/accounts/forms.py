from django import forms
from django.contrib.auth.forms import (
    AuthenticationForm,
    BaseUserCreationForm,
    PasswordChangeForm,
    UserChangeForm,
    UserCreationForm,
)
from django.contrib.auth.password_validation import password_validators_help_text_html
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator

from .models import Location, SavedEvent, User, validate_timezone
from .recovery import INVALID_RECOVERY
from .throttling import release_attempt, reserve_attempt


validate_zip = RegexValidator(r"\A[0-9]{5}(?:-[0-9]{4})?\Z", "Enter a valid US ZIP code.")


class AccountDetailsForm(forms.ModelForm):
    theme = forms.ChoiceField(choices=User.Theme.choices, required=False)

    class Meta:
        model = User
        fields = ("first_name", "last_name", "zip_code", "birth_date", "timezone", "email_notifications", "theme")
        widgets = {
            "first_name": forms.TextInput(attrs={"autocomplete": "given-name"}),
            "last_name": forms.TextInput(attrs={"autocomplete": "family-name"}),
            "zip_code": forms.TextInput(attrs={"autocomplete": "postal-code"}),
            "birth_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "autocomplete": "bday"}),
        }
        help_texts = {"zip_code": "Enter a US ZIP code, such as 95929 or 95929-1234."}

    def clean_theme(self):
        return self.cleaned_data["theme"] or self.instance.theme

    def clean_zip_code(self):
        zip_code = self.cleaned_data["zip_code"]
        if self.instance._state.adding or zip_code != self.instance.zip_code:
            validate_zip(zip_code)
        return zip_code


class SignupForm(BaseUserCreationForm, AccountDetailsForm):
    email = forms.EmailField(label="Email address", widget=forms.EmailInput(attrs={"autocomplete": "username"}))
    theme = None

    class Meta(AccountDetailsForm.Meta):
        fields = ("email", "first_name", "last_name", "zip_code", "birth_date", "timezone")

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        if User.objects.with_email(email).exists():
            raise ValidationError("An account already uses this email address.")
        return email


class LoginForm(AuthenticationForm):
    remember_me = forms.BooleanField(required=False, label="Remember me on this device")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].widget = forms.EmailInput(attrs={"autocomplete": "username", "autofocus": True})


class PasswordResetForm(forms.Form):
    email = forms.EmailField(label="Account email", widget=forms.EmailInput(attrs={"autocomplete": "username"}))
    recovery_code = forms.CharField(
        max_length=128, widget=forms.PasswordInput(attrs={"autocomplete": "off"}),
        error_messages={"required": INVALID_RECOVERY},
    )
    new_password1 = forms.CharField(label="New password", strip=False,
        help_text=password_validators_help_text_html(),
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    new_password2 = forms.CharField(label="Confirm new password", strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    def clean(self):
        data = super().clean()
        if "new_password1" in data and "new_password2" in data and data["new_password1"] != data["new_password2"]:
            self.add_error("new_password2", "The two passwords do not match.")
        return data


class CurrentPasswordForm(forms.Form):
    current_password = forms.CharField(
        strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "current-password"})
    )

    def __init__(self, *args, request, **kwargs):
        super().__init__(*args, **kwargs)
        self.request = request

    def clean_current_password(self):
        password = self.cleaned_data["current_password"]
        verify_current_password(self.request, password)
        return password


def verify_current_password(request, password):
    slots = reserve_attempt(request, "current-password", request.user.email.casefold())
    if slots is None:
        raise ValidationError("Too many attempts. Try again later.")
    if not request.user.check_password(password):
        raise ValidationError("Your current password is incorrect.")
    release_attempt(slots)


class AccountPasswordChangeForm(PasswordChangeForm):
    def __init__(self, *args, request, **kwargs):
        super().__init__(*args, **kwargs)
        self.request = request

    def clean_old_password(self):
        password = self.cleaned_data["old_password"]
        verify_current_password(self.request, password)
        return password


class DeleteAccountForm(CurrentPasswordForm):
    confirm = forms.BooleanField(label="I understand that deleting my account is permanent.")


class SavedEventForm(forms.ModelForm):
    class Meta:
        model = SavedEvent
        fields = ("event_id", "label", "title", "start_time_utc", "end_time_utc", "timezone", "location_label")

    def clean_timezone(self):
        value = self.cleaned_data["timezone"]
        if value:
            validate_timezone(value)
        return value


class LocationForm(forms.ModelForm):
    class Meta:
        model = Location
        fields = ("label", "latitude", "longitude", "elevation_meters", "timezone")
        widgets = {
            "latitude": forms.NumberInput(attrs={"step": "0.00001", "min": "-90", "max": "90"}),
            "longitude": forms.NumberInput(attrs={"step": "0.00001", "min": "-180", "max": "180"}),
            "elevation_meters": forms.NumberInput(attrs={"step": "0.01"}),
        }

    def clean_label(self):
        label = self.cleaned_data["label"]
        if "label" in self.changed_data and Location.objects.filter(
            owner=self.instance.owner, label__iexact=label
        ).exclude(pk=self.instance.pk).exists():
            raise ValidationError("You already have a location with this name.")
        return label


class LocationLookupForm(forms.Form):
    zip_code = forms.CharField(label="US ZIP code", max_length=10, validators=[validate_zip])


class AdminUserCreationForm(UserCreationForm):
    zip_code = forms.CharField(max_length=10, validators=[validate_zip])

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("email", "zip_code", "birth_date")


class AdminUserChangeForm(UserChangeForm):
    class Meta:
        model = User
        fields = "__all__"
