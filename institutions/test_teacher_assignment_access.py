from datetime import date

from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import User
from candidates.models import Candidate
from groups.models import Group
from institutions.models import AcademicPeriod, AcademicSession, Enrolment, Institution, TeachingAssignment
from subjects.models import Subject
from tenants.models import InstitutionMembership


class TeacherAssignmentAccessTests(APITestCase):
    def setUp(self):
        self.institution = Institution.objects.create(name="Teacher Scope School")
        self.other_institution = Institution.objects.create(name="Foreign Scope School")
        self.admin_user = User.objects.create_user("scope-admin@school.test")
        self.teacher_user = User.objects.create_user("scope-teacher@school.test")
        self.admin = InstitutionMembership.objects.create(
            user=self.admin_user, institution=self.institution, role="institution_admin",
        )
        self.teacher = InstitutionMembership.objects.create(
            user=self.teacher_user, institution=self.institution, role="teacher",
        )
        self.session = AcademicSession.objects.create(
            institution=self.institution,
            name="2026/2027",
            start_date=date(2026, 9, 1),
            end_date=date(2027, 7, 31),
        )
        self.period = AcademicPeriod.objects.create(
            institution=self.institution,
            session=self.session,
            name="Term 1",
            position=1,
            start_date=date(2026, 9, 1),
            end_date=date(2026, 12, 31),
        )
        self.assigned_group = Group.objects.create(institution=self.institution, name="Assigned", code="ASSIGNED")
        self.unassigned_group = Group.objects.create(institution=self.institution, name="Unassigned", code="UNASSIGNED")
        self.subject = Subject.objects.create(institution=self.institution, name="Science", code="SCI")
        self.assignment = TeachingAssignment.objects.create(
            institution=self.institution,
            teacher=self.teacher,
            subject=self.subject,
            group=self.assigned_group,
            session=self.session,
        )
        self.assigned_student = Candidate.objects.create(
            institution=self.institution, candidate_id="S-1", first_name="Assigned", last_name="Learner",
            email="private@example.test", phone="555-0101",
        )
        self.unassigned_student = Candidate.objects.create(
            institution=self.institution, candidate_id="S-2", first_name="Other", last_name="Learner",
        )
        self.foreign_student = Candidate.objects.create(
            institution=self.other_institution, candidate_id="F-1", first_name="Foreign", last_name="Learner",
        )
        Enrolment.objects.create(
            institution=self.institution, candidate=self.assigned_student, session=self.session,
            period=self.period, group=self.assigned_group, start_date=date(2026, 9, 1),
        )
        Enrolment.objects.create(
            institution=self.institution, candidate=self.unassigned_student, session=self.session,
            period=self.period, group=self.unassigned_group, start_date=date(2026, 9, 1),
        )

    def select(self, user):
        self.client.force_authenticate(user)
        self.client.credentials(HTTP_X_INSTITUTION_ID=str(self.institution.pk))

    def test_teacher_collections_and_candidate_profiles_follow_assignments_and_enrolments(self):
        self.select(self.teacher_user)
        classes = self.client.get("/api/v1/institution-core/classes/")
        self.assertEqual(classes.status_code, 200, classes.data)
        self.assertEqual([row["id"] for row in classes.data], [self.assigned_group.pk])
        sessions = self.client.get("/api/v1/institution-core/sessions/")
        self.assertEqual([row["id"] for row in sessions.data], [self.session.pk])
        assignments = self.client.get("/api/v1/institution-core/assignments/")
        self.assertEqual([row["id"] for row in assignments.data], [self.assignment.pk])
        enrolments = self.client.get("/api/v1/institution-core/enrolments/")
        self.assertEqual([row["candidate"] for row in enrolments.data], [self.assigned_student.pk])
        students = self.client.get("/api/v1/candidates/")
        self.assertEqual(students.status_code, 200, students.data)
        self.assertEqual([row["id"] for row in students.data["results"]], [self.assigned_student.pk])
        self.assertEqual(
            set(students.data["results"][0]),
            {"id", "candidate_id", "first_name", "last_name"},
        )
        self.assertEqual(
            self.client.get(f"/api/v1/candidates/{self.unassigned_student.pk}/").status_code,
            404,
        )
        self.assertEqual(
            self.client.get(f"/api/v1/groups/{self.unassigned_group.pk}/").status_code,
            404,
        )

    def test_teacher_cannot_write_student_records_or_cross_institution(self):
        self.select(self.teacher_user)
        update = self.client.patch(
            f"/api/v1/candidates/{self.assigned_student.pk}/",
            {"phone": "555-9999"},
            format="json",
        )
        self.assertEqual(update.status_code, 403)
        create = self.client.post(
            "/api/v1/candidates/",
            {"candidate_id": "S-3", "first_name": "New", "last_name": "Learner"},
            format="json",
        )
        self.assertEqual(create.status_code, 403)
        self.assertEqual(
            self.client.get(f"/api/v1/candidates/{self.foreign_student.pk}/").status_code,
            404,
        )
        self.client.credentials(HTTP_X_INSTITUTION_ID=str(self.other_institution.pk))
        self.assertEqual(self.client.get("/api/v1/institution-core/classes/").status_code, 404)

    def test_administrator_retains_institution_wide_student_and_class_visibility(self):
        self.select(self.admin_user)
        classes = self.client.get("/api/v1/institution-core/classes/")
        self.assertEqual({row["id"] for row in classes.data}, {self.assigned_group.pk, self.unassigned_group.pk})
        students = self.client.get("/api/v1/candidates/")
        self.assertEqual(
            {row["id"] for row in students.data["results"]},
            {self.assigned_student.pk, self.unassigned_student.pk},
        )

    def test_directly_created_teacher_assignment_and_attendance_are_visible_to_administrator(self):
        self.client.force_authenticate(self.admin_user)
        self.client.credentials(HTTP_X_INSTITUTION_ID=str(self.institution.pk))
        response = self.client.post(
            "/api/v1/institution-core/staff/teachers/",
            {
                "email": "direct-workflow@school.test",
                "full_name": "Direct Teacher",
                "assignment_session": self.session.pk,
                "assignment_group": self.unassigned_group.pk,
                "assignment_subject": self.subject.pk,
            },
            format="json",
            HTTP_X_INSTITUTION_ID=str(self.institution.pk),
        )
        self.assertEqual(response.status_code, 201, response.data)
        teacher_membership = InstitutionMembership.objects.get(user__email="direct-workflow@school.test")
        self.assertTrue(teacher_membership.is_active)
        self.assertTrue(teacher_membership.user.is_active)
        self.assertTrue(teacher_membership.user.check_password(response.data["initial_password"]))

        teacher_client = self.client.__class__(enforce_csrf_checks=True)
        csrf = teacher_client.get("/api/v1/auth/csrf/").data["csrfToken"]
        signed_in = teacher_client.post(
            "/api/v1/auth/login/",
            {
                "email": teacher_membership.user.email,
                "password": response.data["initial_password"],
            },
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
        )
        self.assertEqual(signed_in.status_code, 200, signed_in.data)
        teacher_client.credentials(HTTP_X_INSTITUTION_ID=str(self.institution.pk))
        classes = teacher_client.get("/api/v1/institution-core/classes/")
        self.assertEqual([row["id"] for row in classes.data], [self.unassigned_group.pk])
        roster = teacher_client.get("/api/v1/candidates/")
        self.assertEqual([row["id"] for row in roster.data["results"]], [self.unassigned_student.pk])

        attendance_path = "/api/v1/academic-operations/attendance/register/"
        attendance_date = timezone.localdate().isoformat()
        register = teacher_client.post(
            attendance_path,
            {
                "group": self.unassigned_group.pk,
                "session": self.session.pk,
                "period": self.period.pk,
                "attendance_date": attendance_date,
                "records": [{"candidate": self.unassigned_student.pk, "status": "present"}],
            },
            format="json",
            HTTP_X_CSRFTOKEN=signed_in.data["csrfToken"],
        )
        self.assertEqual(register.status_code, 200, register.data)
        self.assertEqual(register.data["summary"]["present"], 1)

        self.client.force_authenticate(self.admin_user)
        self.client.credentials(HTTP_X_INSTITUTION_ID=str(self.institution.pk))
        overview = self.client.get(
            "/api/v1/academic-operations/attendance/register/",
            {
                "group": self.unassigned_group.pk,
                "session": self.session.pk,
                "period": self.period.pk,
                "date": attendance_date,
            },
        )
        self.assertEqual(overview.status_code, 200, overview.data)
        self.assertEqual(overview.data["learners"][0]["candidate"], self.unassigned_student.pk)
        self.assertEqual(overview.data["summary"]["present"], 1)
