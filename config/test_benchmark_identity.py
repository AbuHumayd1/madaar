import json
import os
import runpy
import time
import uuid
from types import SimpleNamespace
from unittest.mock import patch

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from rest_framework.request import Request
from rest_framework.parsers import JSONParser
from rest_framework.test import APIClient
from rest_framework.throttling import AnonRateThrottle

from assessments import test_quick_sessions as fixtures
from assessments.models import QuickExamConfiguration, QuickExamSession
from assessments.quick_throttles import QuickSessionThrottle, QuickVerifyIdentifierThrottle, QuickVerifyIPThrottle
from benchmarks.benchmark_grants import FIXTURE, HEADER, issue_grant, validate_grant
from config.benchmark_identity import (
    SETTINGS_MODULE, TOKEN_META, BenchmarkIdentityMiddleware, _ValidatedIdentity,
    activation_configuration, require_dedicated_settings, validated_identity,
    activation_configuration_failures,
)
from config.throttles import BenchmarkAwareAnonRateThrottle

KEY = "unit-test-only-benchmark-key-000000000000000000"
AUDIENCE = "https://staging.example.test"


def policy():
    now = int(time.time())
    return {"run": str(uuid.uuid4()), "audience": AUDIENCE,
            "deployment": {name: str(uuid.uuid4()) for name in ("project", "environment", "service")},
            "database": {"host": "staging-db.internal", "name": "capacity"}, "fixture": FIXTURE,
            "exam_code": "CAPACITY-V1-010-R0001", "candidates": [f"CAP{i:04d}" for i in range(1, 11)],
            "iat": now - 1, "exp": now + 1800}


class BenchmarkIdentityUnitTests(SimpleTestCase):
    def setUp(self):
        self.policy = policy()
        self.token = issue_grant(self.policy, 1, KEY)
        cache.clear()

    def request(self, slot=None, candidate="CAP0001"):
        request = Request(RequestFactory().post("/", {"exam_code": "EXAM", "candidate_id": candidate},
                          content_type="application/json"), parsers=[JSONParser()])
        if slot:
            request._request._madaar_benchmark_identity = _ValidatedIdentity(f"benchmark:{self.policy['run']}:{slot}")
        return request

    def test_grants_are_stable_bound_and_fixed_to_authorized_slots(self):
        self.assertEqual(issue_grant(self.policy, 1, KEY), self.token)
        self.assertEqual(validate_grant(self.token, self.policy, KEY)["candidate"], "CAP0001")
        self.assertNotEqual(self.token, issue_grant(self.policy, 2, KEY))
        for slot in (0, -1, 11, True, "1"):
            with self.subTest(slot=slot), self.assertRaises(ValueError):
                issue_grant(self.policy, slot, KEY)

    def test_wrong_signature_malformed_and_expired_tokens_fail(self):
        for token in (self.token[:-1] + ("0" if self.token[-1] != "0" else "1"), "", "bad", "a" * 3000, "!!!!.abcd"):
            with self.subTest(token_length=len(token)), self.assertRaises(ValueError):
                validate_grant(token, self.policy, KEY)
        with patch("benchmarks.benchmark_grants.time.time", return_value=self.policy["exp"]):
            with self.assertRaises(ValueError):
                validate_grant(self.token, self.policy, KEY)

    def test_every_policy_binding_is_authenticated(self):
        changes = {"run": str(uuid.uuid4()), "audience": "https://other.example.test",
                   "deployment": {name: str(uuid.uuid4()) for name in ("project", "environment", "service")},
                   "database": {"host": "different.internal", "name": "capacity"},
                   "fixture": "foreign", "exam_code": "CAPACITY-V1-010-R0002",
                   "candidates": ["FOREIGN"] * 10, "exp": self.policy["exp"] - 1}
        for name, value in changes.items():
            changed = {**self.policy, name: value}
            with self.subTest(field=name), self.assertRaises(ValueError):
                validate_grant(self.token, changed, KEY)

    def test_plain_headers_or_string_attributes_cannot_create_identity(self):
        request = self.request()
        request._request.META[TOKEN_META] = self.token
        request._request.META["HTTP_X_MADAAR_BENCHMARK_IDENTITY"] = "benchmark:fake:1"
        request._request._madaar_benchmark_identity = "benchmark:fake:1"
        self.assertIsNone(validated_identity(request))

    def test_normal_network_identity_and_rates_are_unchanged(self):
        for meta, expected in (({"REMOTE_ADDR": "192.0.2.1"}, "192.0.2.1"),
                               ({"REMOTE_ADDR": "192.0.2.1", "HTTP_X_FORWARDED_FOR": " 198.51.100.2, 192.0.2.3 "}, "198.51.100.2,192.0.2.3")):
            raw = RequestFactory().get("/", **meta)
            request = Request(raw)
            self.assertEqual(BenchmarkAwareAnonRateThrottle().get_ident(request), expected)
            self.assertEqual(BenchmarkAwareAnonRateThrottle().get_cache_key(request, None),
                             AnonRateThrottle().get_cache_key(request, None))
        self.assertEqual(QuickVerifyIPThrottle().rate, "10/minute")
        self.assertEqual(QuickVerifyIdentifierThrottle().rate, "5/minute")
        self.assertEqual(BenchmarkAwareAnonRateThrottle().rate, "120/hour")

    def test_ip_and_anonymous_limits_still_apply_per_slot(self):
        for throttle_class, limit in ((QuickVerifyIPThrottle, 10), (BenchmarkAwareAnonRateThrottle, 120)):
            one, two = self.request(1), self.request(2)
            throttle = throttle_class()
            for _ in range(limit):
                self.assertTrue(throttle.allow_request(one, None))
            self.assertFalse(throttle.allow_request(one, None))
            self.assertTrue(throttle.allow_request(two, None))
            self.assertNotEqual(throttle.get_cache_key(one, None), throttle.get_cache_key(two, None))

    def test_identifier_limit_still_binds_normalized_identifiers(self):
        one, same, other = self.request(1), self.request(1, "cap0001"), self.request(1, "CAP0002")
        throttle = QuickVerifyIdentifierThrottle()
        self.assertEqual(throttle.get_cache_key(one, None), throttle.get_cache_key(same, None))
        self.assertNotEqual(throttle.get_cache_key(one, None), throttle.get_cache_key(other, None))
        for _ in range(5):
            self.assertTrue(throttle.allow_request(one, None))
        self.assertFalse(throttle.allow_request(same, None))
        self.assertTrue(throttle.allow_request(other, None))

    def test_session_throttle_ignores_benchmark_identity(self):
        request = self.request(1)
        request._auth = SimpleNamespace(quick_session=SimpleNamespace(pk=123))
        throttle = QuickSessionThrottle()
        self.assertEqual(throttle.get_cache_key(request, None), "throttle_None_quick-session-123")
        before = throttle.get_cache_key(request, None)
        request._request._madaar_benchmark_identity = _ValidatedIdentity("benchmark:another:99")
        self.assertEqual(before, throttle.get_cache_key(request, None))

    def test_forwarded_text_cannot_impersonate_benchmark_cache_namespace(self):
        authorized = self.request(1)
        spoofed = self.request()
        spoofed._request.META["HTTP_X_FORWARDED_FOR"] = validated_identity(authorized)
        for throttle_class in (QuickVerifyIPThrottle, QuickVerifyIdentifierThrottle, BenchmarkAwareAnonRateThrottle):
            throttle = throttle_class()
            self.assertNotEqual(throttle.get_cache_key(authorized, None), throttle.get_cache_key(spoofed, None))

    def activation(self):
        values = {"DEBUG": False, "SECRET_KEY": "different-django-key", "SECURE_SSL_REDIRECT": True,
                  "ALLOWED_HOSTS": ["staging.example.test"], "CORS_ALLOWED_ORIGINS": [], "CSRF_TRUSTED_ORIGINS": [],
                  "DATABASES": {"default": {"HOST": "staging-db.internal", "NAME": "capacity"}}}
        environ = {"DJANGO_SETTINGS_MODULE": SETTINGS_MODULE, "MADAAR_BENCHMARK_IDENTITY_ENABLED": "1",
                   "RAILWAY_ENVIRONMENT_NAME": "staging", "RAILWAY_PUBLIC_DOMAIN": "staging.example.test",
                   "MADAAR_BENCHMARK_POLICY": json.dumps(self.policy), "MADAAR_BENCHMARK_SIGNING_KEY": KEY}
        environ.update({f"RAILWAY_{name.upper()}_ID": value for name, value in self.policy["deployment"].items()})
        return values, environ

    def test_activation_requires_all_positive_deployment_bindings(self):
        values, environ = self.activation()
        self.assertEqual(activation_configuration(values, environ), (self.policy, KEY))
        for field in environ:
            changed = {**environ, field: ""}
            with self.subTest(field=field), self.assertRaises(ImproperlyConfigured):
                activation_configuration(values, changed)
        for field, value in (("DEBUG", True), ("SECRET_KEY", KEY), ("ALLOWED_HOSTS", ["*"]),
                             ("SECURE_SSL_REDIRECT", False),
                             ("DATABASES", {"default": {"HOST": "foreign", "NAME": "capacity"}})):
            with self.subTest(field=field), self.assertRaises(ImproperlyConfigured):
                activation_configuration({**values, field: value}, environ)

    def test_activation_diagnostic_reports_expiry_without_relaxing_activation(self):
        values, environ = self.activation()
        self.assertEqual(activation_configuration_failures(values, environ), [])
        with patch("benchmarks.benchmark_grants.time.time", return_value=self.policy["exp"]):
            self.assertEqual(activation_configuration_failures(values, environ), ["benchmark_policy_expired"])
            with self.assertRaises(ImproperlyConfigured):
                activation_configuration(values, environ)

    def test_activation_diagnostic_detects_other_failures_alongside_expiry(self):
        values, environ = self.activation()
        changed = {**environ, "RAILWAY_SERVICE_ID": str(uuid.uuid4()), "MADAAR_BENCHMARK_SIGNING_KEY": ""}
        failures = activation_configuration_failures(values, changed, now=self.policy["exp"])
        self.assertEqual(set(failures), {"benchmark_policy_expired", "benchmark_service_binding_mismatch",
                                        "benchmark_signing_key_missing"})
        self.assertNotIn(KEY, json.dumps(failures))

    def test_activation_diagnostic_names_each_binding_and_missing_policy(self):
        values, environ = self.activation()
        cases = (("RAILWAY_PROJECT_ID", "", "benchmark_project_binding_mismatch"),
                 ("RAILWAY_ENVIRONMENT_ID", "", "benchmark_environment_binding_mismatch"),
                 ("RAILWAY_SERVICE_ID", "", "benchmark_service_binding_mismatch"),
                 ("MADAAR_BENCHMARK_POLICY", "", "benchmark_policy_missing"),
                 ("RAILWAY_PUBLIC_DOMAIN", "wrong.invalid", "benchmark_audience_mismatch"))
        for name, value, expected in cases:
            with self.subTest(name=name):
                self.assertIn(expected, activation_configuration_failures(values, {**environ, name: value}))
        self.assertIn("benchmark_database_binding_mismatch", activation_configuration_failures(
            {**values, "DATABASES": {"default": {"HOST": "different", "NAME": "capacity"}}}, environ))

    def test_boot_only_refresh_invalidates_old_grant_and_retains_bindings(self):
        values, environ = self.activation()
        fresh = {**self.policy, "run": str(uuid.uuid4()), "iat": self.policy["exp"], "exp": self.policy["exp"] + 3600}
        with patch("benchmarks.benchmark_grants.time.time", return_value=fresh["iat"]):
            self.assertEqual(activation_configuration(values,
                {**environ, "MADAAR_BENCHMARK_POLICY": json.dumps(fresh)}), (fresh, KEY))
            with self.assertRaises(ValueError):
                validate_grant(self.token, fresh, KEY)
        self.assertEqual(fresh["exam_code"], self.policy["exam_code"])
        self.assertEqual(fresh["candidates"], self.policy["candidates"])

    def test_production_environment_hosts_database_and_settings_are_rejected(self):
        values, environ = self.activation()
        for changed in ({"RAILWAY_ENVIRONMENT_NAME": "production"},
                        {"DJANGO_SETTINGS_MODULE": "config.settings.production"},
                        {"MADAAR_PRODUCTION_DATABASE_NAME": "capacity"}):
            with self.subTest(fields=list(changed)), self.assertRaises(ImproperlyConfigured):
                activation_configuration(values, {**environ, **changed})
        for origin in ("https://madaar.pages.dev", "https://madaar-production.example.invalid"):
            changed = {**self.policy, "audience": origin}
            with self.assertRaises(ImproperlyConfigured):
                activation_configuration(values, {**environ, "MADAAR_BENCHMARK_POLICY": json.dumps(changed)})
        for module in ("config.settings.production", "config.settings.development"):
            with self.assertRaises(ImproperlyConfigured):
                require_dedicated_settings({**environ, "DJANGO_SETTINGS_MODULE": module})
        # Production's check runs even when base settings were already imported.
        with patch.dict(os.environ, {**environ, "DJANGO_SETTINGS_MODULE": "config.settings.production"}):
            with self.assertRaises(ImproperlyConfigured):
                runpy.run_module("config.settings.production")

    @override_settings(BENCHMARK_IDENTITY_ENABLED=False)
    def test_middleware_cannot_be_installed_in_ordinary_settings(self):
        with self.assertRaises(ImproperlyConfigured):
            BenchmarkIdentityMiddleware(lambda request: HttpResponse())

    def test_middleware_consumes_token_without_modifying_network_headers(self):
        observed = []
        def receive(request):
            observed.append(validated_identity(request))
            self.assertNotIn(TOKEN_META, request.META)
            return HttpResponse()
        network = {"REMOTE_ADDR": "192.0.2.1", "HTTP_X_FORWARDED_FOR": "198.51.100.2",
                   "HTTP_X_REAL_IP": "203.0.113.1", "HTTP_CF_CONNECTING_IP": "203.0.113.2"}
        with override_settings(DEBUG=False, SETTINGS_MODULE=SETTINGS_MODULE, BENCHMARK_IDENTITY_ENABLED=True,
                BENCHMARK_IDENTITY_POLICY=self.policy, MADAAR_BENCHMARK_SIGNING_KEY=KEY,
                ALLOWED_HOSTS=["staging.example.test"]):
            middleware = BenchmarkIdentityMiddleware(receive)
            for _ in range(3):
                request = RequestFactory().get("/api/v1/auth/csrf/", secure=True,
                    HTTP_HOST="staging.example.test", **{TOKEN_META: self.token}, **network)
                self.assertEqual(middleware(request).status_code, 200)
                for field, value in network.items():
                    self.assertEqual(request.META[field], value)
            self.assertEqual(len(set(observed)), 1)
            self.assertEqual(observed[0], f"benchmark:{self.policy['run']}:1")


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class BenchmarkIdentityHTTPTests(TestCase):
    PIN = fixtures.QuickSessionTests.PIN
    make_question = fixtures.QuickSessionTests.make_question
    make_assessment = fixtures.QuickSessionTests.make_assessment

    @classmethod
    def setUpTestData(cls):
        fixtures.QuickSessionTests.setUpTestData.__func__(cls)
        cls.school.slug = FIXTURE
        cls.school.save(update_fields=["slug"])
        cls.quick_candidate.candidate_id = "CAP0001"
        cls.quick_candidate.save(update_fields=["candidate_id"])
        cls.quick_assessment.description = "Synthetic capacity fixture owned by seed_capacity_benchmark v1."
        fixtures.save_prepared_fixture(cls.quick_assessment, update_fields={"description"})
        QuickExamConfiguration.objects.filter(pk=cls.configuration.pk).update(exam_code="CAPACITY-V1-010-R0001")

    def setUp(self):
        cache.clear()
        self.policy = policy()
        self.token = issue_grant(self.policy, 1, KEY)
        self.override = override_settings(
            DEBUG=False, SETTINGS_MODULE=SETTINGS_MODULE, BENCHMARK_IDENTITY_ENABLED=True,
            BENCHMARK_IDENTITY_POLICY=self.policy, MADAAR_BENCHMARK_SIGNING_KEY=KEY,
            ALLOWED_HOSTS=["staging.example.test"],
            MIDDLEWARE=["config.benchmark_identity.BenchmarkIdentityMiddleware", *settings.MIDDLEWARE])
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.client = APIClient(enforce_csrf_checks=True)
        self.headers = {"secure": True, "HTTP_HOST": "staging.example.test",
                        "HTTP_ORIGIN": AUDIENCE, TOKEN_META: self.token}

    def bootstrap(self):
        response = self.client.get("/api/v1/auth/csrf/", **self.headers)
        self.assertEqual(response.status_code, 200)
        self.client.defaults["HTTP_X_CSRFTOKEN"] = response.data["csrfToken"]

    def verify(self, **changes):
        return self.client.post("/api/v1/quick-exam/verify/", {"exam_code": self.policy["exam_code"],
            "candidate_id": "CAP0001", "pin": fixtures.QuickSessionTests.PIN, **changes}, format="json", **self.headers)

    def test_headers_without_valid_grants_are_rejected_and_never_echoed(self):
        for token in ("", "benchmark:fake:1", self.token[:-1] + "x"):
            response = self.client.get("/api/v1/auth/csrf/", **{**self.headers, TOKEN_META: token})
            self.assertEqual(response.status_code, 403)
            self.assertNotIn(self.token.encode(), response.content)
        response = self.client.get("/api/v1/auth/csrf/", secure=True, HTTP_HOST="staging.example.test",
                                   HTTP_X_MADAAR_BENCHMARK_IDENTITY="benchmark:fake:1")
        self.assertEqual(response.status_code, 200)

    def test_expired_wrong_host_insecure_and_unrelated_routes_reject(self):
        with patch("benchmarks.benchmark_grants.time.time", return_value=self.policy["exp"]):
            self.assertEqual(self.client.get("/api/v1/auth/csrf/", **self.headers).status_code, 403)
        self.assertEqual(self.client.get("/api/v1/auth/csrf/", **{**self.headers, "secure": False}).status_code, 403)
        self.assertEqual(self.client.get("/api/v1/auth/csrf/", **{**self.headers, "HTTP_HOST": "other.example.test"}).status_code, 400)
        self.assertEqual(self.client.get("/api/v1/auth/me/", **self.headers).status_code, 403)

    def test_csrf_pin_and_fixture_candidate_checks_are_preserved(self):
        self.assertEqual(self.verify().status_code, 403)  # Grant does not establish CSRF.
        self.bootstrap()
        self.assertEqual(self.verify(pin="INCORRECT").status_code, 401)
        self.assertFalse(QuickExamSession.objects.exists())
        self.assertEqual(self.verify(candidate_id="FOREIGN").status_code, 403)
        self.assertEqual(self.verify(exam_code="FOREIGN").status_code, 403)
        self.quick_assessment.description = "Foreign fixture"
        fixtures.save_prepared_fixture(self.quick_assessment, update_fields={"description"})
        self.assertEqual(self.verify().status_code, 403)

    def test_journey_uses_same_identity_and_preserves_session_authentication(self):
        self.bootstrap()
        self.assertEqual(self.verify().status_code, 200)
        self.bootstrap()
        session = self.client.get("/api/v1/quick-exam/session/", secure=True, HTTP_HOST="staging.example.test")
        self.assertEqual(session.status_code, 200)
        self.assertEqual(session.data["candidate"]["candidate_id"], "CAP0001")
        self.assertEqual(self.client.post("/api/v1/quick-exam/logout/", {}, format="json", **self.headers).status_code, 204)
        self.assertEqual(self.client.get("/api/v1/quick-exam/session/", secure=True, HTTP_HOST="staging.example.test").status_code, 401)
        self.assertFalse(type(self.quick_assessment).objects.get(pk=self.quick_assessment.pk).attempts.exists())

    def test_real_csrf_endpoint_limits_are_separate_for_two_slots(self):
        for _ in range(1200):  # public_bootstrap budget per address or slot
            self.assertEqual(self.client.get("/api/v1/auth/csrf/", **self.headers).status_code, 200)
        self.assertEqual(self.client.get("/api/v1/auth/csrf/", **self.headers).status_code, 429)
        second = issue_grant(self.policy, 2, KEY)
        self.assertEqual(self.client.get("/api/v1/auth/csrf/", **{**self.headers, TOKEN_META: second}).status_code, 200)

    def test_repeated_verification_still_hits_identifier_limit(self):
        self.bootstrap()
        for _ in range(5):
            self.assertEqual(self.verify(pin="INCORRECT").status_code, 401)
        self.assertEqual(self.verify().status_code, 429)

    def test_logout_cannot_use_another_candidates_grant(self):
        self.bootstrap()
        self.assertEqual(self.verify().status_code, 200)
        second = issue_grant(self.policy, 2, KEY)
        response = self.client.post("/api/v1/quick-exam/logout/", {}, format="json", **{**self.headers, TOKEN_META: second})
        self.assertEqual(response.status_code, 403)
        self.assertIsNone(QuickExamSession.objects.get().revoked_at)
