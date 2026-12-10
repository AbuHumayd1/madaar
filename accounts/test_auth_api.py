from django.test import TestCase
from django.conf import settings
from rest_framework.test import APIClient

from candidates.models import Candidate
from institutions.models import Institution
from .models import User


class SessionAuthenticationApiTests(TestCase):
    def setUp(self):
        self.email = "candidate@example.com"
        self.password = "local-test-password-934!"
        self.user = User.objects.create_user(
            self.email,
            self.password,
            first_name="Casey",
            last_name="Candidate",
        )
        institution = Institution.objects.create(name="Authentication Test School")
        Candidate.objects.create(
            institution=institution,
            candidate_id="AUTH-001",
            first_name="Casey",
            last_name="Candidate",
            user=self.user,
        )
        self.client = APIClient(enforce_csrf_checks=True)

    def csrf_token(self):
        response = self.client.get("/api/v1/auth/csrf/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("csrftoken", self.client.cookies)
        return response.data["csrfToken"]

    def test_anonymous_csrf_bootstrap_sets_cookie_and_is_not_cacheable(self):
        response = self.client.get('/api/v1/auth/csrf/')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data['csrfToken'])
        self.assertIn('csrftoken', response.cookies)
        self.assertIn('no-store', response['Cache-Control'])
        self.assertIn('private', response['Cache-Control'])
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_login_establishes_session_and_returns_only_safe_user_fields(self):
        token = self.csrf_token()
        response = self.client.post(
            "/api/v1/auth/login/",
            {"email": self.email, "password": self.password},
            format="json",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["user"], {
            "id": self.user.pk,
            "email": self.email,
            "first_name": "Casey",
            "last_name": "Candidate",
            "is_candidate": True,
        })
        self.assertIn("sessionid", self.client.cookies)
        self.assertNotIn("password", response.data)
        self.assertNotIn("sessionid", response.data)
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 200)

    def test_login_normalizes_email_case_and_surrounding_whitespace(self):
        legacy_case_user = User(
            email="Mixed.Local@Example.test",
            first_name="Legacy",
        )
        legacy_case_user.set_password(self.password)
        legacy_case_user.save()
        token = self.csrf_token()
        response = self.client.post(
            "/api/v1/auth/login/",
            {"email": "  mixed.local@example.test  ", "password": self.password},
            format="json",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["user"]["id"], legacy_case_user.pk)
        self.assertEqual(self.client.get("/api/v1/auth/me/").data["email"], legacy_case_user.email)

    def test_ambiguous_case_variant_accounts_do_not_authenticate(self):
        for email, password in (
            ("duplicate@example.test", self.password),
            ("DUPLICATE@example.test", "different-password"),
        ):
            user = User(email=email)
            user.set_password(password)
            user.save()
        token = self.csrf_token()
        response = self.client.post(
            "/api/v1/auth/login/",
            {"email": "duplicate@example.test", "password": self.password},
            format="json",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data, {"detail": "Email or password is incorrect."})
        self.assertNotIn("sessionid", self.client.cookies)

    def test_invalid_password_and_unknown_email_have_the_same_safe_error(self):
        token = self.csrf_token()
        responses = [
            self.client.post(
                "/api/v1/auth/login/",
                {"email": email, "password": password},
                format="json",
                HTTP_X_CSRFTOKEN=token,
            )
            for email, password in (
                (self.email, "incorrect-password"),
                ("unknown@example.com", "incorrect-password"),
            )
        ]
        self.assertEqual([response.status_code for response in responses], [400, 400])
        self.assertEqual(responses[0].data, responses[1].data)
        self.assertEqual(responses[0].data["detail"], "Email or password is incorrect.")

    def test_inactive_account_cannot_sign_in(self):
        inactive = User.objects.create_user("inactive@example.com", self.password, is_active=False)
        token = self.csrf_token()
        response = self.client.post(
            "/api/v1/auth/login/",
            {"email": inactive.email, "password": self.password},
            format="json",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["detail"], "Email or password is incorrect.")
        self.assertNotIn("sessionid", self.client.cookies)

    def test_current_user_returns_unauthenticated_then_safe_session_identity(self):
        anonymous = self.client.get("/api/v1/auth/me/")
        self.assertEqual(anonymous.status_code, 401)
        self.assertEqual(
            anonymous.data,
            {"authenticated": False, "code": "not_authenticated"},
        )

        self.client.cookies[settings.SESSION_COOKIE_NAME] = "expired-session-key"
        expired = self.client.get("/api/v1/auth/me/")
        self.assertEqual(expired.status_code, 401)
        self.assertEqual(
            expired.data,
            {"authenticated": False, "code": "session_expired"},
        )
        self.client.cookies.pop(settings.SESSION_COOKIE_NAME, None)

        self.client.force_login(self.user)
        authenticated = self.client.get("/api/v1/auth/me/")
        self.assertEqual(authenticated.status_code, 200)
        self.assertEqual(authenticated.data["email"], self.email)
        self.assertNotIn("password", authenticated.data)
        self.assertNotIn("is_staff", authenticated.data)

    def test_login_session_reaches_workspace_context_with_active_membership(self):
        from tenants.models import InstitutionMembership

        institution = Institution.objects.create(
            name="Session Context School",
            requested_plan=Institution.Plan.GROWTH,
            access_state=Institution.AccessState.PENDING,
        )
        InstitutionMembership.objects.create(
            institution=institution,
            user=self.user,
            role=InstitutionMembership.Role.INSTITUTION_ADMIN,
        )
        token = self.csrf_token()
        login_response = self.client.post(
            "/api/v1/auth/login/",
            {"email": self.email, "password": self.password},
            format="json",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(login_response.status_code, 200, login_response.data)
        profile = self.client.get("/api/v1/auth/me/")
        self.assertEqual(profile.status_code, 200, profile.data)
        context = self.client.get("/api/v1/auth/context/")
        self.assertEqual(context.status_code, 200, context.data)
        self.assertEqual(
            [(row["institution"]["id"], row["role"]) for row in context.data["workspaces"]],
            [(institution.pk, InstitutionMembership.Role.INSTITUTION_ADMIN)],
        )
        access = context.data["workspaces"][0]["institution"]["access"]
        self.assertEqual(access["state"], Institution.AccessState.PENDING)
        self.assertEqual(access["requested_plan"], Institution.Plan.GROWTH)
        self.assertFalse(access["capabilities"]["institution_core"]["allowed"])

    def test_authenticated_account_without_membership_has_no_workspace_access(self):
        token = self.csrf_token()
        login_response = self.client.post(
            "/api/v1/auth/login/",
            {"email": self.email, "password": self.password},
            format="json",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(login_response.status_code, 200, login_response.data)
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 200)
        context = self.client.get("/api/v1/auth/context/")
        self.assertEqual(context.status_code, 200, context.data)
        self.assertEqual(context.data["workspaces"], [])

    def test_logout_terminates_server_session(self):
        token = self.csrf_token()
        login_response = self.client.post(
            "/api/v1/auth/login/",
            {"email": self.email, "password": self.password},
            format="json",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(login_response.status_code, 200, login_response.data)
        logout_response = self.client.post(
            "/api/v1/auth/logout/",
            format="json",
            HTTP_X_CSRFTOKEN=login_response.data["csrfToken"],
        )
        self.assertEqual(logout_response.status_code, 204)
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 401)

    def test_login_and_logout_reject_requests_without_csrf(self):
        login_response = self.client.post(
            "/api/v1/auth/login/",
            {"email": self.email, "password": self.password},
            format="json",
        )
        self.assertEqual(login_response.status_code, 403)

        self.client.force_login(self.user)
        logout_response = self.client.post("/api/v1/auth/logout/", format="json")
        self.assertEqual(logout_response.status_code, 403)
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 200)
