"""Local synthetic query profiling; no staging fixture or external HTTP is used."""
import json
from unittest.mock import patch

from django.core.cache import cache
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from assessments.models import Assessment, AssessmentQuestion
from assessments import test_quick_sessions as quick_fixtures
from attempts import tests as fixtures
from attempts.test_submission_acceptance import AcceptanceFixtures
from attempts.grading_jobs import process_grading_job
from attempts.models import AttemptGradingJob


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class RequestCostTests(AcceptanceFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        quick_fixtures.QuickSessionTests.setUpTestData.__func__(cls)

    def profile(self, count):
        cache.clear()
        self.quick_assessment.show_score_immediately = True
        fixtures.save_prepared_fixture(self.quick_assessment, update_fields={"show_score_immediately"})
        if count == 100:
            Assessment.objects.filter(pk=self.quick_assessment.pk).update(status=Assessment.Status.DRAFT)
            self.quick_assessment.status = Assessment.Status.DRAFT
            for position in range(4, 101):
                question = self.make_question(self, self.school, self.subject, self.mcq.question_type,
                                              f"Cost question {position}", 1)
                AssessmentQuestion.objects.create(assessment=self.quick_assessment, question=question,
                                                  order=position, marks=1)
            fixtures.finish_fixture_exam(self.quick_assessment)
        client = APIClient(enforce_csrf_checks=True)
        counts = {}

        def request(label, method, path, data=None):
            with CaptureQueriesContext(connection) as captured:
                response = getattr(client, method)(path, data, format="json")
            self.assertIn(response.status_code, (200, 201), label)
            counts[label] = {"queries": len(captured), "response_bytes": len(response.content)}
            return response

        csrf = request("bootstrap", "get", "/api/v1/auth/csrf/")
        client.defaults["HTTP_X_CSRFTOKEN"] = csrf.data["csrfToken"]
        root = "/api/v1/quick-exam/"
        request("verify", "post", root + "verify/", {"exam_code": self.configuration.exam_code,
                "candidate_id": self.quick_candidate.candidate_id, "pin": self.PIN})
        request("session", "get", root + "session/")
        started = request("start", "post", root + "start/", {})
        attempt_id = started.data["id"]
        base = root + f"attempt/{attempt_id}/"
        navigation = request("navigation", "get", base + "questions/")
        self.assertEqual(len(navigation.data), count)
        request("question", "get", base + f"questions/{self.mcq.pk}/")
        options = list(self.mcq.options.filter(is_correct=True).values_list("pk", flat=True))
        request("answer", "put", base + f"questions/{self.mcq.pk}/answer/", {"selected_options": options})
        request("status", "get", base)
        request("integrity_read", "get", base + "integrity/")
        request("integrity_event", "post", base + "integrity/", {"signal": "page_hidden"})
        with patch("attempts.grading_jobs.dispatch_grading_job", return_value=True):
            with self.captureOnCommitCallbacks(execute=True):
                request("submit", "post", base + "submit/", {})
        request("pending_result", "get", base)
        job = AttemptGradingJob.objects.get(attempt_id=attempt_id)
        with CaptureQueriesContext(connection) as captured:
            process_grading_job(job.pk)
        job.refresh_from_db()
        self.assertEqual(job.state, AttemptGradingJob.State.COMPLETED)
        counts["grading"] = {"queries": len(captured)}
        request("completed_result", "get", base)
        print("LOCAL_REQUEST_COSTS " + json.dumps({"questions": count, "costs": counts}, sort_keys=True))

    def test_three_question_costs(self):
        self.profile(3)

    def test_hundred_question_costs(self):
        self.profile(100)
