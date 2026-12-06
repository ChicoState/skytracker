from django.contrib.auth import views as auth_views
from django.urls import path
from django.views.decorators.cache import never_cache
from django.views.generic import TemplateView

from .views import (
    AccountLoginView,
    AccountPasswordChangeView,
    PasswordResetView,
    SignupView,
    delete_saved_event,
    delete_account,
    export_account,
    location_create,
    location_delete,
    location_edit,
    location_default,
    locations,
    profile,
    security,
    saved_events,
)

app_name = "accounts"

urlpatterns = [
    path("signup/", SignupView.as_view(), name="signup"),
    path("login/", AccountLoginView.as_view(), name="login"),
    path(
        "password-reset/",
        PasswordResetView.as_view(),
        name="password_reset",
    ),
    path(
        "reset/complete/",
        never_cache(TemplateView.as_view(template_name="accounts/password_reset_complete.html")),
        name="password_reset_complete",
    ),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("profile/", profile, name="profile"),
    path("security/", security, name="security"),
    path("password-change/", AccountPasswordChangeView.as_view(), name="password_change"),
    path("privacy/delete/", delete_account, name="delete_account"),
    path("privacy/export/", export_account, name="export_account"),
    path("saved-events/", saved_events, name="saved_events"),
    path("saved-events/<int:pk>/delete/", delete_saved_event, name="delete_saved_event"),
    path("locations/", locations, name="locations"),
    path("locations/add/", location_create, name="location_create"),
    path("locations/<int:pk>/edit/", location_edit, name="location_edit"),
    path("locations/<int:pk>/default/", location_default, name="location_default"),
    path("locations/<int:pk>/delete/", location_delete, name="location_delete"),
]
