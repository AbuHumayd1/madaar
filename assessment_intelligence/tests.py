from datetime import timedelta

from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import User
from academic_records.services import create_card, source_results_visible, transition_card
from attempts.models import Attempt
from audit.models import AuditEvent
from audit.services import record_event
from groups.models import Group
from institutions.academic_models import AcademicPeriod, AcademicSession, Enrolment
from results.models import Result
from results.services import mark_attempt, publish_result
from results.tests import ResultFixtureMixin
from tenants.models import InstitutionMembership

from .models import IncidentReview, RegradeRequest


class IntelligenceTests(ResultFixtureMixin, APITestCase):
    base = "/api/v1/assessment-intelligence/"

    def setUp(self):
        self.school.plan = "growth"
        self.school.access_state = "active"
        self.school.capability_grants = {"advanced_assessment": True, "advanced_integrity": True, "report_cards": True}
        self.school.save()
        self.reviewer = User.objects.create_user("moderator@example.test")
        InstitutionMembership.objects.create(user=self.reviewer, institution=self.school, role="institution_admin")
        self.group = Group.objects.create(institution=self.school, name="Class 2", code="C2")
        self.assessment.group = self.group
        self.assessment.save()
        self.attempt = self.make_attempt()
        self.add_question(self.attempt, self.mcq[0].question, self.mcq, selection=[self.mcq[0]])
        self.add_question(self.attempt, self.multi[0].question, self.multi, selection=[self.multi[0], self.multi[1]])
        self.add_question(self.attempt, self.tf[0].question, self.tf)
        self.result = mark_attempt(self.attempt.pk)
        self.client.force_authenticate(self.admin)

    def get(self, path, institution=None):
        return self.client.get(self.base + path, HTTP_X_INSTITUTION_ID=str(institution or self.school.pk))

    def post(self, path, body):
        return self.client.post(self.base + path, body, format="json", HTTP_X_INSTITUTION_ID=str(self.school.pk))

    def request(self):
        response = self.post(f"results/{self.result.pk}/regrade/", {"reason": "Reconcile marking"})
        self.assertEqual(response.status_code, 201, response.data)
        return response.data["id"]

    def decide(self, case, decision="applied"):
        return self.post(f"regrades/{case}/decide/", {"decision": decision, "note": "Checked historical evidence"})

    def test_question_metrics_and_option_counts(self):
        data = self.get(f"exams/{self.assessment.pk}/analytics/").data
        self.assertEqual(data["summary"]["marked_attempts"], 1)
        self.assertEqual(data["summary"]["distinct_learners"], 1)
        rows = {r["attempt_question__question_id"]: r for r in data["results"]}
        self.assertEqual(rows[self.mcq[0].question_id]["correct"], 1)
        self.assertEqual(rows[self.multi[0].question_id]["incorrect"], 1)
        self.assertEqual(rows[self.tf[0].question_id]["unanswered"], 1)
        self.assertEqual(len(rows[self.multi[0].question_id]["selections"]), 2)
        self.assertEqual(rows[self.tf[0].question_id]["selections"], [])
        self.assertNotIn("is_correct", str(rows))
        self.assertEqual(self.get(f"exams/{self.assessment.pk}/analytics/?kind=topics").data["results"][0]["exposures"], 3)
        self.assertEqual(self.get(f"exams/{self.assessment.pk}/analytics/?kind=learners").data["results"][0]["id"], self.result.pk)
        self.assertEqual(self.get(f"exams/?group={self.group.pk}").data["count"], 1)

    def test_role_tenant_entitlement_and_private_cache(self):
        self.assertEqual(self.get("exams/")["Cache-Control"], "private, no-store")
        self.assertEqual(self.get(f"exams/{self.foreign_assessment.pk}/analytics/").status_code, 404)
        self.assertEqual(self.get("exams/", self.other_school.pk).status_code, 404)
        for actor in (self.teacher, self.student):
            self.client.force_authenticate(actor)
            self.assertIn(self.get("exams/").status_code, (403, 404))
        self.client.force_authenticate(self.admin)
        self.school.capability_grants = {"advanced_integrity": True}
        self.school.save()
        self.assertEqual(self.get("exams/").status_code, 403)
        self.assertEqual(self.get("incidents/").status_code, 200)

    def test_duplicate_self_approval_examiner_and_replay_rejected(self):
        case = self.request()
        self.assertEqual(self.post(f"results/{self.result.pk}/regrade/", {"reason":"Duplicate"}).status_code, 400)
        self.assertEqual(self.decide(case).status_code, 403)
        self.client.force_authenticate(self.examiner)
        self.assertIn(self.decide(case).status_code, (403, 404))
        self.client.force_authenticate(self.reviewer)
        self.assertEqual(self.decide(case).status_code, 200)
        self.assertEqual(self.decide(case).status_code, 400)
        self.assertEqual(RegradeRequest.objects.get(pk=case).state, "applied")
        self.assertEqual(AuditEvent.objects.filter(resource_type="assessment_intelligence.regraderequest").count(), 2)
        self.result.refresh_from_db()
        self.assertEqual(self.result.status, "provisional")

    def test_stale_request_rejected_then_can_close(self):
        case = self.request()
        publish_result(self.result.pk, actor=self.admin)
        self.client.force_authenticate(self.reviewer)
        self.assertEqual(self.decide(case).status_code, 400)
        self.assertEqual(self.decide(case, "rejected").status_code, 200)
        self.assertEqual(RegradeRequest.objects.get(pk=case).after, {})
        self.assertEqual(self.request() > case, True)

    def test_manual_repeat_mark_requires_review(self):
        response = self.client.post(f"/api/v1/results/attempts/{self.attempt.pk}/mark/", {},
                                    HTTP_X_INSTITUTION_ID=str(self.school.pk))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(mark_attempt(self.attempt.pk).pk, self.result.pk)

    def test_changed_published_result_withheld_and_report_card_hidden(self):
        # Simulate stale stored marks; historical answers and question keys are unchanged.
        Result.objects.filter(pk=self.result.pk).update(marks_obtained=2, percentage="66.67", grade="B", passed=True)
        publish_result(self.result.pk, actor=self.admin)
        today = timezone.localdate()
        session = AcademicSession.objects.create(institution=self.school, name="Session", start_date=today-timedelta(days=10),
                                                  end_date=today+timedelta(days=10), status="active")
        period = AcademicPeriod.objects.create(institution=self.school, session=session, name="Term",
            start_date=session.start_date, end_date=session.end_date)
        enrolment = Enrolment.objects.create(institution=self.school, candidate=self.candidate, group=self.group,
            session=session, period=period, start_date=session.start_date)
        card = create_card(self.school, enrolment, period, [self.result.pk], "", self.admin)
        card = transition_card(self.school, card.pk, self.admin, "publish")
        self.assertTrue(source_results_visible(card))
        case = self.request()
        self.client.force_authenticate(self.reviewer)
        response = self.decide(case)
        self.assertEqual(response.status_code, 200, response.data)
        self.result.refresh_from_db()
        self.assertEqual(str(self.result.marks_obtained), "1.00")
        self.assertEqual(self.result.status, "withheld")
        self.assertFalse(source_results_visible(card))
        self.assertEqual(response.data["before"]["score"], "2.00")
        self.assertEqual(response.data["after"]["score"], "1.00")

    def test_incident_evidence_review_is_not_penalty(self):
        for signal in ("page_hidden", "copy_attempt", "copy_attempt"):
            record_event(institution=self.school, actor=self.student, event_type=signal, resource=self.attempt)
        record_event(institution=self.other_school, actor=self.foreign, event_type="page_hidden", resource=self.attempt)
        data = self.get("incidents/").data
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["results"][0]["signals"], {"page_hidden":1,"copy_attempt":2})
        path = f"incidents/{self.attempt.pk}/review/"
        self.assertEqual(self.post(path, {"state":"dismissed", "note":"Reviewed context"}).status_code, 201)
        self.assertEqual(self.post(path, {"state":"resolved", "note":"Duplicate"}).status_code, 400)
        self.assertEqual(self.get("incidents/?state=open").data["count"], 0)
        self.assertEqual(IncidentReview.objects.get().signals, {"page_hidden":1,"copy_attempt":2})
        self.result.refresh_from_db()
        self.attempt.refresh_from_db()
        self.assertEqual(self.result.status, "provisional")
        self.assertEqual(self.attempt.status, Attempt.Status.SUBMITTED)

    def test_no_signal_and_foreign_attempt_rejected(self):
        path = f"incidents/{self.attempt.pk}/review/"
        self.assertEqual(self.post(path, {"state":"resolved","note":"No evidence"}).status_code, 400)
        foreign = self.make_attempt(assessment=self.foreign_assessment)
        self.assertEqual(self.post(f"incidents/{foreign.pk}/review/", {"state":"resolved","note":"Foreign"}).status_code, 404)
        self.assertEqual(self.get("incidents/").data["count"], 0)
