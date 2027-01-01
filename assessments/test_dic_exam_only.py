"""A public DIC exam-only join uses the signed partner identity and hall code."""
import json
import os
from unittest.mock import patch

from django.test import TestCase
from attempts.models import Attempt
from attempts.tests import grade_accepted_attempt
from candidates.models import Candidate
from .models import Assessment, PortalRegistration, QuickExamCredential
from . import test_shared_hall as fixtures


class DICExamOnlyTests(TestCase):
    base = fixtures.SharedHallTests.base
    PIN = fixtures.SharedHallTests.PIN
    make_question = staticmethod(fixtures.SharedHallTests.make_question)
    make_assessment = staticmethod(fixtures.SharedHallTests.make_assessment)
    setUpTestData = classmethod(fixtures.SharedHallTests.setUpTestData.__func__)
    setUp = fixtures.SharedHallTests.setUp
    send = fixtures.SharedHallTests.send
    redeem = fixtures.SharedHallTests.redeem
    create_exam = fixtures.SharedHallTests.create_exam
    hall = fixtures.SharedHallTests.hall
    start = fixtures.SharedHallTests.start

    def exam_only(self, code, subject="a"*64, **extra):
        return self.send("exam_only_enter", subject=subject, hall_code=code, **extra)

    def enrollments(self, exam):
        return (PortalRegistration.objects.filter(assessment=exam).count(),
                QuickExamCredential.objects.filter(configuration__assessment=exam).count(),
                Candidate.objects.filter(institution=exam.institution).count(),
                Attempt.objects.filter(assessment=exam).count())

    def test_wrong_code_never_provisions_and_subject_rate_limit_survives_retries(self):
        exam = self.create_exam()
        before = self.enrollments(exam)
        self.assertEqual(self.exam_only("12345").status_code, 403)
        self.assertEqual(self.exam_only("12345", key="wrong").status_code, 403)
        self.assertEqual(self.enrollments(exam), before)
        code = self.hall("open").data["hall_code"]
        wrong = "00000" if code != "00000" else "00001"
        for _ in range(5):
            response = self.exam_only(wrong)
            self.assertEqual(response.status_code, 403, response.data)
            self.assertNotIn("ticket", response.data)
        self.assertEqual(self.exam_only(code).status_code, 429)
        self.assertEqual(self.enrollments(exam), before)
        new = self.hall("rotate").data["hall_code"]
        self.assertNotEqual(new, code)
        ticket = self.exam_only(new)
        self.assertEqual(ticket.status_code, 200, ticket.data)
        self.assertEqual(set(ticket.data), {"ticket"})
        self.assertEqual(ticket["Cache-Control"], "no-store, private")
        self.assertEqual(self.enrollments(exam), (before[0]+1, before[1]+1, before[2]+1, 0))
        self.assertEqual(self.redeem(ticket.data).status_code, 200)
        wrong = "00000" if new != "00000" else "00001"
        self.assertEqual(self.start(wrong).status_code, 403)
        self.assertEqual(self.start(new).status_code, 201)

    def test_same_subject_uses_original_candidate_and_attempt_deadline(self):
        exam = self.create_exam()
        code = self.hall("open").data["hall_code"]
        first = self.exam_only(code)
        self.assertEqual(first.status_code, 200, first.data)
        redeemed = self.redeem(first.data)
        self.assertEqual(redeemed.status_code, 200, redeemed.data)
        self.assertEqual(self.redeem(first.data).status_code, 403)
        result = self.start(code)
        self.assertEqual(result.status_code, 201, result.data)
        attempt = Attempt.objects.get(pk=result.data["id"])
        original_deadline = attempt.expires_at
        original_candidate = attempt.candidate_id
        question = exam.assessment_questions.first().question
        selected = list(question.options.filter(is_correct=True).values_list("pk", flat=True))
        route = self.base+f"attempt/{attempt.pk}/"
        saved = self.client.put(route+f"questions/{question.pk}/answer/",
                                {"selected_options": selected}, format="json")
        self.assertEqual(saved.status_code, 200, saved.data)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertIsNone(attempt.candidate.user_id)
        self.assertIn(self.client.get("/api/v1/auth/me/").status_code, (401, 403))

        self.hall("close")
        self.assertEqual(self.exam_only(code).status_code, 403)
        new = self.hall("open").data["hall_code"]
        again = self.exam_only(new)
        self.assertEqual(again.status_code, 200, again.data)
        self.assertEqual(self.redeem(again.data).status_code, 200)
        resumed = self.start(new)
        self.assertEqual(resumed.status_code, 200, resumed.data)
        self.assertEqual(resumed.data["id"], attempt.pk)
        self.assertEqual(PortalRegistration.objects.filter(assessment=exam).count(), 1)
        self.assertEqual(Attempt.objects.filter(assessment=exam).count(), 1)
        attempt.refresh_from_db()
        self.assertEqual(attempt.candidate_id, original_candidate)
        self.assertEqual(attempt.expires_at, original_deadline)
        restored = self.client.get(route+f"questions/{question.pk}/")
        self.assertEqual(restored.data["selected_options"], selected)

        submit = self.client.post(route+"submit/", {}, format="json")
        self.assertEqual(submit.status_code, 200, submit.data)
        grade_accepted_attempt(attempt)
        self.assertIsNone(self.client.get(self.base+"attempt/").data["immediate_score"])
        self.assertIsNone(self.send("status").data["result"])
        self.assertEqual(self.send("assessment_roster", officer=42).data["rows"][0]["result"]["marks"], "1.00")
        self.assertEqual(self.exam_only(new).status_code, 403)
        self.assertEqual(Attempt.objects.filter(assessment=exam).count(), 1)

    def test_held_scoped_paper_required_and_rotation_between_ticket_and_start(self):
        exam = self.create_exam()
        code = self.hall("open").data["hall_code"]
        # Simulate an older sitting whose individual result policy was not held.
        Assessment._base_manager.filter(pk=exam.pk).update(dic_results_held=False)
        before = self.enrollments(exam)
        self.assertEqual(self.exam_only(code).status_code, 403)
        self.assertEqual(self.enrollments(exam), before)
        self.assertEqual(self.send("result_policy", officer=42, operation="hold").status_code, 200)
        with patch.dict(os.environ, MADAAR_PORTALS=json.dumps({"dic": {
                **self.config, "institution": self.other_school.pk}})):
            self.assertEqual(self.exam_only(code).status_code, 403)
        self.assertEqual(self.enrollments(exam), before)
        ticket = self.exam_only(code)
        self.assertEqual(ticket.status_code, 200, ticket.data)
        self.hall("rotate")
        redeemed = self.redeem(ticket.data)
        self.assertEqual(redeemed.status_code, 200, redeemed.data)
        self.assertEqual(self.start(code).status_code, 403)
        self.assertFalse(Attempt.objects.filter(assessment=exam).exists())
