from unittest.mock import patch

from django.conf import settings
from django.db import OperationalError
from django.test import Client, SimpleTestCase, TestCase, override_settings

from config.render_runtime import PagesProxyMiddleware


@override_settings(MADAAR_PROXY_SECRET="synthetic-madaar-proxy-secret-for-local-tests", ALLOWED_HOSTS=["testserver"])
class RenderProxyTests(SimpleTestCase):
    def make(self, path="/api/v1/auth/csrf/", **headers):
        with override_settings(MIDDLEWARE=["config.render_runtime.PagesProxyMiddleware", *settings.MIDDLEWARE]):
            return Client().get(path, secure=True, **headers)

    def test_direct_api_rejected_without_cache(self):
        result = self.make(HTTP_X_MADAAR_CLIENT_IP="192.0.2.10")
        self.assertEqual(result.status_code, 403)
        self.assertEqual(result["Cache-Control"], "private, no-store")

    def test_proxy_secret_requires_valid_edge_ip(self):
        result = self.make(HTTP_X_MADAAR_PROXY_SECRET="synthetic-madaar-proxy-secret-for-local-tests",
                           HTTP_X_MADAAR_CLIENT_IP="192.0.2.10, 198.51.100.15")
        self.assertEqual(result.status_code, 403)

    def test_proxy_accepts_edge_ip_and_removes_spoofable_forwarded_header(self):
        from django.http import JsonResponse
        from django.test import RequestFactory

        gateway = PagesProxyMiddleware(lambda r: JsonResponse({
            "ip": r.META["REMOTE_ADDR"],
            "untrusted": "HTTP_X_FORWARDED_FOR" in r.META,
            "secret_visible": "HTTP_X_MADAAR_PROXY_SECRET" in r.META,
        }))
        request = RequestFactory().get("/api/v1/auth/csrf/",
                                       HTTP_X_MADAAR_PROXY_SECRET="synthetic-madaar-proxy-secret-for-local-tests",
                                       HTTP_X_MADAAR_CLIENT_IP="2001:db8::1",
                                       HTTP_X_FORWARDED_FOR="198.51.100.15")
        self.assertJSONEqual(gateway(request).content, {"ip": "2001:db8::1", "untrusted": False, "secret_visible": False})

    def test_health_is_separate_from_api_gateway(self):
        result = self.make("/healthz/")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.content, b"ok")


class RenderReadinessTests(TestCase):
    def test_readiness_is_database_backed_and_rejects_post(self):
        self.assertContains(self.client.get("/readyz/"), "ready")
        self.assertEqual(self.client.post("/readyz/").status_code, 405)
        with patch("django.db.backends.base.base.BaseDatabaseWrapper.cursor",
                   side_effect=OperationalError("sensitive provider diagnostic")):
            result = self.client.get("/readyz/")
        self.assertContains(result, "unavailable", status_code=503)
        self.assertNotIn(b"sensitive provider diagnostic", result.content)
