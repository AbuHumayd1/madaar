import hmac
import json
import os
import time
from unittest.mock import patch
from django.test import TestCase, override_settings
from rest_framework.test import APIRequestFactory
from .portal import PortalTraffic, PortalLaunchTraffic
from django.utils import timezone
from attempts.tests import grade_accepted_attempt
from attempts.models import Attempt
from results.models import Result
from results.services import publish_result, withhold_result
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

    def admit_device(self):
        briefing = self.client.get(self.base+"session/").data
        self.assertFalse(briefing["availability"]["can_start"])
        code = briefing["hall"]["code"]
        self.assertEqual(len(code), 8)
        entry = self.send("roster").data["rows"][0]["entry"]
        self.assertEqual(self.send("admit", entry=entry, officer=42, code=code).status_code, 200)
        self.assertEqual(self.send("admit", entry=entry, officer=42, code=code).status_code, 400)
        self.assertIn("hall_until", self.client.get(self.base+"session/").data)

    def test_in_person_check_is_per_session_and_expires(self):
        from .models import QuickExamSession
        self.send("register")
        self.assertEqual(self.redeem(self.send("launch").data).status_code, 200)
        def start():
            return self.client.post(self.base+"start/", {}, format="json")
        self.assertEqual(start().status_code, 403)
        self.assertFalse(Attempt.objects.filter(assessment=self.quick_assessment).exists())
        self.assertEqual(self.send("admit", entry=99999, code="12345678", officer=42).status_code, 403)
        self.admit_device()
        QuickExamSession.objects.filter(hall_until__isnull=False).update(hall_until=timezone.now())
        self.assertEqual(start().status_code, 403)
        self.redeem(self.send("launch").data)
        self.admit_device()
        attempt = start().data["id"]
        self.assertEqual(start().data["id"], attempt)
        self.redeem(self.send("launch").data)
        self.assertEqual(start().status_code, 403)
        self.assertEqual(self.client.get(self.base+f"attempt/{attempt}/questions/").status_code, 403)
        self.admit_device()
        self.assertEqual(start().data["id"], attempt)
        self.assertEqual(self.client.get(self.base+f"attempt/{attempt}/questions/").status_code, 200)

    def test_flow(self):
        self.assertEqual(self.send("register").data["state"], "registered")
        self.assertEqual(self.send("register").status_code, 200)
        self.assertEqual(PortalRegistration.objects.count(), 1)
        self.assertEqual(self.send("launch", "b"*64).status_code, 403)
        ticket = self.send("launch").data
        self.assertEqual(self.redeem(ticket).status_code, 200)
        self.assertEqual(self.redeem(ticket).status_code, 403)
        self.admit_device()
        start = self.client.post(self.base+"start/", {}, format="json")
        self.assertEqual(start.status_code, 201, start.data)
        attempt = Attempt.objects.get(pk=start.data["id"])
        self.assertEqual(self.send("register", "b"*64).status_code, 400)
        self.assertTrue(self.send("status").data["availability"]["can_resume"])
        self.assertEqual(self.client.post(self.base+f"attempt/{attempt.pk}/submit/", {}, format="json").status_code, 200)
        grade_accepted_attempt(attempt)
        self.assertIsNone(self.send("status").data["result"])
        result = Result.objects.get(attempt=attempt)
        self.school.can_release_candidate_results = True
        self.school.save(update_fields=["can_release_candidate_results"])
        publish_result(result.pk, actor=self.admin)

        self.assertEqual(self.send("status").data["result"]["marks"], "0.00")
        withhold_result(result.pk, actor=self.admin)
        self.assertIsNone(self.send("roster").data["rows"][0]["result"])

    def test_restrictions(self):
        self.assertEqual(self.send("register", key="invalid").status_code, 403)
        with patch.dict(os.environ, MADAAR_PORTALS=json.dumps({"dic": {
            **self.config, "institution": self.other_school.pk}})):
            self.assertEqual(self.send("status").status_code, 403)
        self.send("register")
        old = self.send("launch").data
        fresh = self.send("launch").data
        self.assertEqual(self.redeem(old).status_code, 403)
        PortalRegistration.objects.update(expires=timezone.now())
        self.assertEqual(self.redeem(fresh).status_code, 403)
        self.admin.institution_memberships.update(is_active=False)
        self.assertEqual(self.send("roster").status_code, 403)

    def test_shared_network_budgets(self):
        request = APIRequestFactory().post("/")
        for throttle in (PortalTraffic, PortalLaunchTraffic):
            for _ in range(121):
                self.assertTrue(throttle().allow_request(request, None))
        self.assertNotEqual(PortalTraffic().get_cache_key(request, None),
                            PortalLaunchTraffic().get_cache_key(request, None))

    def test_managed_portal_requires_both_active_admin_and_platform_creator(self):
        cfg = {**self.config, "admin": "managed_creator", "client_admin_email": self.admin.email}
        with patch.dict(os.environ, MADAAR_PORTALS=json.dumps({"dic": cfg})):
            self.assertEqual(self.send("register").status_code, 403)
            self.school.workspace_mode = "managed_exam"
            self.school.save(update_fields=["workspace_mode"])
            self.assertEqual(self.send("register").status_code, 403)
            self.staff.is_superuser = True
            self.staff.save(update_fields=["is_superuser"])
            response = self.send("register")
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(PortalRegistration.objects.get().credential.issued_by_id, self.staff.pk)
            self.admin.institution_memberships.update(is_active=False)
            self.assertEqual(self.send("launch").status_code, 403)

    def test_catalogue_requires_explicit_scope_and_hides_test_papers(self):
        self.assertEqual(self.send("catalogue").status_code, 403)
        def policy(first, institution=None):
            return patch.dict(os.environ, MADAAR_PORTAL_CATALOGUES=json.dumps({
                "dic": {"institution": institution or self.school.pk, "first_exam": first}}))
        with policy(self.quick_assessment.pk+1):
            self.assertEqual(self.send("catalogue").data["exams"], [])
            self.assertEqual(self.send("register").status_code, 403)
        with policy(1, self.other_school.pk):
            self.assertEqual(self.send("catalogue").status_code, 403)
        with policy(self.quick_assessment.pk):
            self.assertEqual(self.send("catalogue", key="wrong").status_code, 403)
            rows = self.send("catalogue").data["exams"]
            self.assertEqual([r["exam"] for r in rows], [self.quick_assessment.pk])
            self.assertEqual(rows[0]["questions"], 3)
            self.assertNotIn("exam_code", rows[0])
            self.assertEqual(self.send("register").status_code, 200)
            self.assertEqual(self.redeem(self.send("launch").data).status_code, 200)
            self.admit_device()
            self.assertEqual(self.client.post(self.base+"start/", {}, format="json").status_code, 201)
            self.assertEqual(self.send("catalogue").data["exams"], [])

    @override_settings(EXAM_INTEGRITY_INTERRUPTION_LIMIT=1)
    def test_supervised_attempt_keeps_integrity_enforcement(self):
        self.send("register")
        self.redeem(self.send("launch").data)
        self.admit_device()
        attempt = self.client.post(self.base+"start/", {}, format="json").data["id"]
        response = self.client.post(self.base+f"attempt/{attempt}/integrity/",
                                    {"signal": "page_hidden"}, format="json")
        self.assertTrue(response.data["automatically_submitted"])
        self.assertEqual(Attempt.objects.get(pk=attempt).status, "submitted")
        self.assertIsNone(self.send("status").data["result"])
