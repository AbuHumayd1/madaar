from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from rest_framework.test import APITestCase

from accounts.models import User
from attempts import tests as attempt_fixtures
from candidates.models import Candidate
from tenants.models import InstitutionMembership
from .models import Assessment, AssessmentCandidate


class ExamCandidateImportTests(APITestCase):
    setUpTestData = classmethod(attempt_fixtures.CandidateAttemptAPITests.setUpTestData.__func__)
    make_question = staticmethod(attempt_fixtures.CandidateAttemptAPITests.make_question)
    make_assessment = staticmethod(attempt_fixtures.CandidateAttemptAPITests.make_assessment)

    def setUp(self):
        Assessment.objects.filter(pk=self.assessment.pk).update(status="draft")
        self.assessment.refresh_from_db()
        self.assessment.candidate_access = "specific_candidates"
        self.assessment.group = None
        self.assessment.save()
        self.client.force_authenticate(self.staff)
        self.client.credentials(HTTP_X_INSTITUTION_ID=str(self.school.pk))
        self.base = f"/api/v1/assessments/{self.assessment.pk}/"

    def preview(self, csv="full_name,candidate_id\nAda Learner,C-001\nNew Learner,\n"):
        return self.client.post(self.base+"candidate-import-preview/", {"file": SimpleUploadedFile("roster.csv", csv.encode())}, format="multipart")

    def confirm(self, token, base=None):
        return self.client.post((base or self.base)+"candidate-import-confirm/", {"token": token}, format="json")

    def test_preview_and_atomic_create_assign(self):
        candidate_count, user_count = Candidate.objects.count(), User.objects.count()
        response = self.preview()
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual([r["action"] for r in response.data["rows"]], ["assign", "create"])
        self.assertEqual(Candidate.objects.count(), candidate_count)
        self.assertFalse(self.assessment.candidate_assignments.exists())
        token = response.data["token"]
        result = self.confirm(token)
        self.assertEqual(result.status_code, 201, result.data)
        self.assertEqual(result.data, {"created_count": 1, "added_count": 2, "assigned_count": 2})
        self.assertEqual(Candidate.objects.count(), candidate_count+1)
        self.assertEqual(User.objects.count(), user_count)
        self.assertEqual(self.confirm(token).status_code, 400)
        self.assertEqual(self.assessment.candidate_assignments.count(), 2)
        existing = self.preview("full_name,candidate_id\nAda Learner,C-001\n")
        self.assertEqual(existing.data["rows"][0]["action"], "already_assigned")
        self.assertEqual(self.confirm(existing.data["token"]).data["added_count"], 0)

    def test_identity_collision_and_duplicate_rejected(self):
        for csv in ["full_name,candidate_id\nWrong Person,C-001\n",
                    "full_name,candidate_id\nAda Learner,\n",
                    "full_name,candidate_id\nAda Learner,C-001\nAda Learner,C-001\n"]:
            response = self.preview(csv)
            self.assertEqual(response.status_code, 200, response.data)
            self.assertTrue(response.data["errors"])
            self.assertIsNone(response.data["token"])
        self.assertFalse(self.assessment.candidate_assignments.exists())

    def test_stale_preview_rolls_back(self):
        response = self.preview()
        Candidate.objects.create(institution=self.school, candidate_id="NEW", first_name="New", last_name="Learner")
        self.assertEqual(self.confirm(response.data["token"]).status_code, 400)
        self.assertFalse(self.assessment.candidate_assignments.exists())

    def test_write_failure_rolls_back(self):
        token = self.preview().data["token"]
        n = Candidate.objects.count()
        with patch("assessments.candidate_import.audit_assessment", side_effect=IntegrityError):
            self.assertEqual(self.confirm(token).status_code, 400)
        self.assertEqual(Candidate.objects.count(), n)
        self.assertFalse(self.assessment.candidate_assignments.exists())

    def test_token_scoped_to_exam_and_actor(self):
        token = self.preview().data["token"]
        second = self.make_assessment(self, self.school, self.subject, None, self.staff, status="draft", candidate_access="specific_candidates")
        self.assertEqual(self.confirm(token, f"/api/v1/assessments/{second.pk}/").status_code, 400)
        actor = User.objects.create_user("different-examiner@example.test", "Safe-pass-8392")
        InstitutionMembership.objects.create(user=actor, institution=self.school, role="examiner")
        self.client.force_authenticate(actor)
        self.assertEqual(self.confirm(token).status_code, 400)
        self.client.force_authenticate(self.staff)
        self.client.credentials(HTTP_X_INSTITUTION_ID=str(self.other_school.pk))
        self.assertIn(self.confirm(token).status_code, (403, 404))
        self.assertFalse(self.assessment.candidate_assignments.exists())

    def test_teacher_and_review_status_rejected(self):
        teacher = User.objects.create_user("teacher@example.test", "Safe-pass-8392")
        InstitutionMembership.objects.create(user=teacher, institution=self.school, role="teacher")
        self.client.force_authenticate(teacher)
        self.assertIn(self.preview().status_code, (403,404))
        self.client.force_authenticate(self.staff)
        token = self.preview().data["token"]
        Assessment.objects.filter(pk=self.assessment.pk).update(status="review")
        self.assertEqual(self.confirm(token).status_code, 403)
        self.assertFalse(self.assessment.candidate_assignments.exists())
