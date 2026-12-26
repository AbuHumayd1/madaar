"""Async acceptance/worker tests use mocked publication, never a Redis server."""
import io
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier, Event
from types import SimpleNamespace
from unittest.mock import patch

from celery.exceptions import Retry
from django.core.cache import cache
from django.core.management import call_command
from django.db import connection, connections, transaction
from django.test import TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from assessments import test_quick_sessions as quick_fixtures
from assessments.models import Assessment, AssessmentQuestion
from assessments.quick_services import revoke_credential
from audit.models import AuditEvent
from results.immediate_score import immediate_score
from results.models import Result, ResultQuestion
from . import test_submission_acceptance as acceptance_fixtures
from . import tests as attempt_fixtures
from .grading_jobs import claim_job, dispatch_grading_job, eligible_jobs, grade_claim, process_grading_job
from .models import Answer, AnswerSelection, Attempt, AttemptGradingJob, AttemptQuestionOption
from .serializers import CandidateAttemptSerializer
from .services import CompletionReason, accept_attempt, finalize_attempt, start_attempt
from .tasks import grade_attempt


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class AsyncGradingTests(acceptance_fixtures.AcceptanceFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        quick_fixtures.QuickSessionTests.setUpTestData.__func__(cls)

    def setUp(self):
        cache.clear()
        self.publisher = patch("attempts.grading_jobs.dispatch_grading_job", return_value=True)
        self.publish = self.publisher.start()
        self.addCleanup(self.publisher.stop)

    def submitted(self, *, quick=True, score=True):
        exam = self.quick_assessment if quick else self.assessment
        exam.show_score_immediately = score
        attempt_fixtures.save_prepared_fixture(exam, update_fields={"show_score_immediately"})
        attempt, context = self.start_quick() if quick else self.start_portal()
        client = self.quick_client() if quick else APIClient()
        if not quick:
            client.force_authenticate(self.user)
        base = f"/api/v1/quick-exam/attempt/{attempt.pk}/" if quick else f"/api/v1/attempts/{attempt.pk}/"
        for row in attempt.attempt_questions.select_related("question"):
            selected = list(row.question.options.filter(is_correct=True).values_list("pk", flat=True))
            self.assertEqual(client.put(base + f"questions/{row.question_id}/answer/",
                {"selected_options": selected}, format="json").status_code, 200)
        with self.captureOnCommitCallbacks(execute=True):
            with patch("results.services.mark_attempt", side_effect=AssertionError("HTTP must not grade")):
                response = client.post(base + "submit/", {}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        return attempt, context, client, base, response

    def test_quick_and_portal_acknowledge_pending_without_inline_marking(self):
        for quick in (True, False):
            with self.subTest(quick=quick):
                attempt, _, client, base, response = self.submitted(quick=quick)
                job = AttemptGradingJob.objects.get(attempt=attempt)
                self.assertEqual(response.data["status"], Attempt.Status.SUBMITTED)
                self.assertEqual(response.data["grading_status"], "pending")
                self.assertIsNone(response.data["immediate_score"])
                self.assertEqual(job.state, AttemptGradingJob.State.PENDING)
                self.assertEqual(job.attempt_count, 0)
                self.assertFalse(Result.objects.filter(attempt=attempt).exists())
                before = list(AnswerSelection.objects.filter(answer__attempt=attempt).values_list("option_id", flat=True))
                self.assertEqual(client.put(base + f"questions/{self.mcq.pk}/answer/",
                    {"selected_options": []}, format="json").status_code, 409)
                self.assertEqual(client.patch(base + f"questions/{self.mcq.pk}/review/",
                    {"marked_for_review": True}, format="json").status_code, 409)
                self.assertEqual(list(AnswerSelection.objects.filter(answer__attempt=attempt).values_list("option_id", flat=True)), before)
                self.assertFalse(Result.objects.filter(attempt=attempt).exists())
                self.assertTrue(self.publish.called)

    def test_repeat_submission_reuses_timestamp_job_and_one_completion_audit(self):
        attempt, _, client, base, first = self.submitted()
        job = AttemptGradingJob.objects.get(attempt=attempt)
        second = client.post(base + "submit/", {}, format="json")
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.data["submitted_at"], first.data["submitted_at"])
        self.assertEqual(second.data["grading_status"], "pending")
        self.assertEqual(AttemptGradingJob.objects.get(attempt=attempt).pk, job.pk)
        self.assertEqual(self.completion_events(attempt).count(), 1)
        self.assertFalse(Result.objects.filter(attempt=attempt).exists())

    def test_cap5_pending_summary_question_navigation_and_integrity_never_grade(self):
        attempt, _, client, base, _ = self.submitted()
        with patch("results.services.mark_attempt", side_effect=AssertionError("Pending GET must not grade")):
            for suffix in ("", "questions/", f"questions/{self.mcq.pk}/", "integrity/"):
                response = client.get(base + suffix)
                self.assertEqual(response.status_code, 200, response.data)
            summary = client.get(base)
        self.assertEqual(summary.data["grading_status"], "pending")
        self.assertIsNone(summary.data["immediate_score"])
        self.assertFalse(Result.objects.filter(attempt=attempt).exists())
        self.assertEqual(AttemptGradingJob.objects.get(attempt=attempt).state, AttemptGradingJob.State.PENDING)

    def test_pending_and_processing_and_retry_pending_hide_score_even_if_result_exists(self):
        attempt, context, _, _, _ = self.submitted()
        job = AttemptGradingJob.objects.get(attempt=attempt)
        self.assertEqual(process_grading_job(job.pk)[0], "complete")
        for state in (AttemptGradingJob.State.PENDING, AttemptGradingJob.State.PROCESSING, AttemptGradingJob.State.RETRY_PENDING):
            AttemptGradingJob.objects.filter(pk=job.pk).update(state=state)
            current = Attempt.objects.select_related("assessment", "candidate", "institution").get(pk=attempt.pk)
            self.assertIsNone(immediate_score(current, SimpleNamespace(auth=context)))

    def test_task_produces_exact_results_details_score_and_one_grading_audit_in_both_modes(self):
        for quick in (True, False):
            attempt, _, client, base, _ = self.submitted(quick=quick)
            job = AttemptGradingJob.objects.get(attempt=attempt)
            self.assertEqual(grade_attempt.run(job.pk), "complete")
            result = Result.objects.get(attempt=attempt)
            total = Decimal("3.00" if quick else "4.00")
            self.assertEqual(result.total_marks, total)
            self.assertEqual(result.marks_obtained, total)
            self.assertEqual(result.questions.count(), int(total))
            for row in result.questions.all():
                self.assertEqual(row.status, ResultQuestion.Status.CORRECT)
                self.assertEqual(row.marks_available, Decimal("1.00"))
                self.assertEqual(row.marks_obtained, Decimal("1.00"))
            summary = client.get(base)
            self.assertEqual(summary.data["grading_status"], "complete")
            self.assertEqual(summary.data["immediate_score"], {"marks_obtained": str(total), "total_marks": str(total)})
            self.assertEqual(result.status, Result.Status.PROVISIONAL)
            self.assertIsNone(result.published_at)
            audits = AuditEvent.objects.filter(event_type=AuditEvent.Type.RESULT_MARKED, resource_id=str(result.pk))
            self.assertEqual(audits.count(), 1)
            self.assertEqual(grade_attempt.run(job.pk), "ignored")
            self.assertEqual(audits.count(), 1)
            self.assertEqual(Result.objects.filter(attempt=attempt).count(), 1)
            self.assertEqual(AttemptGradingJob.objects.get(attempt=attempt).attempt_count, 1)

    def test_completed_response_keeps_disabled_score_hidden(self):
        attempt, _, client, base, _ = self.submitted(score=False)
        process_grading_job(AttemptGradingJob.objects.get(attempt=attempt).pk)
        response = client.get(base)
        self.assertEqual(response.data["grading_status"], "complete")
        self.assertIsNone(response.data["immediate_score"])

    def test_revocation_after_acceptance_does_not_prevent_grading(self):
        attempt, _, _, _, _ = self.submitted()
        job = AttemptGradingJob.objects.get(attempt=attempt)
        revoke_credential(self.configuration, self.quick_candidate, self.admin)
        self.assertEqual(process_grading_job(job.pk)[0], "complete")
        self.assertEqual(Result.objects.filter(attempt=attempt).count(), 1)

    def test_partial_worker_failure_rolls_back_results_but_preserves_accepted_attempt_and_retry(self):
        attempt, _, _, _, _ = self.submitted()
        job = AttemptGradingJob.objects.get(attempt=attempt)
        original = ResultQuestion.objects.bulk_create

        def fail(rows, *args, **kwargs):
            self.assertGreater(len(rows), 1)
            original(rows[:1], *args, **kwargs)
            raise RuntimeError("private credential must never enter job diagnostics")

        with patch("results.services.ResultQuestion.objects.bulk_create", side_effect=fail):
            outcome, delay = process_grading_job(job.pk)
        self.assertEqual(outcome, "retry_pending")
        self.assertGreater(delay, 0)
        self.assertFalse(Result.objects.filter(attempt=attempt).exists())
        self.assertFalse(ResultQuestion.objects.filter(attempt_question__attempt=attempt).exists())
        attempt.refresh_from_db()
        job.refresh_from_db()
        self.assertEqual(attempt.status, Attempt.Status.SUBMITTED)
        self.assertEqual(job.state, AttemptGradingJob.State.RETRY_PENDING)
        self.assertEqual(job.failure_code, AttemptGradingJob.FailureCode.GRADING_FAILED)
        self.assertEqual(job.attempt_count, 1)
        self.assertIsNone(job.lease_token)
        self.assertIsNotNone(job.next_retry_at)
        self.assertEqual(self.completion_events(attempt).count(), 1)
        AttemptGradingJob.objects.filter(pk=job.pk).update(next_retry_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(process_grading_job(job.pk)[0], "complete")
        self.assertEqual(AttemptGradingJob.objects.get(pk=job.pk).attempt_count, 2)

    @override_settings(GRADING_MAX_ATTEMPTS=2)
    def test_retry_budget_is_bounded_and_operator_retry_is_explicit(self):
        attempt, _, _, _, _ = self.submitted()
        job = AttemptGradingJob.objects.get(attempt=attempt)
        with patch("attempts.grading_jobs.mark_attempt", side_effect=RuntimeError("injected")):
            for index in range(2):
                _, delay = process_grading_job(job.pk)
                if index == 0:
                    self.assertGreater(delay, 0)
                    AttemptGradingJob.objects.filter(pk=job.pk).update(next_retry_at=timezone.now() - timedelta(seconds=1))
                else:
                    self.assertIsNone(delay)
        job.refresh_from_db()
        self.assertEqual(job.attempt_count, 2)
        self.assertIsNone(job.next_retry_at)
        self.assertFalse(eligible_jobs().filter(pk=job.pk).exists())
        out = io.StringIO()
        call_command("redispatch_grading_jobs", "--retry-exhausted", "--once", stdout=out)
        job.refresh_from_db()
        self.assertEqual(job.attempt_count, 0)
        self.assertEqual(job.state, AttemptGradingJob.State.PENDING)
        self.assertIn("dispatched 1", out.getvalue())

    def test_task_retry_uses_safe_celery_retry_signal(self):
        attempt, _, _, _, _ = self.submitted()
        job = AttemptGradingJob.objects.get(attempt=attempt)
        with patch("attempts.grading_jobs.mark_attempt", side_effect=RuntimeError("SECRET")):
            with self.assertRaises(Retry) as raised:
                grade_attempt.run(job.pk)
        self.assertNotIn("SECRET", str(raised.exception))
        self.assertEqual(AttemptGradingJob.objects.get(pk=job.pk).state, AttemptGradingJob.State.RETRY_PENDING)

    def test_worker_crash_claim_lease_is_reclaimed_and_old_token_cannot_grade(self):
        attempt, _, _, _, _ = self.submitted()
        job = AttemptGradingJob.objects.get(attempt=attempt)
        old = claim_job(job.pk)
        self.assertIsNotNone(old)
        self.assertIsNone(claim_job(job.pk))
        AttemptGradingJob.objects.filter(pk=job.pk).update(lease_expires_at=timezone.now() - timedelta(seconds=1))
        new = claim_job(job.pk)
        self.assertNotEqual(new, old)
        self.assertFalse(grade_claim(job.pk, old))
        self.assertTrue(grade_claim(job.pk, new))
        self.assertEqual(Result.objects.filter(attempt=attempt).count(), 1)

    def test_redispatch_selects_pending_due_retry_and_stale_processing_only(self):
        attempt, _, _, _, _ = self.submitted()
        job = AttemptGradingJob.objects.get(attempt=attempt)
        for state, changes in (
            (AttemptGradingJob.State.PENDING, {}),
            (AttemptGradingJob.State.RETRY_PENDING, {"next_retry_at": timezone.now() - timedelta(seconds=1)}),
            (AttemptGradingJob.State.PROCESSING, {"lease_expires_at": timezone.now() - timedelta(seconds=1)}),
        ):
            AttemptGradingJob.objects.filter(pk=job.pk).update(state=state, **changes)
            self.publish.reset_mock()
            call_command("redispatch_grading_jobs", "--once", "--batch-size", "1", stdout=io.StringIO())
            self.publish.assert_called_once_with(job.pk)
        AttemptGradingJob.objects.filter(pk=job.pk).update(lease_expires_at=timezone.now() + timedelta(minutes=10))
        self.publish.reset_mock()
        call_command("redispatch_grading_jobs", stdout=io.StringIO())
        self.publish.assert_not_called()

    def test_foreign_tenant_attempt_or_existing_result_is_rejected_without_grading(self):
        attempt, _, _, _, _ = self.submitted()
        job = AttemptGradingJob.objects.get(attempt=attempt)
        Attempt.objects.filter(pk=attempt.pk).update(institution=self.other_school)
        with patch("attempts.grading_jobs.mark_attempt") as mark:
            self.assertEqual(process_grading_job(job.pk)[0], "ignored")
        mark.assert_not_called()
        self.assertFalse(Result.objects.filter(attempt=attempt).exists())
        self.assertEqual(AttemptGradingJob.objects.get(pk=job.pk).failure_code, AttemptGradingJob.FailureCode.INVALID_STATE)

    def test_foreign_existing_result_does_not_get_reused(self):
        attempt, _, _, _, _ = self.submitted()
        job = AttemptGradingJob.objects.get(attempt=attempt)
        Result.objects.create(attempt=attempt, institution=self.other_school, candidate=self.foreign_candidate,
            assessment=self.foreign_assessment, total_marks=3, marks_obtained=0, pass_mark=0,
            marked_at=timezone.now())
        self.assertEqual(process_grading_job(job.pk)[0], "invalid_state")
        self.assertEqual(AttemptGradingJob.objects.get(pk=job.pk).state, AttemptGradingJob.State.RETRY_PENDING)

    def test_unaccepted_attempt_and_malformed_task_payload_never_grade(self):
        attempt, _ = self.start_quick()
        job = AttemptGradingJob.objects.create(attempt=attempt)
        with patch("attempts.grading_jobs.mark_attempt") as mark:
            self.assertEqual(process_grading_job(job.pk)[0], "ignored")
            for value in (None, "1", True, -1, {"private": "data"}):
                self.assertEqual(process_grading_job(value)[0], "ignored")
        mark.assert_not_called()
        self.assertFalse(Result.objects.exists())

    def test_legacy_terminal_without_job_retains_deliberate_synchronous_repair(self):
        attempt, _ = self.start_quick()
        Attempt.objects.filter(pk=attempt.pk).update(status=Attempt.Status.EXPIRED,
            submitted_at=None, expires_at=timezone.now() - timedelta(seconds=1))
        client = self.quick_client()
        response = client.get(f"/api/v1/quick-exam/attempt/{attempt.pk}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["grading_status"], "complete")
        self.assertEqual(AttemptGradingJob.objects.get(attempt=attempt).state, AttemptGradingJob.State.COMPLETED)
        self.assertEqual(Result.objects.filter(attempt=attempt).count(), 1)

    def test_due_get_accepts_expiry_without_inline_grading_and_manual_submit_still_409(self):
        attempt, _ = self.start_quick()
        Attempt.objects.filter(pk=attempt.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        client = self.quick_client()
        base = f"/api/v1/quick-exam/attempt/{attempt.pk}/"
        with patch("results.services.mark_attempt", side_effect=AssertionError("Expiry HTTP must not grade")):
            response = client.get(base)
            self.assertEqual(response.data["status"], Attempt.Status.EXPIRED)
            self.assertEqual(response.data["grading_status"], "pending")
            self.assertEqual(client.post(base + "submit/", {}, format="json").status_code, 409)
        self.assertEqual(self.completion_events(attempt).count(), 1)
        self.assertFalse(Result.objects.filter(attempt=attempt).exists())

    def test_completion_job_write_failure_rolls_back_worker_result_but_not_acceptance(self):
        attempt, _, _, _, _ = self.submitted()
        job = AttemptGradingJob.objects.get(attempt=attempt)
        original = AttemptGradingJob.save

        def fail(instance, *args, **kwargs):
            if instance.state == AttemptGradingJob.State.COMPLETED:
                raise RuntimeError("injected")
            return original(instance, *args, **kwargs)

        with patch.object(AttemptGradingJob, "save", new=fail):
            self.assertEqual(process_grading_job(job.pk)[0], "retry_pending")
        self.assertFalse(Result.objects.filter(attempt=attempt).exists())
        self.assertEqual(Attempt.objects.get(pk=attempt.pk).status, Attempt.Status.SUBMITTED)

    def test_summary_counts_use_one_query_and_reconcile(self):
        attempt, _ = self.start_quick()
        request = SimpleNamespace(auth=None)
        with self.assertNumQueries(1):
            data = CandidateAttemptSerializer(attempt, context={"request": request}).data
        self.assertEqual(data["total_questions"], 3)
        self.assertEqual(data["answered_count"], 0)
        self.assertEqual(data["unanswered_count"], 3)
        self.assertEqual(data["marked_for_review_count"], 0)

    def test_navigation_queries_are_bounded_with_one_hundred_questions(self):
        Assessment.objects.filter(pk=self.quick_assessment.pk).update(status=Assessment.Status.DRAFT)
        self.quick_assessment.status = Assessment.Status.DRAFT
        for position in range(4, 101):
            question = self.make_question(self, self.school, self.subject, self.mcq.question_type,
                f"Navigation question {position}", 1)
            AssessmentQuestion.objects.create(assessment=self.quick_assessment, question=question, order=position, marks=1)
        attempt_fixtures.finish_fixture_exam(self.quick_assessment)
        attempt, _ = self.start_quick()
        client = self.quick_client()
        with CaptureQueriesContext(connection) as captured:
            response = client.get(f"/api/v1/quick-exam/attempt/{attempt.pk}/questions/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 100)
        answer_queries = [item["sql"] for item in captured.captured_queries
                          if "attempts_answer" in item["sql"].lower()]
        self.assertEqual(len(answer_queries), 1)

    def test_hundred_question_grading_batches_reads_and_result_detail_writes(self):
        Assessment.objects.filter(pk=self.quick_assessment.pk).update(status=Assessment.Status.DRAFT)
        self.quick_assessment.status = Assessment.Status.DRAFT
        for position in range(4, 101):
            question = self.make_question(self, self.school, self.subject, self.mcq.question_type,
                f"Grade batch question {position}", 1)
            AssessmentQuestion.objects.create(assessment=self.quick_assessment, question=question, order=position, marks=1)
        attempt_fixtures.finish_fixture_exam(self.quick_assessment)
        attempt, _ = self.start_quick()
        rows = list(attempt.attempt_questions.select_related("question").prefetch_related("question__options"))
        self.assertEqual(len(rows), 100)
        answers = Answer.objects.bulk_create([Answer(attempt=attempt, question_id=row.question_id,
                                                     answered_at=timezone.now()) for row in rows])
        AnswerSelection.objects.bulk_create([AnswerSelection(answer=answer, option=option)
            for row, answer in zip(rows, answers) for option in row.question.options.all() if option.is_correct])
        client = self.quick_client()
        response = client.post(f"/api/v1/quick-exam/attempt/{attempt.pk}/submit/", {}, format="json")
        self.assertEqual(response.status_code, 200)
        job = AttemptGradingJob.objects.get(attempt=attempt)
        with CaptureQueriesContext(connection) as captured:
            self.assertEqual(process_grading_job(job.pk)[0], "complete")
        result = Result.objects.get(attempt=attempt)
        self.assertEqual(result.marks_obtained, Decimal("100.00"))
        self.assertEqual(result.total_marks, Decimal("100.00"))
        self.assertEqual(result.questions.filter(status=ResultQuestion.Status.CORRECT).count(), 100)
        self.assertEqual(result.questions.count(), 100)
        detail_inserts = [row["sql"] for row in captured.captured_queries
            if row["sql"].lstrip().upper().startswith("INSERT") and "results_resultquestion" in row["sql"].lower()]
        self.assertEqual(len(detail_inserts), 1)
        statements = [row["sql"] for row in captured.captured_queries if row["sql"].lstrip().upper().startswith(("SELECT", "INSERT", "UPDATE", "DELETE"))]
        self.assertLessEqual(len(statements), 45, "grading must not perform one SQL round trip per question")
        print(f"100-question grading SQL statements: {len(statements)}")
        ids = set(result.questions.values_list("pk", flat=True))
        from results.services import mark_attempt
        mark_attempt(attempt.pk)
        self.assertEqual(set(result.questions.values_list("pk", flat=True)), ids)

    def test_fresh_start_serializes_exact_snapshot_count_without_another_query(self):
        from .serializers import StartAttemptResponseSerializer
        attempt, _ = self.start_quick()
        with CaptureQueriesContext(connection) as captured:
            data = StartAttemptResponseSerializer(attempt).data
        self.assertEqual(data["total_questions"], 3)
        self.assertEqual(attempt.attempt_questions.count(), 3)
        self.assertFalse(any("attempts_attemptquestion" in row["sql"].lower()
                             for row in captured.captured_queries))
        # A resumed/read-from-database attempt still checks its real snapshots.
        restored = Attempt.objects.select_related("assessment").get(pk=attempt.pk)
        self.assertEqual(StartAttemptResponseSerializer(restored).data["total_questions"], 3)

    def test_start_reuses_prefetched_options_and_batches_option_writes(self):
        with CaptureQueriesContext(connection) as captured:
            attempt, _ = self.start_quick()
        rows = list(attempt.attempt_questions.order_by("order"))
        self.assertEqual({row.question_id for row in rows}, {self.mcq.pk, self.multi.pk, self.truefalse.pk})
        self.assertEqual([row.order for row in rows], [1, 2, 3])
        for row in rows:
            options = list(row.ordered_options.order_by("order"))
            self.assertEqual({option.option_id for option in options}, set(row.question.options.values_list("pk", flat=True)))
            self.assertEqual([option.order for option in options], list(range(1, len(options) + 1)))
            self.assertEqual(row.marks_available, Decimal("1.00"))
        # PostgreSQL writes questions and options in one WITH ... INSERT statement.
        inserts = [item["sql"] for item in captured.captured_queries
                   if 'insert into "attempts_attemptquestionoption"' in item["sql"].lower()]
        self.assertEqual(len(inserts), 1)
        option_reads = [item["sql"] for item in captured.captured_queries
                        if item["sql"].lstrip().upper().startswith("SELECT") and "questions_questionoption" in item["sql"].lower()]
        self.assertEqual(len(option_reads), 1)


@skipUnlessDBFeature("has_select_for_update")
@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class AsyncGradingConcurrencyTests(acceptance_fixtures.AcceptanceFixtures, TransactionTestCase):
    def setUp(self):
        cache.clear()
        quick_fixtures.QuickSessionTests.setUpTestData.__func__(type(self))
        self.publisher = patch("attempts.grading_jobs.dispatch_grading_job", return_value=True)
        self.publish = self.publisher.start()
        self.addCleanup(self.publisher.stop)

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
            futures = [pool.submit(self.worker, lambda op=op: execute(op)) for op in operations]
            return [future.result(timeout=15) for future in futures]

    def test_simultaneous_http_submit_accepts_once_then_concurrent_workers_grade_once(self):
        attempt, _ = self.start_quick()
        def submit():
            return self.quick_client().post(f"/api/v1/quick-exam/attempt/{attempt.pk}/submit/", {}, format="json")
        responses = self.race([submit, submit])
        self.assertEqual([r.status_code for r in responses], [200, 200])
        self.assertEqual(self.completion_events(attempt).count(), 1)
        job = AttemptGradingJob.objects.get(attempt=attempt)
        self.assertFalse(Result.objects.filter(attempt=attempt).exists())
        outcomes = self.race([lambda: process_grading_job(job.pk), lambda: process_grading_job(job.pk)])
        self.assertEqual(sorted(row[0] for row in outcomes), ["complete", "ignored"])
        result = Result.objects.get(attempt=attempt)
        self.assertEqual(result.questions.count(), 3)
        self.assertEqual(AuditEvent.objects.filter(event_type=AuditEvent.Type.RESULT_MARKED,
            resource_id=str(result.pk)).count(), 1)

    def test_broker_failure_happens_after_real_commit_and_leaves_recoverable_job(self):
        self.publisher.stop()
        attempt, _ = self.start_quick()
        def fail(*args, **kwargs):
            self.assertTrue(connection.get_autocommit())
            def check():
                self.assertEqual(Attempt.objects.get(pk=attempt.pk).status, Attempt.Status.SUBMITTED)
                self.assertTrue(AttemptGradingJob.objects.filter(attempt=attempt).exists())
            with ThreadPoolExecutor(max_workers=1) as pool:
                pool.submit(self.worker, check).result(timeout=5)
            raise RuntimeError("redis://secret-password-must-not-be-logged")
        with patch("attempts.tasks.grade_attempt.apply_async", side_effect=fail) as failed_publish:
            with self.assertLogs("madaar.grading", level="WARNING") as logs:
                response = self.quick_client().post(f"/api/v1/quick-exam/attempt/{attempt.pk}/submit/", {}, format="json")
        failed_publish.assert_called_once()
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("secret-password", " ".join(logs.output))
        job = AttemptGradingJob.objects.get(attempt=attempt)
        self.assertTrue(eligible_jobs().filter(pk=job.pk).exists())
        # The command may have been loaded by an earlier test while the module
        # dispatcher was mocked. Restore its imported alias for this real
        # publication/recovery test; stopping the module patch cannot do that.
        with patch("attempts.management.commands.redispatch_grading_jobs.dispatch_grading_job", dispatch_grading_job), \
                patch("attempts.tasks.grade_attempt.apply_async") as publish:
            call_command("redispatch_grading_jobs", "--once", stdout=io.StringIO())
        publish.assert_called_once()
        self.assertEqual(publish.call_args.kwargs["args"], [job.pk])

    def test_submission_database_failure_does_not_dispatch_or_accept(self):
        attempt, _ = self.start_quick()
        with patch("attempts.services.AttemptGradingJob.objects.get_or_create", side_effect=RuntimeError("injected")):
            with self.assertRaises(RuntimeError):
                self.quick_client().post(f"/api/v1/quick-exam/attempt/{attempt.pk}/submit/", {}, format="json")
        self.assert_unaccepted(attempt)
        self.publish.assert_not_called()

    def test_expiry_get_races_manual_submit_with_one_job_and_one_event(self):
        attempt, _ = self.start_quick()
        Attempt.objects.filter(pk=attempt.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        base = f"/api/v1/quick-exam/attempt/{attempt.pk}/"
        outcomes = self.race([
            lambda: self.quick_client().get(base),
            lambda: self.quick_client().post(base + "submit/", {}, format="json"),
        ])
        self.assertEqual([row.status_code for row in outcomes], [200, 409])
        self.assertEqual(AttemptGradingJob.objects.filter(attempt=attempt).count(), 1)
        self.assertEqual(self.completion_events(attempt).count(), 1)
        self.assertFalse(Result.objects.filter(attempt=attempt).exists())

    def test_pending_get_during_worker_grading_reads_committed_state_without_waiting(self):
        attempt, context = self.start_quick()
        closed, _, job = accept_attempt(attempt, reason=CompletionReason.MANUAL, context=context)
        entered, release = Event(), Event()
        from results.services import _question_mark
        def hold():
            def mark(*args, **kwargs):
                entered.set()
                if not release.wait(10):
                    raise AssertionError("worker not released")
                return _question_mark(*args, **kwargs)
            with patch("results.services._question_mark", side_effect=mark):
                return process_grading_job(job.pk)
        def read():
            client = self.quick_client()
            response = client.get(f"/api/v1/quick-exam/attempt/{attempt.pk}/")
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(response.data["status"], closed.status)
            self.assertEqual(response.data["grading_status"], "processing")
            self.assertIsNone(response.data["immediate_score"])
            self.assertFalse(Result.objects.filter(attempt=attempt).exists())
        with ThreadPoolExecutor(max_workers=2) as pool:
            held = pool.submit(self.worker, hold)
            try:
                self.assertTrue(entered.wait(10))
                pool.submit(self.worker, read).result(timeout=5)
            finally:
                release.set()
            self.assertEqual(held.result(timeout=10)[0], "complete")
