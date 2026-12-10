"""Validated application identities; never modify proxy or network identity."""
import json
import os
from dataclasses import dataclass
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.http import JsonResponse
from django.views.decorators.debug import sensitive_variables

from benchmarks.benchmark_grants import HEADER, forbidden, validate_grant, validate_policy

SETTINGS_MODULE = "config.settings.benchmark_staging"
TOKEN_META = "HTTP_" + HEADER.upper().replace("-", "_")
ROUTES = {("GET", "/api/v1/auth/csrf/"), ("POST", "/api/v1/quick-exam/verify/"),
          ("POST", "/api/v1/quick-exam/logout/")}


def require_dedicated_settings(environ=None):
    environ = os.environ if environ is None else environ
    if (environ.get("MADAAR_BENCHMARK_IDENTITY_ENABLED", "")
            and environ.get("DJANGO_SETTINGS_MODULE") != SETTINGS_MODULE):
        raise ImproperlyConfigured("Benchmark identity requires dedicated isolated-staging settings.")


def activation_configuration(values, environ=None):
    """Positive deployment binding in addition to production rejection."""
    environ = os.environ if environ is None else environ
    try:
        if (environ.get("DJANGO_SETTINGS_MODULE") != SETTINGS_MODULE
                or environ.get("MADAAR_BENCHMARK_IDENTITY_ENABLED") != "1"
                or environ.get("RAILWAY_ENVIRONMENT_NAME", "").casefold() != "staging"
                or values["DEBUG"] is not False):
            raise ValueError()
        policy = validate_policy(json.loads(environ.get("MADAAR_BENCHMARK_POLICY", "")))
        from benchmarks.benchmark_grants import signing_key
        key = environ.get("MADAAR_BENCHMARK_SIGNING_KEY", "")
        signing_key(key)
        if key == values["SECRET_KEY"]:
            raise ValueError()
        host = urlsplit(policy["audience"]).hostname
        if (values["ALLOWED_HOSTS"] != [host] or environ.get("RAILWAY_PUBLIC_DOMAIN") != host
                or not values["SECURE_SSL_REDIRECT"]):
            raise ValueError()
        for name in ("CORS_ALLOWED_ORIGINS", "CSRF_TRUSTED_ORIGINS"):
            if any(forbidden(urlsplit(origin).hostname or "") for origin in values[name]):
                raise ValueError()
        for name, expected in policy["deployment"].items():
            if environ.get(f"RAILWAY_{name.upper()}_ID") != expected:
                raise ValueError()
        database = values["DATABASES"]["default"]
        for field, expected in policy["database"].items():
            if str(database[field.upper()]) != expected:
                raise ValueError()
        # Production fingerprints are an additional deny guard, never the sole activation check.
        for field in ("HOST", "NAME"):
            production = environ.get("MADAAR_PRODUCTION_DATABASE_" + field)
            if production and str(database[field]) == production:
                raise ValueError()
    except (ValueError, TypeError, KeyError):
        raise ImproperlyConfigured("Invalid isolated-staging benchmark configuration.") from None
    return policy, key


def activation_configuration_failures(values, environ, now=None):
    """Operator-only diagnostic: fixed codes, no values; activation is unchanged."""
    import time
    from benchmarks.benchmark_grants import signing_key
    failures = []
    def check(valid, code):
        if not valid:
            failures.append(code)
    check(environ.get("DJANGO_SETTINGS_MODULE") == SETTINGS_MODULE, "benchmark_settings_module_invalid")
    check(environ.get("MADAAR_BENCHMARK_IDENTITY_ENABLED") == "1", "benchmark_activation_flag_invalid")
    check(environ.get("RAILWAY_ENVIRONMENT_NAME", "").casefold() == "staging", "benchmark_environment_invalid")
    check(values.get("DEBUG") is False, "benchmark_debug_invalid")
    key = environ.get("MADAAR_BENCHMARK_SIGNING_KEY", "")
    try:
        signing_key(key)
    except (ValueError, TypeError):
        failures.append("benchmark_signing_key_missing" if not key else "benchmark_signing_key_invalid")
    check(key != values.get("SECRET_KEY"), "benchmark_signing_key_reuses_django_key")
    raw = environ.get("MADAAR_BENCHMARK_POLICY", "")
    try:
        policy = json.loads(raw)
        # Classify structure separately from the clock; never use this result to
        # activate middleware or authorize HTTP. The real validator still runs.
        validate_policy(policy, now=policy["iat"])
    except (ValueError, TypeError, KeyError, AttributeError):
        failures.append("benchmark_policy_missing" if not raw else "benchmark_policy_invalid")
        return failures
    now = time.time() if now is None else now
    check(now < policy["exp"], "benchmark_policy_expired")
    check(now >= policy["iat"], "benchmark_policy_not_yet_valid")
    host = urlsplit(policy["audience"]).hostname
    check(values.get("ALLOWED_HOSTS") == [host] and environ.get("RAILWAY_PUBLIC_DOMAIN") == host,
          "benchmark_audience_mismatch")
    check(bool(values.get("SECURE_SSL_REDIRECT")), "benchmark_https_redirect_invalid")
    for name in ("CORS_ALLOWED_ORIGINS", "CSRF_TRUSTED_ORIGINS"):
        try:
            valid = not any(forbidden(urlsplit(origin).hostname or "") for origin in values[name])
        except (ValueError, TypeError, KeyError):
            valid = False
        check(valid, "benchmark_" + name.lower() + "_invalid")
    for name, expected in policy["deployment"].items():
        check(environ.get("RAILWAY_" + name.upper() + "_ID") == expected,
              "benchmark_" + name + "_binding_mismatch")
    database = values.get("DATABASES", {}).get("default", {})
    check(all(str(database.get(k.upper())) == v for k,v in policy["database"].items()),
          "benchmark_database_binding_mismatch")
    check(not any(environ.get("MADAAR_PRODUCTION_DATABASE_" + field)
                  and str(database.get(field)) == environ["MADAAR_PRODUCTION_DATABASE_" + field]
                  for field in ("HOST", "NAME")), "benchmark_production_database_forbidden")
    return failures


@dataclass(frozen=True, repr=False)
class _ValidatedIdentity:
    value: str


def validated_identity(request):
    value = getattr(request, "_madaar_benchmark_identity", None)
    return value.value if isinstance(value, _ValidatedIdentity) else None


class BenchmarkIdentityMiddleware:
    def __init__(self, get_response):
        if (not getattr(settings, "BENCHMARK_IDENTITY_ENABLED", False)
                or settings.SETTINGS_MODULE != SETTINGS_MODULE or settings.DEBUG):
            raise ImproperlyConfigured("Benchmark middleware is isolated-staging only.")
        self.get_response = get_response

    @sensitive_variables()
    def __call__(self, request):
        # Consume before request.headers is materialized; do not retain grants in error reports.
        token = request.META.pop(TOKEN_META, None)
        if token is None:
            return self.get_response(request)
        try:
            policy = settings.BENCHMARK_IDENTITY_POLICY
            if ((request.method, request.path_info) not in ROUTES or not request.is_secure()
                    or "https://" + request.get_host() != policy["audience"]):
                raise ValueError()
            payload = validate_grant(token, policy, settings.MADAAR_BENCHMARK_SIGNING_KEY)
            self.bind_fixture(request, policy, payload["candidate"])
            request._madaar_benchmark_identity = _ValidatedIdentity(f"benchmark:{policy['run']}:{payload['slot']}")
        except (ValueError, TypeError, KeyError, UnicodeError, RecursionError):
            response = JsonResponse({"detail": "Benchmark authorization rejected."}, status=403)
            response["Cache-Control"] = "no-store, private"
            return response
        return self.get_response(request)

    @staticmethod
    @sensitive_variables()
    def bind_fixture(request, policy, candidate):
        if request.path_info == "/api/v1/auth/csrf/":
            return  # Pre-session bootstrap has no exam operation or candidate authentication.
        from assessments.models import QuickExamCredential, QuickExamSession
        from assessments.quick_sessions import COOKIE_NAME, token_digest
        filters = {"configuration__exam_code": policy["exam_code"],
                   "configuration__assessment__institution__slug": policy["fixture"],
                   "configuration__assessment__description": "Synthetic capacity fixture owned by seed_capacity_benchmark v1.",
                   "candidate__candidate_id": candidate,
                   "candidate__institution__slug": policy["fixture"]}
        if request.path_info == "/api/v1/quick-exam/verify/":
            if request.content_type != "application/json" or len(request.body) > 4096:
                raise ValueError()
            data = json.loads(request.body)
            if (not isinstance(data, dict) or data.get("exam_code") != policy["exam_code"]
                    or data.get("candidate_id") != candidate
                    or not QuickExamCredential.objects.filter(**filters).exists()):
                raise ValueError()
        else:
            token = request.COOKIES.get(COOKIE_NAME)
            if token is not None:
                if (len(token) != 43 or not token.isascii()
                        or not QuickExamSession.objects.filter(token_digest=token_digest(token),
                            **{"credential__" + key: value for key, value in filters.items()}).exists()):
                    raise ValueError()
