from datetime import date

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import User
from audit.models import AuditEvent
from groups.models import Group
from institutions.academic_models import AcademicSession, TeachingAssignment
from institutions.models import Institution
from subjects.models import Subject
from tenants.models import InstitutionMembership


class TeacherProvisioningTests(TestCase):
    create_url = "/api/v1/institution-core/staff/teachers/"

    def setUp(self):
        self.institution = Institution.objects.create(name="Direct Provisioning School")
        self.other_institution = Institution.objects.create(name="Other Provisioning School")
        self.admin = User.objects.create_user("provision-admin@school.test", "existing-admin-pass-871!")
        self.other_admin = User.objects.create_user("other-provision-admin@school.test", "existing-admin-pass-871!")
        InstitutionMembership.objects.create(
            user=self.admin,
            institution=self.institution,
            role=InstitutionMembership.Role.INSTITUTION_ADMIN,
        )
        InstitutionMembership.objects.create(
            user=self.other_admin,
            institution=self.other_institution,
            role=InstitutionMembership.Role.INSTITUTION_ADMIN,
        )
        self.session = AcademicSession.objects.create(
            institution=self.institution,
            name="2026/2027",
            start_date=date(2026, 9, 1),
            end_date=date(2027, 7, 31),
            status=AcademicSession.Status.ACTIVE,
        )
        self.group = Group.objects.create(institution=self.institution, name="Science", code="SCI")
        self.subject = Subject.objects.create(institution=self.institution, name="Science", code="SCI")
        self.foreign_group = Group.objects.create(
            institution=self.other_institution,
            name="Foreign class",
            code="FOREIGN",
        )
        self.client = APIClient()
        self.client.force_authenticate(self.admin)
        self.client.credentials(HTTP_X_INSTITUTION_ID=str(self.institution.pk))

    def payload(self, **overrides):
        data = {
            "full_name": "Terry Teacher",
            "email": "terry.teacher@school.test",
            "job_title": "Science teacher",
            "department": "Science",
        }
        data.update(overrides)
        return data

    def test_admin_creates_active_teacher_account_and_returns_generated_credentials_once(self):
        response = self.client.post(
            self.create_url,
            self.payload(
                assignment_session=self.session.pk,
                assignment_group=self.group.pk,
                assignment_subject=self.subject.pk,
            ),
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertIn("no-cache", response["Pragma"])
        self.assertTrue(response.data["password_generated"])
        self.assertEqual(response.data["user"]["email"], "terry.teacher@school.test")
        self.assertEqual((response.data["user"]["first_name"], response.data["user"]["last_name"]), ("Terry", "Teacher"))
        self.assertEqual(response.data["membership"]["role"], InstitutionMembership.Role.TEACHER)
        self.assertTrue(response.data["membership"]["is_active"])

        teacher = User.objects.get(email="terry.teacher@school.test")
        membership = InstitutionMembership.objects.get(user=teacher, institution=self.institution)
        self.assertTrue(teacher.is_active)
        self.assertTrue(teacher.check_password(response.data["initial_password"]))
        self.assertNotEqual(teacher.password, response.data["initial_password"])
        self.assertEqual(membership.role, InstitutionMembership.Role.TEACHER)
        self.assertEqual(membership.job_title, "Science teacher")
        assignment = TeachingAssignment.objects.get(teacher=membership)
        self.assertEqual((assignment.session_id, assignment.group_id, assignment.subject_id), (
            self.session.pk,
            self.group.pk,
            self.subject.pk,
        ))
        audit = AuditEvent.objects.get(resource_id=str(membership.pk))
        self.assertNotIn(response.data["initial_password"], str(audit.metadata))
        staff_rows = self.client.get("/api/v1/institution-core/staff/").data
        self.assertNotIn(response.data["initial_password"], str(staff_rows))
        self.assertNotIn(teacher.password, str(staff_rows))

        teacher_client = APIClient(enforce_csrf_checks=True)
        csrf = teacher_client.get("/api/v1/auth/csrf/").data["csrfToken"]
        login = teacher_client.post(
            "/api/v1/auth/login/",
            {"email": teacher.email, "password": response.data["initial_password"]},
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
        )
        self.assertEqual(login.status_code, 200, login.data)
        self.assertEqual(teacher_client.get("/api/v1/auth/me/").data["email"], teacher.email)

    def test_admin_supplied_initial_password_is_validated_and_returned_only_on_creation(self):
        response = self.client.post(
            self.create_url,
            self.payload(initial_password="Secure custom teacher password 2026!"),
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertFalse(response.data["password_generated"])
        self.assertEqual(response.data["initial_password"], "Secure custom teacher password 2026!")
        self.assertTrue(User.objects.get(email=response.data["user"]["email"]).check_password(response.data["initial_password"]))

        weak = self.client.post(
            self.create_url,
            self.payload(email="weak-teacher@school.test", initial_password="123"),
            format="json",
        )
        self.assertEqual(weak.status_code, 400)
        self.assertFalse(User.objects.filter(email="weak-teacher@school.test").exists())

    def test_teacher_creation_rejects_duplicate_identity_injected_roles_and_foreign_assignments(self):
        existing = User.objects.create_user("existing@school.test", "existing-teacher-pass-871!")
        InstitutionMembership.objects.create(
            user=existing,
            institution=self.institution,
            role=InstitutionMembership.Role.TEACHER,
        )
        duplicate = self.client.post(self.create_url, self.payload(email=existing.email), format="json")
        self.assertEqual(duplicate.status_code, 400)

        for data in (
            self.payload(email="foreign-class@school.test", assignment_session=self.session.pk,
                         assignment_group=self.foreign_group.pk, assignment_subject=self.subject.pk),
            self.payload(email="injected-role@school.test", role=InstitutionMembership.Role.INSTITUTION_ADMIN),
            self.payload(email="cross-tenant@school.test", institution=self.other_institution.pk),
            self.payload(email="partial-assignment@school.test", assignment_session=self.session.pk),
        ):
            response = self.client.post(self.create_url, data, format="json")
            self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(User.objects.filter(email__in=(
            "foreign-class@school.test",
            "injected-role@school.test",
            "cross-tenant@school.test",
            "partial-assignment@school.test",
        )).exists())
        self.assertFalse(InstitutionMembership.objects.filter(
            user__email="injected-role@school.test",
            role=InstitutionMembership.Role.INSTITUTION_ADMIN,
        ).exists())

    def test_only_selected_institution_admin_can_create_or_reset_teacher_credentials(self):
        teacher_response = self.client.post(self.create_url, self.payload(), format="json")
        membership_id = teacher_response.data["membership"]["id"]
        self.client.force_authenticate(User.objects.create_user("ordinary@school.test", "ordinary-user-pass-871!"))
        self.assertIn(self.client.post(self.create_url, self.payload(email="blocked@school.test"), format="json").status_code, (403, 404))
        self.assertIn(self.client.post(
            f"/api/v1/institution-core/staff/{membership_id}/reset-password/",
            {},
            format="json",
        ).status_code, (403, 404))

        self.client.force_authenticate(self.admin)
        self.client.credentials(HTTP_X_INSTITUTION_ID=str(self.other_institution.pk))
        foreign_reset = self.client.post(
            f"/api/v1/institution-core/staff/{membership_id}/reset-password/",
            {},
            format="json",
        )
        self.assertIn(foreign_reset.status_code, (403, 404))

    def test_admin_reset_replaces_password_without_exposing_or_retrieving_the_old_one(self):
        response = self.client.post(
            self.create_url,
            self.payload(initial_password="Old strong teacher password 2026!"),
            format="json",
        )
        membership = InstitutionMembership.objects.get(pk=response.data["membership"]["id"])
        reset = self.client.post(
            f"/api/v1/institution-core/staff/{membership.pk}/reset-password/",
            {},
            format="json",
        )
        self.assertEqual(reset.status_code, 200, reset.data)
        self.assertIn("no-store", reset["Cache-Control"])
        self.assertNotIn("Old strong teacher password 2026!", str(reset.data))
        membership.user.refresh_from_db()
        self.assertTrue(membership.user.check_password(reset.data["temporary_password"]))
        self.assertFalse(membership.user.check_password("Old strong teacher password 2026!"))
        audit_metadata = list(AuditEvent.objects.filter(resource_id=str(membership.pk)).values_list("metadata", flat=True))
        self.assertNotIn(reset.data["temporary_password"], str(audit_metadata))

    def test_inactive_legacy_teacher_requires_explicit_reactivation_to_issue_credentials(self):
        inactive_user = User.objects.create_user(
            "legacy-teacher@school.test",
            None,
            is_active=False,
            first_name="Legacy",
        )
        membership = InstitutionMembership.objects.create(
            user=inactive_user,
            institution=self.institution,
            role=InstitutionMembership.Role.TEACHER,
            is_active=False,
        )
        blocked = self.client.post(
            f"/api/v1/institution-core/staff/{membership.pk}/reset-password/",
            {},
            format="json",
        )
        self.assertEqual(blocked.status_code, 400)
        membership.refresh_from_db()
        inactive_user.refresh_from_db()
        self.assertFalse(membership.is_active)
        self.assertFalse(inactive_user.is_active)

        issued = self.client.post(
            f"/api/v1/institution-core/staff/{membership.pk}/reset-password/",
            {"reactivate": True},
            format="json",
        )
        self.assertEqual(issued.status_code, 200, issued.data)
        membership.refresh_from_db()
        inactive_user.refresh_from_db()
        self.assertTrue(membership.is_active)
        self.assertTrue(inactive_user.is_active)
        self.assertTrue(inactive_user.check_password(issued.data["temporary_password"]))

    def test_invitation_endpoints_are_no_longer_registered(self):
        self.assertEqual(self.client.get("/api/v1/institution-core/staff/invitations/").status_code, 404)
        self.assertEqual(self.client.post(
            "/api/v1/institution-core/staff/invitations/accept/",
            {},
            format="json",
        ).status_code, 404)
