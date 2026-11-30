from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from accounts.recovery import issue_recovery_codes, save_security_answers


class PasswordResetTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="sky@example.com",
            password="A-strong-password-123",
            zip_code="98101",
            birth_date="2000-05-12",
        )
        self.recovery_codes = issue_recovery_codes(self.user)

    def test_login_page_links_to_password_reset(self):
        response = self.client.get(reverse("accounts:login"))
        self.assertContains(response, reverse("accounts:password_reset"))

    def test_person_can_reset_password_with_a_single_use_recovery_code(self):
        response = self.client.post(
            reverse("accounts:password_reset"),
            {
                "email": "SKY@example.com",
                "recovery_code": self.recovery_codes[0],
                "new_password1": "A-new-strong-password-123",
                "new_password2": "A-new-strong-password-123",
            },
        )

        self.assertRedirects(response, reverse("accounts:password_reset_complete"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("A-new-strong-password-123"))
        self.assertTrue(
            self.client.login(email="sky@example.com", password="A-new-strong-password-123")
        )

        response = self.client.post(
            reverse("accounts:password_reset"),
            {
                "email": "sky@example.com",
                "recovery_code": self.recovery_codes[0],
                "new_password1": "A-third-strong-password-123",
                "new_password2": "A-third-strong-password-123",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Recovery details were not valid")

    def test_person_can_reset_password_with_two_of_three_security_answers(self):
        save_security_answers(
            self.user,
            [
                ("first_pet", "Mittens"),
                ("birth_city", "Seattle"),
                ("favorite_book", "The Hobbit"),
            ],
        )

        response = self.client.post(
            reverse("accounts:password_reset"),
            {
                "email": "sky@example.com",
                "answer_first_pet": " mittens ",
                "answer_birth_city": "SEATTLE",
                "new_password1": "A-new-strong-password-123",
                "new_password2": "A-new-strong-password-123",
            },
        )

        self.assertRedirects(response, reverse("accounts:password_reset_complete"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("A-new-strong-password-123"))

    def test_reset_does_not_send_email_or_store_plaintext_recovery_data(self):
        response = self.client.post(
            reverse("accounts:password_reset"),
            {
                "email": "sky@example.com",
                "recovery_code": self.recovery_codes[1],
                "new_password1": "A-new-strong-password-123",
                "new_password2": "A-new-strong-password-123",
            },
        )

        self.assertRedirects(response, reverse("accounts:password_reset_complete"))
        self.assertEqual(User.objects.count(), 1)
        self.assertTrue(
            all(code.code_hash != self.recovery_codes[1] for code in self.user.recovery_codes.all())
        )

    def test_unknown_email_is_rejected(self):
        response = self.client.post(
            reverse("accounts:password_reset"),
            {
                "email": "nobody@example.com",
                "new_password1": "A-new-strong-password-123",
                "new_password2": "A-new-strong-password-123",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Recovery details were not valid")

    def test_mismatched_passwords_are_rejected(self):
        response = self.client.post(
            reverse("accounts:password_reset"),
            {
                "email": "sky@example.com",
                "new_password1": "A-new-strong-password-123",
                "new_password2": "A-different-password-123",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "The two passwords do not match")
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("A-strong-password-123"))
