from decimal import Decimal
from django.utils import timezone
from rest_framework.test import APITestCase

from academic_records import tests as fixtures
from assessments.models import Assessment
from attempts.models import AttemptQuestion
from audit.models import AuditEvent
from candidates.models import Candidate
from questions.models import Question, Topic
from results.models import ResultQuestion
from subjects.models import Subject
from .models import SupportAction
from .services import topic_state


class LearnerIntelligenceTests(APITestCase):
    base = "/api/v1/learner-intelligence/"

    def setUp(self):
        self.make_result = fixtures.ReportCardTests.make_result.__get__(self)
        fixtures.ReportCardTests.setUp(self)
        self.institution.capability_grants = {"learner_intelligence": True, "intervention": True}
        self.institution.save()
        self.topic = Topic.objects.create(institution=self.institution, subject=self.subject, name="Algebra")
        self.foreign_candidate = Candidate.objects.create(institution=self.foreign, candidate_id="FX", first_name="Foreign", last_name="Learner")
        self.detail = f"staff/learners/{self.candidate.pk}/"

    def get(self, path, institution=None):
        return self.client.get(self.base+path, HTTP_X_INSTITUTION_ID=str(institution or self.institution.pk))

    def post(self, path, payload):
        return self.client.post(self.base+path, payload, format="json", HTTP_X_INSTITUTION_ID=str(self.institution.pk))

    def add_rows(self, result, statuses, topic=None):
        topic = topic or self.topic
        for order, status in enumerate(statuses, 1):
            question = Question.objects.create(institution=topic.institution, subject=topic.subject, topic=topic,
                question_type="multiple_choice", text=f"Fixture question {result.pk}-{order}", created_by=self.admin)
            attempt_question = AttemptQuestion.objects.create(attempt=result.attempt, question=question,
                order=order, marks_available=Decimal("1"))
            ResultQuestion.objects.create(result=result, attempt_question=attempt_question, marks_available=Decimal("1"),
                marks_obtained=Decimal("1") if status=="correct" else Decimal("0"), status=status)

    def second_result(self, *, visibility='after_submission', **kwargs):
        original = self.exam
        self.exam = Assessment.objects.create(institution=self.institution, subject=self.subject, group=self.group,
            title="Algebra review", assessment_type="class_test", duration_minutes=30, created_by=self.admin,
            result_visibility=visibility)
        try:
            return self.make_result(**kwargs)
        finally:
            self.exam = original

    def evidence(self, path=None):
        r = self.get(path or self.detail)
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r["Cache-Control"], "private, no-store")
        return r.data["evidence"]

    def test_released_evidence_exact_counts_minimum_and_withdrawal(self):
        self.add_rows(self.result, ["correct", "incorrect", "unanswered"])
        evidence = self.evidence()
        self.assertEqual(evidence["attendance"], {"present": 1})
        self.assertEqual(evidence["topics"][0]["state"], "insufficient")
        second = self.second_result()
        self.add_rows(second, ["correct", "incorrect", "incorrect", "invalid"])
        e = self.evidence()
        row = e["topics"][0]
        self.assertEqual((row["observations"], row["assessments"], row["percentage"], row["state"]),
                         (6, 2, Decimal("33.33"), "focus"))
        self.assertEqual(e["attention_topics"], 1)
        self.client.force_authenticate(self.learner)
        self.assertEqual(self.evidence("my/"), e)
        second.status = "withheld"
        second.save()
        self.assertEqual(self.evidence("my/")["topics"][0]["state"], "insufficient")

    def test_latest_released_retry_and_hidden_result_do_not_inflate_evidence(self):
        self.add_rows(self.result, ["correct", "correct"])
        retry = self.make_result(number=2)
        self.add_rows(retry, ["incorrect"])
        e = self.evidence()
        self.assertEqual(e["assessments"], 1)
        self.assertEqual(e["topics"][0]["observations"], 1)
        self.assertEqual(e["latest_results"][0]["id"], retry.pk)
        retry.status = "provisional"
        retry.save()
        self.assertEqual(self.evidence()["topics"][0]["observations"], 2)
        hidden = self.second_result(visibility="hidden")
        self.add_rows(hidden, ["correct", "correct", "correct"])
        self.assertEqual(self.evidence()["topics"][0]["observations"], 2)
        self.assertEqual(self.evidence()["assessments"], 1)
        self.result.status = "withheld"
        self.result.save()
        self.assertEqual(self.evidence()["topics"], [])
        self.assertEqual(self.evidence()["assessments"], 0)

    def test_tenant_identity_and_capability_fail_closed(self):
        self.assertEqual(self.get(f"staff/learners/{self.foreign_candidate.pk}/").status_code,404)
        self.assertEqual(self.get("staff/learners/?search=Foreign").data["items"],[])
        self.client.force_authenticate(self.teacher)
        self.assertIn(self.get(self.detail).status_code,(403,404))
        self.client.force_authenticate(self.other_user)
        self.assertEqual(self.evidence("my/")["assessments"],0)
        self.client.force_authenticate(self.learner)
        self.assertIn(self.get(self.detail).status_code,(403,404))
        self.institution.capability_grants = {}
        self.institution.save()
        self.assertFalse(self.get("access/").data["allowed"])
        self.assertEqual(self.get("my/").status_code,403)

    def test_cross_tenant_and_invalid_question_rows_excluded(self):
        foreign_subject = Subject.objects.create(institution=self.foreign, name="Foreign Maths", code="FM")
        foreign_topic = Topic.objects.create(institution=self.foreign, subject=foreign_subject, name="Secret topic")
        self.add_rows(self.result, ["correct"], foreign_topic)
        self.assertEqual(self.evidence()["topics"], [])

    def test_action_lifecycle_review_audit_and_isolation(self):
        data = {"title":"Revise algebra","instructions":"Complete five practice questions.","due_date":str(timezone.localdate())}
        r = self.post(self.detail+"actions/", data)
        self.assertEqual(r.status_code,201,r.data)
        pk=r.data["id"]
        self.assertEqual(self.post(self.detail+"actions/",data).status_code,400)
        staff_path=self.detail+f"actions/{pk}/"
        student_path=f"my/actions/{pk}/"
        self.client.force_authenticate(self.other_user)
        self.assertEqual(self.get("my/").data["actions"],[])
        self.assertEqual(self.post(student_path,{"state":"submitted","expected_state":"assigned"}).status_code,404)
        self.client.force_authenticate(self.learner)
        self.assertEqual(self.get("my/").data["actions"][0]["id"],pk)
        self.assertEqual(self.post(student_path,{"state":"completed","expected_state":"assigned"}).status_code,409)
        self.assertEqual(self.post(student_path,{"state":"submitted","expected_state":"assigned"}).status_code,200)
        self.assertEqual(self.post(student_path,{"state":"submitted","expected_state":"assigned"}).status_code,409)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.post(staff_path,{"state":"assigned","expected_state":"submitted"}).status_code,200)
        self.client.force_authenticate(self.learner)
        self.assertEqual(self.post(student_path,{"state":"submitted","expected_state":"assigned"}).status_code,200)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.post(staff_path,{"state":"completed","expected_state":"submitted"}).status_code,200)
        self.assertEqual(SupportAction.objects.get(pk=pk).state,"completed")
        self.assertEqual(AuditEvent.objects.filter(resource_type="learner_intelligence.supportaction",resource_id=str(pk)).count(),5)

    def test_intervention_grant_revocation_hides_existing_plan_and_blocks_writes(self):
        r=self.post(self.detail+"actions/",{"title":"Review notes"})
        self.assertEqual(r.status_code,201,r.data)
        self.institution.capability_grants={"learner_intelligence":True}
        self.institution.save()
        self.assertEqual(self.get(self.detail).data["actions"],[])
        self.assertEqual(self.post(self.detail+"actions/",{"title":"No"}).status_code,403)
        self.client.force_authenticate(self.learner)
        self.assertFalse(self.get("my/").data["can_plan"])
        self.assertEqual(self.post(f"my/actions/{r.data['id']}/",{"state":"submitted","expected_state":"assigned"}).status_code,403)

    def test_evidence_thresholds_are_descriptive(self):
        for observations, assessments, score, state in [(4,2,100,"insufficient"),(5,1,20,"insufficient"),(5,2,59,"focus"),
                 (5,2,60,"developing"),(5,2,79,"developing"),(5,2,80,"strong")]:
            self.assertEqual(topic_state(observations, assessments, Decimal(score)), state)
