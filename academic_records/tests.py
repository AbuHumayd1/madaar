from datetime import timedelta

from django.core.exceptions import ValidationError
from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import User
from academic_operations.models import AttendanceRecord
from assessments.models import Assessment
from attempts.models import Attempt
from audit.models import AuditEvent
from candidates.models import Candidate
from groups.models import Group
from institutions.academic_models import AcademicPeriod, AcademicSession, Enrolment
from institutions.models import Institution
from results.models import Result
from subjects.models import Subject
from tenants.models import InstitutionMembership

from .models import ReportCard


class ReportCardTests(APITestCase):
    base = "/api/v1/academic-records/"

    def setUp(self):
        today = timezone.localdate()
        self.institution = Institution.objects.create(name="Reports Academy", plan="growth", access_state="active",
            capability_grants={"report_cards": True}, can_release_candidate_results=True)
        self.foreign = Institution.objects.create(name="Other Reports Academy")
        self.admin = User.objects.create_user("records-admin@example.test")
        self.teacher = User.objects.create_user("records-teacher@example.test")
        self.learner = User.objects.create_user("records-learner@example.test")
        self.other_user = User.objects.create_user("records-other@example.test")
        InstitutionMembership.objects.create(institution=self.institution, user=self.admin, role="institution_admin")
        InstitutionMembership.objects.create(institution=self.institution, user=self.teacher, role="teacher")
        self.session = AcademicSession.objects.create(institution=self.institution, name="2026/27", start_date=today-timedelta(days=30), end_date=today+timedelta(days=30), status="active")
        self.period = AcademicPeriod.objects.create(institution=self.institution, session=self.session, name="Term 1", start_date=self.session.start_date, end_date=self.session.end_date)
        self.group = Group.objects.create(institution=self.institution, name="Year 8", code="Y8")
        self.subject = Subject.objects.create(institution=self.institution, name="Mathematics", code="MATH")
        self.candidate = Candidate.objects.create(institution=self.institution, user=self.learner, candidate_id="R001", first_name="Ada", last_name="Learner")
        self.other_candidate = Candidate.objects.create(institution=self.institution, user=self.other_user, candidate_id="R002", first_name="Other", last_name="Learner")
        self.enrolment = Enrolment.objects.create(institution=self.institution, candidate=self.candidate, group=self.group, session=self.session, period=self.period, start_date=self.session.start_date)
        self.exam = Assessment.objects.create(institution=self.institution, subject=self.subject, group=self.group, title="Algebra", assessment_type="class_test", duration_minutes=30, created_by=self.admin, result_visibility="after_submission", attempt_limit=2)
        self.result = self.make_result()
        AttendanceRecord.objects.create(institution=self.institution, candidate=self.candidate, group=self.group, session=self.session, period=self.period, attendance_date=today, status="present")
        self.client.force_authenticate(self.admin)

    def make_result(self, *, candidate=None, number=1, score="75.00", state="published", started=None):
        now = timezone.now()
        started = started or now
        learner = candidate or self.candidate
        attempt = Attempt.objects.create(institution=self.institution, candidate=learner, assessment=self.exam, attempt_number=number,
            status="submitted", started_at=started, expires_at=started+timedelta(minutes=30), submitted_at=started+timedelta(minutes=1), last_activity_at=started)
        return Result.objects.create(institution=self.institution, candidate=learner, assessment=self.exam, attempt=attempt,
            total_marks="100.00", marks_obtained=score, pass_mark="50.00", percentage=score, grade="B",
            status=state, marked_at=now, published_at=now if state=="published" else None)

    def post(self, path, payload=None, institution=None):
        return self.client.post(self.base+path, payload or {}, format="json", HTTP_X_INSTITUTION_ID=str(institution or self.institution.pk))

    def get(self, path, institution=None):
        return self.client.get(self.base+path, HTTP_X_INSTITUTION_ID=str(institution or self.institution.pk))

    def create(self, ids=None):
        return self.post("cards/", {"period": self.period.pk, "enrolment": self.enrolment.pk, "result_ids": ids if ids is not None else [self.result.pk], "remark":"Good progress."})

    def test_snapshot_and_audited_publication_with_student_isolation(self):
        response = self.create()
        self.assertEqual(response.status_code, 201, response.data)
        card = response.data
        self.assertEqual(card["snapshot"]["results"][0]["score"], "75.00")
        self.assertEqual(card["snapshot"]["attendance"]["present"], 1)
        self.assertEqual(card["snapshot"]["learner"], "Ada Learner")
        self.client.force_authenticate(self.learner)
        self.assertEqual(self.get("my/").data, [])
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.post(f"cards/{card['id']}/publish/").status_code, 200)
        self.client.force_authenticate(self.learner)
        response = self.get("my/", institution=self.foreign.pk)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.client.force_authenticate(self.other_user)
        self.assertEqual(self.get("my/").data, [])
        self.assertEqual(AuditEvent.objects.filter(resource_type="academic_records.reportcard", resource_id=str(card["id"])).count(), 2)

    def test_wrong_learner_provisional_out_of_period_and_duplicate_assessment_rejected(self):
        other = self.make_result(candidate=self.other_candidate)
        self.assertEqual(self.create([other.pk]).status_code, 400)
        previous = self.make_result(number=2, started=timezone.now()-timedelta(days=60))
        self.assertEqual(self.create([previous.pk]).status_code, 400)
        self.result.status="provisional"
        self.result.save()
        self.assertEqual(self.create().status_code, 400)
        self.result.status="published"
        self.result.save()
        another = self.make_result(number=3)
        self.assertEqual(self.create([self.result.pk, another.pk]).status_code, 400)
        self.assertEqual(self.create([self.result.pk, self.result.pk]).status_code, 400)
        self.assertFalse(ReportCard.objects.exists())

    def test_withdrawal_preserves_snapshot_and_allows_new_revision(self):
        first = self.create().data
        self.assertEqual(self.create().status_code, 400)
        self.assertEqual(self.post(f"cards/{first['id']}/publish/").status_code, 200)
        self.assertEqual(self.post(f"cards/{first['id']}/withdraw/").status_code, 200)
        card = ReportCard.objects.get(pk=first["id"])
        card.snapshot = {"forged": True}
        with self.assertRaises(ValidationError):
            card.save()
        second = self.create()
        self.assertEqual(second.status_code, 201)
        self.assertEqual(second.data["revision"], 2)
        self.assertEqual(ReportCard.objects.count(), 2)
        self.client.force_authenticate(self.learner)
        self.assertEqual(self.get("my/").data, [])

    def test_stale_draft_refuses_publication_and_changed_results_hide_old_publication(self):
        card = self.create().data
        self.result.marks_obtained="70.00"
        self.result.percentage="70.00"
        self.result.save()
        self.assertEqual(self.post(f"cards/{card['id']}/publish/").status_code, 400)
        self.assertEqual(self.post(f"cards/{card['id']}/withdraw/").status_code, 200)
        card = self.create().data
        self.assertEqual(self.post(f"cards/{card['id']}/publish/").status_code, 200)
        self.result.status="withheld"
        self.result.save()
        self.client.force_authenticate(self.learner)
        self.assertEqual(self.get("my/").data, [])

    def test_permissions_entitlement_and_tenant_boundary(self):
        card = self.create().data
        self.assertEqual(self.get("options/", self.foreign.pk).status_code, 404)
        self.assertEqual(self.post(f"cards/{card['id']}/publish/", institution=self.foreign.pk).status_code, 404)
        self.client.force_authenticate(self.teacher)
        self.assertEqual(self.get("options/").status_code, 404)
        self.client.force_authenticate(self.admin)
        self.institution.capability_grants={}
        self.institution.save()
        self.assertEqual(self.get("options/").status_code, 403)
        self.assertEqual(self.create().status_code, 403)

    def test_release_permission_and_report_filters(self):
        options = self.get(f"options/?period={self.period.pk}&group={self.group.pk}").data
        self.assertEqual([r["id"] for r in options["learners"]], [self.enrolment.pk])
        rows = self.get(f"cards/?period={self.period.pk}&enrolment={self.enrolment.pk}").data
        self.assertEqual([r["result_id"] for r in rows["results"]], [self.result.pk])
        card = self.create().data
        self.institution.can_release_candidate_results=False
        self.institution.save()
        self.assertEqual(self.post(f"cards/{card['id']}/publish/").status_code, 403)
        self.assertEqual(ReportCard.objects.get(pk=card["id"]).state, "draft")
