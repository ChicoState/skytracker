from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, PasswordChangeView
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods, require_POST, require_safe
from django.views.generic.edit import FormView
from implementation.astronomy.models import ProviderError
from implementation.astronomy.providers.open_meteo import geocode_zip

from .activity import HISTORY_AGE, HISTORY_LIMIT, record_activity
from .forms import (
    AccountDetailsForm, AccountPasswordChangeForm, CurrentPasswordForm, DeleteAccountForm, LocationForm,
    LocationLookupForm, LoginForm, PasswordResetForm, SavedEventForm, SignupForm,
)
from .models import AccountActivity, Location, SavedEvent, User
from .recovery import INVALID_RECOVERY, issue_recovery_codes, reset_with_code
from .throttling import account_identifier, release_attempt, reserve_attempt


class AccountLoginView(LoginView):
    authentication_form = LoginForm
    template_name = "accounts/login.html"

    def form_valid(self, form):
        response = super().form_valid(form)
        self.request.session.set_expiry(settings.SESSION_COOKIE_AGE if form.cleaned_data["remember_me"] else 0)
        return response

    def form_invalid(self, form):
        if getattr(self.request, "login_throttled", False):
            form.add_error(None, "Too many attempts. Try again later.")
            return self.render_to_response(self.get_context_data(form=form), status=429)
        return super().form_invalid(form)


@method_decorator([sensitive_post_parameters(), never_cache], name="dispatch")
class SignupView(FormView):
    form_class = SignupForm
    template_name = "accounts/signup.html"

    def post(self, request, *args, **kwargs):
        identifier = account_identifier(request.POST.get("email", ""))
        if reserve_attempt(request, "signup", identifier) is None:
            return self.render_to_response(self.get_context_data(form=None, throttled=True), status=429)
        return super().post(request, *args, **kwargs)

    @sensitive_variables("codes")
    def form_valid(self, form):
        try:
            with transaction.atomic():
                user = form.save()
                codes = issue_recovery_codes(user)
                record_activity(user, AccountActivity.Action.RECOVERY_CODES)
        except IntegrityError:
            if not User.objects.with_email(form.cleaned_data["email"]).exists():
                raise
            form.add_error("email", "An account already uses this email address.")
            return self.form_invalid(form)
        login(self.request, user)
        self.request.session.set_expiry(0)
        return render(self.request, "accounts/recovery_codes.html", {"recovery_codes": codes})


@method_decorator([sensitive_post_parameters(), never_cache], name="dispatch")
class PasswordResetView(FormView):
    form_class = PasswordResetForm
    template_name = "accounts/password_reset_form.html"
    success_url = reverse_lazy("accounts:password_reset_complete")

    def post(self, request, *args, **kwargs):
        identifier = account_identifier(request.POST.get("email", ""))
        slots = reserve_attempt(request, "recovery", identifier)
        form = self.get_form()
        if slots is None:
            return self.render_to_response(self.get_context_data(form=None, throttled=True), status=429)
        if not form.is_valid():
            return self.form_invalid(form)

        result = reset_with_code(form.cleaned_data["email"], form.cleaned_data["recovery_code"], request.POST)
        if result is None:
            form.add_error(None, INVALID_RECOVERY)
        elif result.errors:
            for field, errors in result.errors.as_data().items():
                form.add_error(None if field == "__all__" else field, errors)
        else:
            release_attempt(slots)
            return super().form_valid(form)
        return self.form_invalid(form)


@method_decorator(never_cache, name="dispatch")
class AccountPasswordChangeView(PasswordChangeView):
    form_class = AccountPasswordChangeForm
    template_name = "accounts/password_change.html"
    success_url = reverse_lazy("accounts:security")

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "request": self.request}

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        request.user = get_object_or_404(User.objects.select_for_update(), pk=request.user.pk)
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        response = super().form_valid(form)
        record_activity(self.request.user, AccountActivity.Action.PASSWORD_CHANGE)
        messages.success(self.request, "Your password was changed.")
        return response


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def profile(request):
    form = AccountDetailsForm(request.POST if request.method == "POST" else None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        # Restrict writes to profile fields so password changes are never overwritten.
        with transaction.atomic():
            get_object_or_404(User.objects.select_for_update(), pk=request.user.pk)
            form.instance.save(update_fields=form.changed_data)
            if {"first_name", "last_name", "zip_code", "birth_date", "timezone"}.intersection(form.changed_data):
                record_activity(request.user, AccountActivity.Action.PROFILE_CHANGE)
        messages.success(request, "Your account settings were saved.")
        return redirect("accounts:profile")
    if form.errors:
        messages.error(request, "Review the highlighted account fields.")
    request.session.pop("new_recovery_codes", None)
    return render(request, "accounts/profile.html", {"form": form})


@login_required
@never_cache
@sensitive_post_parameters()
@sensitive_variables("codes")
@require_http_methods(["GET", "POST"])
def security(request):
    if request.method == "POST":
        with transaction.atomic():
            user = get_object_or_404(User.objects.select_for_update(), pk=request.user.pk)
            request.user = user
            form = CurrentPasswordForm(request.POST, request=request)
            if form.is_valid():
                codes = issue_recovery_codes(user)
                record_activity(user, AccountActivity.Action.RECOVERY_CODES)
                messages.success(request, "Replacement recovery codes were generated.")
                return render(request, "accounts/recovery_codes.html", {"recovery_codes": codes})
    else:
        form = CurrentPasswordForm(request=request)
    return render(request, "accounts/security.html", {
        "form": form,
        "unused_codes": request.user.recovery_codes.filter(used_at__isnull=True).count(),
        "profile_complete": bool(request.user.zip_code and request.user.birth_date and request.user.timezone),
        "activity": request.user.account_activity.filter(created_at__gte=timezone.now() - HISTORY_AGE)[:HISTORY_LIMIT],
    })


@login_required
@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def delete_account(request):
    if request.method == "POST":
        with transaction.atomic():
            user = get_object_or_404(User.objects.select_for_update(), pk=request.user.pk)
            request.user = user
            form = DeleteAccountForm(request.POST, request=request)
            if form.is_valid():
                user.delete()
                logout(request)
                messages.success(request, "Your account was permanently deleted.")
                return redirect("accounts:login")
    else:
        form = DeleteAccountForm(request=request)
    return render(request, "accounts/delete_account.html", {"form": form})


@login_required
@never_cache
@require_safe
def export_account(request):
    user = request.user
    response = JsonResponse({
        "profile": {
            "email": user.email, "first_name": user.first_name, "last_name": user.last_name,
            "birth_date": user.birth_date, "zip_code": user.zip_code, "date_joined": user.date_joined,
        },
        "preferences": {
            "timezone": user.timezone, "email_notifications": user.email_notifications, "theme": user.theme,
        },
        "locations": list(user.locations.values(
            "label", "latitude", "longitude", "elevation_meters", "timezone", "source", "is_default",
        )),
        "saved_events": list(user.saved_events.values(
            "event_id", "label", "title", "start_time_utc", "end_time_utc", "timezone", "location_label",
        )),
        "account_activity": list(user.account_activity.filter(
            created_at__gte=timezone.now() - HISTORY_AGE,
        ).values("action", "created_at")[:HISTORY_LIMIT]),
    }, json_dumps_params={"indent": 2})
    response["Content-Disposition"] = 'attachment; filename="skytracker-account.json"'
    return response


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def saved_events(request):
    if request.method == "POST":
        form = SavedEventForm(request.POST)
        if form.is_valid():
            event = form.cleaned_data.copy()
            event_id = event.pop("event_id")
            if "title" not in request.POST:
                event["title"] = event["label"]
            SavedEvent.objects.update_or_create(
                owner=request.user,
                event_id=event_id,
                defaults=event,
            )
            messages.success(request, "Event saved.")
            return redirect("accounts:saved_events")
        messages.error(request, "The event could not be saved. Review the event details.")
    else:
        form = SavedEventForm()

    return render(
        request,
        "accounts/saved_events.html",
        {
            "form": form,
            "saved_events": SavedEvent.objects.filter(owner=request.user),
        },
    )


@login_required
@require_POST
def delete_saved_event(request, pk):
    get_object_or_404(request.user.saved_events, pk=pk).delete()
    messages.success(request, "Saved event removed.")
    return redirect("accounts:saved_events")


@login_required
@never_cache
def locations(request):
    return render(request, "accounts/locations.html", {"locations": request.user.locations.all()})


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def location_create(request):
    return location_form(request)


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def location_edit(request, pk):
    return location_form(request, pk)


def location_form(request, pk=None):
    location = get_object_or_404(request.user.locations, pk=pk) if pk else Location(owner=request.user)
    title = "Edit location" if pk else "Add a location"
    lookup = LocationLookupForm(prefix="lookup", initial={"zip_code": request.user.zip_code})
    form = LocationForm(instance=location)
    if request.method == "POST":
        if request.POST.get("action") == "lookup" and pk is None:
            lookup = LocationLookupForm(request.POST, prefix="lookup")
            if lookup.is_valid():
                try:
                    result = geocode_zip(lookup.cleaned_data["zip_code"][:5])
                except ProviderError as error:
                    lookup.add_error("zip_code", error.message)
                else:
                    form = LocationForm(instance=location, initial={
                        "label": result.label,
                        "latitude": round(result.latitude, 5),
                        "longitude": round(result.longitude, 5),
                        "timezone": result.timezone,
                    })
                    messages.info(request, "ZIP code found. Review the location before saving.")
        else:
            with transaction.atomic():
                get_object_or_404(User.objects.select_for_update(), pk=request.user.pk)
                if pk:
                    location = get_object_or_404(request.user.locations, pk=pk)
                form = LocationForm(request.POST, instance=location)
                if form.is_valid():
                    form.save()
                    messages.success(request, "Saved location updated." if pk else "Location added.")
                    return redirect("accounts:locations")
            messages.error(request, "Review the highlighted location fields.")
    return render(request, "accounts/location_form.html", {"form": form, "title": title, "lookup": lookup if pk is None else None})


@login_required
@require_POST
@transaction.atomic
def location_default(request, pk):
    get_object_or_404(User.objects.select_for_update(), pk=request.user.pk)
    location = get_object_or_404(request.user.locations, pk=pk)
    if not location.is_default:
        request.user.locations.filter(is_default=True).update(is_default=False)
        location.is_default = True
        location.save(update_fields=["is_default", "updated_at"])
    messages.success(request, "Default observing location updated.")
    return redirect("accounts:locations")


@login_required
@require_POST
@transaction.atomic
def location_delete(request, pk):
    get_object_or_404(User.objects.select_for_update(), pk=request.user.pk)
    get_object_or_404(request.user.locations, pk=pk).delete()
    messages.success(request, "Saved location deleted.")
    return redirect("accounts:locations")
