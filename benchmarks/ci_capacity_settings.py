"""Ephemeral GitHub Actions HTTP capacity settings. Not deployment settings."""
import os
from django.core.exceptions import ImproperlyConfigured

if (
    os.environ.get("GITHUB_ACTIONS") != "true"
    or os.environ.get("GITHUB_REPOSITORY", "").casefold() != "abuhumayd1/madaar"
    or os.environ.get("DATABASE_URL") != "postgresql://madaar_capacity_ci:ci-only@127.0.0.1:5432/madaar_capacity_ci"
    or os.environ.get("CELERY_BROKER_URL") != "redis://127.0.0.1:6379/0"
    or os.environ.get("DJANGO_SETTINGS_MODULE") != "benchmarks.ci_capacity_settings"
):
    raise ImproperlyConfigured("Capacity CI requires its dedicated ephemeral services.")

from config.settings.base import *  # noqa: F403,E402

ALLOWED_HOSTS = ["127.0.0.1"]
MIDDLEWARE = ["benchmarks.ci_timing.CapacityTimingMiddleware", *MIDDLEWARE]
DEBUG = False
# Match Render's shared multi-worker throttle backend with the already
# provisioned loopback Redis service. Dedicated DB /1 isolates throttle
# state from Celery; no limits, credentials, or production settings change.
CACHES = {"default": {
    "BACKEND": "django.core.cache.backends.redis.RedisCache",
    "LOCATION": "redis://127.0.0.1:6379/1",
    "OPTIONS": {"socket_connect_timeout": 1, "socket_timeout": 1},
    "KEY_PREFIX": "madaar-capacity-ci",
}}
CELERY_TASK_ALWAYS_EAGER = False
# Experiment only in guarded disposable CI: reuse each WSGI thread's
# connection, with Django health checks after idle/reused connections.
# Production and ordinary regression settings retain their defaults.
DATABASES["default"]["CONN_MAX_AGE"] = 60
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True
# All virtual users share the runner's loopback IP. Relax only shared-IP
# budgets here; per-candidate authentication and request limits are unchanged.
# Never import this module into staging or production.
REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"].update({
    "anon": "1000/hour",
    "quick_verify_ip": "200/minute",
    "quick_verify_ip_total": "300/minute",
})

if os.environ.get("MADAAR_CI_SCALED_CAPACITY") == "1":
    # 5,000 synthetic browser sessions use one loopback IP. Keep every
    # per-candidate throttle and PIN check in place.
    REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"].update({
        "anon": "100000/hour",
        "quick_verify_ip": "10000/minute",
        "quick_verify_ip_total": "10000/minute",
    })
