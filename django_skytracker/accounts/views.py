from django.contrib.auth import login
from django.core.cache import cache
from django.contrib.auth.decorators import login_required
from django.utils.dateparse import parse_datetime
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.views.generic.edit import FormView

from .forms import AccountDetailsForm, LocationForm, PasswordResetForm, SavedEventForm, SecurityQuestionsForm, SignupForm
from .models import Location, RecoveryCode, SavedEvent
from .recovery import issue_recovery_codes


class SignupView(FormView):
    form_class = SignupForm
    template_name = "accounts/signup.html"
    success_url = reverse_lazy("accounts:profile")

    def form_valid(self, form):
        user = form.save()
        self.request.session["new_recovery_codes"] = issue_recovery_codes(user)
        login(self.request, user)
        return super().form_valid(form)


class PasswordResetView(FormView):
    form_class = PasswordResetForm
    template_name = "accounts/password_reset_form.html"
    success_url = reverse_lazy("accounts:password_reset_complete")

    def _attempt_key(self, form):
        email = form.data.get("email", "").strip().lower()
        address = self.request.META.get("REMOTE_ADDR", "unknown")
        return f"password-recovery:{address}:{email}"

    def post(self, request, *args, **kwargs):
        form = self.get_form()
        if cache.get(self._attempt_key(form), 0) >= 5:
            form.add_error(None, "Too many recovery attempts. Try again later.")
            return self.form_invalid(form)
        return super().post(request, *args, **kwargs)

    def form_invalid(self, form):
        key = self._attempt_key(form)
        cache.add(key, 0, timeout=900)
        cache.incr(key)
        if cache.get(key, 0) > 5:
            form.add_error(None, "Too many recovery attempts. Try again later.")
        return super().form_invalid(form)

    def form_valid(self, form):
        cache.delete(self._attempt_key(form))
        form.save()
        return super().form_valid(form)


@login_required
def profile(request):
    if request.method == "POST":
        if request.POST.get("form_type") == "security":
            form = AccountDetailsForm(instance=request.user)
            security_form = SecurityQuestionsForm(request.POST, user=request.user)
            if security_form.is_valid():
                security_form.save()
                return redirect("accounts:profile")
        else:
            form = AccountDetailsForm(request.POST, instance=request.user)
            security_form = SecurityQuestionsForm(user=request.user)
            if form.is_valid():
                form.save()
                return redirect("accounts:profile")
    else:
        form = AccountDetailsForm(instance=request.user)
        security_form = SecurityQuestionsForm(user=request.user)
    recovery_codes = request.session.pop("new_recovery_codes", None)
    if recovery_codes is None and not RecoveryCode.objects.filter(user=request.user).exists():
        recovery_codes = issue_recovery_codes(request.user)
    return render(request, "accounts/profile.html", {"form": form, "security_form": security_form, "recovery_codes": recovery_codes})


@login_required
def saved_events(request):
    if request.method == "POST":
        form = SavedEventForm(request.POST)
        if form.is_valid():
            SavedEvent.objects.update_or_create(
                owner=request.user,
                event_id=form.cleaned_data["event_id"],
                defaults={
                    "label": form.cleaned_data["label"],
                    "title": request.POST.get("title", form.cleaned_data["label"]),
                    "start_time_utc": parse_datetime(request.POST.get("start_time_utc", "")),
                    "end_time_utc": parse_datetime(request.POST.get("end_time_utc", "")),
                    "timezone": request.POST.get("timezone", ""),
                    "location_label": request.POST.get("location_label", ""),
                },
            )
            return redirect("accounts:saved_events")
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
def delete_saved_event(request, pk):
    if request.method == "POST":
        SavedEvent.objects.filter(pk=pk, owner=request.user).delete()
    return redirect("accounts:saved_events")


@login_required
def locations(request):
    return render(request, "accounts/locations.html", {"locations": Location.objects.filter(owner=request.user)})


@login_required
def location_create(request):
    form = LocationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        location = form.save(commit=False)
        location.owner = request.user
        location.full_clean()
        location.save()
        return redirect("accounts:locations")
    return render(request, "accounts/location_form.html", {"form": form, "title": "Add a location"})


@login_required
def location_edit(request, pk):
    location = get_object_or_404(Location, pk=pk, owner=request.user)
    form = LocationForm(request.POST or None, instance=location)
    if request.method == "POST" and form.is_valid():
        form.save()
        return redirect("accounts:locations")
    return render(request, "accounts/location_form.html", {"form": form, "title": "Edit location"})


@login_required
def location_delete(request, pk):
    if request.method == "POST":
        Location.objects.filter(pk=pk, owner=request.user).delete()
    return redirect("accounts:locations")
