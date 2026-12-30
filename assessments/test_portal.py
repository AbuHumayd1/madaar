import hmac
import json
import os
import time
from unittest.mock import patch
from django.test import TestCase
from django.utils import timezone
from attempts.tests import grade_accepted_attempt
from attempts.models import Attempt
from results.models import Result
from . import test_quick_sessions as fixtures
from .models import PortalRegistration


class PortalTests(TestCase):
    base = fixtures.QuickSessionTests.base
    PIN = fixtures.QuickSessionTests.PIN
    make_question = staticmethod(fixtures.QuickSessionTests.make_question)
    @staticmethod
    def make_assessment(cls, *args, **kwargs):
        if kwargs.get("candidate_access") == "access_code":
            kwargs["result_visibility"] = "after_submission"
        return fixtures.QuickSessionTests.make_assessment(cls, *args, **kwargs)
    setUpTestData = classmethod(fixtures.QuickSessionTests.setUpTestData.__func__)

    def setUp(self):
        fixtures.QuickSessionTests.setUp(self)
        self.config = {"key": "k"*40, "institution": self.school.pk,
                       "admin": self.admin.pk, "exams": [self.quick_assessment.pk]}
        self.enterContext(patch.dict(os.environ, MADAAR_PORTALS=json.dumps({"dic": self.config})))

    def send(self, action, subject="a"*64, key="k"*40, **extra):
        data = json.dumps(dict(action=action, subject=subject, name="Aisha Test",
                               exam=self.quick_assessment.pk, **extra)).encode()
        stamp = str(int(time.time()))
        signature = hmac.digest(key.encode(), f"portal-v1.dic.{stamp}.".encode()+data, "sha256").hex()
        return self.client.post(self.base+"portal/", data, content_type="application/json",
            HTTP_X_TIME=stamp, HTTP_X_PORTAL="dic", HTTP_X_SIGNATURE=signature)

    def redeem(self, data):
        return self.client.post(self.base+"portal/redeem/", data, format="json")

    def test_flow(self):
        self.assertEqual(self.send("register").data["state"], "registered")
        self.assertEqual(self.send("register").status_code, 200)
        self.assertEqual(PortalRegistration.objects.count(), 1)
        self.assertEqual(self.send("launch", "b"*64).status_code, 403)
        ticket = self.send("launch").data
        self.assertEqual(self.redeem(ticket).status_code, 200)
        self.assertEqual(self.redeem(ticket).status_code, 403)
        start = self.client.post(self.base+"start/", {}, format="json")
        self.assertEqual(start.status_code, 201, start.data)
        attempt = Attempt.objects.get(pk=start.data["id"])
        self.assertEqual(self.send("register", "b"*64).status_code, 400)
        self.assertTrue(self.send("status").data["availability"]["can_resume"])
        self.assertEqual(self.client.post(self.base+f"attempt/{attempt.pk}/submit/", {}, format="json").status_code, 200)
        grade_accepted_attempt(attempt)
        self.assertIsNone(self.send("status").data["result"])
        Result.objects.filter(attempt=attempt).update(status="published", published_at=timezone.now())

        self.assertEqual(self.send("status").data["result"]["marks"], "0.00")
        Result.objects.filter(attempt=attempt).update(status="withheld")
        self.assertIsNone(self.send("roster").data["rows"][0]["result"])

    def test_restrictions(self):
        self.assertEqual(self.send("register", key="invalid").status_code, 403)
        self.send("register")
        old = self.send("launch").data
        fresh = self.send("launch").data
        self.assertEqual(self.redeem(old).status_code, 403)
        PortalRegistration.objects.update(expires=timezone.now())
        self.assertEqual(self.redeem(fresh).status_code, 403)
        self.admin.institution_memberships.update(is_active=False)
        self.assertEqual(self.send("roster").status_code, 403)
