from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django import forms
from django.contrib.auth.forms import UserChangeForm, UserCreationForm
from django.contrib.auth import password_validation
from django.contrib.auth.hashers import check_password
from django.core.exceptions import ValidationError

from .models import Location, SavedEvent, SecurityQuestionAnswer, User
from .recovery import CURATED_SECURITY_QUESTIONS, save_security_answers, verify_security_answers


class AccountDetailsForm(forms.ModelForm):
    class Meta:
        model = User
        fields = (
            "first_name",
            "last_name",
            "zip_code",
            "birth_date",
            "timezone",
            "email_notifications",
        )

    def clean_timezone(self):
        timezone = self.cleaned_data["timezone"]
        try:
            ZoneInfo(timezone)
        except ZoneInfoNotFoundError:
            raise ValidationError("Use an IANA timezone, such as America/Los_Angeles.")
        return timezone


class SignupForm(AccountDetailsForm):
    email = forms.EmailField(label="Email address")

    class Meta(AccountDetailsForm.Meta):
        fields = ("email",) + AccountDetailsForm.Meta.fields

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError("An account already uses this email address.")
        return email
    password1 = forms.CharField(label="Password", strip=False, widget=forms.PasswordInput)
    password2 = forms.CharField(label="Confirm password", strip=False, widget=forms.PasswordInput)

    def clean_password2(self):
        password2 = self.cleaned_data["password2"]
        if self.cleaned_data.get("password1") != password2:
            raise ValidationError("The two passwords do not match.")
        return password2

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get("password2")
        if password:
            password_validation.validate_password(password, self.instance)
        return cleaned_data

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password1"])
        if commit:
            user.save()
        return user


class PasswordResetForm(forms.Form):
    email = forms.EmailField(label="Account email")
    new_password1 = forms.CharField(label="New password", strip=False, widget=forms.PasswordInput)
    new_password2 = forms.CharField(label="Confirm new password", strip=False, widget=forms.PasswordInput)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["recovery_code"] = forms.CharField(label="Recovery code", required=False)
        for key, question in CURATED_SECURITY_QUESTIONS.items():
            self.fields[f"answer_{key}"] = forms.CharField(label=question, required=False)

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        try:
            self.user = User.objects.get(email__iexact=email)
        except User.DoesNotExist:
            raise ValidationError("Recovery details were not valid.")
        return email

    def clean(self):
        cleaned_data = super().clean()
        password1 = cleaned_data.get("new_password1")
        password2 = cleaned_data.get("new_password2")
        if password1 and password1 != password2:
            self.add_error("new_password2", "The two passwords do not match.")
        if password1 and hasattr(self, "user"):
            password_validation.validate_password(password1, self.user)
        if hasattr(self, "user"):
            code = cleaned_data.get("recovery_code", "").strip()
            answers = {key: cleaned_data.get(f"answer_{key}", "") for key in CURATED_SECURITY_QUESTIONS}
            has_answers = any(answers.values())
            if code and has_answers:
                raise ValidationError("Use a recovery code or security answers, not both.")
            valid_code = code and any(
                check_password(code, saved.code_hash)
                for saved in self.user.recovery_codes.filter(used_at__isnull=True)
            )
            valid_answers = verify_security_answers(self.user, answers) if has_answers else False
            if not (valid_code or valid_answers):
                raise ValidationError("Recovery details were not valid.")
        return cleaned_data

    def save(self):
        from .recovery import consume_recovery_code

        code = self.cleaned_data.get("recovery_code", "").strip()
        if code and not consume_recovery_code(self.user, code):
            raise ValidationError("Recovery details were not valid.")
        self.user.set_password(self.cleaned_data["new_password1"])
        self.user.save(update_fields=["password"])
        return self.user


class SecurityQuestionsForm(forms.Form):
    current_password = forms.CharField(widget=forms.PasswordInput)

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        choices = list(CURATED_SECURITY_QUESTIONS.items())
        for index in range(1, 4):
            self.fields[f"question_{index}"] = forms.ChoiceField(choices=choices)
            self.fields[f"answer_{index}"] = forms.CharField()

    def clean(self):
        cleaned_data = super().clean()
        if self.user and not self.user.check_password(cleaned_data.get("current_password", "")):
            raise ValidationError("Your current password is incorrect.")
        keys = [cleaned_data.get(f"question_{index}") for index in range(1, 4)]
        if len(set(keys)) != 3:
            raise ValidationError("Choose three different security questions.")
        if any(not cleaned_data.get(f"answer_{index}", "").strip() for index in range(1, 4)):
            raise ValidationError("All security question answers are required.")
        return cleaned_data

    def save(self):
        save_security_answers(
            self.user,
            [
                (self.cleaned_data[f"question_{index}"], self.cleaned_data[f"answer_{index}"])
                for index in range(1, 4)
            ],
        )


class SavedEventForm(forms.ModelForm):
    class Meta:
        model = SavedEvent
        fields = ("event_id", "label")

    def clean_event_id(self):
        return self.cleaned_data["event_id"].strip()


class LocationForm(forms.ModelForm):
    class Meta:
        model = Location
        fields = ("label", "latitude", "longitude", "elevation_meters", "timezone")
        widgets = {
            "latitude": forms.NumberInput(attrs={"step": "0.00001", "min": "-90", "max": "90"}),
            "longitude": forms.NumberInput(attrs={"step": "0.00001", "min": "-180", "max": "180"}),
            "elevation_meters": forms.NumberInput(attrs={"step": "0.01"}),
        }

    def clean_timezone(self):
        timezone = self.cleaned_data["timezone"]
        try:
            ZoneInfo(timezone)
        except ZoneInfoNotFoundError:
            raise ValidationError("Use an IANA timezone, such as America/Los_Angeles.")
        return timezone


class AdminUserCreationForm(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("email",)


class AdminUserChangeForm(UserChangeForm):
    class Meta(UserChangeForm.Meta):
        model = User
        fields = "__all__"
