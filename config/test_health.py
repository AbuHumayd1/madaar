from django.test import SimpleTestCase
from django.urls import reverse


class DeploymentHealthCheckTests(SimpleTestCase):
    def test_health_probe_needs_no_login_or_database(self):
        response = self.client.get(reverse("healthz"), secure=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"ok")
