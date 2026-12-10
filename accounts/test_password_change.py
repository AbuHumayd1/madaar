from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import User


class PasswordChangeTests(TestCase):
    url = "/api/v1/auth/password/change/"

    def setUp(self):
        self.old_password = "existing-account-password-871!"
        self.new_password = "new-account-password-962!"
        self.user = User.objects.create_user("password-change@example.test", self.old_password)
        self.client = APIClient(enforce_csrf_checks=True)
        self.client.force_login(self.user)

    def csrf_token(self):
        response = self.client.get("/api/v1/auth/csrf/")
        self.assertEqual(response.status_code, 200)
        return response.data["csrfToken"]

    def submit(self, **overrides):
        payload = {
            "current_password": self.old_password,
            "new_password": self.new_password,
            "password_confirmation": self.new_password,
        }
        payload.update(overrides)
        return self.client.post(
            self.url,
            payload,
            format="json",
            HTTP_X_CSRFTOKEN=self.csrf_token(),
        )

    def test_authenticated_user_changes_password_and_keeps_current_session(self):
        response = self.submit()
        self.assertEqual(response.status_code, 204)
        self.assertIn("no-store", response["Cache-Control"])
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(self.new_password))
        self.assertFalse(self.user.check_password(self.old_password))
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 200)

    def test_incorrect_current_password_and_invalid_new_password_are_rejected(self):
        response = self.submit(current_password="incorrect-old-password")
        self.assertEqual(response.status_code, 400)
        self.assertIn("current_password", response.data)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(self.old_password))

        mismatch = self.submit(password_confirmation="different-new-password-962!")
        self.assertEqual(mismatch.status_code, 400)
        self.assertIn("password_confirmation", mismatch.data)
        weak = self.submit(new_password="123", password_confirmation="123")
        self.assertEqual(weak.status_code, 400)
        self.assertIn("new_password", weak.data)

    def test_password_change_requires_session_and_csrf(self):
        anonymous = APIClient(enforce_csrf_checks=True).post(
            self.url,
            {
                "current_password": self.old_password,
                "new_password": self.new_password,
                "password_confirmation": self.new_password,
            },
            format="json",
        )
        self.assertEqual(anonymous.status_code, 403)

        no_csrf = self.client.post(
            self.url,
            {
                "current_password": self.old_password,
                "new_password": self.new_password,
                "password_confirmation": self.new_password,
            },
            format="json",
        )
        self.assertEqual(no_csrf.status_code, 403)
