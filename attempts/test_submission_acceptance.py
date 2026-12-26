"""CAP-6A acceptance correctness; no HTTP asynchronous cutover."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier, Event
from unittest.mock import patch

from django.core.cache import cache
from django.db import IntegrityError, connection, connections, transaction
from django.test import TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed, NotFound
from rest_framework.test import APIClient

from assessments import test_quick_sessions as quick_fixtures
from assessments.models import QuickExamSession
from assessments.quick_services import configure_quick_access, reset_credential, revoke_credential
from assessments.quick_sessions import COOKIE_NAME, resolve_session, verify_and_create_session
from audit.models import AuditEvent
from candidates.models import Candidate
from institutions.models import Institution
from results.immediate_score import immediate_score
from results.models import Result, ResultQuestion
from . import tests as attempt_fixtures
from .access import ExamAccessContext
from .models import Answer, AnswerSelection, Attempt, AttemptGradingJob
from .services import CompletionReason, accept_attempt, finalize_attempt, start_access_attempt, start_attempt


class AcceptanceFixtures:
    PIN = quick_fixtures.QuickSessionTests.PIN
    make_question = staticmethod(attempt_fixtures.CandidateAttemptAPITests.make_question)
    make_assessment = staticmethod(attempt_fixtures.CandidateAttemptAPITests.make_assessment)

    def start_quick(self):
        _, self.token = verify_and_create_session(
            self.configuration.exam_code, self.quick_candidate.candidate_id, self.PIN,
        )
        context = resolve_session(token=self.token)
        attempt, _ = start_access_attempt(context)
        return attempt, context

    def start_portal(self):
        attempt, _ = start_attempt(self.user, self.assessment.pk)
        context = ExamAccessContext("portal", self.candidate, self.assessment, self.school, user=self.user)
        return attempt, context

    def quick_client(self):
        client = APIClient(enforce_csrf_checks=True)
        client.defaults["HTTP_X_CSRFTOKEN"] = client.get("/api/v1/auth/csrf/").data["csrfToken"]
        client.cookies[COOKIE_NAME] = self.token
        return client

    def completion_events(self, attempt):
        return AuditEvent.objects.filter(
            resource_type=Attempt._meta.label_lower, resource_id=str(attempt.pk),
            event_type__in=(AuditEvent.Type.ATTEMPT_SUBMITTED, AuditEvent.Type.ATTEMPT_EXPIRED),
        )

    def assert_unaccepted(self, attempt):
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, Attempt.Status.IN_PROGRESS)
        self.assertIsNone(attempt.submitted_at)
        self.assertFalse(AttemptGradingJob.objects.filter(attempt=attempt).exists())
        self.assertFalse(self.completion_events(attempt).exists())
        self.assertFalse(Result.objects.filter(attempt=attempt).exists())


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class SubmissionAcceptanceTests(AcceptanceFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        quick_fixtures.QuickSessionTests.setUpTestData.__func__(cls)

    def setUp(self):
        cache.clear()

    def test_manual_acceptance_records_terminal_attempt_job_and_one_audit_without_result(self):
        attempt, context = self.start_quick()
        now = timezone.now()
        closed, created, job = accept_attempt(attempt, reason=CompletionReason.MANUAL, now=now, context=context)
        self.assertTrue(created)
        self.assertEqual(closed.status, Attempt.Status.SUBMITTED)
        self.assertEqual(closed.submitted_at, now)
        self.assertEqual(closed.last_activity_at, now)
        self.assertEqual(job.attempt_id, attempt.pk)
        self.assertEqual(job.state, AttemptGradingJob.State.PENDING)
        self.assertEqual(job.attempt_count, 0)
        for field in ("next_retry_at", "lease_token", "lease_expires_at", "completed_at"):
            self.assertIsNone(getattr(job, field))
        self.assertEqual(job.failure_code, "")
        self.assertEqual(self.completion_events(attempt).count(), 1)
        self.assertEqual(self.completion_events(attempt).get().metadata, {"reason": CompletionReason.MANUAL})
        self.assertFalse(Result.objects.filter(attempt=attempt).exists())
        from types import SimpleNamespace
        self.assertIsNone(immediate_score(closed, SimpleNamespace(auth=context)))

    def test_sequential_duplicate_acceptance_preserves_job_timestamp_and_audit(self):
        attempt, context = self.start_quick()
        first, changed, job = accept_attempt(attempt.pk, reason=CompletionReason.MANUAL, context=context)
        second, duplicate, reused = accept_attempt(attempt.pk, reason=CompletionReason.MANUAL,
            now=first.submitted_at + timedelta(seconds=1), context=context)
        self.assertTrue(changed)
        self.assertFalse(duplicate)
        self.assertEqual(second.submitted_at, first.submitted_at)
        self.assertEqual(reused.pk, job.pk)
        self.assertEqual(AttemptGradingJob.objects.filter(attempt=attempt).count(), 1)
        self.assertEqual(self.completion_events(attempt).count(), 1)

    def test_database_rejects_a_second_job_for_an_attempt(self):
        attempt, context = self.start_quick()
        accept_attempt(attempt, reason=CompletionReason.MANUAL, context=context)
        with self.assertRaises(IntegrityError), transaction.atomic():
            AttemptGradingJob.objects.create(attempt=attempt)
        self.assertEqual(AttemptGradingJob.objects.filter(attempt=attempt).count(), 1)

    def test_not_yet_due_expiry_has_no_job_or_completion_side_effects(self):
        attempt, context = self.start_quick()
        closed, created, job = accept_attempt(attempt, reason=CompletionReason.TIME_EXPIRED,
            now=attempt.expires_at - timedelta(seconds=1), context=context)
        self.assertEqual(closed.status, Attempt.Status.IN_PROGRESS)
        self.assertFalse(created)
        self.assertIsNone(job)
        self.assert_unaccepted(attempt)
        finalize_attempt(attempt, reason=CompletionReason.TIME_EXPIRED,
            now=attempt.expires_at - timedelta(seconds=1))
        self.assert_unaccepted(attempt)

    def test_manual_at_deadline_accepts_as_expired(self):
        attempt, context = self.start_quick()
        closed, created, job = accept_attempt(attempt, reason=CompletionReason.MANUAL,
            now=attempt.expires_at, context=context)
        self.assertTrue(created)
        self.assertEqual(closed.status, Attempt.Status.EXPIRED)
        self.assertEqual(closed.submitted_at, attempt.expires_at)
        self.assertEqual(job.state, AttemptGradingJob.State.PENDING)
        self.assertEqual(self.completion_events(attempt).get().event_type, AuditEvent.Type.ATTEMPT_EXPIRED)


    def test_integrity_acceptance_preserves_existing_reason_and_single_audit(self):
        attempt, context = self.start_quick()
        closed, changed, job = accept_attempt(attempt, reason=CompletionReason.INTEGRITY,
            metadata={"interruption_count": 3}, context=context)
        self.assertTrue(changed)
        self.assertEqual(closed.status, Attempt.Status.SUBMITTED)
        _, duplicate, reused = accept_attempt(attempt, reason=CompletionReason.MANUAL, context=context)
        self.assertFalse(duplicate)
        self.assertEqual(job.pk, reused.pk)
        self.assertEqual(self.completion_events(attempt).count(), 1)
        self.assertEqual(self.completion_events(attempt).get().metadata, {"reason": "integrity_interruption_limit"})
        from .services import INTEGRITY_AUTO_SUBMITTED_EVENT
        audits = AuditEvent.objects.filter(resource_type=Attempt._meta.label_lower,
            resource_id=str(attempt.pk), event_type=INTEGRITY_AUTO_SUBMITTED_EVENT)
        self.assertEqual(audits.count(), 1)
        self.assertEqual(audits.get().metadata, {"interruption_count": 3})
        self.assertFalse(Result.objects.filter(attempt=attempt).exists())

    def test_existing_terminal_attempt_lazily_gets_one_job_without_new_completion_event(self):
        attempt, _ = self.start_portal()
        timestamp = timezone.now()
        Attempt.objects.filter(pk=attempt.pk).update(status=Attempt.Status.SUBMITTED, submitted_at=timestamp)
        first, changed, job = accept_attempt(attempt, reason=CompletionReason.MANUAL)
        second, duplicate, reused = accept_attempt(attempt, reason=CompletionReason.MANUAL)
        self.assertFalse(changed)
        self.assertFalse(duplicate)
        self.assertEqual(first.submitted_at, timestamp)
        self.assertEqual(second.submitted_at, timestamp)
        self.assertEqual(job.pk, reused.pk)
        self.assertFalse(self.completion_events(attempt).exists())
        self.assertFalse(Result.objects.filter(attempt=attempt).exists())

    def test_legacy_expired_timestamp_repair_preserves_deadline_without_new_audit(self):
        attempt, _ = self.start_portal()
        Attempt.objects.filter(pk=attempt.pk).update(status=Attempt.Status.EXPIRED, submitted_at=None)
        closed, changed, job = accept_attempt(attempt, reason=CompletionReason.TIME_EXPIRED)
        self.assertFalse(changed)
        self.assertEqual(closed.submitted_at, attempt.expires_at)
        self.assertEqual(job.state, AttemptGradingJob.State.PENDING)
        self.assertFalse(self.completion_events(attempt).exists())

    def test_cancelled_and_invalid_reason_do_not_create_jobs(self):
        from .services import AttemptConflict
        attempt, context = self.start_quick()
        with self.assertRaises(ValueError):
            accept_attempt(attempt, reason="unsupported", context=context)
        self.assert_unaccepted(attempt)
        Attempt.objects.filter(pk=attempt.pk).update(status=Attempt.Status.CANCELLED)
        with self.assertRaises(AttemptConflict):
            accept_attempt(attempt, reason=CompletionReason.MANUAL, context=context)
        self.assertFalse(AttemptGradingJob.objects.exists())

    def test_attempt_write_failure_rolls_back_acceptance(self):
        attempt, context = self.start_quick()
        original = Attempt.save

        def fail(instance, *args, **kwargs):
            original(instance, *args, **kwargs)
            if instance.pk == attempt.pk and instance.status == Attempt.Status.SUBMITTED:
                raise RuntimeError("Injected Attempt write failure")

        with patch.object(Attempt, "save", new=fail):
            with self.assertRaises(RuntimeError):
                accept_attempt(attempt, reason=CompletionReason.MANUAL, context=context)
        self.assert_unaccepted(attempt)

    def test_job_creation_failure_rolls_back_attempt_and_audit(self):
        attempt, context = self.start_quick()
        original = AttemptGradingJob.objects.get_or_create

        def fail(*args, **kwargs):
            original(*args, **kwargs)
            raise RuntimeError("Injected job write failure")

        with patch("attempts.services.AttemptGradingJob.objects.get_or_create", side_effect=fail):
            with self.assertRaises(RuntimeError):
                accept_attempt(attempt, reason=CompletionReason.MANUAL, context=context)
        self.assert_unaccepted(attempt)

    def test_completion_audit_failure_rolls_back_attempt(self):
        attempt, context = self.start_quick()
        from audit.services import record_event

        def fail(**kwargs):
            record_event(**kwargs)
            raise RuntimeError("Injected audit write failure")

        with patch("attempts.services.record_event", side_effect=fail):
            with self.assertRaises(RuntimeError):
                accept_attempt(attempt, reason=CompletionReason.MANUAL, context=context)
        self.assert_unaccepted(attempt)

    def test_outer_transaction_failure_rolls_back_acceptance_and_job(self):
        attempt, context = self.start_quick()
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                accept_attempt(attempt, reason=CompletionReason.MANUAL, context=context)
                raise RuntimeError("Injected caller failure")
        self.assert_unaccepted(attempt)

    def test_answer_and_review_reject_after_acceptance_without_changing_saved_answers(self):
        attempt, context = self.start_quick()
        client = self.quick_client()
        base = f"/api/v1/quick-exam/attempt/{attempt.pk}/"
        selected = [self.mcq.options.get(is_correct=True).pk]
        self.assertEqual(client.put(base + f"questions/{self.mcq.pk}/answer/",
            {"selected_options": selected}, format="json").status_code, 200)
        before = list(AnswerSelection.objects.filter(answer__attempt=attempt).values_list("option_id", flat=True))
        accept_attempt(attempt, reason=CompletionReason.MANUAL, context=context)
        self.assertFalse(Result.objects.filter(attempt=attempt).exists())
        self.assertEqual(client.put(base + f"questions/{self.mcq.pk}/answer/",
            {"selected_options": []}, format="json").status_code, 409)
        self.assertEqual(client.patch(base + f"questions/{self.mcq.pk}/review/",
            {"marked_for_review": True}, format="json").status_code, 409)
        self.assertEqual(list(AnswerSelection.objects.filter(answer__attempt=attempt).values_list("option_id", flat=True)), before)
        self.assertFalse(attempt.attempt_questions.filter(marked_for_review=True).exists())
        self.assertEqual(self.completion_events(attempt).count(), 1)
        self.assertEqual(AttemptGradingJob.objects.filter(attempt=attempt).count(), 1)
        # Standalone acceptance records pending grading work without creating a Result.
        self.assertEqual(AttemptGradingJob.objects.get(attempt=attempt).state, AttemptGradingJob.State.PENDING)

    def assert_quick_invalidation_rejects(self, invalidate):
        attempt, context = self.start_quick()
        invalidate(context)
        with self.assertRaises(AuthenticationFailed):
            accept_attempt(attempt, reason=CompletionReason.MANUAL, context=context)
        self.assert_unaccepted(attempt)

    def test_quick_reset_rejects_cached_context(self):
        self.assert_quick_invalidation_rejects(lambda context: reset_credential(
            self.configuration, self.quick_candidate, self.admin))

    def test_quick_revocation_rejects_cached_context(self):
        self.assert_quick_invalidation_rejects(lambda context: revoke_credential(
            self.configuration, self.quick_candidate, self.admin))

    def test_quick_candidate_deactivation_rejects(self):
        self.assert_quick_invalidation_rejects(lambda context: Candidate.objects.filter(
            pk=self.quick_candidate.pk).update(status=Candidate.Status.INACTIVE))

    def test_quick_institution_deactivation_rejects(self):
        self.assert_quick_invalidation_rejects(lambda context: Institution.objects.filter(
            pk=self.school.pk).update(is_active=False))

    def test_quick_configuration_disable_rejects(self):
        self.assert_quick_invalidation_rejects(lambda context: configure_quick_access(
            self.quick_assessment, self.admin, enabled=False))

    def test_quick_session_expiry_rejects(self):
        self.assert_quick_invalidation_rejects(lambda context: QuickExamSession.objects.filter(
            pk=context.quick_session.pk).update(expires_at=timezone.now() - timedelta(seconds=1)))

    def test_quick_foreign_candidate_assessment_and_institution_cannot_accept(self):
        own, context = self.start_quick()
        now = timezone.now()
        for candidate, assessment, institution in (
            (self.candidate, self.quick_assessment, self.school),
            (self.quick_candidate, self.assessment, self.school),
            (self.foreign_candidate, self.foreign_assessment, self.other_school),
        ):
            other = Attempt.objects.create(candidate=candidate, assessment=assessment, institution=institution,
                attempt_number=1, started_at=now, expires_at=now + timedelta(minutes=30), last_activity_at=now)
            with self.assertRaises(NotFound):
                accept_attempt(other, reason=CompletionReason.MANUAL, context=context)
            self.assert_unaccepted(other)
        self.assert_unaccepted(own)

    def test_portal_acceptance_has_same_boundary_and_audit_actor(self):
        attempt, context = self.start_portal()
        closed, created, job = accept_attempt(attempt, reason=CompletionReason.MANUAL, context=context)
        self.assertTrue(created)
        self.assertEqual(closed.status, Attempt.Status.SUBMITTED)
        self.assertEqual(self.completion_events(attempt).get().actor_id, self.user.pk)
        self.assertEqual(job.state, AttemptGradingJob.State.PENDING)
        self.assertFalse(Result.objects.filter(attempt=attempt).exists())

    def test_portal_foreign_owner_and_quick_delivery_cannot_accept(self):
        attempt, context = self.start_portal()
        wrong = ExamAccessContext("portal", self.candidate, self.assessment, self.school, user=self.other_user)
        with self.assertRaises(NotFound):
            accept_attempt(attempt, reason=CompletionReason.MANUAL, context=wrong)
        self.assert_unaccepted(attempt)
        self.quick_candidate.user = self.user
        self.quick_candidate.save(update_fields=("user",))
        quick, _ = self.start_quick()
        wrong_delivery = ExamAccessContext("portal", self.quick_candidate, self.quick_assessment, self.school, user=self.user)
        with self.assertRaises(NotFound):
            accept_attempt(quick, reason=CompletionReason.MANUAL, context=wrong_delivery)
        self.assert_unaccepted(quick)

    def test_synchronous_wrapper_both_modes_keep_exact_results_scores_and_duplicate_semantics(self):
        for quick in (False, True):
            with self.subTest(quick=quick):
                exam = self.quick_assessment if quick else self.assessment
                exam.show_score_immediately = True
                attempt_fixtures.save_prepared_fixture(exam, update_fields={"show_score_immediately"})
                attempt, _ = self.start_quick() if quick else self.start_portal()
                client = self.quick_client() if quick else APIClient()
                if not quick:
                    client.force_authenticate(self.user)
                base = f"/api/v1/quick-exam/attempt/{attempt.pk}/" if quick else f"/api/v1/attempts/{attempt.pk}/"
                for row in attempt.attempt_questions.select_related("question"):
                    correct = list(row.question.options.filter(is_correct=True).values_list("pk", flat=True))
                    response = client.put(base + f"questions/{row.question_id}/answer/",
                        {"selected_options": correct}, format="json")
                    self.assertEqual(response.status_code, 200, response.data)
                self.assertFalse(AttemptGradingJob.objects.filter(attempt=attempt).exists())
                finalize_attempt(attempt, reason=CompletionReason.MANUAL)
                submitted = client.post(base + "submit/", {}, format="json")
                self.assertEqual(submitted.status_code, 200, submitted.data)
                result = Result.objects.get(attempt=attempt)
                total = Decimal("3.00" if quick else "4.00")
                self.assertEqual(result.total_marks, total)
                self.assertEqual(result.marks_obtained, total)
                self.assertEqual(result.status, Result.Status.PROVISIONAL)
                self.assertIsNone(result.published_at)
                self.assertEqual(result.questions.count(), int(total))
                self.assertFalse(result.questions.exclude(status=ResultQuestion.Status.CORRECT).exists())
                for detail in result.questions.all():
                    self.assertEqual(detail.marks_available, Decimal("1.00"))
                    self.assertEqual(detail.marks_obtained, Decimal("1.00"))
                self.assertEqual(submitted.data["immediate_score"],
                    {"marks_obtained": str(total), "total_marks": str(total)})
                self.assertEqual(set(submitted.data), {"id", "status", "submitted_at", "immediate_score", "grading_status", "detail"})
                job = AttemptGradingJob.objects.get(attempt=attempt)
                self.assertEqual(job.state, AttemptGradingJob.State.COMPLETED)
                self.assertEqual(job.attempt_count, 1)
                self.assertIsNotNone(job.completed_at)
                completed_at = job.completed_at
                again = client.post(base + "submit/", {}, format="json")
                self.assertEqual(again.status_code, 200)
                self.assertEqual(again.data["submitted_at"], submitted.data["submitted_at"])
                self.assertEqual(again.data["immediate_score"], submitted.data["immediate_score"])
                job.refresh_from_db()
                self.assertEqual(job.completed_at, completed_at)
                self.assertEqual(job.attempt_count, 1)
                self.assertEqual(self.completion_events(attempt).count(), 1)
                self.assertEqual(Result.objects.filter(attempt=attempt).count(), 1)

    def test_synchronous_partial_marking_failure_rolls_back_submission_job_and_result_details(self):
        for quick in (False, True):
            with self.subTest(quick=quick):
                attempt, _ = self.start_quick() if quick else self.start_portal()
                client = self.quick_client() if quick else APIClient()
                if not quick:
                    client.force_authenticate(self.user)
                base = f"/api/v1/quick-exam/attempt/{attempt.pk}/" if quick else f"/api/v1/attempts/{attempt.pk}/"
                original = ResultQuestion.objects.bulk_create

                def fail(rows, *args, **kwargs):
                    self.assertGreater(len(rows), 1)
                    original(rows[:1], *args, **kwargs)
                    raise RuntimeError("Injected partial grading failure")

                with patch("results.services.ResultQuestion.objects.bulk_create", side_effect=fail):
                    with self.assertRaises(RuntimeError):
                        finalize_attempt(attempt, reason=CompletionReason.MANUAL)
                self.assert_unaccepted(attempt)
                self.assertFalse(ResultQuestion.objects.filter(attempt_question__attempt=attempt).exists())
                finalize_attempt(attempt, reason=CompletionReason.MANUAL)
                response = client.post(base + "submit/", {}, format="json")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(AttemptGradingJob.objects.get(attempt=attempt).state, AttemptGradingJob.State.COMPLETED)

    def test_previously_accepted_job_survives_synchronous_grading_failure(self):
        attempt, context = self.start_quick()
        closed, _, job = accept_attempt(attempt, reason=CompletionReason.MANUAL, context=context)
        with patch("results.services.mark_attempt", side_effect=RuntimeError("Injected failure")):
            with self.assertRaises(RuntimeError):
                finalize_attempt(attempt, reason=CompletionReason.MANUAL)
        attempt.refresh_from_db()
        job.refresh_from_db()
        self.assertEqual(attempt.submitted_at, closed.submitted_at)
        self.assertEqual(attempt.status, Attempt.Status.SUBMITTED)
        self.assertEqual(job.state, AttemptGradingJob.State.PENDING)
        self.assertIsNone(job.completed_at)
        self.assertEqual(self.completion_events(attempt).count(), 1)
        self.assertFalse(Result.objects.filter(attempt=attempt).exists())


    def test_job_completion_write_failure_rolls_back_synchronous_marking_and_acceptance(self):
        attempt, _ = self.start_portal()
        original = AttemptGradingJob.save

        def fail(instance, *args, **kwargs):
            original(instance, *args, **kwargs)
            if instance.state == AttemptGradingJob.State.COMPLETED:
                raise RuntimeError("Injected completion write failure")

        with patch.object(AttemptGradingJob, "save", new=fail):
            with self.assertRaises(RuntimeError):
                finalize_attempt(attempt, reason=CompletionReason.MANUAL)
        self.assert_unaccepted(attempt)
        self.assertFalse(ResultQuestion.objects.filter(attempt_question__attempt=attempt).exists())

    def test_historical_result_is_reused_and_lazy_job_completes_without_remarking(self):
        attempt, _ = self.start_portal()
        finalize_attempt(attempt, reason=CompletionReason.MANUAL)
        AttemptGradingJob.objects.filter(attempt=attempt).delete()
        result = Result.objects.get(attempt=attempt)
        audits = AuditEvent.objects.filter(event_type=AuditEvent.Type.RESULT_MARKED).count()
        with patch("results.services.mark_attempt") as mark:
            _, changed = finalize_attempt(attempt, reason=CompletionReason.MANUAL)
        mark.assert_not_called()
        self.assertFalse(changed)
        job = AttemptGradingJob.objects.get(attempt=attempt)
        self.assertEqual(job.state, AttemptGradingJob.State.COMPLETED)
        self.assertEqual(job.attempt_count, 0)
        self.assertIsNotNone(job.completed_at)
        self.assertEqual(Result.objects.get(attempt=attempt).pk, result.pk)
        self.assertEqual(AuditEvent.objects.filter(event_type=AuditEvent.Type.RESULT_MARKED).count(), audits)


@skipUnlessDBFeature("has_select_for_update")
@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class SubmissionAcceptanceConcurrencyTests(AcceptanceFixtures, TransactionTestCase):
    def setUp(self):
        cache.clear()
        quick_fixtures.QuickSessionTests.setUpTestData.__func__(type(self))

    @staticmethod
    def worker(operation):
        connections.close_all()
        try:
            return operation()
        finally:
            connections.close_all()

    def race(self, operations):
        barrier = Barrier(len(operations))

        def execute(operation):
            barrier.wait(timeout=10)
            return operation()

        with ThreadPoolExecutor(max_workers=len(operations)) as pool:
            futures = [pool.submit(self.worker, lambda op=operation: execute(op)) for operation in operations]
            return [future.result(timeout=15) for future in futures]

    def test_simultaneous_acceptance_has_one_transition_job_and_audit(self):
        attempt, context = self.start_quick()
        outcomes = self.race([
            lambda: accept_attempt(attempt.pk, reason=CompletionReason.MANUAL, context=context),
            lambda: accept_attempt(attempt.pk, reason=CompletionReason.MANUAL, context=context),
        ])
        self.assertEqual(sorted(outcome[1] for outcome in outcomes), [False, True])
        self.assertEqual(outcomes[0][2].pk, outcomes[1][2].pk)
        self.assertEqual(outcomes[0][0].submitted_at, outcomes[1][0].submitted_at)
        self.assertEqual(AttemptGradingJob.objects.filter(attempt=attempt).count(), 1)
        self.assertEqual(self.completion_events(attempt).count(), 1)
        self.assertFalse(Result.objects.filter(attempt=attempt).exists())

    def test_manual_expiry_race_uses_deadline_and_one_job(self):
        attempt, context = self.start_quick()
        deadline = attempt.expires_at + timedelta(seconds=1)
        outcomes = self.race([
            lambda: accept_attempt(attempt.pk, reason=CompletionReason.MANUAL, now=deadline, context=context),
            lambda: accept_attempt(attempt.pk, reason=CompletionReason.TIME_EXPIRED, now=deadline, context=context),
        ])
        self.assertEqual(sorted(outcome[1] for outcome in outcomes), [False, True])
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, Attempt.Status.EXPIRED)
        self.assertEqual(attempt.submitted_at, deadline)
        self.assertEqual(AttemptGradingJob.objects.filter(attempt=attempt).count(), 1)
        self.assertEqual(self.completion_events(attempt).count(), 1)

    def test_cap5_gets_during_acceptance_see_committed_state_and_no_read_locks(self):
        attempt, context = self.start_quick()
        entered, release = Event(), Event()
        original = AttemptGradingJob.objects.get_or_create

        def hold():
            def pause(*args, **kwargs):
                result = original(*args, **kwargs)
                entered.set()
                if not release.wait(10):
                    raise AssertionError("Acceptance was not released")
                return result
            with patch("attempts.services.AttemptGradingJob.objects.get_or_create", side_effect=pause):
                return accept_attempt(attempt.pk, reason=CompletionReason.MANUAL, context=context)

        def read():
            client = APIClient()
            client.cookies[COOKIE_NAME] = self.token
            with CaptureQueriesContext(connection) as captured:
                summary = client.get(f"/api/v1/quick-exam/attempt/{attempt.pk}/")
                self.assertEqual(summary.status_code, 200, summary.data)
                self.assertEqual(summary.data["status"], Attempt.Status.IN_PROGRESS)
                self.assertIsNone(summary.data["submitted_at"])
                self.assertIsNone(summary.data["immediate_score"])
                for suffix in ("questions/", f"questions/{self.mcq.pk}/", "integrity/"):
                    response = client.get(f"/api/v1/quick-exam/attempt/{attempt.pk}/" + suffix)
                    self.assertEqual(response.status_code, 200, response.data)
            for query in captured.captured_queries:
                for clause in ("FOR UPDATE", "FOR SHARE", "LOCK IN SHARE MODE"):
                    self.assertNotIn(clause, query["sql"].upper())
            self.assertFalse(AttemptGradingJob.objects.filter(attempt=attempt).exists())
            self.assertFalse(Result.objects.filter(attempt=attempt).exists())

        with ThreadPoolExecutor(max_workers=2) as pool:
            held = pool.submit(self.worker, hold)
            try:
                self.assertTrue(entered.wait(10))
                pool.submit(self.worker, read).result(timeout=5)
            finally:
                release.set()
            held.result(timeout=10)
        committed = Attempt.objects.get(pk=attempt.pk)
        self.assertEqual(committed.status, Attempt.Status.SUBMITTED)
        self.assertEqual(AttemptGradingJob.objects.get(attempt=attempt).state, AttemptGradingJob.State.PENDING)
        self.assertFalse(Result.objects.filter(attempt=attempt).exists())


    def test_committed_acceptance_is_visible_and_rejects_answer_review_and_resume(self):
        attempt, context = self.start_quick()
        closed, created, job = accept_attempt(attempt, reason=CompletionReason.MANUAL, context=context)
        self.assertTrue(created)
        self.assertTrue(connection.get_autocommit())

        def observe_and_mutate():
            current = Attempt.objects.get(pk=attempt.pk)
            self.assertEqual(current.status, Attempt.Status.SUBMITTED)
            self.assertEqual(current.submitted_at, closed.submitted_at)
            self.assertEqual(AttemptGradingJob.objects.get(attempt=attempt).pk, job.pk)
            self.assertFalse(Result.objects.filter(attempt=attempt).exists())
            client = self.quick_client()
            base = f"/api/v1/quick-exam/attempt/{attempt.pk}/"
            self.assertEqual(client.put(base + f"questions/{self.mcq.pk}/answer/",
                {"selected_options": []}, format="json").status_code, 409)
            self.assertEqual(client.patch(base + f"questions/{self.mcq.pk}/review/",
                {"marked_for_review": True}, format="json").status_code, 409)
            self.assertEqual(client.post("/api/v1/quick-exam/start/", {}, format="json").status_code, 403)

        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(self.worker, observe_and_mutate).result(timeout=10)
        self.assertFalse(Answer.objects.filter(attempt=attempt).exists())
        self.assertFalse(attempt.attempt_questions.filter(marked_for_review=True).exists())
        self.assertEqual(self.completion_events(attempt).count(), 1)
        self.assertEqual(AttemptGradingJob.objects.filter(attempt=attempt).count(), 1)
