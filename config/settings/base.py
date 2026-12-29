import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(BASE_DIR / ".env")
from config.benchmark_identity import require_dedicated_settings
require_dedicated_settings()
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "unsafe-development-key")
MADAAR_PUBLIC_REGISTRATION_ENABLED = os.getenv("MADAAR_PUBLIC_REGISTRATION_ENABLED", "true").strip().lower() in {"1", "true", "yes"}
MADAAR_PUBLIC_WORKSPACE_CREATION_ENABLED = os.getenv("MADAAR_PUBLIC_WORKSPACE_CREATION_ENABLED", "true").strip().lower() in {"1", "true", "yes"}
DEBUG = False
# Server-side commercial configuration; absent prices deliberately disable checkout.
import json
MADAAR_ENVIRONMENT = os.getenv('MADAAR_ENVIRONMENT', 'production').strip().lower()
MADAAR_PAYSTACK_MODE = os.getenv('MADAAR_PAYSTACK_MODE', 'test').strip().lower()
MADAAR_PAYSTACK_TEST_SECRET_KEY = os.getenv('MADAAR_PAYSTACK_TEST_SECRET_KEY', '').strip()
MADAAR_PAYSTACK_LIVE_SECRET_KEY = os.getenv('MADAAR_PAYSTACK_LIVE_SECRET_KEY', '').strip()
MADAAR_PAYMENT_RETURN_URL = os.getenv('MADAAR_PAYMENT_RETURN_URL', '').strip()
try:
    MADAAR_WORKSPACE_PRICES = json.loads(os.getenv('MADAAR_WORKSPACE_PRICES', '{}'))
except ValueError:
    MADAAR_WORKSPACE_PRICES = {}
MADAAR_ALLOW_TEST_SUBSCRIPTION_BYPASS = os.getenv('MADAAR_ALLOW_TEST_SUBSCRIPTION_BYPASS', 'false').lower() == 'true'
ALLOWED_HOSTS = [
    host.strip()
    for host in os.getenv("DJANGO_ALLOWED_HOSTS", "").split(",")
    if host.strip()
]
INSTALLED_APPS = [
    "teaching_learning", "academic_records", "assessment_intelligence",
    "exam_readiness", "guardian_portal", "learner_intelligence",
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes",
    "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles",
    "corsheaders", "rest_framework", "accounts", "tenants", "institutions", "candidates", "groups", "subjects", "questions", "assessments", "attempts", "results", "audit", "academic_operations",
]
MIDDLEWARE = [
    "config.benchmark_observability.BenchmarkObservabilityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware", "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware", "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware", "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
from corsheaders.defaults import default_headers
CORS_ALLOW_HEADERS = (*default_headers, "x-institution-id")
CORS_ALLOW_ALL_ORIGINS = False
CORS_URLS_REGEX = r"^/api/.*$"
QUICK_EXAM_COOKIE_SAMESITE = "Lax"
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "DIRS": [], "APP_DIRS": True,
              "OPTIONS": {"context_processors": ["django.template.context_processors.request", "django.contrib.auth.context_processors.auth", "django.contrib.messages.context_processors.messages"]}}]
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"
from config.database import postgres_settings
DATABASES = {"default": postgres_settings(os.environ)}
AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LANGUAGE_CODE = "en-us"
TIME_ZONE = "Africa/Lagos"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"
QUESTION_PRIVATE_ROOT = Path(os.getenv("QUESTION_PRIVATE_ROOT", "").strip() or BASE_DIR / "private-question-media")
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication", "rest_framework.authentication.BasicAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    # Anonymous API requests are throttled by client IP; sensitive mutations use per-user scopes.
    "DEFAULT_THROTTLE_CLASSES": ["config.throttles.BenchmarkAwareAnonRateThrottle"],
    "DEFAULT_THROTTLE_RATES": {"anon": "120/hour", "auth_login": "10/minute", "auth_register": "10/minute", "workspace_create": "10/hour", "attempt_start": "300/hour",
                               "candidate_provision": "30/hour", "quick_exam_admin": "60/hour", "attempt_submit": "60/minute", "attempt_integrity": "120/hour",
                               "result_mark": "60/minute", "result_publish": "60/minute", "result_withhold": "60/minute",
                               "teacher_create": "10/hour", "teacher_password_reset": "10/hour"},
}
EXAM_INTEGRITY_INTERRUPTION_LIMIT = max(1, int(os.getenv("EXAM_INTEGRITY_INTERRUPTION_LIMIT", "3")))
EXAM_INTEGRITY_DEDUPE_SECONDS = max(0, int(os.getenv("EXAM_INTEGRITY_DEDUPE_SECONDS", "5")))

QUICK_EXAM_SESSION_BASE_SECONDS = max(1, int(os.getenv("QUICK_EXAM_SESSION_BASE_SECONDS", "28800")))
QUICK_EXAM_RECOVERY_BUFFER_SECONDS = max(1, int(os.getenv("QUICK_EXAM_RECOVERY_BUFFER_SECONDS", "7200")))
QUICK_EXAM_COOKIE_SECURE = False
REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"].update({
    # quick_verify_ip counts failed sign-ins only; the total counts every one.
    "quick_verify_ip": "10/minute", "quick_verify_identifier": "5/minute", "quick_exam_requests": "600/minute",
    "quick_verify_ip_total": os.getenv("MADAAR_QUICK_VERIFY_IP_TOTAL_RATE", "300/minute"),
    "public_bootstrap": "1200/minute",
})

# Controlled benchmark instrumentation; absence of configuration is inert.
from config.benchmark_observability import environment_controls
BENCHMARK_OBSERVABILITY_ENABLED, BENCHMARK_SQL_SAMPLE_RATE = environment_controls()
LOGGING = {
    "version": 1, "disable_existing_loggers": False,
    "handlers": {"benchmark_console": {"class": "logging.StreamHandler"}},
    "loggers": {"madaar.benchmark": {"handlers": ["benchmark_console"],
                                      "level": "INFO", "propagate": False}},
}

# Redis is transport only. AttemptGradingJob and Result in PostgreSQL are authoritative.
CELERY_BROKER_URL = (
    os.getenv("CELERY_BROKER_URL") or os.getenv("REDIS_URL") or "redis://127.0.0.1:6379/0"
).strip()
CELERY_RESULT_BACKEND = None
CELERY_TASK_IGNORE_RESULT = True
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TASK_DEFAULT_QUEUE = "madaar_grading"
CELERY_TASK_ROUTES = {"attempts.grade_attempt": {"queue": "madaar_grading"}}
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_BROKER_CONNECTION_TIMEOUT = 1
CELERY_TASK_PUBLISH_RETRY = False
CELERY_BROKER_TRANSPORT_OPTIONS = {
    "socket_connect_timeout": 1, "socket_timeout": 1, "visibility_timeout": 3600,
}
CELERY_TASK_SOFT_TIME_LIMIT = 300
CELERY_TASK_TIME_LIMIT = 360
CELERY_TASK_ALWAYS_EAGER = False
GRADING_MAX_ATTEMPTS = max(1, min(10, int(os.getenv("GRADING_MAX_ATTEMPTS", "5"))))
GRADING_RETRY_BASE_SECONDS = max(1, min(300, int(os.getenv("GRADING_RETRY_BASE_SECONDS", "30"))))
GRADING_LEASE_SECONDS = max(420, min(3600, int(os.getenv("GRADING_LEASE_SECONDS", "600"))))
