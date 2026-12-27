"""Opt-in isolated CI rehearsal: real Redis, real HTTP, real PIN hashing.

Not a production load test or a 100-question capacity benchmark.
"""
import http.cookiejar
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener
from unittest import skipUnless

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.core.cache import cache
from django.test import LiveServerTestCase, override_settings
from kombu import Connection
from redis import Redis
from redis.exceptions import RedisError

from assessments import test_quick_sessions as quick
from assessments.models import AssessmentCandidate, QuickExamCredential, QuickExamSession
from assessments.quick_sessions import dummy_password_hash
from candidates.models import Candidate
from deploy.render_start import redis_command, redis_urls


@skipUnless(os.getenv("MADAAR_RUN_SOCKET_REHEARSAL") == "1", "Dedicated disposable CI rehearsal")
class SocketHallRehearsal(LiveServerTestCase):
    make_question = quick.QuickSessionTests.__dict__["make_question"]
    make_assessment = quick.QuickSessionTests.__dict__["make_assessment"]
    PIN = quick.QuickSessionTests.PIN
    proxy_secret = "synthetic-only-proxy-rehearsal-secret"
    address = "192.0.2.71"
    base = "/api/v1/quick-exam/"

    @classmethod
    def setUpClass(cls):
        # Refuse accidental execution against any remote or deployed database.
        db = settings.DATABASES["default"]
        if (os.getenv("DJANGO_SETTINGS_MODULE") != "config.settings.postgres_ci"
                or db["HOST"] != "127.0.0.1" or db["NAME"] != "test_madaar_ci"):
            raise RuntimeError("Use only the disposable CI test database.")
        if not shutil.which("redis-server"):
            raise RuntimeError("Redis must be installed for this rehearsal.")
        directory = cls.enterClassContext(tempfile.TemporaryDirectory(prefix="madaar-redis-", dir="/tmp"))
        cls.socket_path = str(Path(directory) / "redis.sock")
        cls.proc = subprocess.Popen(redis_command(cls.socket_path), stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL)
        cls.addClassCleanup(cls.stop_redis)
        cls.redis = Redis(unix_socket_path=cls.socket_path, socket_timeout=1)
        cls.addClassCleanup(cls.redis.close)
        for _ in range(100):
            try:
                if cls.redis.ping():
                    break
            except RedisError:
                time.sleep(.05)
        else:
            raise RuntimeError("Private Redis did not start.")
        cls.broker, cache_url = redis_urls(cls.socket_path)
        cls.enterClassContext(override_settings(
            CACHES={"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache",
                                "LOCATION": cache_url,
                                "OPTIONS": {"socket_connect_timeout": 1, "socket_timeout": 1}}},
            MADAAR_PROXY_SECRET=cls.proxy_secret,
            MIDDLEWARE=["config.render_runtime.PagesProxyMiddleware", *settings.MIDDLEWARE],
            PASSWORD_HASHERS=["django.contrib.auth.hashers.PBKDF2PasswordHasher"],
        ))
        dummy_password_hash.cache_clear()
        cls.addClassCleanup(dummy_password_hash.cache_clear)
        super().setUpClass()

    @classmethod
    def stop_redis(cls):
        cls.proc.terminate()
        try:
            cls.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            cls.proc.kill()
            cls.proc.wait()

    def request(self, opener, path, data=None, csrf=None, spoof=None, trusted=True):
        headers = {}
        if trusted:
            headers.update({"X-Madaar-Proxy-Secret": self.proxy_secret,
                            "X-Madaar-Client-IP": self.address})
        if spoof:
            headers["X-Forwarded-For"] = spoof
        if data is not None:
            headers.update({"Content-Type": "application/json", "X-CSRFToken": csrf})
        req = Request(self.live_server_url + path,
                      data=None if data is None else json.dumps(data).encode(), headers=headers)
        try:
            response = opener.open(req, timeout=30)
        except HTTPError as error:
            response = error
        with response:
            body = response.read()
            parsed = json.loads(body) if body and response.headers.get_content_type() == "application/json" else None
            return response.status, parsed, response.headers

    def new_http_client(self):
        opener = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
        status, payload, _ = self.request(opener, "/api/v1/auth/csrf/")
        self.assertEqual(status, 200)
        return opener, payload["csrfToken"]

    def verify(self, opener, csrf, candidate, pin, spoof=None):
        return self.request(opener, self.base + "verify/", {
            "exam_code": self.configuration.exam_code, "candidate_id": candidate, "pin": pin,
        }, csrf, spoof)

    def test_private_socket_broker_cache_and_shared_address_sign_in(self):
        self.assertEqual(stat.S_IMODE(Path(self.socket_path).parent.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(Path(self.socket_path).stat().st_mode), 0o600)
        self.assertEqual(self.redis.config_get("port")["port"], "0")
        self.assertEqual(self.redis.config_get("protected-mode")["protected-mode"], "yes")
        self.assertEqual(self.redis.config_get("maxmemory-policy")["maxmemory-policy"], "noeviction")
        # Import the actual Render settings in a process with synthetic values.
        # This must neither initialise Django nor connect to a database.
        _, cache_url = redis_urls(self.socket_path)
        env = {**os.environ, "DJANGO_SETTINGS_MODULE": "config.settings.render",
               "DATABASE_URL": "postgresql://madaar_owner:synthetic@madaar.invalid/madaar?sslmode=verify-full",
               "MADAAR_EXPECTED_DATABASE_HOST": "madaar.invalid", "DJANGO_ALLOWED_HOSTS": "madaar.invalid",
               "DJANGO_CSRF_TRUSTED_ORIGINS": "https://madaar.invalid", "MADAAR_PROXY_SECRET": self.proxy_secret,
               "MADAAR_R2_ENDPOINT": "https://" + "a" * 32 + ".r2.cloudflarestorage.com",
               "MADAAR_R2_BUCKET": "synthetic", "MADAAR_R2_ACCESS_KEY_ID": "synthetic",
               "MADAAR_R2_SECRET_ACCESS_KEY": "synthetic", "MADAAR_LOCAL_REDIS_SOCKET": self.socket_path,
               "CELERY_BROKER_URL": self.broker, "MADAAR_THROTTLE_CACHE_URL": cache_url}
        check = ("from config.settings import render; "
                 "from redis import Redis; "
                 "assert Redis.from_url(render.CACHES['default']['LOCATION']).ping()")
        subprocess.run([sys.executable, "-c", check], env=env, check=True, timeout=10)
        rejected = subprocess.run([sys.executable, "-c", check],
                                  env={**env, "CELERY_BROKER_URL": "redis://127.0.0.1:6379/0"},
                                  capture_output=True, timeout=10)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn(b"Render requires the supervised private Redis socket", rejected.stderr)
        # Exercise actual Celery/Kombu Redis transport, not just a URL string.
        with Connection(self.broker, connect_timeout=2) as connection:
            with connection.SimpleQueue("socket-rehearsal") as queue:
                queue.put({"synthetic": True})
                cache.set("socket-cache", "ok", 30)
                self.assertEqual(cache.get("socket-cache"), "ok")
                cache.clear()  # database 1 only; must not erase the broker message in database 0.
                message = queue.get(block=True, timeout=3)
                self.assertEqual(message.payload, {"synthetic": True})
                message.ack()

        quick.QuickSessionTests.setUpTestData.__func__(type(self))
        # Separate candidate IDs, separate HTTP cookie jars, one trusted edge IP.
        pin_hash = make_password(self.PIN)
        ids = []
        for number in range(60):
            candidate_id = f"HALL-{number:03d}"
            candidate = Candidate.objects.create(institution=self.school, candidate_id=candidate_id,
                                                 first_name="Synthetic", last_name=candidate_id)
            AssessmentCandidate.objects.create(assessment=self.quick_assessment, candidate=candidate,
                                               assigned_by=self.admin)
            QuickExamCredential.objects.create(configuration=self.configuration, candidate=candidate, pin_hash=pin_hash)
            ids.append(candidate_id)

        self.assertEqual(self.request(build_opener(), "/api/v1/auth/csrf/", trusted=False)[0], 403)

        def sign_in(candidate_id):
            opener, csrf = self.new_http_client()
            self.assertEqual(self.request(opener, "/api/v1/auth/me/")[0], 401)
            # A third bootstrap hit crosses the previous 120/hour hall budget.
            self.assertEqual(self.request(opener, "/api/v1/auth/csrf/")[0], 200)
            before = time.perf_counter()
            status, payload, headers = self.verify(opener, csrf, candidate_id, self.PIN)
            elapsed = (time.perf_counter() - before) * 1000
            self.assertEqual((status, payload), (200, {"verified": True}))
            self.assertIn("no-store", headers["Cache-Control"])
            status, payload, _ = self.request(opener, self.base + "session/")
            self.assertEqual(status, 200)
            self.assertEqual(payload["candidate"]["candidate_id"], candidate_id)
            return elapsed

        started = time.perf_counter()
        # Four simultaneous requests reflect the current single four-thread
        # backend topology. This does not assert capacity for 60 simultaneous requests.
        with ThreadPoolExecutor(max_workers=4) as pool:
            timings = sorted(pool.map(sign_in, ids))
        elapsed = time.perf_counter() - started
        self.assertEqual(QuickExamSession.objects.filter(revoked_at__isnull=True).count(), 60)
        self.assertEqual(QuickExamSession.objects.values("credential_id").distinct().count(), 60)
        print(f"Shared-IP rehearsal: 60/60 sign-ins; 4 in flight; verify p95={timings[56]:.0f}ms; "
              f"wall={elapsed:.1f}s; 180 bootstrap requests; 60 isolated sessions", flush=True)

        # New isolated window; successful sign-in cannot erase previous failures.
        cache.clear()
        opener, csrf = self.new_http_client()
        for i in range(3):
            self.assertEqual(self.verify(opener, csrf, f"UNKNOWN-{i}", "INVALID", f"198.51.100.{i+1}")[0], 401)
        self.assertEqual(self.verify(opener, csrf, ids[0], self.PIN)[0], 200)
        for i in range(3, 10):
            self.assertEqual(self.verify(opener, csrf, f"UNKNOWN-{i}", "INVALID", f"198.51.100.{i+1}")[0], 401)
        status, _, headers = self.verify(opener, csrf, "UNKNOWN-11", "INVALID", "198.51.100.100")
        self.assertEqual(status, 429)
        self.assertIn("Retry-After", headers)
        self.assertEqual(self.verify(opener, csrf, ids[1], self.PIN)[0], 429)
        print("Shared-IP security: 10 failed PIN guesses retained; 11th blocked; spoofed XFF ineffective.", flush=True)
