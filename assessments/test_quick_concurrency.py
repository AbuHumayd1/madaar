"""CAP-3 lock properties require committed fixtures and independent DB connections."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from datetime import timedelta
from threading import Barrier, Event
from unittest.mock import patch

from django.contrib.auth.hashers import make_password
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import connections, connection, transaction
from django.test import TransactionTestCase, override_settings, skipUnlessDBFeature
from django.test.utils import CaptureQueriesContext
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied
from rest_framework.test import APIClient

from attempts.models import Attempt, AttemptGradingJob, AttemptQuestion
from attempts.grading_jobs import process_grading_job
from attempts.services import CompletionReason, finalize_attempt, lock_access_attempt, start_access_attempt
from attempts import tests as attempt_tests
from audit.models import AuditEvent
from candidates.models import Candidate
from institutions.models import Institution
from results.models import Result, ResultQuestion
from .models import AssessmentCandidate, QuickExamCredential
from .quick_services import configure_quick_access, reset_credential, revoke_credential
from .quick_sessions import COOKIE_NAME, logout_session, resolve_session, verify_and_create_session
from . import test_quick_sessions as quick_tests


@skipUnlessDBFeature("has_select_for_update")
@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class QuickExecutionLockTests(TransactionTestCase):
    PIN = quick_tests.QuickSessionTests.PIN
    make_question = staticmethod(attempt_tests.CandidateAttemptAPITests.make_question)
    make_assessment = staticmethod(attempt_tests.CandidateAttemptAPITests.make_assessment)

    def setUp(self):
        cache.clear()
        publisher = patch("attempts.grading_jobs.dispatch_grading_job", return_value=True)
        publisher.start()
        self.addCleanup(publisher.stop)
        quick_tests.QuickSessionTests.setUpTestData.__func__(type(self))
        second = Candidate.objects.create(institution=self.school, candidate_id="QUICK-CAP3-002",
                                           first_name="Second", last_name="Learner")
        AssessmentCandidate.objects.create(assessment=self.quick_assessment, candidate=second, assigned_by=self.admin)
        QuickExamCredential.objects.create(configuration=self.configuration, candidate=second,
                                           pin_hash=make_password(quick_tests.QuickSessionTests.PIN))
        self.candidates = [self.quick_candidate, second]
        self.tokens = [
            verify_and_create_session(self.configuration.exam_code, candidate.candidate_id, quick_tests.QuickSessionTests.PIN)[1]
            for candidate in self.candidates
        ]

    @staticmethod
    def worker(operation):
        connections.close_all()
        try:
            return operation()
        finally:
            connections.close_all()

    def start(self, index):
        return start_access_attempt(resolve_session(token=self.tokens[index]))

    def submit(self, index, attempt_id):
        client = APIClient(enforce_csrf_checks=True)
        csrf = client.get("/api/v1/auth/csrf/").data["csrfToken"]
        client.defaults["HTTP_X_CSRFTOKEN"] = csrf
        client.cookies[COOKIE_NAME] = self.tokens[index]
        return client.post(f"/api/v1/quick-exam/attempt/{attempt_id}/submit/", {}, format="json")

    def grade(self, attempt_id):
        outcome, _ = process_grading_job(AttemptGradingJob.objects.get(attempt_id=attempt_id).pk)
        self.assertIn(outcome, ("complete", "ignored"))

    def while_paused(self, holder, independent):
        entered, release = Event(), Event()

        def pause():
            entered.set()
            if not release.wait(10):
                raise AssertionError("Timed out waiting to release held transaction.")

        with ThreadPoolExecutor(max_workers=2) as pool:
            held = pool.submit(self.worker, lambda: holder(pause))
            try:
                self.assertTrue(entered.wait(10), "Holder did not reach its critical section.")
                other = pool.submit(self.worker, independent)
                result = other.result(timeout=5)
            finally:
                release.set()
            held.result(timeout=10)
        return result

    def test_independent_sessions_validate_while_first_transaction_remains_open(self):
        def holder(pause):
            with transaction.atomic():
                context = resolve_session(token=self.tokens[0], lock=True)
                self.assertEqual(context.candidate.pk, self.candidates[0].pk)
                pause()

        def other():
            with transaction.atomic():
                return resolve_session(token=self.tokens[1], lock=True).candidate.pk

        self.assertEqual(self.while_paused(holder, other), self.candidates[1].pk)

    def test_different_candidate_start_progresses_while_first_copies_questions(self):
        original = AttemptQuestion.objects.bulk_create

        def holder(pause):
            def create(rows, **kwargs):
                if rows and rows[0].attempt.candidate_id == self.candidates[0].pk:
                    pause()
                return original(rows, **kwargs)
            with patch("attempts.services.AttemptQuestion.objects.bulk_create", side_effect=create):
                self.start(0)

        second, created = self.while_paused(holder, lambda: self.start(1))
        self.assertTrue(created)
        self.assertEqual(Attempt.objects.filter(assessment=self.quick_assessment).count(), 2)
        self.assertEqual(second.attempt_questions.count(), 3)
        for attempt in Attempt.objects.filter(assessment=self.quick_assessment):
            self.assertEqual(attempt.attempt_questions.count(), 3)
            self.assertEqual(attempt.expires_at - attempt.started_at,
                             timedelta(minutes=self.quick_assessment.duration_minutes))

    def test_independent_submission_and_get_progress_while_first_is_marking(self):
        attempts = [self.start(index)[0] for index in range(2)]
        from results.services import _question_mark
        first_id = attempts[0].pk

        def holder(pause):
            def mark(attempt, row):
                if attempt.pk == first_id:
                    pause()
                return _question_mark(attempt, row)
            with patch("results.services._question_mark", side_effect=mark):
                response = self.submit(0, first_id)
                self.assertEqual(response.status_code, 200, response.data)
                self.grade(first_id)

        def other():
            client = APIClient()
            client.cookies[COOKIE_NAME] = self.tokens[1]
            response = client.get(f"/api/v1/quick-exam/attempt/{attempts[1].pk}/")
            self.assertEqual(response.status_code, 200, response.data)
            response = self.submit(1, attempts[1].pk)
            self.grade(attempts[1].pk)
            return response

        response = self.while_paused(holder, other)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(Result.objects.filter(assessment=self.quick_assessment).count(), 2)
        self.assertEqual(ResultQuestion.objects.filter(result__assessment=self.quick_assessment).count(), 6)

    def race(self, operations):
        barrier = Barrier(len(operations))

        def run(operation):
            barrier.wait(timeout=10)
            return operation()

        with ThreadPoolExecutor(max_workers=len(operations)) as pool:
            futures = [pool.submit(self.worker, lambda operation=op: run(operation)) for op in operations]
            return [future.result(timeout=15) for future in futures]

    def test_same_attempt_full_quick_submissions_are_idempotent(self):
        attempt = self.start(0)[0]
        responses = self.race([lambda: self.submit(0, attempt.pk)] * 2)
        self.assertEqual([response.status_code for response in responses], [200, 200])
        self.grade(attempt.pk)
        self.assertEqual(Result.objects.filter(attempt=attempt).count(), 1)
        self.assertEqual(ResultQuestion.objects.filter(result__attempt=attempt).count(), 3)
        self.assertEqual(AuditEvent.objects.filter(resource_type=Attempt._meta.label_lower,
            resource_id=str(attempt.pk), event_type=AuditEvent.Type.ATTEMPT_SUBMITTED).count(), 1)

    def test_manual_and_expiry_race_has_one_result_and_deadline_wins(self):
        attempt = self.start(0)[0]
        after_deadline = attempt.expires_at + timedelta(seconds=1)
        outcomes = self.race([
            lambda: finalize_attempt(attempt.pk, reason=CompletionReason.MANUAL, now=after_deadline)[1],
            lambda: finalize_attempt(attempt.pk, reason=CompletionReason.TIME_EXPIRED, now=after_deadline)[1],
        ])
        self.assertEqual(sorted(outcomes), [False, True])
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, Attempt.Status.EXPIRED)
        self.assertEqual(Result.objects.filter(attempt=attempt).count(), 1)
        self.assertEqual(ResultQuestion.objects.filter(result__attempt=attempt).count(), 3)

    def test_marking_failure_rolls_back_completion_and_all_result_rows(self):
        attempt = self.start(0)[0]
        original = ResultQuestion.objects.bulk_create

        def fail(rows, *args, **kwargs):
            self.assertGreater(len(rows), 1)
            original(rows[:1], *args, **kwargs)
            raise RuntimeError("Injected marking failure")

        with patch("results.services.ResultQuestion.objects.bulk_create", side_effect=fail):
            with self.assertRaisesMessage(RuntimeError, "Injected marking failure"):
                with transaction.atomic():
                    owned = lock_access_attempt(resolve_session(token=self.tokens[0]), attempt.pk)
                    finalize_attempt(owned, reason=CompletionReason.MANUAL)
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, Attempt.Status.IN_PROGRESS)
        self.assertIsNone(attempt.submitted_at)
        self.assertFalse(Result.objects.filter(attempt=attempt).exists())
        self.assertFalse(ResultQuestion.objects.exists())
        self.assertEqual(self.submit(0, attempt.pk).status_code, 200)
        self.grade(attempt.pk)

    def assert_writer_waits_for_validated_operation(self, writer):
        entered, release, writer_entered = Event(), Event(), Event()

        def holder():
            with transaction.atomic():
                resolve_session(token=self.tokens[0], lock=True)
                entered.set()
                if not release.wait(10):
                    raise AssertionError("Holder was not released.")

        def invalidate():
            writer_entered.set()
            writer()

        with ThreadPoolExecutor(max_workers=2) as pool:
            held = pool.submit(self.worker, holder)
            try:
                self.assertTrue(entered.wait(10))
                changed = pool.submit(self.worker, invalidate)
                self.assertTrue(writer_entered.wait(10))
                with self.assertRaises(TimeoutError):
                    changed.result(timeout=0.25)
            finally:
                release.set()
            held.result(timeout=10)
            changed.result(timeout=10)
        with self.assertRaises(AuthenticationFailed):
            resolve_session(token=self.tokens[0], lock=True)
        self.assertFalse(Attempt.objects.exists())

    def test_configuration_disable_waits_then_invalidates_session(self):
        self.assert_writer_waits_for_validated_operation(
            lambda: configure_quick_access(self.quick_assessment, self.admin, enabled=False))

    def test_reset_waits_then_invalidates_session(self):
        self.assert_writer_waits_for_validated_operation(
            lambda: reset_credential(self.configuration, self.quick_candidate, self.admin))

    def test_revoke_waits_then_invalidates_session(self):
        self.assert_writer_waits_for_validated_operation(
            lambda: revoke_credential(self.configuration, self.quick_candidate, self.admin))

    def test_takeover_waits_then_invalidates_session(self):
        self.assert_writer_waits_for_validated_operation(
            lambda: verify_and_create_session(self.configuration.exam_code,
                                               self.quick_candidate.candidate_id, quick_tests.QuickSessionTests.PIN))

    def test_logout_waits_then_invalidates_session(self):
        self.assert_writer_waits_for_validated_operation(lambda: logout_session(self.tokens[0]))

    def test_candidate_deactivation_waits_then_invalidates_session(self):
        self.assert_writer_waits_for_validated_operation(
            lambda: Candidate.objects.filter(pk=self.quick_candidate.pk).update(status="inactive"))

    def test_institution_deactivation_waits_then_invalidates_session(self):
        self.assert_writer_waits_for_validated_operation(
            lambda: Institution.objects.filter(pk=self.school.pk).update(is_active=False))

    def test_committing_disable_first_rejects_stale_context_before_attempt_creation(self):
        context = resolve_session(token=self.tokens[0])
        from .quick_services import _invalidate
        entered, release, reader_entered = Event(), Event(), Event()

        def pause_invalidation(*args, **kwargs):
            entered.set()
            if not release.wait(10):
                raise AssertionError("Invalidation was not released.")
            return _invalidate(*args, **kwargs)

        def writer():
            with patch("assessments.quick_services._invalidate", side_effect=pause_invalidation):
                configure_quick_access(self.quick_assessment, self.admin, enabled=False)

        def reader():
            reader_entered.set()
            with self.assertRaises(AuthenticationFailed):
                start_access_attempt(context)

        with ThreadPoolExecutor(max_workers=2) as pool:
            changed = pool.submit(self.worker, writer)
            try:
                self.assertTrue(entered.wait(10))
                started = pool.submit(self.worker, reader)
                self.assertTrue(reader_entered.wait(10))
                with self.assertRaises(TimeoutError):
                    started.result(timeout=0.25)
            finally:
                release.set()
            changed.result(timeout=10)
            started.result(timeout=10)
        self.assertFalse(Attempt.objects.exists())

    def assert_execution_lock_scope(self, force_fallback=False):
        with patch.object(connection.features, "has_select_for_update_of",
                          False if force_fallback else connection.features.has_select_for_update_of):
            with CaptureQueriesContext(connection) as queries:
                attempt = self.start(0)[0]
                with transaction.atomic():
                    context = resolve_session(token=self.tokens[0])
                    lock_access_attempt(context, attempt.pk)
                    finalize_attempt(attempt.pk, reason=CompletionReason.MANUAL)
        statements = [row["sql"] for row in queries if "FOR UPDATE" in row["sql"].upper()]
        self.assertTrue(any("attempts_attempt" in sql for sql in statements))
        for sql in statements:
            shared_tables = ("assessments_assessment", "assessments_quickexamconfiguration",
                             "institutions_institution", "candidates_candidate", "questions_question")
            if "JOIN" in sql.upper() and any(table in sql.lower() for table in shared_tables):
                tail = sql.upper().split("FOR UPDATE", 1)[1]
                self.assertIn(" OF ", tail)
                self.assertNotIn("ASSESSMENTS_ASSESSMENT", tail)
                self.assertNotIn("INSTITUTIONS_INSTITUTION", tail)
                self.assertNotIn("CANDIDATES_CANDIDATE", tail)
            else:
                self.assertNotIn("assessments_assessment", sql)
                self.assertNotIn("assessments_quickexamconfiguration", sql)
                self.assertNotIn("institutions_institution", sql)
                self.assertNotIn("questions_question", sql)
        self.assertEqual(Result.objects.filter(attempt=attempt).count(), 1)

    def test_execution_sql_locks_only_mutable_rows(self):
        self.assert_execution_lock_scope()

    def test_backend_without_of_uses_join_free_exclusive_queries(self):
        self.assert_execution_lock_scope(force_fallback=True)

    def assert_lifecycle_writer_first_rejects_start(self, mutate, reason):
        context = resolve_session(token=self.tokens[0])
        entered, release, reader_entered = Event(), Event(), Event()

        def writer():
            with transaction.atomic():
                mutate()
                entered.set()
                if not release.wait(10):
                    raise AssertionError("Lifecycle writer was not released.")

        def reader():
            reader_entered.set()
            with self.assertRaises(PermissionDenied) as error:
                start_access_attempt(context)
            self.assertEqual(error.exception.get_codes(), reason)

        with ThreadPoolExecutor(max_workers=2) as pool:
            changed = pool.submit(self.worker, writer)
            try:
                self.assertTrue(entered.wait(10))
                started = pool.submit(self.worker, reader)
                self.assertTrue(reader_entered.wait(10))
                with self.assertRaises(TimeoutError):
                    started.result(timeout=0.25)
            finally:
                release.set()
            changed.result(timeout=10)
            started.result(timeout=10)
        self.assertFalse(Attempt.objects.exists())

    def test_assignment_removal_first_rejects_start(self):
        self.assert_lifecycle_writer_first_rejects_start(
            lambda: AssessmentCandidate.objects.get(
                assessment=self.quick_assessment, candidate=self.quick_candidate).delete(),
            "not_eligible",
        )

    def test_assessment_archival_first_rejects_start(self):
        def archive():
            assessment = type(self.quick_assessment).objects.get(pk=self.quick_assessment.pk)
            assessment.status = assessment.Status.ARCHIVED
            assessment.save(update_fields=("status", "updated_at"))
        self.assert_lifecycle_writer_first_rejects_start(archive, "not_open")

    def test_revision_and_option_content_remain_immutable_during_snapshot_copy(self):
        original = AttemptQuestion.objects.bulk_create

        def holder(pause):
            def create(rows, **kwargs):
                pause()
                return original(rows, **kwargs)
            with patch("attempts.services.AttemptQuestion.objects.bulk_create", side_effect=create):
                self.start(0)

        def immutable_writer():
            question = type(self.mcq).objects.get(pk=self.mcq.pk)
            original_text = question.text
            question.text = "Attempted concurrent content mutation"
            with self.assertRaises(ValidationError):
                question.save()
            option = question.options.first()
            original_option_text = option.text
            option.text = "Attempted concurrent option mutation"
            with self.assertRaises(ValidationError):
                option.save()
            question.refresh_from_db()
            option.refresh_from_db()
            self.assertEqual(question.text, original_text)
            self.assertEqual(option.text, original_option_text)

        self.while_paused(holder, immutable_writer)
        attempt = Attempt.objects.get(candidate=self.quick_candidate, assessment=self.quick_assessment)
        self.assertEqual(attempt.attempt_questions.count(), 3)


    def quick_get(self, attempt, suffix="", *, token=None):
        client = APIClient()
        client.cookies[COOKIE_NAME] = token or self.tokens[0]
        return client.get(f"/api/v1/quick-exam/attempt/{attempt.pk}/" + suffix)

    def test_cap5_same_session_reads_complete_while_first_prepares_response(self):
        attempt = self.start(0)[0]
        from attempts.services import recheck_access_attempt
        from threading import get_ident

        def holder(pause):
            owner = get_ident()

            def check(*args, **kwargs):
                if get_ident() == owner:
                    pause()
                return recheck_access_attempt(*args, **kwargs)

            with patch("attempts.views.recheck_access_attempt", side_effect=check):
                response = self.quick_get(attempt)
                self.assertEqual(response.status_code, 200, response.data)

        response = self.while_paused(holder, lambda: self.quick_get(attempt, "questions/"))
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(len(response.data), 3)

    def test_cap5_same_candidate_gets_see_committed_state_while_submission_grades(self):
        self.quick_assessment.show_score_immediately = True
        attempt_tests.save_prepared_fixture(self.quick_assessment, update_fields={"show_score_immediately"})
        attempt = self.start(0)[0]
        original = ResultQuestion.objects.bulk_create

        def holder(pause):
            def write(rows, *args, **kwargs):
                if rows and rows[0].result.attempt_id == attempt.pk:
                    first = original(rows[:1], *args, **kwargs)
                    # Acceptance is committed; Result and at least one detail
                    # are still uncommitted and must remain invisible.
                    pause()
                    return first + original(rows[1:], *args, **kwargs)
                return original(rows, *args, **kwargs)
            with patch("results.services.ResultQuestion.objects.bulk_create", side_effect=write):
                response = self.submit(0, attempt.pk)
                self.assertEqual(response.status_code, 200, response.data)
                self.grade(attempt.pk)

        def reads():
            summary = self.quick_get(attempt)
            self.assertEqual(summary.status_code, 200, summary.data)
            self.assertEqual(summary.data["status"], Attempt.Status.SUBMITTED)
            self.assertIsNotNone(summary.data["submitted_at"])
            self.assertIsNone(summary.data["immediate_score"])
            for suffix in ("questions/", f"questions/{self.mcq.pk}/", "integrity/"):
                response = self.quick_get(attempt, suffix)
                self.assertEqual(response.status_code, 200, response.data)
            client = APIClient()
            client.cookies[COOKIE_NAME] = self.tokens[0]
            for route in ("attempt/", "session/"):
                response = client.get("/api/v1/quick-exam/" + route)
                self.assertEqual(response.status_code, 200, response.data)
            self.assertFalse(Result.objects.filter(attempt=attempt).exists())
            self.assertFalse(ResultQuestion.objects.filter(result__attempt=attempt).exists())

        self.while_paused(holder, reads)
        summary = self.quick_get(attempt)
        self.assertEqual(summary.data["status"], Attempt.Status.SUBMITTED)
        self.assertIsNotNone(summary.data["submitted_at"])
        self.assertIsNotNone(summary.data["immediate_score"])
        self.assertEqual(Result.objects.filter(attempt=attempt).count(), 1)
        self.assertEqual(ResultQuestion.objects.filter(result__attempt=attempt).count(), 3)

    def assert_cap5_invalidation_discards_prepared_read(self, writer, *, repeatable_read=False):
        attempt = self.start(0)[0]
        from attempts.services import recheck_access_attempt

        def holder(pause):
            if repeatable_read:
                with connection.cursor() as cursor:
                    cursor.execute("SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            try:
                def check(*args, **kwargs):
                    pause()
                    return recheck_access_attempt(*args, **kwargs)
                with patch("attempts.views.recheck_access_attempt", side_effect=check):
                    response = self.quick_get(attempt, f"questions/{self.mcq.pk}/")
                self.assertEqual(response.status_code, 401, response.data)
                self.assertEqual(set(response.data), {"detail"})
            finally:
                if repeatable_read:
                    with connection.cursor() as cursor:
                        cursor.execute("SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")

        # The writer must commit before we release the prepared read.
        self.while_paused(holder, writer)
        self.assertFalse(Result.objects.filter(attempt=attempt).exists())

    def test_cap5_reset_commits_during_read_and_final_check_rejects(self):
        self.assert_cap5_invalidation_discards_prepared_read(
            lambda: reset_credential(self.configuration, self.quick_candidate, self.admin))

    def test_cap5_revoke_commits_during_read_and_final_check_rejects(self):
        self.assert_cap5_invalidation_discards_prepared_read(
            lambda: revoke_credential(self.configuration, self.quick_candidate, self.admin))

    def test_cap5_logout_commits_during_read_and_final_check_rejects(self):
        self.assert_cap5_invalidation_discards_prepared_read(lambda: logout_session(self.tokens[0]))

    def test_cap5_takeover_commits_during_read_and_final_check_rejects(self):
        self.assert_cap5_invalidation_discards_prepared_read(
            lambda: verify_and_create_session(self.configuration.exam_code, self.quick_candidate.candidate_id, self.PIN))

    def test_cap5_candidate_deactivation_is_seen_at_final_check(self):
        self.assert_cap5_invalidation_discards_prepared_read(
            lambda: Candidate.objects.filter(pk=self.quick_candidate.pk).update(status=Candidate.Status.INACTIVE))

    def test_cap5_institution_deactivation_is_seen_at_final_check(self):
        self.assert_cap5_invalidation_discards_prepared_read(
            lambda: Institution.objects.filter(pk=self.school.pk).update(is_active=False))

    def test_cap5_configuration_disable_is_seen_at_final_check(self):
        self.assert_cap5_invalidation_discards_prepared_read(
            lambda: configure_quick_access(self.quick_assessment, self.admin, enabled=False))

    def test_cap5_final_recheck_has_fresh_snapshot_even_under_mysql_repeatable_read(self):
        if connection.vendor != "mysql":
            self.skipTest("MySQL repeatable-read snapshot regression")
        self.assert_cap5_invalidation_discards_prepared_read(
            lambda: revoke_credential(self.configuration, self.quick_candidate, self.admin),
            repeatable_read=True,
        )

    def test_cap5_ordinary_get_sql_has_no_exclusive_or_shared_locks(self):
        attempt = self.start(0)[0]
        with CaptureQueriesContext(connection) as captured:
            for suffix in ("", "questions/", f"questions/{self.mcq.pk}/", "integrity/"):
                response = self.quick_get(attempt, suffix)
                self.assertEqual(response.status_code, 200, response.data)
            client = APIClient()
            client.cookies[COOKIE_NAME] = self.tokens[0]
            for route in ("attempt/", "session/"):
                self.assertEqual(client.get("/api/v1/quick-exam/" + route).status_code, 200)
        for item in captured.captured_queries:
            sql = item["sql"].upper()
            for locking_clause in ("FOR UPDATE", "FOR SHARE", "LOCK IN SHARE MODE"):
                self.assertNotIn(locking_clause, sql)

    def test_cap5_expiry_get_retains_mutation_locks_and_one_terminal_result(self):
        from django.utils import timezone
        attempt = self.start(0)[0]
        Attempt.objects.filter(pk=attempt.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        with CaptureQueriesContext(connection) as captured:
            first = self.quick_get(attempt)
        self.assertEqual(first.status_code, 200, first.data)
        self.assertEqual(first.data["status"], Attempt.Status.EXPIRED)
        self.assertTrue(any("FOR UPDATE" in query["sql"].upper() for query in captured.captured_queries))
        outcomes = self.race([lambda: self.quick_get(attempt)] * 2)
        self.assertEqual([r.status_code for r in outcomes], [200, 200])
        self.grade(attempt.pk)
        self.assertEqual(Result.objects.filter(attempt=attempt).count(), 1)
        self.assertEqual(ResultQuestion.objects.filter(result__attempt=attempt).count(), 3)
        self.assertEqual(AuditEvent.objects.filter(resource_type=Attempt._meta.label_lower,
            resource_id=str(attempt.pk), event_type=AuditEvent.Type.ATTEMPT_EXPIRED).count(), 1)

    def test_cap5_expiry_fallback_races_manual_submission_safely(self):
        from django.utils import timezone
        attempt = self.start(0)[0]
        Attempt.objects.filter(pk=attempt.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        outcomes = self.race([lambda: self.quick_get(attempt), lambda: self.submit(0, attempt.pk)])
        self.assertEqual([r.status_code for r in outcomes], [200, 409])
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, Attempt.Status.EXPIRED)
        self.grade(attempt.pk)
        self.assertEqual(Result.objects.filter(attempt=attempt).count(), 1)
        self.assertEqual(ResultQuestion.objects.filter(result__attempt=attempt).count(), 3)


    def test_cap5_autocommit_projections_are_fresh_without_transaction_roundtrips(self):
        from attempts.services import read_access_attempt, recheck_access_attempt
        if connection.vendor != "postgresql":
            self.skipTest("PostgreSQL consolidated committed projection")
        attempt = self.start(0)[0]
        self.assertTrue(connection.get_autocommit())
        self.assertFalse(connection.in_atomic_block)
        with CaptureQueriesContext(connection) as captured:
            context = resolve_session(token=self.tokens[0], identity_only=True)
            read = read_access_attempt(context, attempt.pk)
            final = recheck_access_attempt(context, attempt.pk, question_id=self.mcq.pk)
            self.assertEqual(read.assessment.title, self.quick_assessment.title)
            self.assertEqual(read.assessment.duration_minutes, self.quick_assessment.duration_minutes)
            self.assertEqual(read.assessment.assessment_type, self.quick_assessment.assessment_type)
            self.assertEqual(final.assessment.show_score_immediately, self.quick_assessment.show_score_immediately)
        sql = [row["sql"].lstrip() for row in captured]
        self.assertEqual(len(sql), 3)
        self.assertTrue(all(statement.upper().startswith("SELECT") for statement in sql))
        self.assertTrue(all("pin_hash" not in statement for statement in sql))
        self.assertTrue(connection.get_autocommit())
        logout_session(self.tokens[0])
        for operation in (read_access_attempt, recheck_access_attempt):
            with self.assertRaises(AuthenticationFailed):
                operation(context, attempt.pk)

    def test_cap5_read_boundary_refuses_an_outer_production_transaction(self):
        from attempts.services import read_access_attempt
        attempt = self.start(0)[0]
        context = resolve_session(token=self.tokens[0])
        with transaction.atomic():
            with self.assertRaisesMessage(RuntimeError, "durable atomic block"):
                read_access_attempt(context, attempt.pk)
