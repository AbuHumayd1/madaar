"""DIC-specific privacy, signed staff roster and publication tests."""
import json
import os
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from attempts.models import Attempt
from attempts.tests import grade_accepted_attempt, save_prepared_fixture
from audit.models import AuditEvent
from results.models import Result
from results.services import publish_result, withhold_result
from results.views import _candidate_visible
from .models import Assessment, AssessmentCandidate
from . import test_shared_hall as fixtures


class DICResultTests(TestCase):
    base = fixtures.SharedHallTests.base
    PIN = fixtures.SharedHallTests.PIN
    make_question = staticmethod(fixtures.SharedHallTests.make_question)
    make_assessment = staticmethod(fixtures.SharedHallTests.make_assessment)
    setUpTestData = classmethod(fixtures.SharedHallTests.setUpTestData.__func__)
    setUp = fixtures.SharedHallTests.setUp
    send = fixtures.SharedHallTests.send
    redeem = fixtures.SharedHallTests.redeem
    admit_device = fixtures.SharedHallTests.admit_device
    create_exam = fixtures.SharedHallTests.create_exam
    enter = fixtures.SharedHallTests.enter
    hall = fixtures.SharedHallTests.hall
    start = fixtures.SharedHallTests.start

    def admin_roster(self, **extra):
        return self.send("assessment_roster", officer=42, **extra)

    def policy(self, operation, **extra):
        return self.send("result_policy", officer=42, operation=operation, **extra)

    def finish_attempt(self, attempt, *, correct=False):
        if correct:
            question = attempt.assessment.assessment_questions.first().question
            options = list(question.options.filter(is_correct=True).values_list("pk", flat=True))
            response = self.client.put(self.base + f"attempt/{attempt.pk}/questions/{question.pk}/answer/",
                {"selected_options": options}, format="json")
            self.assertEqual(response.status_code, 200, response.data)
        response = self.client.post(self.base+f"attempt/{attempt.pk}/submit/", {}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        return response

    def test_new_dic_paper_and_private_grade_do_not_leak(self):
        # Even an outdated caller requesting immediate display cannot defeat the DIC default.
        self.paper["release"] = "immediate"
        exam = self.create_exam()
        self.assertTrue(self.policy("status").data["held"])
        self.assertTrue(self.admin_roster().data["can_delete"])
        self.enter()
        code = self.hall("open").data["hall_code"]
        start = self.start(code)
        self.assertEqual(start.status_code, 201, start.data)
        attempt = Attempt.objects.get(pk=start.data["id"])
        self.assertIsNone(self.admin_roster().data["rows"][0]["result"])
        submit = self.finish_attempt(attempt)
        self.assertIsNone(submit.data["immediate_score"])
        self.assertIsNone(self.admin_roster().data["rows"][0]["result"])
        grade_accepted_attempt(attempt)
        row = self.admin_roster().data["rows"][0]
        self.assertEqual(row["subject"], "a"*64)
        self.assertIsInstance(row["entry"], int)
        self.assertEqual(row["state"], "submitted")
        self.assertEqual(row["result"]["marks"], "0.00")  # genuine graded zero
        self.assertEqual(row["result"]["total"], "1.00")
        self.assertEqual(row["result_status"], "provisional")
        self.assertFalse(self.admin_roster().data["can_delete"])
        self.assertIsNone(self.send("status").data["result"])
        self.assertIsNone(self.send("roster").data["rows"][0]["result"])
        self.assertNotIn("subject", self.send("roster").data["rows"][0])
        self.assertIsNone(self.client.get(self.base+"attempt/").data["immediate_score"])
        self.assertIsNone(self.client.get(self.base+f"attempt/{attempt.pk}/").data["immediate_score"])
        result = Result.objects.get(attempt=attempt)
        self.school.can_release_candidate_results = True
        self.school.save(update_fields=["can_release_candidate_results"])
        with self.assertRaises(ValidationError):
            publish_result(result.pk, actor=self.admin)
        withhold_result(result.pk, actor=self.admin)
        row = self.admin_roster().data["rows"][0]
        self.assertIsNone(row["result"])
        self.assertEqual(row["result_status"], "withheld")

    def test_signed_admin_policy_restricts_existing_published_exam_without_changing_marks(self):
        exam = self.quick_assessment
        # Recreate an existing legacy DIC paper with the original immediate policy.
        # Remove the fixture's native assignment before any participant is enrolled.
        AssessmentCandidate.objects.filter(assessment=exam).delete()
        exam.show_score_immediately = True
        exam.result_visibility = "after_submission"
        exam.result_release_mode = "immediate"
        save_prepared_fixture(exam, update_fields=["show_score_immediately", "result_visibility", "result_release_mode"])
        with patch.dict(os.environ, MADAAR_PORTAL_CATALOGUES=json.dumps({
                "dic": {"institution": self.school.pk, "first_exam": exam.pk}})):
            self.assertFalse(self.policy("status").data["held"])
            self.assertEqual(self.send("register").status_code, 200)
            self.assertEqual(self.redeem(self.send("launch").data).status_code, 200)
            self.admit_device()
            start = self.start()
            self.assertEqual(start.status_code, 201, start.data)
            attempt = Attempt.objects.get(pk=start.data["id"])
            submit = self.finish_attempt(attempt, correct=True)
            self.assertEqual(submit.status_code, 200)
            grade_accepted_attempt(attempt)
            result = Result.objects.get(attempt=attempt)
            original_marks, original_status, original_published = result.marks_obtained, result.status, result.published_at
            self.assertEqual(original_status, Result.Status.PUBLISHED)
            self.assertIsNotNone(self.send("status").data["result"])
            self.assertIsNotNone(self.client.get(self.base+"attempt/").data["immediate_score"])

            denied = self.send("result_policy", key="wrong", operation="hold", officer=42)
            self.assertEqual(denied.status_code, 403)
            self.assertEqual(self.send("result_policy", operation="hold").status_code, 403)
            self.assertEqual(self.send("assessment_roster").status_code, 403)
            self.assertEqual(self.admin_roster(key="wrong").status_code, 403)
            self.assertFalse(self.policy("status").data["held"])
            held = self.policy("hold")
            self.assertEqual(held.status_code, 200, held.data)
            self.assertEqual(held.data, {"held": True})
            self.assertEqual(held["Cache-Control"], "no-store, private")
            self.assertTrue(self.policy("hold").data["held"])
            exam.refresh_from_db()
            self.assertTrue(exam.dic_results_held)
            self.assertEqual(exam.result_visibility, "after_submission")
            self.assertTrue(exam.show_score_immediately)
            self.assertEqual(AuditEvent.objects.filter(event_type="dic_individual_results_held",
                metadata__assessment_id=exam.pk).count(), 1)
            row = self.admin_roster().data["rows"][0]
            self.assertEqual(row["result"]["marks"], str(original_marks))
            self.assertEqual(self.admin_roster()["Cache-Control"], "no-store, private")
            self.assertIsNone(self.send("status").data["result"])
            self.assertIsNone(self.client.get(self.base+"attempt/").data["immediate_score"])
            result.refresh_from_db()
            self.assertEqual(result.marks_obtained, original_marks)
            self.assertEqual(result.status, original_status)
            self.assertEqual(result.published_at, original_published)
            self.assertFalse(_candidate_visible(result))
            self.admin.institution_memberships.update(is_active=False)
            self.assertEqual(self.admin_roster().status_code, 403)

    def test_manually_assigned_native_exam_cannot_be_held(self):
        with patch.dict(os.environ, MADAAR_PORTAL_CATALOGUES=json.dumps({
                "dic": {"institution": self.school.pk, "first_exam": self.quick_assessment.pk}})):
            response = self.policy("hold")
            self.assertEqual(response.status_code, 400, response.data)
        self.quick_assessment.refresh_from_db()
        self.assertFalse(self.quick_assessment.dic_results_held)

    def test_other_tenant_and_hall_operations_cannot_bypass_hold_scope(self):
        exam = self.create_exam()
        self.assertEqual(self.hall("hold").status_code, 400)
        self.assertEqual(self.policy("open").status_code, 400)
        with patch.dict(os.environ, MADAAR_PORTALS=json.dumps({"dic": {
                **self.config, "institution": self.other_school.pk}})):
            self.assertEqual(self.admin_roster().status_code, 403)
            self.assertEqual(self.policy("hold").status_code, 403)
