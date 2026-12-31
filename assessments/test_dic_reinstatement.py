"""A witnessed early submission can continue exactly once using saved evidence."""
from datetime import timedelta

from django.test import TestCase, override_settings
from django.utils import timezone

from attempts.models import Attempt, Answer, AnswerSelection
from attempts.tests import grade_accepted_attempt
from audit.models import AuditEvent
from results.models import Result
from .models import Assessment, PortalRegistration
from . import test_shared_hall as fixtures


class DICReinstatementTests(TestCase):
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
    enter = fixtures.SharedHallTests.enter
    make_client = fixtures.SharedHallTests.make_client

    def submitted(self, *, grade=True, integrity=False):
        exam = self.create_exam()
        code = self.hall("open").data["hall_code"]
        self.enter()
        started = self.start(code)
        self.assertEqual(started.status_code, 201, started.data)
        original = Attempt.objects.get(pk=started.data["id"])
        question = exam.assessment_questions.first().question
        selected = list(question.options.filter(is_correct=True).values_list("pk", flat=True))
        result = self.client.put(self.base+f"attempt/{original.pk}/questions/{question.pk}/answer/",
                                 {"selected_options": selected}, format="json")
        self.assertEqual(result.status_code, 200, result.data)
        if integrity:
            submitted = self.client.post(self.base+f"attempt/{original.pk}/integrity/", {"signal": "page_hidden"}, format="json")
            self.assertTrue(submitted.data["automatically_submitted"])
        else:
            submitted = self.client.post(self.base+f"attempt/{original.pk}/submit/", {}, format="json")
        self.assertEqual(submitted.status_code, 200, submitted.data)
        if grade:
            grade_accepted_attempt(original)
        original.refresh_from_db()
        row = PortalRegistration.objects.get(assessment=exam)
        return exam, code, original, row, question, selected

    def request_reinstatement(self, original, row, **kwargs):
        return self.send("reinstate", **{
            "entry": row.pk, "expected_attempt": original.pk, "officer": 42,
            "confirmed": True, "reason": "accidental_exit", **kwargs})

    def test_reinstate_once_preserves_history_and_answers_and_restores_remaining_seconds(self):
        exam, code, original, row, question, selected = self.submitted()
        before = self.send("assessment_roster", officer=42).data["rows"][0]
        offer = before["reinstatement"]
        self.assertEqual(offer["attempt"], original.pk)
        self.assertGreater(offer["remaining_seconds"], 0)
        self.assertEqual(self.request_reinstatement(original, row, confirmed=False).status_code, 403)
        self.assertEqual(self.request_reinstatement(original, row, key="untrusted").status_code, 403)
        self.assertEqual(self.request_reinstatement(original, row, entry=row.pk+999).status_code, 403)
        self.assertEqual(self.request_reinstatement(original, row, expected_attempt=original.pk+999).status_code, 400)
        result = self.request_reinstatement(original, row)
        self.assertEqual(result.status_code, 200, result.data)
        new = Attempt.objects.get(pk=result.data["attempt"])
        original.refresh_from_db()
        self.assertEqual(original.status, Attempt.Status.SUBMITTED)
        self.assertEqual(new.candidate_id, original.candidate_id)
        self.assertEqual(new.assessment_id, exam.pk)
        self.assertEqual(new.status, Attempt.Status.IN_PROGRESS)
        self.assertEqual((new.expires_at-new.started_at).total_seconds(), offer["remaining_seconds"])
        self.assertEqual(list(original.attempt_questions.values_list("question_id", "order", "marks_available")),
                         list(new.attempt_questions.values_list("question_id", "order", "marks_available")))
        self.assertEqual(AnswerSelection.objects.filter(answer__attempt=new).values_list("option_id", flat=True).get(), selected[0])
        self.assertEqual(AnswerSelection.objects.filter(answer__attempt=original).values_list("option_id", flat=True).get(), selected[0])
        old_grade = Result.objects.get(attempt=original)
        self.assertEqual(old_grade.status, Result.Status.WITHHELD)
        self.assertEqual(str(old_grade.marks_obtained), "1.00")
        self.assertEqual(AuditEvent.objects.get(event_type="dic_exam_reinstated").metadata["continuation_id"], new.pk)
        self.assertEqual(self.request_reinstatement(original, row).status_code, 400)
        self.assertNotIn("reinstatement", self.send("assessment_roster", officer=42).data["rows"][0])
        self.assertIsNone(self.send("assessment_roster", officer=42).data["rows"][0]["result"])
        self.assertNotIn("reinstatement", self.send("status").data)
        # Re-entry still requires the original credential, valid hall code and
        # the normal session/attempt guards, not the staff recovery endpoint.
        self.client = self.make_client()
        ticket = self.send("exam_only_enter", hall_code=code)
        self.assertEqual(ticket.status_code, 200, ticket.data)
        self.assertEqual(self.redeem(ticket.data).status_code, 200)
        self.assertEqual(self.start().status_code, 403)
        resumed = self.start(code)
        self.assertEqual(resumed.status_code, 200, resumed.data)
        self.assertEqual(resumed.data["id"], new.pk)
        restored = self.client.get(self.base+f"attempt/{new.pk}/questions/{question.pk}/")
        self.assertEqual(restored.data["selected_options"], selected)
        self.assertEqual(self.client.post(self.base+f"attempt/{new.pk}/submit/", {}, format="json").status_code, 200)
        grade_accepted_attempt(new)
        self.assertEqual(self.send("assessment_roster", officer=42).data["rows"][0]["result"]["marks"], "1.00")
        self.assertIsNone(self.send("status").data["result"])
        self.assertEqual(Attempt.objects.filter(assessment=exam).count(), 2)
        self.assertEqual(self.request_reinstatement(new, row).status_code, 400)

    @override_settings(EXAM_INTEGRITY_INTERRUPTION_LIMIT=1)
    def test_supervised_recovery_preserves_original_integrity_audit_and_reenforces_limit(self):
        exam, code, original, row, question, selected = self.submitted(integrity=True)
        self.assertTrue(AuditEvent.objects.filter(resource_id=str(original.pk), event_type="integrity_auto_submitted").exists())
        result = self.request_reinstatement(original, row)
        self.assertEqual(result.status_code, 200, result.data)
        self.client = self.make_client()
        self.assertEqual(self.redeem(self.send("exam_only_enter", hall_code=code).data).status_code, 200)
        resumed = self.start(code)
        self.assertEqual(resumed.status_code, 200, resumed.data)
        response = self.client.post(self.base+f"attempt/{result.data['attempt']}/integrity/",
                                    {"signal": "page_hidden"}, format="json")
        self.assertTrue(response.data["automatically_submitted"])
        self.assertEqual(self.request_reinstatement(Attempt.objects.get(pk=result.data["attempt"]), row).status_code, 400)
        self.assertTrue(AuditEvent.objects.filter(resource_id=str(original.pk), event_type="integrity_auto_submitted").exists())

    def test_pending_grading_and_actual_expiry_are_not_reinstated(self):
        exam, code, original, row, question, selected = self.submitted(grade=False)
        self.assertEqual(self.request_reinstatement(original, row).status_code, 400)
        grade_accepted_attempt(original)
        Attempt.objects.filter(pk=original.pk).update(submitted_at=original.expires_at,
                                                      status=Attempt.Status.EXPIRED)
        self.assertEqual(self.request_reinstatement(original, row).status_code, 400)
        self.assertEqual(Attempt.objects.filter(assessment=exam).count(), 1)

    def test_unheld_paper_is_denied_even_after_early_submission(self):
        exam, code, original, row, question, selected = self.submitted()
        Assessment._base_manager.filter(pk=exam.pk).update(dic_results_held=False)
        self.assertEqual(self.request_reinstatement(original, row).status_code, 400)
        self.assertEqual(Attempt.objects.filter(assessment=exam).count(), 1)
