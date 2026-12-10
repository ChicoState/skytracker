from datetime import timedelta
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.hashers import check_password
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.activity import HISTORY_LIMIT, record_activity
from accounts.models import AccountActivity, AuthAttempt, Location, SavedEvent, User
from accounts.recovery import issue_recovery_codes


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class AccountSettingsTests(TestCase):
    password = "My-original-password-542"

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            email="sky@example.com", password=cls.password, zip_code="98101", birth_date="2000-05-12",
        )

    def test_login_is_case_insensitive_and_remember_me_controls_session(self):
        url = reverse("accounts:login")
        for remember in (False, True):
            with self.subTest(remember=remember):
                client = Client()
                payload = {"username": "SKY@example.com", "password": self.password, "next": "/?city=Chico"}
                if remember:
                    payload["remember_me"] = "on"
                self.assertRedirects(client.post(url, payload), "/?city=Chico", fetch_redirect_response=False)
                self.assertEqual(client.session.get_expire_at_browser_close(), not remember)

    def test_login_rejects_external_redirect(self):
        response = self.client.post(reverse("accounts:login"), {
            "username": self.user.email, "password": self.password, "next": "//example.com",
        })
        self.assertRedirects(response, reverse("accounts:profile"))

    def test_login_cooldown_blocks_hashing_and_expires(self):
        url = reverse("accounts:login")
        for index in range(5):
            result = self.client.post(url, {"username": self.user.email.upper(), "password": "incorrect"},
                                      REMOTE_ADDR=f"192.0.2.{index + 1}")
            self.assertEqual(result.status_code, 200)
        with patch("accounts.models.User.check_password", side_effect=AssertionError("Unexpected password check")):
            result = self.client.post(url, {"username": self.user.email, "password": self.password})
        self.assertContains(result, "Too many attempts", status_code=429)

        AuthAttempt.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        result = self.client.post(url, {"username": self.user.email, "password": self.password})
        self.assertRedirects(result, reverse("accounts:profile"))

    def test_signup_enforces_strength_and_password_confirmation(self):
        data = {"email": "new@example.com", "zip_code": "98101", "birth_date": "2000-01-01", "timezone": "UTC"}
        for first, second, field in (
            ("123", "123", "password2"),
            ("Some-long-password-845", "different", "password2"),
        ):
            with self.subTest(first=first):
                response = self.client.post(reverse("accounts:signup"), {**data, "password1": first, "password2": second})
                self.assertTrue(response.context["form"].errors[field])
        self.assertFalse(User.objects.filter(email=data["email"]).exists())

    def test_change_password_requires_current_password_and_matching_confirmation(self):
        self.client.force_login(self.user)
        url = reverse("accounts:password_change")
        for old, confirmation, field in (
            ("incorrect", "Another-strong-password-123", "old_password"),
            (self.password, "different", "new_password2"),
        ):
            with self.subTest(field=field):
                result = self.client.post(url, {
                    "old_password": old, "new_password1": "Another-strong-password-123", "new_password2": confirmation,
                })
                self.assertTrue(result.context["form"].errors[field])
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(self.password))

    def test_password_change_preserves_current_session(self):
        self.client.force_login(self.user)
        password = "Another-strong-password-123"
        response = self.client.post(reverse("accounts:password_change"), {
            "old_password": self.password, "new_password1": password, "new_password2": password,
        }, follow=True)
        self.assertContains(response, "Your password was changed.")
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(password))

    def test_profile_rejects_invalid_zip_timezone_and_birth_date(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse("accounts:profile"), {
            "zip_code": "abc", "timezone": "../UTC", "birth_date": "2999-01-01", "theme": "dark",
        })
        self.assertEqual(set(response.context["form"].errors), {"zip_code", "timezone", "birth_date"})

    def test_malformed_recovery_email_is_a_form_error(self):
        response = self.client.post(reverse("accounts:password_reset"), {"email": "sky\x00@example.com"})
        self.assertIn("email", response.context["form"].errors)

    def test_profile_theme_is_used(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse("accounts:profile"), {
            "zip_code": "98101-1234", "timezone": "America/Los_Angeles", "birth_date": "2000-05-12", "theme": "dark",
        }, follow=True)
        self.assertContains(response, 'data-theme="dark"')
        self.assertContains(self.client.get(reverse("home")), 'data-theme="dark"')

    def test_replacement_codes_require_password_and_invalidate_previous_codes(self):
        old_code = issue_recovery_codes(self.user)[0]
        self.client.force_login(self.user)
        url = reverse("accounts:security")
        response = self.client.post(url, {"current_password": "wrong"})
        self.assertContains(response, "Your current password is incorrect.")
        self.assertTrue(any(check_password(old_code, item.code_hash) for item in self.user.recovery_codes.all()))

        response = self.client.post(url, {"current_password": self.password})
        codes = response.context["recovery_codes"]
        self.assertEqual(len(codes), 10)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertNotIn("new_recovery_codes", self.client.session)
        self.assertFalse(any(check_password(old_code, item.code_hash) for item in self.user.recovery_codes.all()))
        response = self.client.get(url)
        self.assertContains(response, "<p><strong>10</strong> unused recovery codes.</p>", html=True)
        self.assertNotContains(response, codes[0])

    def test_legacy_account_can_get_codes_without_automatic_issuance(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("accounts:security"))
        self.assertContains(response, "<p><strong>0</strong> unused recovery codes.</p>", html=True)
        self.assertFalse(self.user.recovery_codes.exists())
        self.assertContains(self.client.post(reverse("accounts:security"), {"current_password": self.password}),
                            "Save your recovery codes")

    def test_delete_requires_confirmation_password_and_csrf(self):
        url = reverse("accounts:delete_account")
        self.client.force_login(self.user)
        self.assertContains(self.client.post(url, {"current_password": "wrong", "confirm": "on"}),
                            "Your current password is incorrect.")
        response = self.client.post(url, {"current_password": self.password})
        self.assertIn("confirm", response.context["form"].errors)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.user)
        self.assertEqual(csrf_client.post(url, {"current_password": self.password, "confirm": "on"}).status_code, 403)
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())

    def test_delete_removes_related_data_and_logs_out(self):
        self.client.force_login(self.user)
        Location.objects.create(owner=self.user, label="Deck", latitude=0, longitude=0)
        SavedEvent.objects.create(owner=self.user, event_id="example")
        issue_recovery_codes(self.user)
        response = self.client.post(reverse("accounts:delete_account"), {"current_password": self.password, "confirm": "on"})
        self.assertRedirects(response, reverse("accounts:login"))
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertFalse(User.objects.filter(pk=self.user.pk).exists())
        self.assertFalse(Location.objects.filter(owner=self.user).exists())
        self.assertFalse(SavedEvent.objects.filter(owner=self.user).exists())
        self.assertFalse(self.user.recovery_codes.exists())

    def test_export_only_contains_allowed_owned_data(self):
        self.client.force_login(self.user)
        other = User.objects.create_user(email="other@example.com", zip_code="98101", birth_date="2000-05-12")
        Location.objects.create(owner=self.user, label="Deck", latitude=0, longitude=0)
        SavedEvent.objects.create(owner=self.user, event_id="mine")
        SavedEvent.objects.create(owner=other, event_id="private")
        code = issue_recovery_codes(self.user)[0]
        response = self.client.get(reverse("accounts:export_account"))
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(set(response.json()), {"profile", "preferences", "locations", "saved_events", "account_activity"})
        self.assertEqual(response.json()["locations"][0]["label"], "Deck")
        self.assertEqual(response.json()["preferences"]["theme"], "system")
        self.assertEqual([event["event_id"] for event in response.json()["saved_events"]], ["mine"])
        for secret in (self.user.password, code, "security_answers", "code_hash", "session_key"):
            self.assertNotContains(response, secret)

    def test_security_and_privacy_views_require_login(self):
        for name in ("security", "password_change", "delete_account", "export_account"):
            with self.subTest(view=name):
                url = reverse(f"accounts:{name}")
                self.assertRedirects(self.client.get(url), f"{reverse('accounts:login')}?next={url}")

    def test_locations_reject_duplicate_names_bad_coordinates_and_invalid_timezone(self):
        self.client.force_login(self.user)
        Location.objects.create(owner=self.user, label="Deck", latitude=0, longitude=0)
        response = self.client.post(reverse("accounts:location_create"), {
            "label": "deck", "latitude": "91", "longitude": "bad", "timezone": "bad/timezone",
        })
        self.assertEqual(set(response.context["form"].errors), {"label", "latitude", "longitude", "timezone"})
        self.assertEqual(self.user.locations.count(), 1)

    def test_default_location_and_mutations_are_owner_scoped(self):
        self.client.force_login(self.user)
        other = User.objects.create_user(email="other@example.com", zip_code="98101", birth_date="2000-05-12")
        foreign = Location.objects.create(owner=other, label="Private", latitude=0, longitude=0)
        event = SavedEvent.objects.create(owner=other, event_id="private")
        for name, pk in (("location_default", foreign.pk), ("location_edit", foreign.pk),
                         ("location_delete", foreign.pk), ("delete_saved_event", event.pk)):
            with self.subTest(view=name):
                self.assertEqual(self.client.post(reverse(f"accounts:{name}", args=[pk])).status_code, 404)

        first = Location.objects.create(owner=self.user, label="First", latitude=0, longitude=0, is_default=True)
        second = Location.objects.create(owner=self.user, label="Second", latitude=0, longitude=0)
        self.assertRedirects(self.client.post(reverse("accounts:location_default", args=[second.pk])),
                             reverse("accounts:locations"))
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertFalse(first.is_default)
        self.assertTrue(second.is_default)

    def test_zip_lookup_prefills_coordinates_for_review_without_saving(self):
        self.client.force_login(self.user)
        result = SimpleNamespace(label="Chico", latitude=39.728494, longitude=-121.837478, timezone="America/Los_Angeles")
        with patch("accounts.views.geocode_zip", return_value=result) as lookup:
            response = self.client.post(reverse("accounts:location_create"), {"action": "lookup", "lookup-zip_code": "95929-1234"})
        lookup.assert_called_once_with("95929")
        self.assertEqual(response.context["form"].initial["latitude"], 39.72849)
        self.assertFalse(self.user.locations.exists())

    def test_activity_is_bounded_and_contains_no_credential_data(self):
        for _ in range(HISTORY_LIMIT + 1):
            record_activity(self.user, AccountActivity.Action.PROFILE_CHANGE)
        self.assertEqual(self.user.account_activity.count(), HISTORY_LIMIT)
        self.client.force_login(self.user)
        response = self.client.get(reverse("accounts:export_account"))
        activity = response.json()["account_activity"]
        self.assertEqual(len(activity), HISTORY_LIMIT)
        self.assertEqual(set(activity[0]), {"action", "created_at"})
        self.assertEqual(activity[0]["action"], AccountActivity.Action.LOGIN)

    def test_cleanup_removes_expired_security_rows(self):
        now = timezone.now()
        AuthAttempt.objects.create(key="old", count=5, expires_at=now - timedelta(minutes=1))
        AuthAttempt.objects.create(key="new", count=1, expires_at=now + timedelta(minutes=1))
        activity = self.user.account_activity.create(action=AccountActivity.Action.LOGIN)
        self.user.account_activity.filter(pk=activity.pk).update(created_at=now - timedelta(days=91))
        call_command("clearaccountsecurity", stdout=StringIO())
        self.assertEqual(list(AuthAttempt.objects.values_list("pk", flat=True)), ["new"])
        self.assertFalse(self.user.account_activity.exists())

    def test_existing_profile_can_keep_a_legacy_zip_while_updating_preferences(self):
        User.objects.filter(pk=self.user.pk).update(zip_code="legacy")
        self.client.force_login(self.user)
        response = self.client.post(reverse("accounts:profile"), {
            "zip_code": "legacy", "birth_date": "2000-05-12", "timezone": "UTC", "theme": "dark",
        })
        self.assertRedirects(response, reverse("accounts:profile"))
        self.user.refresh_from_db()
        self.assertEqual(self.user.zip_code, "legacy")
        self.assertEqual(self.user.theme, User.Theme.DARK)
