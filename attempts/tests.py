from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError as DjangoValidationError
from django.test import override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import User
from assessments.models import Assessment, AssessmentQuestion
from candidates.models import Candidate
from groups.models import Group, GroupMembership
from institutions.models import Institution
from questions.models import Question, QuestionOption
from results.models import Result
from subjects.models import Subject
from tenants.models import InstitutionMembership
from audit.models import AuditEvent
from .models import Answer, AnswerSelection, Attempt, AttemptQuestion, AttemptQuestionOption
from .services import start_attempt


def finish_fixture_exam(exam, status=None):
    """Publish only after isolated fixture preparation is complete."""
    target = status or getattr(exam, '_fixture_status', Assessment.Status.APPROVED)
    if target == Assessment.Status.DRAFT:
        return exam
    exam.status = Assessment.Status.REVIEW
    exam.save(update_fields=['status'])
    if target != Assessment.Status.REVIEW:
        exam.status = Assessment.Status.APPROVED
        exam.save(update_fields=['status'])
        if target != Assessment.Status.APPROVED:
            exam.status = target
            exam.save(update_fields=['status'])
    return exam


def save_prepared_fixture(exam, *, update_fields):
    # Reopen BEFORE participation, configure, and approve again. Never bypass locks.
    Assessment.objects.filter(pk=exam.pk).update(status=Assessment.Status.DRAFT)
    exam.status = Assessment.Status.DRAFT
    exam.save(update_fields=set(update_fields) | {'status'})
    return finish_fixture_exam(exam, Assessment.Status.APPROVED)


def grade_accepted_attempt(attempt):
    """Explicit worker phase for regression tests; HTTP acceptance stays separate."""
    from .grading_jobs import process_grading_job
    from .models import AttemptGradingJob
    job = AttemptGradingJob.objects.get(attempt=attempt)
    if job.state == AttemptGradingJob.State.PENDING and Result.objects.filter(attempt=attempt).exists():
        raise AssertionError("A new pending job unexpectedly already has a Result.")
    outcome, _ = process_grading_job(job.pk)
    if outcome not in ("complete", "ignored"):
        raise AssertionError("Synthetic grading did not complete.")


class CandidateAttemptAPITests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        now = timezone.now()
        cls.school = Institution.objects.create(name="Attempt Academy", timezone="Africa/Lagos")
        cls.other_school = Institution.objects.create(name="Other Attempt Academy")
        cls.subject = Subject.objects.create(institution=cls.school, name="Mathematics", code="MATH")
        cls.other_subject = Subject.objects.create(institution=cls.other_school, name="Mathematics", code="MATH")
        cls.group = Group.objects.create(institution=cls.school, name="Cohort", code="C1")
        cls.other_group = Group.objects.create(institution=cls.other_school, name="Other cohort", code="C1")
        cls.user = User.objects.create_user("candidate@example.test", "Safe-pass-8392")
        cls.other_user = User.objects.create_user("othercandidate@example.test", "Safe-pass-8392")
        cls.foreign_user = User.objects.create_user("foreigncandidate@example.test", "Safe-pass-8392")
        cls.staff = User.objects.create_user("examiner@example.test", "Safe-pass-8392")
        InstitutionMembership.objects.create(user=cls.user, institution=cls.school, role="student")
        InstitutionMembership.objects.create(user=cls.foreign_user, institution=cls.other_school, role="student")
        InstitutionMembership.objects.create(user=cls.staff, institution=cls.school, role="examiner")
        InstitutionMembership.objects.create(user=cls.staff, institution=cls.other_school, role="examiner")
        cls.candidate = Candidate.objects.create(
            institution=cls.school, user=cls.user, candidate_id="C-001", first_name="Ada", last_name="Learner",
        )
        cls.other_candidate = Candidate.objects.create(
            institution=cls.school, user=cls.other_user, candidate_id="C-002", first_name="Ben", last_name="Learner",
        )
        cls.foreign_candidate = Candidate.objects.create(
            institution=cls.other_school, user=cls.foreign_user, candidate_id="C-003", first_name="Cam", last_name="Learner",
        )
        GroupMembership.objects.create(candidate=cls.candidate, group=cls.group, is_active=True)
        GroupMembership.objects.create(candidate=cls.other_candidate, group=cls.group, is_active=True)
        GroupMembership.objects.create(candidate=cls.foreign_candidate, group=cls.other_group, is_active=True)
        cls.mcq = cls.make_question(cls, cls.school, cls.subject, Question.Type.MULTIPLE_CHOICE, "What is 2 + 2?", 1)
        cls.mcq_two = cls.make_question(cls, cls.school, cls.subject, Question.Type.MULTIPLE_CHOICE, "What is 3 + 3?", 1)
        cls.multi = cls.make_question(cls, cls.school, cls.subject, Question.Type.MULTIPLE_SELECT, "Select prime numbers", 1)
        cls.truefalse = cls.make_question(cls, cls.school, cls.subject, Question.Type.TRUE_FALSE, "The sky is blue", 1)
        cls.foreign_q = cls.make_question(cls, cls.other_school, cls.other_subject, Question.Type.MULTIPLE_CHOICE, "Foreign question", 1)
        cls.assessment = cls.make_assessment(cls, institution=cls.school, subject=cls.subject, group=cls.group, created_by=cls.staff)
        for position, question in enumerate((cls.mcq, cls.mcq_two, cls.multi, cls.truefalse), 1):
            AssessmentQuestion.objects.create(assessment=cls.assessment, question=question, order=position, marks=Decimal("1.00"))
        finish_fixture_exam(cls.assessment)
        cls.foreign_assessment = cls.make_assessment(cls, institution=cls.other_school, subject=cls.other_subject, group=cls.other_group, created_by=cls.staff)
        AssessmentQuestion.objects.create(assessment=cls.foreign_assessment, question=cls.foreign_q, order=1, marks=Decimal("1.00"))
        finish_fixture_exam(cls.foreign_assessment)

    @staticmethod
    def make_question(cls, institution, subject, question_type, text, correct_order):
        q = Question.objects.create(
            institution=institution, subject=subject, question_type=question_type, text=text,
            created_by=cls.staff, status=Question.Status.DRAFT,
        )
        count = 2 if question_type == Question.Type.TRUE_FALSE else 3
        for index in range(1, count + 1):
            QuestionOption.objects.create(
                question=q, text=f"{text} option {index}", order=index,
                is_correct=index == correct_order or (question_type == Question.Type.MULTIPLE_SELECT and index == 3),
            )
        q.status = Question.Status.APPROVED
        q.save(update_fields=['status'])
        return q

    @staticmethod
    def make_assessment(cls, institution, subject, group, created_by, **kwargs):
        values = dict(
            institution=institution, title="Term assessment", assessment_type=Assessment.Type.TERM_EXAM,
            subject=subject, group=group, duration_minutes=30, attempt_limit=1,
            candidate_access=Assessment.CandidateAccess.ASSIGNED_GROUP,
            status=Assessment.Status.APPROVED, created_by=created_by,
            start_at=timezone.now() - timedelta(hours=1), end_at=timezone.now() + timedelta(hours=2),
        )
        values.update(kwargs)
        target = values.pop('status')
        exam = Assessment.objects.create(**values)
        exam._fixture_status = target
        return exam

    def setUp(self):
        self.client.force_authenticate(self.user)
        self.base = "/api/v1/attempts/"

    def start(self, assessment=None, **extra):
        data = {"assessment": (assessment or self.assessment).pk, **extra}
        return self.client.post(f"{self.base}start/", data, format="json")

    def begin(self, assessment=None):
        response = self.start(assessment)
        self.assertIn(response.status_code, (200, 201), response.data)
        return Attempt.objects.get(pk=response.data["id"])

    def question_url(self, attempt, question=None, suffix=""):
        return f"{self.base}{attempt.pk}/questions/{(question or self.mcq).pk}/{suffix}"

    def integrity_url(self, attempt):
        return f"{self.base}{attempt.pk}/integrity/"

    def integrity_signal(self, attempt, signal, **extra):
        return self.client.post(self.integrity_url(attempt), {"signal": signal, **extra}, format="json")

    def answer(self, attempt, question, option_ids):
        return self.client.put(self.question_url(attempt, question, "answer/"), {"selected_options": option_ids}, format="json")

    def test_start_validation_loads_assessment_question_links_in_one_query(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from .services import _validate_assessment_for_candidate

        with CaptureQueriesContext(connection) as queries:
            rows = _validate_assessment_for_candidate(
                self.assessment, self.candidate, timezone.now(),
            )
        link_queries = [
            query["sql"] for query in queries.captured_queries
            if 'FROM "assessments_assessmentquestion"' in query["sql"]
        ]
        self.assertEqual(len(link_queries), 1, link_queries)
        self.assertEqual(len(rows), 4)
        self.assertTrue(all("assessment_id" not in row.get_deferred_fields() for row in rows))

    def test_snapshot_creation_batches_question_inserts(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        if not connection.features.can_return_rows_from_bulk_insert:
            self.skipTest("Backend does not return bulk insert primary keys")
        with CaptureQueriesContext(connection) as queries:
            attempt = self.begin()
        inserts = [q["sql"] for q in queries.captured_queries
                   if 'INSERT INTO "attempts_attemptquestion"' in q["sql"]]
        self.assertEqual(len(inserts), 1)
        self.assertEqual(attempt.attempt_questions.count(), 4)
        for row in attempt.attempt_questions.all():
            self.assertEqual(
                set(row.ordered_options.values_list("option_id", flat=True)),
                set(row.question.options.values_list("pk", flat=True)),
            )

    def test_eligible_candidate_starts(self):
        response = self.start()
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["status"], "in_progress")

    def test_attempt_is_owned_by_linked_candidate(self):
        attempt = self.begin()
        self.assertEqual(attempt.candidate_id, self.candidate.pk)

    def test_inactive_candidate_cannot_start(self):
        self.candidate.status = Candidate.Status.INACTIVE
        self.candidate.save(update_fields=("status",))
        self.assertEqual(self.start().status_code, 403)

    def test_account_without_candidate_profile_cannot_start(self):
        self.client.force_authenticate(self.staff)
        self.assertEqual(self.start().status_code, 403)

    def test_candidate_must_be_active_group_member(self):
        GroupMembership.objects.filter(candidate=self.candidate).update(is_active=False)
        self.assertEqual(self.start().status_code, 403)

    def test_future_dated_group_membership_is_ineligible(self):
        GroupMembership.objects.filter(candidate=self.candidate).update(start_date=timezone.localdate() + timedelta(days=1))
        self.assertEqual(self.start().status_code, 403)

    def test_expired_group_membership_is_ineligible(self):
        GroupMembership.objects.filter(candidate=self.candidate).update(end_date=timezone.localdate() - timedelta(days=1))
        self.assertEqual(self.start().status_code, 403)

    def test_wrong_tenant_assessment_is_hidden(self):
        self.assertEqual(self.start(self.foreign_assessment).status_code, 404)

    def test_draft_assessment_cannot_start(self):
        a = self.make_assessment(self, self.school, self.subject, self.group, self.staff, status=Assessment.Status.DRAFT)
        AssessmentQuestion.objects.create(assessment=a, question=self.mcq, order=1, marks=1)
        finish_fixture_exam(a)
        self.assertEqual(self.start(a).status_code, 403)

    def test_review_assessment_cannot_start(self):
        a = self.make_assessment(self, self.school, self.subject, self.group, self.staff, status=Assessment.Status.REVIEW)
        AssessmentQuestion.objects.create(assessment=a, question=self.mcq, order=1, marks=1)
        finish_fixture_exam(a)
        self.assertEqual(self.start(a).status_code, 403)

    def test_archived_assessment_cannot_start(self):
        a = self.make_assessment(self, self.school, self.subject, self.group, self.staff, status=Assessment.Status.ARCHIVED)
        AssessmentQuestion.objects.create(assessment=a, question=self.mcq, order=1, marks=1)
        finish_fixture_exam(a)
        self.assertEqual(self.start(a).status_code, 403)

    def test_approved_assessment_can_start(self):
        a = self.make_assessment(self, self.school, self.subject, self.group, self.staff, status=Assessment.Status.APPROVED)
        AssessmentQuestion.objects.create(assessment=a, question=self.mcq, order=1, marks=1)
        finish_fixture_exam(a)
        self.assertEqual(self.start(a).status_code, 201)

    def test_start_before_start_at_rejected(self):
        self.assessment.start_at = timezone.now() + timedelta(hours=1)
        save_prepared_fixture(self.assessment, update_fields=("start_at",))
        self.assertEqual(self.start().status_code, 403)

    def test_start_after_end_at_rejected(self):
        self.assessment.end_at = timezone.now() - timedelta(seconds=1)
        save_prepared_fixture(self.assessment, update_fields=("end_at",))
        self.assertEqual(self.start().status_code, 403)

    def test_assessment_without_questions_cannot_start(self):
        a = self.make_assessment(self, self.school, self.subject, self.group, self.staff)
        with self.assertRaises(DjangoValidationError):
            finish_fixture_exam(a)
        self.assertEqual(self.start(a).status_code, 403)

    def test_invalid_duration_assessment_cannot_start(self):
        a = self.make_assessment(self, self.school, self.subject, self.group, self.staff, duration_minutes=0)
        AssessmentQuestion.objects.create(assessment=a, question=self.mcq, order=1, marks=1)
        with self.assertRaises(DjangoValidationError):
            finish_fixture_exam(a)
        self.assertEqual(self.start(a).status_code, 403)

    def test_specific_candidate_access_is_not_enabled(self):
        self.assessment.candidate_access = Assessment.CandidateAccess.SPECIFIC_CANDIDATES
        save_prepared_fixture(self.assessment, update_fields=("candidate_access",))
        self.assertEqual(self.start().status_code, 403)

    def test_access_code_mode_is_not_enabled(self):
        self.assessment.candidate_access = Assessment.CandidateAccess.ACCESS_CODE
        with self.assertRaises(DjangoValidationError):
            self.assessment.save(update_fields=("candidate_access",))

    def test_attempt_number_starts_at_one(self):
        self.assertEqual(self.begin().attempt_number, 1)

    def test_attempt_number_increments_for_same_candidate_and_assessment(self):
        self.assessment.attempt_limit = 2
        save_prepared_fixture(self.assessment, update_fields=("attempt_limit",))
        first = self.begin()
        first.status = Attempt.Status.SUBMITTED
        first.submitted_at = timezone.now()
        first.save(update_fields=("status", "submitted_at"))
        second = self.begin()
        self.assertEqual(second.attempt_number, 2)

    def test_different_candidate_starts_at_attempt_one(self):
        self.client.force_authenticate(self.other_user)
        response = self.start()
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["id"], Attempt.objects.get(candidate=self.other_candidate).pk)
        self.assertEqual(Attempt.objects.get(candidate=self.other_candidate).attempt_number, 1)

    def test_attempt_limit_one_blocks_second_started_attempt(self):
        first = self.begin()
        first.status = Attempt.Status.SUBMITTED
        first.save(update_fields=("status",))
        self.assertEqual(self.start().status_code, 403)

    def test_attempt_limit_two_allows_second_attempt(self):
        self.assessment.attempt_limit = 2
        save_prepared_fixture(self.assessment, update_fields=("attempt_limit",))
        first = self.begin()
        first.status = Attempt.Status.SUBMITTED
        first.save(update_fields=("status",))
        self.assertEqual(self.start().status_code, 201)

    def test_duplicate_start_returns_existing_attempt(self):
        first = self.start()
        second = self.start()
        self.assertEqual(first.data["id"], second.data["id"])
        self.assertEqual(Attempt.objects.filter(candidate=self.candidate, assessment=self.assessment).count(), 1)

    def test_active_attempt_is_resumed_when_resume_allowed(self):
        attempt = self.begin()
        response = self.start()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["id"], attempt.pk)

    def test_active_attempt_not_resumed_when_resume_disabled(self):
        self.assessment.resume_allowed = False
        save_prepared_fixture(self.assessment, update_fields=("resume_allowed",))
        self.begin()
        self.assertEqual(self.start().status_code, 409)

    def test_client_cannot_choose_candidate_or_attempt_number(self):
        response = self.start(candidate=self.candidate.pk, attempt_number=77)
        self.assertEqual(response.status_code, 400)

    def test_client_cannot_supply_expiry_or_started_time(self):
        response = self.start(expires_at="2099-01-01T00:00:00Z", started_at="2099-01-01T00:00:00Z")
        self.assertEqual(response.status_code, 400)

    def test_expiry_uses_server_start_plus_duration(self):
        now = timezone.now()
        attempt, _ = start_attempt(self.user, self.assessment.pk, now=now)
        self.assertEqual(attempt.started_at, now)
        self.assertEqual(attempt.expires_at, now + timedelta(minutes=self.assessment.duration_minutes))

    def test_start_response_contains_required_safe_fields(self):
        data = self.start().data
        self.assertTrue({"id", "assessment_title", "assessment_type", "duration_minutes", "started_at", "expires_at", "status", "total_questions"}.issubset(data))

    def test_attempt_questions_are_created_from_assessment_set(self):
        attempt = self.begin()
        self.assertEqual(set(attempt.attempt_questions.values_list("question_id", flat=True)), {self.mcq.pk, self.mcq_two.pk, self.multi.pk, self.truefalse.pk})

    def test_attempt_question_order_matches_configured_order_without_randomization(self):
        attempt = self.begin()
        self.assertEqual(list(attempt.attempt_questions.values_list("question_id", flat=True)), [self.mcq.pk, self.mcq_two.pk, self.multi.pk, self.truefalse.pk])

    def test_random_question_order_is_stored(self):
        self.assessment.randomize_questions = True
        save_prepared_fixture(self.assessment, update_fields=("randomize_questions",))
        attempt = self.begin()
        self.assertEqual(attempt.attempt_questions.count(), 4)
        self.assertEqual(list(attempt.attempt_questions.values_list("order", flat=True)), [1, 2, 3, 4])

    def test_random_question_order_is_stable_after_refresh(self):
        self.assessment.randomize_questions = True
        save_prepared_fixture(self.assessment, update_fields=("randomize_questions",))
        attempt = self.begin()
        first = list(attempt.attempt_questions.values_list("question_id", flat=True))
        self.client.get(f"{self.base}{attempt.pk}/questions/")
        self.assertEqual(first, list(attempt.attempt_questions.values_list("question_id", flat=True)))

    def test_random_option_order_is_stored(self):
        self.assessment.randomize_options = True
        save_prepared_fixture(self.assessment, update_fields=("randomize_options",))
        attempt = self.begin()
        row = attempt.attempt_questions.get(question=self.mcq)
        self.assertEqual(list(row.ordered_options.values_list("order", flat=True)), [1, 2, 3])

    def test_random_option_order_is_stable_after_refresh(self):
        self.assessment.randomize_options = True
        save_prepared_fixture(self.assessment, update_fields=("randomize_options",))
        attempt = self.begin()
        path = self.question_url(attempt)
        first = self.client.get(path).data["options"]
        second = self.client.get(path).data["options"]
        self.assertEqual(first, second)

    def test_only_assessment_selected_questions_are_delivered(self):
        attempt = self.begin()
        delivered = self.client.get(f"{self.base}{attempt.pk}/questions/").data
        self.assertEqual(len(delivered), 4)
        self.assertNotIn(self.foreign_q.pk, [row["id"] for row in delivered])

    def test_candidate_cannot_access_other_candidate_attempt(self):
        attempt = self.begin()
        self.client.force_authenticate(self.other_user)
        self.assertEqual(self.client.get(f"{self.base}{attempt.pk}/").status_code, 404)

    def test_candidate_cannot_modify_other_candidate_answer(self):
        attempt = self.begin()
        self.client.force_authenticate(self.other_user)
        self.assertEqual(self.answer(attempt, self.mcq, [self.mcq.options.first().pk]).status_code, 404)

    def test_candidate_cannot_submit_other_candidate_attempt(self):
        attempt = self.begin()
        self.client.force_authenticate(self.other_user)
        self.assertEqual(self.client.post(f"{self.base}{attempt.pk}/submit/", {}, format="json").status_code, 404)

    def test_candidate_cannot_access_other_institution_attempt(self):
        self.client.force_authenticate(self.foreign_user)
        response = self.start(self.foreign_assessment)
        self.assertEqual(response.status_code, 201)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get(f"{self.base}{response.data['id']}/").status_code, 404)

    def test_candidate_cannot_access_foreign_institution_question_data(self):
        attempt = self.begin()
        self.assertEqual(self.client.get(self.question_url(attempt, self.foreign_q)).status_code, 404)

    def test_mcq_accepts_one_option(self):
        attempt = self.begin()
        response = self.answer(attempt, self.mcq, [self.mcq.options.first().pk])
        self.assertEqual(response.status_code, 200, response.data)

    def test_mcq_rejects_multiple_options(self):
        attempt = self.begin()
        ids = list(self.mcq.options.values_list("pk", flat=True)[:2])
        self.assertEqual(self.answer(attempt, self.mcq, ids).status_code, 400)

    def test_true_false_accepts_one_option(self):
        attempt = self.begin()
        option_id = self.truefalse.options.first().pk
        self.assertEqual(self.answer(attempt, self.truefalse, [option_id]).status_code, 200)

    def test_multiple_select_accepts_multiple_options(self):
        attempt = self.begin()
        ids = list(self.multi.options.values_list("pk", flat=True)[:2])
        self.assertEqual(self.answer(attempt, self.multi, ids).status_code, 200)

    def test_multiple_select_can_be_cleared_to_unanswered(self):
        attempt = self.begin()
        ids = list(self.multi.options.values_list("pk", flat=True)[:2])
        self.answer(attempt, self.multi, ids)
        response = self.answer(attempt, self.multi, [])
        self.assertEqual(response.data["answered"], False)
        self.assertFalse(Answer.objects.filter(attempt=attempt, question=self.multi).exists())

    def test_invalid_option_id_rejected(self):
        attempt = self.begin()
        self.assertEqual(self.answer(attempt, self.mcq, [99999999]).status_code, 400)

    def test_option_from_another_question_rejected(self):
        attempt = self.begin()
        other_option = self.mcq_two.options.first().pk
        self.assertEqual(self.answer(attempt, self.mcq, [other_option]).status_code, 400)

    def test_answer_rejects_option_missing_from_attempt_snapshot_without_overwriting(self):
        attempt = self.begin()
        first, second = list(self.mcq.options.values_list("pk", flat=True)[:2])
        self.assertEqual(self.answer(attempt, self.mcq, [first]).status_code, 200)
        AttemptQuestionOption.objects.filter(
            attempt_question__attempt=attempt, attempt_question__question=self.mcq,
            option_id=second,
        ).delete()
        self.assertEqual(self.answer(attempt, self.mcq, [second]).status_code, 400)
        self.assertEqual(list(AnswerSelection.objects.filter(
            answer__attempt=attempt, answer__question=self.mcq,
        ).values_list("option_id", flat=True)), [first])

    def test_answer_is_updated_idempotently(self):
        attempt = self.begin()
        first, second = list(self.mcq.options.values_list("pk", flat=True)[:2])
        self.answer(attempt, self.mcq, [first])
        self.answer(attempt, self.mcq, [second])
        self.assertEqual(Answer.objects.filter(attempt=attempt, question=self.mcq).count(), 1)
        self.assertEqual(list(AnswerSelection.objects.filter(answer__attempt=attempt).values_list("option_id", flat=True)), [second])

    def test_answer_save_updates_last_activity(self):
        attempt = self.begin()
        old = attempt.last_activity_at
        self.answer(attempt, self.mcq, [self.mcq.options.first().pk])
        attempt.refresh_from_db()
        self.assertGreaterEqual(attempt.last_activity_at, old)

    def test_client_cannot_set_answer_timestamp(self):
        attempt = self.begin()
        response = self.client.put(self.question_url(attempt, self.mcq, "answer/"), {"selected_options": [self.mcq.options.first().pk], "answered_at": "2099-01-01T00:00:00Z"}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_navigation_projection_preserves_order_review_and_cleared_answers(self):
        attempt = self.begin()
        self.answer(attempt, self.multi, list(self.multi.options.values_list("pk", flat=True)[:2]))
        self.answer(attempt, self.mcq, [self.mcq.options.first().pk])
        self.answer(attempt, self.mcq, [])
        self.assertEqual(self.client.patch(
            self.question_url(attempt, self.multi, "review/"),
            {"marked_for_review": True}, format="json",
        ).status_code, 200)
        response = self.client.get(f"{self.base}{attempt.pk}/questions/")
        self.assertEqual(response.status_code, 200)
        expected = [
            {"id": row.question_id, "order": row.order,
             "answered": row.question_id == self.multi.pk,
             "marked_for_review": row.question_id == self.multi.pk}
            for row in attempt.attempt_questions.order_by("order")
        ]
        self.assertEqual(response.data, expected)

    def test_navigation_reports_answered_and_unanswered(self):
        attempt = self.begin()
        self.answer(attempt, self.mcq, [self.mcq.options.first().pk])
        rows = self.client.get(f"{self.base}{attempt.pk}/questions/").data
        states = {row["id"]: row["answered"] for row in rows}
        self.assertTrue(states[self.mcq.pk])
        self.assertFalse(states[self.mcq_two.pk])

    def test_mark_for_review_and_unmark(self):
        attempt = self.begin()
        url = self.question_url(attempt, self.mcq, "review/")
        self.assertTrue(self.client.patch(url, {"marked_for_review": True}, format="json").data["marked_for_review"])
        self.assertFalse(self.client.patch(url, {"marked_for_review": False}, format="json").data["marked_for_review"])

    def test_review_flag_updates_navigator_state(self):
        attempt = self.begin()
        self.client.patch(self.question_url(attempt, self.mcq, "review/"), {"marked_for_review": True}, format="json")
        rows = self.client.get(f"{self.base}{attempt.pk}/questions/").data
        row = next(value for value in rows if value["id"] == self.mcq.pk)
        self.assertTrue(row["marked_for_review"])

    def test_attempt_summary_has_counts_and_remaining_time(self):
        attempt = self.begin()
        self.answer(attempt, self.mcq, [self.mcq.options.first().pk])
        data = self.client.get(f"{self.base}{attempt.pk}/").data
        self.assertEqual(data["total_questions"], 4)
        self.assertEqual(data["answered_count"], 1)
        self.assertEqual(data["unanswered_count"], 3)
        self.assertGreater(data["remaining_seconds"], 0)

    def test_unexpired_attempt_check_does_not_open_database_savepoint(self):
        from .services import expire_attempt

        attempt = self.begin()
        with self.assertNumQueries(0):
            self.assertFalse(expire_attempt(attempt, attempt.started_at))

    def test_expired_attempt_becomes_expired_on_access(self):
        attempt = self.begin()
        option = self.mcq.options.first()
        self.assertEqual(self.answer(attempt, self.mcq, [option.pk]).status_code, 200)
        Attempt.objects.filter(pk=attempt.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        response = self.client.get(f"{self.base}{attempt.pk}/")
        self.assertEqual(response.data["status"], "expired")
        attempt.refresh_from_db()
        self.assertIsNotNone(attempt.submitted_at)
        self.assertGreaterEqual(attempt.submitted_at, attempt.expires_at)
        self.assertEqual(list(AnswerSelection.objects.filter(answer__attempt=attempt).values_list("option_id", flat=True)), [option.pk])
        grade_accepted_attempt(attempt)
        result = Result.objects.get(attempt=attempt)
        self.assertIsNotNone(result.marked_at)
        self.assertEqual(result.status, Result.Status.PROVISIONAL)

    def test_expiry_finalization_is_idempotent_on_repeated_access(self):
        attempt = self.begin()
        Attempt.objects.filter(pk=attempt.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.client.get(f"{self.base}{attempt.pk}/")
        self.client.get(f"{self.base}{attempt.pk}/")
        grade_accepted_attempt(attempt)
        self.assertEqual(Result.objects.filter(attempt=attempt).count(), 1)
        self.assertEqual(AuditEvent.objects.filter(resource_id=str(attempt.pk), event_type=AuditEvent.Type.ATTEMPT_EXPIRED).count(), 1)
        result = Result.objects.get(attempt=attempt)
        self.assertEqual(AuditEvent.objects.filter(resource_id=str(result.pk), event_type=AuditEvent.Type.RESULT_MARKED).count(), 1)

    def test_expired_attempt_rejects_answer_save(self):
        attempt = self.begin()
        Attempt.objects.filter(pk=attempt.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.answer(attempt, self.mcq, [self.mcq.options.first().pk]).status_code, 409)
        grade_accepted_attempt(attempt)
        self.assertTrue(Result.objects.filter(attempt=attempt, marked_at__isnull=False).exists())

    def test_expired_attempt_cannot_be_submitted_as_normal(self):
        attempt = self.begin()
        Attempt.objects.filter(pk=attempt.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.client.post(f"{self.base}{attempt.pk}/submit/", {}, format="json").status_code, 409)
        grade_accepted_attempt(attempt)
        self.assertTrue(Result.objects.filter(attempt=attempt).exists())

    def test_expired_attempt_consumes_attempt_limit(self):
        attempt = self.begin()
        Attempt.objects.filter(pk=attempt.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.client.get(f"{self.base}{attempt.pk}/")
        self.assertEqual(self.start().status_code, 403)

    def test_expired_attempt_not_resumed(self):
        attempt = self.begin()
        Attempt.objects.filter(pk=attempt.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.start().status_code, 403)

    def test_submit_sets_server_timestamp_and_status(self):
        attempt = self.begin()
        response = self.client.post(f"{self.base}{attempt.pk}/submit/", {}, format="json")
        self.assertEqual(response.data["status"], "submitted")
        self.assertIsNotNone(response.data["submitted_at"])
        grade_accepted_attempt(attempt)
        result = Result.objects.get(attempt=attempt)
        self.assertIsNotNone(result.marked_at)
        self.assertEqual(result.status, Result.Status.PROVISIONAL)

    def test_manual_submission_preserves_answers_and_marks_automatically(self):
        attempt = self.begin()
        option = self.mcq.options.first()
        self.assertEqual(self.answer(attempt, self.mcq, [option.pk]).status_code, 200)
        response = self.client.post(f"{self.base}{attempt.pk}/submit/", {}, format="json")
        self.assertEqual(response.status_code, 200)
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, Attempt.Status.SUBMITTED)
        self.assertEqual(list(AnswerSelection.objects.filter(answer__attempt=attempt).values_list("option_id", flat=True)), [option.pk])
        grade_accepted_attempt(attempt)
        self.assertTrue(Result.objects.filter(attempt=attempt, marked_at__isnull=False).exists())

    def test_submission_uses_immediate_release_only_when_assessment_allows_it(self):
        self.assessment.result_visibility = Assessment.ResultVisibility.AFTER_SUBMISSION
        self.assessment.result_release_mode = Assessment.ResultReleaseMode.IMMEDIATE
        save_prepared_fixture(self.assessment, update_fields=("result_visibility", "result_release_mode"))
        attempt = self.begin()
        self.client.post(f"{self.base}{attempt.pk}/submit/", {}, format="json")
        grade_accepted_attempt(attempt)
        result = Result.objects.get(attempt=attempt)
        self.assertEqual(result.status, Result.Status.PUBLISHED)
        self.assertIsNotNone(result.published_at)

    def test_submission_does_not_bypass_manual_hidden_or_scheduled_release(self):
        policies = (
            (Assessment.ResultVisibility.AFTER_SUBMISSION, Assessment.ResultReleaseMode.APPROVAL_REQUIRED),
            (Assessment.ResultVisibility.AFTER_SUBMISSION, Assessment.ResultReleaseMode.MANUAL_RELEASE),
            (Assessment.ResultVisibility.HIDDEN, Assessment.ResultReleaseMode.IMMEDIATE),
            (Assessment.ResultVisibility.SCHEDULED_RELEASE, Assessment.ResultReleaseMode.IMMEDIATE),
        )
        for attempt_limit, (visibility, release_mode) in enumerate(policies, start=1):
            with self.subTest(visibility=visibility, release_mode=release_mode):
                self.assessment = self.make_assessment(self, self.school, self.subject, self.group, self.staff,
                    result_visibility=visibility, result_release_mode=release_mode)
                AssessmentQuestion.objects.create(assessment=self.assessment, question=self.mcq, order=1, marks=1)
                finish_fixture_exam(self.assessment)
                attempt = self.begin()
                self.client.post(f"{self.base}{attempt.pk}/submit/", {}, format="json")
                grade_accepted_attempt(attempt)
                self.assertEqual(Result.objects.get(attempt=attempt).status, Result.Status.PROVISIONAL)

    def test_repeated_manual_submission_returns_terminal_state_idempotently(self):
        attempt = self.begin()
        self.client.post(f"{self.base}{attempt.pk}/submit/", {}, format="json")
        retry = self.client.post(f"{self.base}{attempt.pk}/submit/", {}, format="json")
        self.assertEqual(retry.status_code, 200)
        self.assertEqual(retry.data["status"], Attempt.Status.SUBMITTED)
        grade_accepted_attempt(attempt)
        self.assertEqual(Result.objects.filter(attempt=attempt).count(), 1)
        self.assertEqual(AuditEvent.objects.filter(resource_id=str(attempt.pk), event_type=AuditEvent.Type.ATTEMPT_SUBMITTED).count(), 1)

    def test_submission_locks_answer_changes(self):
        attempt = self.begin()
        self.client.post(f"{self.base}{attempt.pk}/submit/", {}, format="json")
        self.assertEqual(self.answer(attempt, self.mcq, [self.mcq.options.first().pk]).status_code, 409)

    def test_submission_locks_review_flags(self):
        attempt = self.begin()
        self.client.post(f"{self.base}{attempt.pk}/submit/", {}, format="json")
        self.assertEqual(self.client.patch(self.question_url(attempt, self.mcq, "review/"), {"marked_for_review": True}, format="json").status_code, 409)

    def test_submission_does_not_return_score_or_result(self):
        attempt = self.begin()
        response = self.client.post(f"{self.base}{attempt.pk}/submit/", {}, format="json")
        self.assertFalse({"score", "grade", "percentage", "result", "passed"}.intersection(response.data))
        grade_accepted_attempt(attempt)
        self.assertTrue(Result.objects.filter(attempt=attempt, marked_at__isnull=False).exists())

    def test_staff_can_list_attempts_for_their_tenant(self):
        attempt = self.begin()
        self.client.force_authenticate(self.staff)
        response = self.client.get(self.base)
        self.assertEqual(response.status_code, 200)
        self.assertIn(attempt.pk, [row["id"] for row in response.data])

    def test_staff_cannot_list_attempts_for_other_tenant(self):
        self.client.force_authenticate(self.foreign_user)
        self.assertEqual(self.start(self.foreign_assessment).status_code, 201)
        InstitutionMembership.objects.filter(user=self.staff, institution=self.other_school).update(is_active=False)
        self.client.force_authenticate(self.staff)
        response = self.client.get(self.base)
        self.assertNotIn(self.foreign_assessment.pk, [row.get("assessment_id") for row in response.data])

    def test_staff_attempt_serializer_does_not_include_answer_selections(self):
        attempt = self.begin()
        self.client.force_authenticate(self.staff)
        row = next(item for item in self.client.get(self.base).data if item["id"] == attempt.pk)
        self.assertNotIn("answers", row)
        self.assertNotIn("selected_options", row)

    def test_candidate_list_contains_only_own_attempts(self):
        first = self.begin()
        self.client.force_authenticate(self.other_user)
        other = self.start().data
        self.client.force_authenticate(self.user)
        ids = [item["id"] for item in self.client.get(self.base).data]
        self.assertEqual(ids, [first.pk])
        self.assertNotIn(other["id"], ids)

    def test_candidate_response_contains_no_correctness_or_question_metadata(self):
        attempt = self.begin()
        response = self.client.get(self.question_url(attempt))
        self.assertEqual(response.status_code, 200)
        forbidden = {"is_correct", "explanation", "status", "difficulty", "created_by", "reviewed_by", "source", "learning_objective", "institution", "score", "grade", "percentage", "answer_key", "marks", "marks_available"}
        self.assertFalse(forbidden.intersection(response.data))
        self.assertFalse(forbidden.intersection(response.data["question"]))
        self.assertEqual(response.data["question"]["question_type"], Question.Type.MULTIPLE_CHOICE)
        self.assertTrue(all(not forbidden.intersection(option) for option in response.data["options"]))

    def test_postgresql_first_answer_and_activity_are_one_atomic_write(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        if connection.vendor != "postgresql":
            self.skipTest("PostgreSQL dependent answer write")
        attempt = self.begin()
        selected = list(self.multi.options.order_by("pk").values_list("pk", flat=True)[:2])
        before = attempt.last_activity_at
        with CaptureQueriesContext(connection) as captured:
            response = self.answer(attempt, self.multi, selected)
        self.assertEqual(response.status_code, 200, response.data)
        writes = [row["sql"] for row in captured if "WITH saved_answer AS" in row["sql"]]
        self.assertEqual(len(writes), 1)
        self.assertIn("saved_choices AS", writes[0])
        answer = Answer.objects.get(attempt=attempt, question=self.multi)
        self.assertEqual(list(answer.selections.order_by("option_id").values_list("option_id", flat=True)), selected)
        attempt.refresh_from_db()
        self.assertGreaterEqual(attempt.last_activity_at, before)
        self.assertEqual(attempt.last_activity_at, answer.answered_at)
        # A subsequent legitimate edit still uses the original replace path.
        self.assertEqual(self.answer(attempt, self.multi, selected[1:]).status_code, 200)
        self.assertEqual(list(answer.selections.values_list("option_id", flat=True)), selected[1:])
        self.assertEqual(self.answer(attempt, self.multi, []).status_code, 200)
        self.assertFalse(Answer.objects.filter(pk=answer.pk).exists())

    def test_postgresql_first_answer_write_rolls_back_on_foreign_key_failure(self):
        from django.db import connection, IntegrityError, transaction
        from django.db.models import Max
        from .views import _insert_first_answer
        if connection.vendor != "postgresql":
            self.skipTest("PostgreSQL dependent answer write")
        attempt = self.begin()
        before = attempt.last_activity_at
        absent_option = QuestionOption.objects.aggregate(max_id=Max("pk"))["max_id"] + 100
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                locked = Attempt.objects.select_for_update().get(pk=attempt.pk)
                _insert_first_answer(locked, self.mcq.pk, [absent_option], timezone.now())
                # Django's deferred PostgreSQL foreign keys are checked at the
                # transaction boundary. Force that check inside this savepoint.
                connection.check_constraints()
        self.assertFalse(Answer.objects.filter(attempt=attempt, question=self.mcq).exists())
        attempt.refresh_from_db()
        self.assertEqual(attempt.last_activity_at, before)

    def test_postgresql_question_projection_preserves_exact_candidate_contract(self):
        from django.db import connection
        from .serializers import CandidateExamQuestionSerializer
        from .views import _candidate_question_projection
        if connection.vendor != "postgresql":
            self.skipTest("PostgreSQL array projection")
        attempt = self.begin()
        chosen = self.multi.options.order_by("pk").values_list("pk", flat=True)[:2]
        self.assertEqual(self.answer(attempt, self.multi, list(chosen)).status_code, 200)
        row = AttemptQuestion.objects.get(attempt=attempt, question=self.multi)
        row.marked_for_review = True
        row.save(update_fields=("marked_for_review",))
        expected = CandidateExamQuestionSerializer(row).data
        with self.assertNumQueries(1):
            actual = _candidate_question_projection(attempt, self.multi.pk)
        self.assertEqual(actual, expected)
        response = self.client.get(self.question_url(attempt, self.multi))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, expected)
        self.assertEqual(actual["selected_options"], list(chosen))
        self.assertTrue(actual["marked_for_review"])

    def test_candidate_summary_projection_preserves_generic_serializer_contract(self):
        from rest_framework import serializers
        from unittest.mock import patch
        from .serializers import CandidateAttemptSerializer
        attempt = self.begin()
        self.assertEqual(self.answer(attempt, self.mcq, [self.mcq.options.first().pk]).status_code, 200)
        now = timezone.now()
        with patch("django.utils.timezone.now", return_value=now):
            expected = serializers.ModelSerializer.to_representation(CandidateAttemptSerializer(attempt), attempt)
            self.assertEqual(CandidateAttemptSerializer(attempt).data, expected)
        self.assertEqual(expected["answered_count"], 1)
        self.assertEqual(expected["unanswered_count"], 3)
        with self.assertNumQueries(1):
            self.assertEqual(CandidateAttemptSerializer(attempt)._counts(attempt), (4, 1, 0))

    def test_candidate_navigation_and_summary_contain_no_result_fields(self):
        attempt = self.begin()
        forbidden = {"score", "grade", "percentage", "result", "is_correct", "answer_key"}
        for payload in (self.client.get(f"{self.base}{attempt.pk}/").data, *self.client.get(f"{self.base}{attempt.pk}/questions/").data):
            self.assertFalse(forbidden.intersection(payload))

    def test_answer_response_contains_only_candidate_selection_state(self):
        attempt = self.begin()
        response = self.answer(attempt, self.mcq, [self.mcq.options.first().pk])
        forbidden = {"is_correct", "explanation", "score", "grade", "result", "answer_key"}
        self.assertFalse(forbidden.intersection(response.data))

    def test_question_content_cannot_be_edited_after_attempt_exists(self):
        self.begin()
        self.mcq.text = "Changed question"
        with self.assertRaises(DjangoValidationError):
            self.mcq.save()

    def test_question_option_cannot_be_changed_after_attempt_exists(self):
        self.begin()
        option = self.mcq.options.first()
        option.text = "Changed choice"
        with self.assertRaises(DjangoValidationError):
            option.save()

    def test_question_option_cannot_be_added_after_attempt_exists(self):
        self.begin()
        option = QuestionOption(question=self.mcq, text="New choice", order=99)
        with self.assertRaises(DjangoValidationError):
            option.save()

    def test_attempt_question_is_referenced_from_assessment_selection(self):
        attempt = self.begin()
        row = attempt.attempt_questions.first()
        self.assertTrue(self.assessment.assessment_questions.filter(question=row.question).exists())

    def test_assessment_question_set_cannot_be_changed_after_scheduling(self):
        attempt = self.begin()
        self.client.force_authenticate(self.staff)
        response = self.client.post(f"/api/v1/assessments/{self.assessment.pk}/questions/", {"question": self.mcq.pk, "order": 9, "marks": "1.00"}, format="json",
            HTTP_X_INSTITUTION_ID=str(self.school.pk))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(attempt.attempt_questions.count(), 4)

    def test_unauthenticated_attempt_endpoint_is_protected(self):
        self.client.force_authenticate(user=None)
        self.assertIn(self.client.get(self.base).status_code, (401, 403))

    def test_institution_header_must_match_linked_candidate(self):
        response = self.client.post(f"{self.base}start/", {"assessment": self.assessment.pk}, format="json", HTTP_X_INSTITUTION_ID=str(self.other_school.pk))
        self.assertEqual(response.status_code, 403)

    def test_candidate_can_record_own_integrity_event(self):
        attempt = self.begin()
        response = self.integrity_signal(attempt, "window_blur")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["interruption_count"], 0)
        self.assertTrue(AuditEvent.objects.filter(
            resource_type="attempts.attempt", resource_id=str(attempt.pk), event_type="window_blur",
        ).exists())

    def test_candidate_cannot_record_integrity_event_for_another_attempt(self):
        attempt = self.begin()
        self.client.force_authenticate(self.other_user)
        own = self.start()
        self.assertEqual(own.status_code, 201, own.data)
        self.client.force_authenticate(self.user)
        response = self.integrity_signal(Attempt.objects.get(pk=own.data["id"]), "page_hidden")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.integrity_signal(attempt, "page_hidden").status_code, 200)

    def test_integrity_endpoint_preserves_tenant_isolation(self):
        self.client.force_authenticate(self.foreign_user)
        foreign_response = self.start(self.foreign_assessment)
        self.assertEqual(foreign_response.status_code, 201, foreign_response.data)
        self.client.force_authenticate(self.user)
        foreign_attempt = Attempt.objects.get(pk=foreign_response.data["id"])
        self.assertEqual(self.integrity_signal(foreign_attempt, "page_hidden").status_code, 404)

    def test_closed_attempt_rejects_new_integrity_event(self):
        attempt = self.begin()
        self.assertEqual(self.client.post(f"{self.base}{attempt.pk}/submit/", {}, format="json").status_code, 200)
        response = self.integrity_signal(attempt, "page_hidden")
        self.assertEqual(response.status_code, 409)

    def test_expired_attempt_rejects_new_integrity_event_and_stays_expired(self):
        attempt = self.begin()
        attempt.expires_at = timezone.now() - timedelta(seconds=1)
        attempt.save(update_fields=("expires_at",))
        response = self.integrity_signal(attempt, "page_hidden")
        self.assertEqual(response.status_code, 409)
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, Attempt.Status.EXPIRED)

    def test_correlated_interruption_signals_count_once(self):
        attempt = self.begin()
        self.assertEqual(self.integrity_signal(attempt, "page_hidden").data["interruption_count"], 1)
        self.assertTrue(self.integrity_signal(attempt, "page_hidden").data["deduplicated"])
        response = self.integrity_signal(attempt, "navigation_attempt")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data["deduplicated"])
        self.assertEqual(response.data["interruption_count"], 1)
        self.assertEqual(AuditEvent.objects.filter(resource_id=str(attempt.pk), event_type="navigation_attempt").count(), 0)

    def test_visibility_return_resolves_before_a_new_interruption(self):
        attempt = self.begin()
        self.assertEqual(self.integrity_signal(attempt, "page_hidden").data["interruption_count"], 1)
        self.assertEqual(self.integrity_signal(attempt, "page_visible").data["interruption_count"], 1)
        response = self.integrity_signal(attempt, "page_hidden")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["interruption_count"], 2)

    @override_settings(EXAM_INTEGRITY_INTERRUPTION_LIMIT=2, EXAM_INTEGRITY_DEDUPE_SECONDS=0)
    def test_interruption_threshold_submits_attempt_and_preserves_saved_answers(self):
        attempt = self.begin()
        option = self.mcq.options.first()
        self.assertEqual(self.answer(attempt, self.mcq, [option.pk]).status_code, 200)
        self.assertEqual(self.integrity_signal(attempt, "page_hidden").status_code, 200)
        response = self.integrity_signal(attempt, "navigation_attempt")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["attempt_status"], Attempt.Status.SUBMITTED)
        self.assertTrue(response.data["automatically_submitted"])
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, Attempt.Status.SUBMITTED)
        self.assertIsNotNone(attempt.submitted_at)
        self.assertEqual(list(AnswerSelection.objects.filter(answer__attempt=attempt).values_list("option_id", flat=True)), [option.pk])
        grade_accepted_attempt(attempt)
        result = Result.objects.get(attempt=attempt)
        self.assertIsNotNone(result.marked_at)
        self.assertEqual(result.status, Result.Status.PROVISIONAL)
        self.assertEqual(AuditEvent.objects.filter(resource_id=str(attempt.pk), event_type="integrity_auto_submitted").count(), 1)
        self.assertEqual(self.answer(attempt, self.mcq_two, [self.mcq_two.options.first().pk]).status_code, 409)
        self.assertEqual(self.client.patch(self.question_url(attempt, self.mcq_two, "review/"), {"marked_for_review": True}, format="json").status_code, 409)
        self.assertEqual(self.start().status_code, 403)
        retry = self.integrity_signal(attempt, "page_hidden")
        self.assertEqual(retry.status_code, 409)
        self.assertEqual(Result.objects.filter(attempt=attempt).count(), 1)

    def test_candidate_cannot_supply_authoritative_interruption_count(self):
        attempt = self.begin()
        response = self.integrity_signal(attempt, "page_hidden", interruption_count=0)
        self.assertEqual(response.status_code, 400)

    def test_unsupported_integrity_signal_is_rejected(self):
        attempt = self.begin()
        response = self.integrity_signal(attempt, "devtools_detected")
        self.assertEqual(response.status_code, 400)

    def test_integrity_state_does_not_expose_exam_or_answer_data(self):
        attempt = self.begin()
        self.integrity_signal(attempt, "page_hidden")
        response = self.client.get(self.integrity_url(attempt))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["interruption_count"], 1)
        self.assertFalse({"questions", "answers", "selected_options", "score", "result", "assessment_title"}.intersection(response.data))
