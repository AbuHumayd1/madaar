from datetime import timedelta

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from assessments.models import Assessment, AssessmentCandidate, AssessmentQuestion
from assessments import test_quick_sessions as quick
from attempts.models import Attempt, AttemptQuestion, AttemptQuestionOption, PreparedPaper
from attempts.services import prepare_papers
from candidates.models import Candidate


class PreparedPaperTests(TestCase):
    PIN, base = quick.QuickSessionTests.PIN, quick.QuickSessionTests.base
    make_question = quick.QuickSessionTests.__dict__["make_question"]
    make_assessment = quick.QuickSessionTests.__dict__["make_assessment"]
    setUpTestData = quick.QuickSessionTests.__dict__["setUpTestData"]
    setUp = quick.QuickSessionTests.setUp
    verify = quick.QuickSessionTests.verify
    login_quick = quick.QuickSessionTests.login_quick
    begin = quick.QuickSessionTests.begin

    def prepare(self):
        return prepare_papers(self.quick_assessment.pk)

    def start(self):
        return self.client.post(self.base + "start/", {}, format="json")

    def delivered(self, attempt):
        return [[row.question_id, str(row.marks_available),
                 list(row.ordered_options.order_by("order").values_list("option_id", flat=True))]
                for row in attempt.attempt_questions.order_by("order")]

    def force(self, model, pk, **values):
        """Write past the model freeze guards, as an out-of-band change would."""
        columns = ", ".join(f"{model._meta.get_field(name).column} = %s" for name in values)
        with connection.cursor() as cursor:
            cursor.execute(f"UPDATE {model._meta.db_table} SET {columns} WHERE id = %s", [*values.values(), pk])

    def update_exam(self, **values):
        self.force(Assessment, self.quick_assessment.pk, **values)

    def test_preparation_creates_no_attempt_or_timer_and_is_repeatable(self):
        self.assertEqual(self.prepare(), 1)
        self.assertEqual(self.prepare(), 0)
        self.assertEqual(PreparedPaper.objects.count(), 1)
        self.assertFalse(Attempt.objects.exists())
        self.assertFalse(AttemptQuestion.objects.exists())
        self.assertFalse(AttemptQuestionOption.objects.exists())

    def test_prepared_start_delivers_the_prepared_order_with_full_duration(self):
        self.prepare()
        # The exam opened long before this late candidate arrives.
        self.update_exam(start_at=timezone.now() - timedelta(hours=1), end_at=timezone.now() + timedelta(hours=5))
        before = timezone.now()
        attempt = self.begin()
        self.assertEqual(self.delivered(attempt), PreparedPaper.objects.get().plan)
        self.assertGreaterEqual(attempt.started_at, before)
        self.assertEqual(attempt.expires_at - attempt.started_at,
                         timedelta(minutes=self.quick_assessment.duration_minutes))

    def test_preparation_before_release_does_not_open_the_exam(self):
        self.update_exam(start_at=timezone.now() + timedelta(hours=1), end_at=timezone.now() + timedelta(hours=5))
        self.assertEqual(self.prepare(), 1)
        self.login_quick()
        response = self.start()
        self.assertEqual(response.status_code, 403, response.data)
        self.assertEqual(response.data["reason"], "upcoming")
        self.assertFalse(Attempt.objects.exists())

    def test_eligibility_is_rechecked_at_release(self):
        self.prepare()
        self.login_quick()
        AssessmentCandidate.objects.filter(candidate=self.quick_candidate).delete()
        self.assertIn(self.start().status_code, (401, 403))
        self.assertFalse(Attempt.objects.exists())

    def test_suspended_candidate_cannot_use_a_prepared_paper(self):
        self.prepare()
        self.login_quick()
        Candidate.objects.filter(pk=self.quick_candidate.pk).update(status="inactive")
        self.assertIn(self.start().status_code, (401, 403))
        self.assertFalse(Attempt.objects.exists())

    def test_outdated_paper_is_ignored_and_can_be_prepared_again(self):
        self.prepare()
        row = AssessmentQuestion.objects.get(assessment=self.quick_assessment, question=self.truefalse)
        self.force(AssessmentQuestion, row.pk, marks=2)
        attempt = self.begin()
        self.assertEqual(attempt.attempt_questions.get(question=self.truefalse).marks_available, 2)
        self.assertEqual(self.prepare(), 1)

    def test_start_without_a_paper_still_works(self):
        attempt = self.begin()
        self.assertEqual(attempt.attempt_questions.count(), 3)

    def test_prepared_start_skips_question_and_option_validation_reads(self):
        self.prepare()
        self.login_quick()
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(self.start().status_code, 201)
        sql = " ".join(query["sql"] for query in queries)
        self.assertNotIn('FROM "questions_questionoption"', sql)
