"""Render runtime. Keep EthioDeploy settings independent during cutover."""
import re
from .production import *

if not os.getenv("DATABASE_URL", "").strip():
    raise ImproperlyConfigured("Render requires an explicit PostgreSQL DATABASE_URL.")
if DATABASES["default"]["OPTIONS"].get("sslmode") != "verify-full":
    raise ImproperlyConfigured("Render's external PostgreSQL connection must verify server identity.")
if (DATABASES["default"]["HOST"] != os.getenv("MADAAR_EXPECTED_DATABASE_HOST")
        or DATABASES["default"]["NAME"] != "madaar"
        or DATABASES["default"]["USER"] != "madaar_owner"
        or "-pooler." in DATABASES["default"]["HOST"]):
    raise ImproperlyConfigured("Render PostgreSQL does not match the dedicated Madaar database.")
DATABASES["default"]["OPTIONS"]["sslrootcert"] = os.getenv(
    "MADAAR_DB_CA_FILE", "/etc/ssl/certs/ca-certificates.crt",
)
DATABASES["default"]["OPTIONS"]["connect_timeout"] = 5

MADAAR_PROXY_SECRET = os.getenv("MADAAR_PROXY_SECRET", "")
if not re.fullmatch(r"[!-~]{32,256}", MADAAR_PROXY_SECRET):
    raise ImproperlyConfigured("Render requires a valid Madaar Pages proxy secret.")
if not CSRF_TRUSTED_ORIGINS or any(not x.startswith("https://") or "*" in x for x in CSRF_TRUSTED_ORIGINS):
    raise ImproperlyConfigured("Render requires explicit HTTPS CSRF trusted origins.")
MIDDLEWARE.insert(0, "config.render_runtime.PagesProxyMiddleware")
SESSION_COOKIE_SAMESITE = CSRF_COOKIE_SAMESITE = QUICK_EXAM_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_DOMAIN = CSRF_COOKIE_DOMAIN = None
CORS_ALLOWED_ORIGINS = []
CORS_ALLOW_CREDENTIALS = False
SECURE_HSTS_SECONDS = 3600
SECURE_SSL_REDIRECT = True

MADAAR_PUBLIC_REGISTRATION_ENABLED = False
MADAAR_PUBLIC_WORKSPACE_CREATION_ENABLED = False
MADAAR_PAYSTACK_MODE = "test"
MADAAR_PAYSTACK_LIVE_SECRET_KEY = ""
MADAAR_ALLOW_TEST_SUBSCRIPTION_BYPASS = False

# The supervised startup owns the private local Redis transport; never fall
# back to a TCP listener or to an unrelated external store.
local_socket = os.getenv("MADAAR_LOCAL_REDIS_SOCKET", "")
if (not re.fullmatch(r"/tmp/madaar-redis-[A-Za-z0-9_]+/redis\.sock", local_socket)
        or CELERY_BROKER_URL != f"redis+socket://{local_socket}?virtual_host=0"
        or os.getenv("MADAAR_THROTTLE_CACHE_URL") != f"unix://{local_socket}?db=1"):
    raise ImproperlyConfigured("Render requires the supervised private Redis socket.")

CACHES = {"default": {
    "BACKEND": "django.core.cache.backends.redis.RedisCache",
    "LOCATION": os.environ["MADAAR_THROTTLE_CACHE_URL"],
    "OPTIONS": {"socket_connect_timeout": 1, "socket_timeout": 1},
}}

storage_names = ("MADAAR_R2_ENDPOINT", "MADAAR_R2_BUCKET", "MADAAR_R2_ACCESS_KEY_ID", "MADAAR_R2_SECRET_ACCESS_KEY")
r2_endpoint, r2_bucket, r2_id, r2_secret = (os.getenv(key, "").strip() for key in storage_names)
if not (re.fullmatch(r"https://[a-f0-9]{32}\.r2\.cloudflarestorage\.com", r2_endpoint)
        and r2_bucket and r2_id and r2_secret):
    raise ImproperlyConfigured("Render requires a Madaar-only private R2 bucket and credentials.")
r2_options = {
    "endpoint_url": r2_endpoint, "region_name": "auto", "bucket_name": r2_bucket,
    "access_key": r2_id, "secret_key": r2_secret, "default_acl": None,
    "file_overwrite": False, "querystring_auth": True, "querystring_expire": 120,
}
STORAGES = {
    "default": {"BACKEND": "storages.backends.s3.S3Storage", "OPTIONS": {**r2_options, "location": "logos"}},
    "questions_private": {"BACKEND": "storages.backends.s3.S3Storage", "OPTIONS": {**r2_options, "location": "questions"}},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
