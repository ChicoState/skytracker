from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth.hashers import MD5PasswordHasher, make_password
from django.db import connections
from django.test import Client, TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone

from accounts.models import SecurityQuestionAnswer, User
from accounts.recovery import issue_recovery_codes


OLD_PASSWORD = "A-strong-password-123"
NEW_PASSWORD = "Jupiter-Eclipse-1985"
INVALID_CODE = "invalid-code-123"
FAST_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


def make_account(email="sky@example.com"):
    return User.objects.create_user(
        email=email, password=OLD_PASSWORD, zip_code="98101", birth_date="2000-05-12"
    )


def reset_payload(email, code, password=NEW_PASSWORD):
    return {
        "email": email,
        "recovery_code": code,
        "new_password1": password,
        "new_password2": password,
    }


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class PasswordResetTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = make_account()
        cls.recovery_codes = issue_recovery_codes(cls.user)

    def setUp(self):
        self.reset_url = reverse("accounts:password_reset")
        self.complete_url = reverse("accounts:password_reset_complete")

    def test_login_page_links_to_password_reset(self):
        response = self.client.get(reverse("accounts:login"))
        self.assertContains(response, self.reset_url)

    def test_recovery_resets_password_without_authenticating_or_retaining_the_code(self):
        code = self.recovery_codes[0]
        response = self.client.post(self.reset_url, reset_payload("SKY@example.com", code))

        self.assertRedirects(response, self.complete_url)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertNotIn(code, str(dict(self.client.session)))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(NEW_PASSWORD))
        consumed = self.user.recovery_codes.get(used_at__isnull=False)
        self.assertNotEqual(consumed.code_hash, code)

    def test_consumed_code_fails_while_another_code_is_unused(self):
        payload = reset_payload(self.user.email, self.recovery_codes[0])
        self.assertRedirects(self.client.post(self.reset_url, payload), self.complete_url)

        response = self.client.post(self.reset_url, payload)
        self.assertContains(response, "Recovery details were not valid.")
        self.assertEqual(self.user.recovery_codes.filter(used_at__isnull=True).count(), len(self.recovery_codes) - 1)

    def test_exhausted_codes_leave_no_remaining_recovery_credential(self):
        self.user.recovery_codes.update(used_at=timezone.now())

        response = self.client.post(
            self.reset_url, reset_payload(self.user.email, self.recovery_codes[-1])
        )
        self.assertContains(response, "Recovery details were not valid.")
        self.assertFalse(self.user.recovery_codes.filter(used_at__isnull=True).exists())

    def test_legacy_security_answers_cannot_reset_a_password(self):
        answers = {"first_pet": "Mittens", "birth_city": "Seattle", "favorite_book": "The Hobbit"}
        SecurityQuestionAnswer.objects.bulk_create(
            [
                SecurityQuestionAnswer(
                    user=self.user, question_key=question, answer_hash=make_password(answer.casefold())
                )
                for question, answer in answers.items()
            ]
        )
        payload = reset_payload(self.user.email, "")
        payload.update({f"answer_{question}": answer for question, answer in answers.items()})

        response = self.client.post(self.reset_url, payload)

        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(OLD_PASSWORD))
        self.assertEqual(self.user.security_answers.count(), 3)

    def test_missing_recovery_code_does_not_reset_password(self):
        response = self.client.post(self.reset_url, reset_payload(self.user.email, ""))

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(OLD_PASSWORD))

    def test_unknown_email_and_invalid_code_get_the_same_error(self):
        for email in (self.user.email, "nobody@example.com"):
            with self.subTest(email=email):
                response = self.client.post(self.reset_url, reset_payload(email, INVALID_CODE))
                self.assertContains(response, "Recovery details were not valid.")
                self.assertNotContains(response, INVALID_CODE)

    def test_a_code_from_another_account_is_rejected(self):
        other_user = make_account("other@example.com")
        other_code = issue_recovery_codes(other_user)[0]

        response = self.client.post(self.reset_url, reset_payload(self.user.email, other_code))

        self.assertContains(response, "Recovery details were not valid.")
        self.assertTrue(other_user.recovery_codes.filter(used_at__isnull=True).exists())
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(OLD_PASSWORD))

    def test_mismatched_passwords_do_not_consume_the_code(self):
        payload = reset_payload(self.user.email, self.recovery_codes[0])
        payload["new_password2"] = "A-different-password-123"

        response = self.client.post(self.reset_url, payload)

        self.assertContains(response, "match.")
        self.assertTrue(response.context["form"].errors.get("new_password2"))
        self.assertFalse(self.user.recovery_codes.filter(used_at__isnull=False).exists())
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(OLD_PASSWORD))

    def test_a_failed_password_update_rolls_back_recovery_code_consumption(self):
        payload = reset_payload(self.user.email, self.recovery_codes[0])

        with patch.object(User, "save", side_effect=RuntimeError("Password write failed")):
            with self.assertRaisesMessage(RuntimeError, "Password write failed"):
                self.client.post(self.reset_url, payload)

        self.assertFalse(self.user.recovery_codes.filter(used_at__isnull=False).exists())
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(OLD_PASSWORD))
        self.assertRedirects(self.client.post(self.reset_url, payload), self.complete_url)

    def test_account_cooldown_applies_across_ip_addresses_and_email_capitalization(self):
        for attempt in range(5):
            response = self.client.post(
                self.reset_url,
                reset_payload(self.user.email, INVALID_CODE),
                REMOTE_ADDR=f"192.0.2.{attempt + 1}",
            )
            self.assertEqual(response.status_code, 200)

        with patch.object(MD5PasswordHasher, "encode", side_effect=AssertionError("Unexpected hashing")):
            response = self.client.post(
                self.reset_url,
                reset_payload(self.user.email.upper(), self.recovery_codes[0]),
                REMOTE_ADDR="192.0.2.100",
            )

        self.assertEqual(response.status_code, 429)
        self.assertFalse(self.user.recovery_codes.filter(used_at__isnull=False).exists())

    def test_ip_cooldown_applies_across_different_email_addresses(self):
        for attempt in range(30):
            response = self.client.post(
                self.reset_url,
                reset_payload(f"unused-{attempt}@example.com", INVALID_CODE),
                REMOTE_ADDR="192.0.2.5",
            )
            self.assertEqual(response.status_code, 200)

        payload = reset_payload(self.user.email, self.recovery_codes[0])
        response = self.client.post(self.reset_url, payload, REMOTE_ADDR="192.0.2.5")

        self.assertEqual(response.status_code, 429)
        self.assertFalse(self.user.recovery_codes.filter(used_at__isnull=False).exists())
        self.assertRedirects(
            self.client.post(self.reset_url, payload, REMOTE_ADDR="192.0.2.6"), self.complete_url
        )

    def test_recovery_form_and_result_disable_caching(self):
        form = self.client.get(self.reset_url)
        reset = self.client.post(self.reset_url, reset_payload(self.user.email, self.recovery_codes[0]))
        for response in (form, reset, self.client.get(self.complete_url)):
            self.assertIn("no-store", response.headers.get("Cache-Control", ""))


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
@skipUnlessDBFeature("has_select_for_update")
class ConcurrentPasswordResetTests(TransactionTestCase):
    def test_only_one_concurrent_request_can_reset_with_the_same_code(self):
        user = make_account()
        code = issue_recovery_codes(user)[0]
        reset_url = reverse("accounts:password_reset")
        complete_url = reverse("accounts:password_reset_complete")
        start = Barrier(2, timeout=10)

        def reset_password(password, ip_address):
            try:
                start.wait()
                return Client().post(
                    reset_url, reset_payload(user.email, code, password), REMOTE_ADDR=ip_address
                )
            finally:
                connections.close_all()

        passwords = (NEW_PASSWORD, "Saturn-Conjunction-471")
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(reset_password, passwords[0], "192.0.2.1")
            second = pool.submit(reset_password, passwords[1], "192.0.2.2")
            responses = (first.result(timeout=30), second.result(timeout=30))

        self.assertCountEqual([response.status_code for response in responses], [200, 302])
        user.refresh_from_db()
        for response, password in zip(responses, passwords):
            if response.status_code == 302:
                self.assertRedirects(response, complete_url, fetch_redirect_response=False)
                self.assertTrue(user.check_password(password))
            else:
                self.assertContains(response, "Recovery details were not valid.")
                self.assertFalse(user.check_password(password))
        self.assertEqual(user.recovery_codes.filter(used_at__isnull=False).count(), 1)
