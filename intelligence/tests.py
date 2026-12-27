from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import User
from attempts.integrity import record_integrity_signal
from attempts.models import Answer, Attempt
from audit.models import AuditEvent
from candidates.models import Candidate
from questions.models import Topic
from results.models import Result
from results.services import mark_attempt, publish_result
from results.tests import ResultFixtureMixin
from tenants.models import InstitutionMembership
from .models import GradingAdjustment, IncidentEntry, IntegrityIncident, ResultRevision


class IntelligenceFixture(ResultFixtureMixin, APITestCase):
    def setUp(self):
        self.approver = User.objects.create_user("approver@example.test", "Safe-pass-8392")
        InstitutionMembership.objects.create(user=self.approver, institution=self.school, role="institution_admin")
        self.client.force_authenticate(self.admin)

    def url(self, path, institution=None):
        return f"/api/v1/intelligence/{path}?institution={institution or self.school.pk}"

    def exam(self, path=""):
        return self.url(f"assessments/{self.assessment.pk}/{path}")

    def sit(self, number, choice, *, status=Attempt.Status.SUBMITTED, mark=True):
        """One candidate answering the MCQ with option index `choice` (None = blank)."""
        candidate = self.candidate if number == 0 else Candidate.objects.create(
            institution=self.school, candidate_id=f"C-{number:03}", first_name=f"Learner{number:02}", last_name="Test")
        attempt = self.make_attempt(status, candidate=candidate, pass_mark=Decimal("1.00"))
        attempt.submitted_at = timezone.now(); attempt.save()
        self.add_question(attempt, self.mcq[0].question, self.mcq,
                          selection=None if choice is None else [self.mcq[choice]])
        if mark:
            mark_attempt(attempt.pk)
        return attempt

    def propose(self, **data):
        data.setdefault("question", self.mcq[0].question_id)
        data.setdefault("reason", "The published key was wrong.")
        return self.client.post(self.exam("adjustments/"), data, format="json")

    def decide(self, pk, action="approve", user=None, **data):
        self.client.force_authenticate(user or self.approver)
        response = self.client.post(self.exam(f"adjustments/{pk}/{action}/"), data, format="json")
        self.client.force_authenticate(self.admin)
        return response

    def score(self, attempt):
        return Result.objects.get(attempt=attempt).marks_obtained


class AnalyticsTests(IntelligenceFixture):
    def test_exam_question_and_distractor_analysis(self):
        # 4 correct, 7 choose option 2, 1 blank.
        for number, choice in enumerate([0] * 4 + [1] * 7 + [None]):
            self.sit(number, choice)
        data = self.client.get(self.exam()).data
        self.assertEqual(data["summary"]["participants"], 12)
        self.assertEqual(data["summary"]["pass_rate"], 33.3)
        question = data["questions"][0]
        self.assertEqual((question["responses"], question["unanswered"], question["correct_rate"]), (12, 1, 33.3))
        self.assertEqual([o["selected"] for o in question["options"]], [4, 7, 0])
        self.assertGreater(question["discrimination"], 0)
        self.assertIn("weak_distractor", question["flags"])
        self.assertIn("low_pass_rate", [i["code"] for i in data["insights"]])

    def test_small_samples_are_not_flagged(self):
        self.sit(0, 1)
        data = self.client.get(self.exam()).data
        self.assertEqual(data["questions"][0]["flags"], [])
        self.assertIsNone(data["questions"][0]["discrimination"])
        self.assertIn("small_sample", [i["code"] for i in data["insights"]])

    def test_only_latest_attempt_counts(self):
        first = self.sit(0, 1)
        second = Attempt.objects.create(
            institution=self.school, assessment=self.assessment, candidate=self.candidate, attempt_number=2,
            status=Attempt.Status.SUBMITTED, started_at=first.started_at, expires_at=first.expires_at,
            last_activity_at=timezone.now(), pass_mark_snapshot=Decimal("1.00"), submitted_at=timezone.now())
        self.add_question(second, self.mcq[0].question, self.mcq, selection=[self.mcq[0]])
        mark_attempt(second.pk)
        summary = self.client.get(self.exam()).data["summary"]
        self.assertEqual((summary["participants"], summary["average"]), (1, 100.0))

    def test_cohorts_learner_and_topic_gaps(self):
        topic = Topic.objects.create(institution=self.school, subject=self.subject, name="Fractions")
        question = self.mcq[0].question
        from django.db import connection
        with connection.cursor() as cursor:   # revisions are immutable through the ORM
            cursor.execute("UPDATE questions_question SET topic_id=%s WHERE id=%s", [topic.pk, question.pk])
        self.sit(0, 1)
        cohorts = self.client.get(self.url("cohorts/")).data
        self.assertEqual(cohorts["subjects"][0]["name"], "Maths")
        self.assertEqual(cohorts["gaps"]["topics"][0], {"name": "Fractions", "subject": "Maths", "responses": 1, "score": 0.0})
        learners = self.client.get(self.url("learners/")).data
        self.assertGreaterEqual(learners["count"], 1)
        learner = self.client.get(self.url(f"learners/{self.candidate.pk}/")).data
        self.assertEqual(learner["history"][0]["percentage"], 0.0)

    def test_tenant_and_role_isolation(self):
        self.sit(0, 0)
        self.client.force_authenticate(self.foreign)
        self.assertEqual(self.client.get(self.exam()).status_code, 404)
        other = self.school.pk
        self.assertEqual(self.client.get(self.url(f"learners/{self.candidate.pk}/", self.other_school.pk)).status_code, 404)
        self.assertEqual(self.client.get(self.url("cohorts/", other)).status_code, 404)
        self.client.force_authenticate(self.student)
        for path in ("assessments/", "cohorts/", "learners/"):
            self.assertIn(self.client.get(self.url(path)).status_code, (403, 404), path)
        self.client.force_authenticate(None)
        self.assertIn(self.client.get(self.exam()).status_code, (401, 403))

    def test_unassigned_teacher_sees_nothing(self):
        self.sit(0, 0)
        self.client.force_authenticate(self.teacher)
        self.assertEqual(self.client.get(self.url("assessments/")).data["count"], 0)
        self.assertEqual(self.client.get(self.exam()).status_code, 404)
        self.assertEqual(self.client.get(self.url("learners/")).data["count"], 0)
        self.assertEqual(self.client.get(self.url(f"learners/{self.candidate.pk}/")).status_code, 404)
        self.assertEqual(self.client.get(self.exam("integrity/")).status_code, 403)
        self.assertEqual(self.client.get(self.exam("grading/")).status_code, 403)

    def test_managed_workspace_hides_answer_key(self):
        self.sit(0, 0)
        type(self.school).objects.filter(pk=self.school.pk).update(workspace_mode="managed_exam")
        data = self.client.get(self.exam()).data
        self.assertEqual(data["questions"][0]["options"], [])
        self.assertFalse(data["permissions"]["answer_key"])
        self.assertEqual(self.propose(kind="full_marks").status_code, 403)


class RegradingTests(IntelligenceFixture):
    def test_two_people_are_required(self):
        attempt = self.sit(0, 1)
        pk = self.propose(kind="answer_key", option_ids=[self.mcq[1].pk]).data["id"]
        self.assertEqual(self.decide(pk, user=self.admin).status_code, 403)
        self.assertEqual(self.decide(pk, user=self.examiner).status_code, 403)
        self.assertEqual(self.score(attempt), 0)

    def test_key_correction_records_history_and_survives_remark_then_reverts(self):
        was_wrong, was_right, blank = self.sit(0, 1), self.sit(1, 0), self.sit(2, None)
        pk = self.propose(kind="answer_key", option_ids=[self.mcq[1].pk]).data["id"]
        preview = self.decide(pk, "preview").data
        self.assertEqual((preview["changed"], preview["now_passing"], preview["now_failing"]), (2, 1, 1))
        self.assertEqual(self.score(was_wrong), 0)
        self.assertFalse(ResultRevision.objects.exists())
        response = self.decide(pk)
        self.assertEqual((response.status_code, response.data["changed"]), (200, 2))
        self.assertEqual([self.score(a) for a in (was_wrong, was_right, blank)], [1, 0, 0])
        question = self.client.get(self.exam()).data["questions"][0]
        self.assertEqual([o["is_correct"] for o in question["options"]], [False, True, False])
        self.assertIn("corrected", question["flags"])
        detail = self.client.get(f"/api/v1/assessments/{self.assessment.pk}/submissions/{was_wrong.pk}/?institution={self.school.pk}")
        self.assertTrue(detail.data["questions"][0]["corrected_after_review"])
        mark_attempt(was_wrong.pk)
        self.assertEqual(self.score(was_wrong), 1)
        self.assertEqual(Answer.objects.get(attempt=was_wrong).selections.get().option_id, self.mcq[1].pk)
        self.assertEqual(self.decide(pk, "revert").status_code, 400)
        self.assertEqual(self.decide(pk, "revert", note="Original key was right.").status_code, 200)
        self.assertEqual([self.score(a) for a in (was_wrong, was_right)], [0, 1])
        self.assertEqual(ResultRevision.objects.count(), 4)
        self.assertTrue(AuditEvent.objects.filter(event_type="grading_adjustment_reverted").exists())

    def test_also_accept_full_marks_and_candidate_moderation(self):
        second, third, blank = self.sit(0, 1), self.sit(1, 2), self.sit(2, None)
        self.decide(self.propose(kind="also_accept", option_ids=[self.mcq[1].pk]).data["id"])
        self.assertEqual([self.score(a) for a in (second, third, blank)], [1, 0, 0])
        self.decide(self.propose(kind="full_marks").data["id"])
        self.assertEqual([self.score(a) for a in (second, third, blank)], [1, 1, 1])
        self.decide(self.propose(kind="candidate_marks", attempt=third.pk, marks="0.50").data["id"])
        self.assertEqual([self.score(a) for a in (second, third)], [1, Decimal("0.50")])

    def test_published_result_stays_published_and_provisional_stays_unpublished(self):
        published, waiting = self.sit(0, 1), self.sit(1, 1)
        publish_result(Result.objects.get(attempt=published).pk, actor=self.admin)
        self.decide(self.propose(kind="full_marks").data["id"])
        self.assertEqual(Result.objects.get(attempt=published).status, "published")
        self.assertEqual(Result.objects.get(attempt=waiting).status, "provisional")

    def test_rejected_while_anyone_is_still_writing(self):
        self.sit(0, 1)
        live = self.sit(1, 0, status=Attempt.Status.IN_PROGRESS, mark=False)
        pk = self.propose(kind="full_marks").data["id"]
        self.assertEqual(self.decide(pk).status_code, 400)
        self.assertEqual(GradingAdjustment.objects.get(pk=pk).status, "pending")
        self.assertEqual(Attempt.objects.get(pk=live.pk).status, "in_progress")

    def test_invalid_proposals(self):
        self.sit(0, 1)
        foreign_option = self.foreign_mcq[0].pk
        for data in ({"kind": "answer_key", "option_ids": [foreign_option]},
                     {"kind": "answer_key", "option_ids": [self.mcq[0].pk, self.mcq[1].pk]},
                     {"kind": "also_accept", "option_ids": []},
                     {"kind": "full_marks", "question": self.foreign_mcq[0].question_id},
                     {"kind": "candidate_marks", "attempt": 999999, "marks": "1"}):
            self.assertEqual(self.propose(**data).status_code, 400, data)

    def test_mark_missing_results(self):
        attempt = self.sit(0, 0, mark=False)
        self.assertEqual(self.client.get(self.exam("grading/")).data["unmarked_count"], 1)
        response = self.client.post(self.exam("grading/mark-missing/"), {}, format="json")
        self.assertEqual((response.data["marked"], response.data["remaining"]), (1, 0))
        self.assertEqual(self.score(attempt), 1)


class IntegrityTests(IntelligenceFixture):
    def test_monitor_and_auditable_incident(self):
        attempt = self.sit(0, 0, status=Attempt.Status.IN_PROGRESS, mark=False)
        Attempt.objects.filter(pk=attempt.pk).update(expires_at=timezone.now() + timedelta(hours=1))
        record_integrity_signal(self.student, attempt.pk, "page_hidden")
        monitor = self.client.get(self.exam("integrity/")).data
        self.assertEqual((monitor["rows"][0]["interruptions"], monitor["rows"][0]["level"]), (1, "low"))
        created = self.client.post(self.exam("integrity/"), {
            "attempt": attempt.pk, "category": "focus_loss", "summary": "Left the screen twice."}, format="json")
        self.assertEqual(created.status_code, 201)
        path = self.exam(f"integrity/incidents/{created.data['id']}/")
        self.assertEqual(self.client.post(path, {"note": "Spoke to invigilator.", "status": "resolved"}, format="json").status_code, 200)
        self.assertEqual(self.client.post(path, {"note": "Dismiss it", "status": "dismissed"}, format="json").status_code, 400)
        incident = IntegrityIncident.objects.get()
        self.assertEqual((incident.status, incident.entries.count()), ("resolved", 2))
        with self.assertRaises(ValidationError):
            IncidentEntry.objects.first().delete()
        with self.assertRaises(ValidationError):
            incident.delete()
        self.assertEqual(Attempt.objects.get(pk=attempt.pk).status, "in_progress")
        self.client.force_authenticate(self.foreign)
        self.assertEqual(self.client.post(path, {"note": "intrude"}, format="json").status_code, 404)


class AssignedTeacherTests(IntelligenceFixture):
    def test_teacher_sees_only_the_assigned_class_and_subject(self):
        from groups.models import Group
        from institutions.academic_models import AcademicSession, Enrolment, TeachingAssignment
        group = Group.objects.create(institution=self.school, name="JSS 1", code="J1")
        other = Group.objects.create(institution=self.school, name="JSS 2", code="J2")
        today = timezone.localdate()
        session = AcademicSession.objects.create(institution=self.school, name="2026", start_date=today - timedelta(days=90),
                                                 end_date=today + timedelta(days=90), status="active")
        membership = InstitutionMembership.objects.get(user=self.teacher, institution=self.school)
        TeachingAssignment.objects.create(institution=self.school, teacher=membership, subject=self.subject,
                                          group=group, session=session)
        Enrolment.objects.create(institution=self.school, candidate=self.candidate, group=group, session=session,
                                 start_date=today - timedelta(days=30))
        from django.db import connection
        with connection.cursor() as cursor:
            cursor.execute("UPDATE assessments_assessment SET group_id=%s WHERE id=%s", [group.pk, self.assessment.pk])
        self.sit(0, 0)
        self.sit(1, 0)          # not enrolled in the teacher's class
        self.client.force_authenticate(self.teacher)
        self.assertEqual(self.client.get(self.url("assessments/")).data["count"], 1)
        data = self.client.get(self.exam()).data
        self.assertEqual((data["summary"]["participants"], data["permissions"]["oversight"]), (2, False))
        self.assertEqual([row["id"] for row in self.client.get(self.url("learners/")).data["results"]], [self.candidate.pk])
        self.assertEqual(self.client.get(self.url(f"learners/{self.candidate.pk}/")).status_code, 200)
        self.assertEqual(self.propose(kind="full_marks").status_code, 403)
        with connection.cursor() as cursor:
            cursor.execute("UPDATE assessments_assessment SET group_id=%s WHERE id=%s", [other.pk, self.assessment.pk])
        self.assertEqual(self.client.get(self.exam()).status_code, 404)
