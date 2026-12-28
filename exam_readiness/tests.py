from datetime import timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import User
from assessments.models import Assessment
from attempts.models import Attempt
from audit.models import AuditEvent
from candidates.models import Candidate
from groups.models import Group, GroupMembership
from results.models import Result
from results.services import mark_attempt, publish_result, withhold_result
from results.tests import ResultFixtureMixin
from .models import PreparationAssessment


class ReadinessTests(ResultFixtureMixin, APITestCase):
    base = "/api/v1/exam-readiness/"

    def setUp(self):
        self.school.plan = "growth"
        self.school.access_state = "active"
        self.school.capability_grants = {"external_exam_readiness": True}
        self.school.save()
        self.group = Group.objects.create(institution=self.school, name="Preparation class", code="PREP")
        self.membership = GroupMembership.objects.create(candidate=self.candidate, group=self.group)
        self.assessment.group = self.group
        self.assessment.attempt_limit = 2
        self.assessment.save()
        self.assessment.status = Assessment.Status.APPROVED
        self.assessment.save()
        self.client.force_authenticate(self.admin)

    def get(self, path, institution=None):
        return self.client.get(self.base+path, HTTP_X_INSTITUTION_ID=str(institution or self.school.pk))

    def post(self, path, body):
        return self.client.post(self.base+path, body, format="json", HTTP_X_INSTITUTION_ID=str(self.school.pk))

    def register(self, **overrides):
        data = {"assessment": self.assessment.pk, "board":"jamb", "purpose":"practice", "target_percentage":"60.00"}
        data.update(overrides)
        return self.post("profiles/", data)

    def profile(self):
        response = self.register()
        self.assertEqual(response.status_code, 201, response.data)
        return response.data["id"]

    def result(self, number=1, selected=None, candidate=None):
        candidate = candidate or self.candidate
        now = timezone.now()
        attempt = Attempt.objects.create(institution=self.school, assessment=self.assessment, candidate=candidate,
            attempt_number=number, status=Attempt.Status.SUBMITTED, started_at=now-timedelta(minutes=30),
            expires_at=now-timedelta(minutes=1), submitted_at=now-timedelta(minutes=2), last_activity_at=now,
            pass_mark_snapshot=Decimal("2.00"))
        self.add_question(attempt, self.mcq[0].question, self.mcq, selection=selected or [self.mcq[0]])
        self.add_question(attempt, self.multi[0].question, self.multi, selection=[self.multi[0], self.multi[2]])
        self.add_question(attempt, self.tf[0].question, self.tf)
        return mark_attempt(attempt.pk)

    def test_catalogue_classification_audit_and_duplicate(self):
        self.assertEqual(self.get("catalogue/").data["count"], 1)
        self.assertEqual(self.register(board="unknown").status_code, 400)
        self.assertEqual(self.register(purpose="mock").status_code, 400)
        self.assertEqual(self.register(target_percentage="100.01").status_code, 400)
        self.assertEqual(self.register(assessment=self.foreign_assessment.pk).status_code, 404)
        pk = self.profile()
        self.assertEqual(self.register().status_code, 400)
        self.assertEqual(self.get("catalogue/").data["count"], 0)
        self.assertEqual(self.get("profiles/?board=waec").data["count"], 0)
        self.assertEqual(self.get("profiles/?board=jamb").data["results"][0]["id"], pk)
        self.assertEqual(AuditEvent.objects.filter(resource_type="exam_readiness.preparationassessment").count(), 1)
        self.assertEqual(self.get("profiles/")["Cache-Control"], "private, no-store")
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.status, Assessment.Status.APPROVED)
        self.assertFalse(self.assessment.attempts.exists())

    def test_role_and_entitlement_denial(self):
        self.profile()
        for actor in (self.teacher, self.student, self.foreign):
            self.client.force_authenticate(actor)
            self.assertIn(self.get("profiles/").status_code, (403,404))
        self.client.force_authenticate(self.admin)
        self.school.capability_grants = {}
        self.school.save()
        self.assertEqual(self.get("profiles/").status_code, 403)
        self.client.force_authenticate(self.student)
        self.assertFalse(self.get("access/").data["allowed"])
        self.assertEqual(self.get("my/").status_code, 403)

    def test_published_only_topic_evidence_and_release_revocation(self):
        pk = self.profile()
        result = self.result()
        self.client.force_authenticate(self.student)
        data = self.get("my/").data
        self.assertEqual(data["summary"]["assigned_assessments"], 1)
        self.assertEqual(data["summary"]["released_assessments"], 0)
        self.assertIsNone(data["results"][0]["result"])
        self.assertEqual(self.get(f"my/{pk}/topics/").data["count"], 0)
        publish_result(result.pk, actor=self.admin)
        data = self.get("my/").data
        self.assertEqual(data["summary"]["released_assessments"], 1)
        self.assertEqual(data["summary"]["target_met"], 1)
        self.assertEqual(data["results"][0]["result"]["percentage"], Decimal("66.67"))
        self.assertEqual(data["results"][0]["result"]["attempt"], 1)
        topics = self.get(f"my/{pk}/topics/").data["results"]
        self.assertEqual(topics[0]["exposures"], 3)
        self.assertEqual(topics[0]["correct"], 2)
        self.assertEqual(topics[0]["unanswered"], 1)
        self.assertNotIn("is_correct", str(topics))
        withhold_result(result.pk, actor=self.admin)
        self.assertIsNone(self.get("my/").data["results"][0]["result"])
        self.assertEqual(self.get(f"my/{pk}/topics/").data["count"], 0)

    def test_latest_released_attempt_not_best_or_duplicate(self):
        pk = self.profile()
        first = self.result()
        publish_result(first.pk, actor=self.admin)
        second = self.result(2, [self.mcq[1]])
        self.client.force_authenticate(self.student)
        self.assertEqual(self.get("my/").data["results"][0]["result"]["attempt"], 1)
        publish_result(second.pk, actor=self.admin)
        data = self.get("my/").data
        self.assertEqual(data["results"][0]["result"]["attempt"], 2)
        self.assertEqual(data["summary"]["released_assessments"], 1)
        self.assertEqual(data["summary"]["target_met"], 0)
        self.assertEqual(data["results"][0]["result"]["percentage"], Decimal("33.33"))
        self.client.force_authenticate(self.admin)
        staff = self.get("profiles/").data["results"][0]["evidence"]
        self.assertEqual(staff["learners"], 1)
        self.assertEqual(self.get(f"profiles/{pk}/learners/").data["results"][0]["attempt"], 2)

    def test_unassigned_learner_and_cross_tenant_selector_cannot_read(self):
        pk = self.profile()
        result = self.result()
        publish_result(result.pk, actor=self.admin)
        user = User.objects.create_user("other-readiness@example.test")
        candidate = Candidate.objects.create(user=user, institution=self.school, candidate_id="UNASSIGNED",
                                             first_name="Other", last_name="Student")
        self.client.force_authenticate(user)
        self.assertEqual(self.get("my/").data["count"], 0)
        self.assertEqual(self.get(f"my/{pk}/topics/").status_code, 404)
        GroupMembership.objects.create(candidate=candidate, group=self.group)
        data = self.get("my/").data
        self.assertEqual(data["count"], 1)
        self.assertIsNone(data["results"][0]["result"])
        self.client.force_authenticate(self.student)
        self.assertEqual(self.get("my/", self.other_school.pk).data["results"][0]["result"]["attempt"], 1)
        self.membership.is_active = False
        self.membership.save()
        self.assertEqual(self.get("my/").data["count"], 0)
        self.assertEqual(self.get(f"my/{pk}/topics/").status_code, 404)

    def test_pause_and_reenable_does_not_change_exam_or_result(self):
        pk = self.profile()
        result = self.result()
        publish_result(result.pk, actor=self.admin)
        self.assertEqual(self.post(f"profiles/{pk}/activation/",{"active":False}).status_code,200)
        self.client.force_authenticate(self.student)
        self.assertEqual(self.get("my/").data["count"],0)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.post(f"profiles/{pk}/activation/",{"active":True}).status_code,200)
        self.client.force_authenticate(self.student)
        self.assertEqual(self.get("my/").data["count"],1)
        result.refresh_from_db()
        self.assertEqual(result.status, Result.Status.PUBLISHED)
        self.assertEqual(PreparationAssessment.objects.count(), 1)

    def test_foreign_staff_cannot_modify_profile(self):
        pk = self.profile()
        self.other_school.plan = "growth"
        self.other_school.access_state = "active"
        self.other_school.capability_grants = {"external_exam_readiness":True}
        self.other_school.save()
        self.client.force_authenticate(self.foreign)
        response = self.client.post(self.base+f"profiles/{pk}/activation/",{"active":False},format="json",
                                    HTTP_X_INSTITUTION_ID=str(self.other_school.pk))
        self.assertEqual(response.status_code,404)
        self.assertTrue(PreparationAssessment.objects.get(pk=pk).is_active)
