from datetime import date, timedelta

from django.core.exceptions import ValidationError as ModelValidationError
from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import User
from audit.models import AuditEvent
from candidates.models import Candidate
from groups.models import Group
from institutions.academic_models import AcademicPeriod, AcademicSession, Enrolment, TeachingAssignment
from institutions.models import Institution
from subjects.models import Subject
from tenants.models import InstitutionMembership

from .models import AttendanceRecord, Timetable, TimetableSlot


class AcademicOperationsTests(APITestCase):
    base = "/api/v1/academic-operations/"

    def setUp(self):
        today = timezone.localdate()
        self.start = today - timedelta(days=30)
        self.end = today + timedelta(days=150)
        self.institution = Institution.objects.create(name="Operations Academy")
        self.other_institution = Institution.objects.create(name="Other Academy")
        self.admin = User.objects.create_user("operations-admin@example.test")
        self.teacher_user = User.objects.create_user("operations-teacher@example.test")
        self.other_teacher_user = User.objects.create_user("operations-other-teacher@example.test")
        self.other_admin = User.objects.create_user("other-admin@example.test")
        self.admin_membership = InstitutionMembership.objects.create(
            institution=self.institution, user=self.admin, role="institution_admin",
        )
        self.teacher_membership = InstitutionMembership.objects.create(
            institution=self.institution, user=self.teacher_user, role="teacher",
        )
        self.other_teacher_membership = InstitutionMembership.objects.create(
            institution=self.institution, user=self.other_teacher_user, role="teacher",
        )
        InstitutionMembership.objects.create(
            institution=self.other_institution, user=self.other_admin, role="institution_admin",
        )
        self.session = AcademicSession.objects.create(
            institution=self.institution,
            name="Current session",
            start_date=self.start,
            end_date=self.end,
            status=AcademicSession.Status.ACTIVE,
            current_for=self.institution,
        )
        self.period = AcademicPeriod.objects.create(
            institution=self.institution,
            session=self.session,
            name="Term 1",
            position=1,
            start_date=self.start,
            end_date=self.end,
            current_for=self.session,
        )
        self.group = Group.objects.create(institution=self.institution, name="Year 8", code="Y8")
        self.other_group = Group.objects.create(institution=self.institution, name="Year 9", code="Y9")
        self.unassigned_group = Group.objects.create(institution=self.institution, name="Year 10", code="Y10")
        self.foreign_group = Group.objects.create(institution=self.other_institution, name="Foreign", code="FG")
        self.subject = Subject.objects.create(institution=self.institution, name="Science", code="SCI")
        self.second_subject = Subject.objects.create(institution=self.institution, name="Mathematics", code="MTH")
        self.candidate = Candidate.objects.create(
            institution=self.institution, candidate_id="S001", first_name="Ada", last_name="Learner",
        )
        self.second_candidate = Candidate.objects.create(
            institution=self.institution, candidate_id="S002", first_name="Sam", last_name="Learner",
        )
        self.foreign_candidate = Candidate.objects.create(
            institution=self.other_institution, candidate_id="X001", first_name="Other", last_name="Learner",
        )
        self.enrolment = Enrolment.objects.create(
            institution=self.institution, candidate=self.candidate, session=self.session, period=self.period,
            group=self.group, start_date=self.start,
        )
        self.second_enrolment = Enrolment.objects.create(
            institution=self.institution, candidate=self.second_candidate, session=self.session, period=self.period,
            group=self.group, start_date=self.start,
        )
        self.assignment = TeachingAssignment.objects.create(
            institution=self.institution, teacher=self.teacher_membership, subject=self.subject,
            group=self.group, session=self.session, period=self.period,
        )
        self.second_group_assignment = TeachingAssignment.objects.create(
            institution=self.institution, teacher=self.other_teacher_membership, subject=self.second_subject,
            group=self.other_group, session=self.session, period=self.period,
        )
        self.client.force_authenticate(self.admin)

    def get(self, path, *, institution=None):
        institution_id = institution or self.institution.pk
        return self.client.get(
            self.base + path, HTTP_X_INSTITUTION_ID=str(institution_id),
        )

    def post(self, path, data, *, institution=None):
        institution_id = institution or self.institution.pk
        return self.client.post(
            self.base + path, data, format="json", HTTP_X_INSTITUTION_ID=str(institution_id),
        )

    def test_timetable_models_support_custom_times_and_cancelled_slots(self):
        timetable = Timetable.objects.create(
            institution=self.institution, session=self.session, period=self.period, group=self.group, name="Year 8",
        )
        slot = TimetableSlot.objects.create(
            timetable=timetable, day_of_week=0, subject=self.subject, teacher=self.teacher_membership,
            start_time="09:10", end_time="10:05", room="Lab 2",
        )
        self.assertEqual(slot.start_time.isoformat(), "09:10:00")
        slot.status = TimetableSlot.Status.CANCELLED
        slot.save()
        self.assertEqual(TimetableSlot.objects.get(pk=slot.pk).status, TimetableSlot.Status.CANCELLED)

    def test_timetable_rejects_invalid_time_and_interval_conflicts(self):
        timetable = Timetable.objects.create(
            institution=self.institution, session=self.session, period=self.period, group=self.group, name="Year 8",
        )
        TimetableSlot.objects.create(
            timetable=timetable, day_of_week=1, subject=self.subject, teacher=self.teacher_membership,
            start_time="09:00", end_time="10:00", room="Room A",
        )
        non_overlapping = TimetableSlot.objects.create(
            timetable=timetable, day_of_week=1, subject=self.subject, teacher=self.teacher_membership,
            start_time="10:00", end_time="11:00", room="Room A",
        )
        self.assertEqual(non_overlapping.status, TimetableSlot.Status.SCHEDULED)
        with self.assertRaises(ModelValidationError) as time_error:
            TimetableSlot.objects.create(
                timetable=timetable, day_of_week=2, subject=self.subject, teacher=self.teacher_membership,
                start_time="10:00", end_time="10:00",
            )
        self.assertIn("end_time", time_error.exception.message_dict)
        with self.assertRaises(ModelValidationError) as conflict_error:
            TimetableSlot.objects.create(
                timetable=timetable, day_of_week=1, subject=self.subject, teacher=self.teacher_membership,
                start_time="09:30", end_time="10:30", room="Room B",
            )
        self.assertIn("teacher", conflict_error.exception.message_dict)
        self.assertIn("timetable", conflict_error.exception.message_dict)

    def test_timetable_requires_teacher_assignment_and_detects_room_overlap(self):
        first = Timetable.objects.create(
            institution=self.institution, session=self.session, period=self.period, group=self.group, name="Year 8",
        )
        other = Timetable.objects.create(
            institution=self.institution, session=self.session, period=self.period, group=self.other_group, name="Year 9",
        )
        TimetableSlot.objects.create(
            timetable=first, day_of_week=2, subject=self.subject, teacher=self.teacher_membership,
            start_time="11:00", end_time="12:00", room="Lab 1",
        )
        with self.assertRaises(ModelValidationError) as room_error:
            TimetableSlot.objects.create(
                timetable=other, day_of_week=2, subject=self.second_subject, teacher=self.other_teacher_membership,
                start_time="11:30", end_time="12:30", room="lab 1",
            )
        self.assertIn("room", room_error.exception.message_dict)
        with self.assertRaises(ModelValidationError) as assignment_error:
            TimetableSlot.objects.create(
                timetable=other, day_of_week=3, subject=self.subject, teacher=self.other_teacher_membership,
                start_time="12:00", end_time="13:00",
            )
        self.assertIn("teacher", assignment_error.exception.message_dict)

    def test_timetable_api_is_tenant_scoped_and_admin_managed(self):
        other_session = AcademicSession.objects.create(
            institution=self.other_institution, name="Foreign session", start_date=self.start, end_date=self.end,
        )
        foreign_timetable = Timetable.objects.create(
            institution=self.other_institution, session=other_session, group=self.foreign_group, name="Foreign timetable",
        )
        response = self.post("timetables/", {
            "name": "Year 8", "session": self.session.pk, "period": self.period.pk, "group": self.group.pk,
        })
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["institution"], self.institution.pk)
        self.assertEqual(self.get(f"timetables/{foreign_timetable.pk}/").status_code, 404)
        self.assertNotIn(foreign_timetable.pk, [row["id"] for row in self.get("timetables/").data])
        self.assertEqual(
            self.post("timetables/", {
                "institution": self.other_institution.pk, "name": "Injected", "session": self.session.pk,
                "period": self.period.pk, "group": self.group.pk,
            }).status_code,
            400,
        )

    def test_timetable_slot_api_reports_partial_conflicts(self):
        timetable = Timetable.objects.create(
            institution=self.institution, session=self.session, period=self.period, group=self.group, name="Year 8",
        )
        TimetableSlot.objects.create(
            timetable=timetable, day_of_week=1, subject=self.subject, teacher=self.teacher_membership,
            start_time="09:00", end_time="10:00",
        )
        response = self.post("slots/", {
            "timetable": timetable.pk, "day_of_week": 1, "subject": self.subject.pk,
            "teacher": self.teacher_membership.pk, "start_time": "09:30", "end_time": "10:30",
        })
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("teacher", response.data)
        self.assertIn("another scheduled lesson", str(response.data["teacher"]))

    def test_options_endpoint_scopes_timetable_and_attendance_choices_to_role(self):
        admin_response = self.get("options/?module=attendance")
        self.assertEqual(admin_response.status_code, 200, admin_response.data)
        self.assertEqual(admin_response.data["institution"], self.institution.pk)
        self.assertEqual(len(admin_response.data["groups"]), 3)
        self.assertEqual(len(admin_response.data["assignments"]), 2)
        invalid_module = self.get("options/?module=finance")
        self.assertEqual(invalid_module.status_code, 400)

        self.client.force_authenticate(self.teacher_user)
        teacher_response = self.get("options/?module=attendance")
        self.assertEqual(teacher_response.status_code, 200, teacher_response.data)
        self.assertEqual([group["id"] for group in teacher_response.data["groups"]], [self.group.pk])
        self.assertEqual([item["id"] for item in teacher_response.data["assignments"]], [self.assignment.pk])

    def test_teacher_reads_assigned_timetable_but_cannot_manage_schedule(self):
        timetable = Timetable.objects.create(
            institution=self.institution, session=self.session, period=self.period, group=self.group, name="Year 8",
        )
        self.client.force_authenticate(self.teacher_user)
        headers = {"HTTP_X_INSTITUTION_ID": str(self.institution.pk)}
        self.assertEqual(self.client.get(self.base + "timetables/", **headers).status_code, 200)
        self.assertIn(
            self.client.post(self.base + "timetables/", {
                "name": "Teacher created", "session": self.session.pk, "period": self.period.pk, "group": self.group.pk,
            }, format="json", **headers).status_code,
            (403, 404),
        )
        self.assertIn(
            self.client.post(self.base + "slots/", {
                "timetable": timetable.pk, "day_of_week": 1, "subject": self.subject.pk,
                "teacher": self.teacher_membership.pk, "start_time": "09:00", "end_time": "10:00",
            }, format="json", **headers).status_code,
            (403, 404),
        )

    def test_attendance_register_keeps_missing_separate_from_absent(self):
        response = self.get(
            f"attendance/register/?group={self.group.pk}&session={self.session.pk}&period={self.period.pk}&date={timezone.localdate().isoformat()}",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["register_status"], "not_started")
        self.assertEqual(response.data["summary"]["unrecorded"], 2)
        self.assertEqual(response.data["summary"]["absent"], 0)
        self.assertIsNone(response.data["summary"]["attendance_rate"])

    def test_institution_admin_can_review_register_but_cannot_record_attendance(self):
        response = self.post("attendance/register/", {
            "group": self.group.pk,
            "session": self.session.pk,
            "period": self.period.pk,
            "attendance_date": timezone.localdate().isoformat(),
            "records": [{"candidate": self.candidate.pk, "status": "present"}],
        })
        self.assertEqual(response.status_code, 404, response.data)
        self.assertEqual(AttendanceRecord.objects.count(), 0)

        review = self.get(
            f"attendance/register/?group={self.group.pk}&session={self.session.pk}&period={self.period.pk}&date={timezone.localdate().isoformat()}",
        )
        self.assertEqual(review.status_code, 200, review.data)
        self.assertEqual(review.data["register_status"], "not_started")

    def test_pending_institution_access_denies_assigned_teacher_attendance(self):
        self.institution.access_state = Institution.AccessState.PENDING
        self.institution.save(update_fields=["access_state", "updated_at"])
        self.client.force_authenticate(self.teacher_user)
        path = f"attendance/register/?group={self.group.pk}&session={self.session.pk}&period={self.period.pk}&date={timezone.localdate().isoformat()}"

        self.assertEqual(self.get(path).status_code, 403)
        response = self.post("attendance/register/", {
            "group": self.group.pk, "session": self.session.pk, "period": self.period.pk,
            "attendance_date": timezone.localdate().isoformat(),
            "records": [{"candidate": self.candidate.pk, "status": "present"}],
        })
        self.assertEqual(response.status_code, 403, response.data)
        self.assertEqual(AttendanceRecord.objects.count(), 0)

    def test_attendance_saves_all_statuses_updates_without_duplicates_and_audits(self):
        self.client.force_authenticate(self.teacher_user)
        attendance_date = timezone.localdate()
        response = self.post("attendance/register/", {
            "group": self.group.pk,
            "session": self.session.pk,
            "period": self.period.pk,
            "attendance_date": attendance_date.isoformat(),
            "records": [
                {"candidate": self.candidate.pk, "status": "present"},
                {"candidate": self.second_candidate.pk, "status": "late"},
            ],
        })
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["register_status"], "saved")
        self.assertEqual(response.data["summary"]["attendance_rate"], 100)
        self.assertEqual(AttendanceRecord.objects.filter(group=self.group, attendance_date=attendance_date).count(), 2)
        self.assertEqual(AuditEvent.objects.filter(metadata__action="attendance_register_saved").count(), 1)

        updated = self.post("attendance/register/", {
            "group": self.group.pk,
            "session": self.session.pk,
            "period": self.period.pk,
            "attendance_date": attendance_date.isoformat(),
            "records": [
                {"candidate": self.candidate.pk, "status": "excused", "note": "Approved leave"},
                {"candidate": self.second_candidate.pk, "status": "absent"},
            ],
        })
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertEqual(AttendanceRecord.objects.filter(group=self.group, attendance_date=attendance_date).count(), 2)
        self.assertEqual(updated.data["summary"]["excused"], 1)
        self.assertEqual(updated.data["summary"]["absent"], 1)
        self.assertEqual(updated.data["summary"]["attendance_rate"], 0)

    def test_attendance_batch_rejects_duplicate_and_unenrolled_or_foreign_learners(self):
        self.client.force_authenticate(self.teacher_user)
        base = {
            "group": self.group.pk, "session": self.session.pk, "period": self.period.pk,
            "attendance_date": timezone.localdate().isoformat(),
        }
        duplicate = self.post("attendance/register/", {
            **base, "records": [
                {"candidate": self.candidate.pk, "status": "present"},
                {"candidate": self.candidate.pk, "status": "absent"},
            ],
        })
        self.assertEqual(duplicate.status_code, 400)
        foreign = self.post("attendance/register/", {
            **base, "records": [{"candidate": self.foreign_candidate.pk, "status": "present"}],
        })
        self.assertEqual(foreign.status_code, 400)
        unenrolled_candidate = Candidate.objects.create(
            institution=self.institution, candidate_id="S003", first_name="New", last_name="Learner",
        )
        unenrolled = self.post("attendance/register/", {
            **base, "records": [{"candidate": unenrolled_candidate.pk, "status": "present"}],
        })
        self.assertEqual(unenrolled.status_code, 400)
        self.assertEqual(AttendanceRecord.objects.count(), 0)

    def test_teacher_can_record_only_assigned_class_and_cannot_view_other_tenant(self):
        self.client.force_authenticate(self.teacher_user)
        attendance_date = timezone.localdate().isoformat()
        headers = {"HTTP_X_INSTITUTION_ID": str(self.institution.pk)}
        data = {
            "group": self.group.pk, "session": self.session.pk, "period": self.period.pk,
            "attendance_date": attendance_date,
            "records": [{"candidate": self.candidate.pk, "status": "present"}],
        }
        self.assertEqual(self.client.post(self.base + "attendance/register/", data, format="json", **headers).status_code, 200)
        other_data = {**data, "group": self.unassigned_group.pk}
        self.assertEqual(self.client.post(self.base + "attendance/register/", other_data, format="json", **headers).status_code, 403)
        self.assertEqual(
            self.client.get(self.base + "attendance/register/", {
                "group": self.group.pk, "session": self.session.pk, "period": self.period.pk, "date": attendance_date,
            }, **{"HTTP_X_INSTITUTION_ID": str(self.other_institution.pk)}).status_code,
            404,
        )

    def test_teacher_history_is_limited_to_assigned_session_and_period(self):
        later_session = AcademicSession.objects.create(
            institution=self.institution, name="Later session",
            start_date=self.start + timedelta(days=1), end_date=self.end,
        )
        later_enrolment = Enrolment.objects.create(
            institution=self.institution, candidate=self.candidate, session=later_session,
            group=self.group, start_date=later_session.start_date,
        )
        later_assignment = TeachingAssignment.objects.create(
            institution=self.institution, teacher=self.other_teacher_membership, subject=self.subject,
            group=self.group, session=later_session,
        )
        AttendanceRecord.objects.create(
            institution=self.institution, candidate=later_enrolment.candidate, group=self.group,
            session=later_session, attendance_date=later_session.start_date, status=AttendanceRecord.Status.PRESENT,
        )

        self.client.force_authenticate(self.teacher_user)
        response = self.get(f"attendance/history/?group={self.group.pk}&session={later_session.pk}")

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["count"], 0)
        self.assertNotEqual(later_assignment.teacher_id, self.teacher_membership.pk)

    def test_admin_overview_shares_teacher_register_and_filters_by_assignment(self):
        attendance_date = timezone.localdate()
        self.client.force_authenticate(self.teacher_user)
        saved = self.post("attendance/register/", {
            "group": self.group.pk,
            "session": self.session.pk,
            "period": self.period.pk,
            "attendance_date": attendance_date.isoformat(),
            "records": [{"candidate": self.candidate.pk, "status": "absent"}],
        })
        self.assertEqual(saved.status_code, 200, saved.data)

        self.client.force_authenticate(self.admin)
        correction = self.post("attendance/register/", {
            "group": self.group.pk,
            "session": self.session.pk,
            "period": self.period.pk,
            "attendance_date": attendance_date.isoformat(),
            "records": [{"candidate": self.candidate.pk, "status": "present"}],
        })
        self.assertEqual(correction.status_code, 404, correction.data)
        record = AttendanceRecord.objects.get(candidate=self.candidate, group=self.group, attendance_date=attendance_date)
        self.assertEqual(record.status, AttendanceRecord.Status.ABSENT)
        overview = self.get(f"attendance/overview/?session={self.session.pk}&date={attendance_date.isoformat()}")

        self.assertEqual(overview.status_code, 200, overview.data)
        groups = {row["group"]: row for row in overview.data["groups"]}
        self.assertEqual(groups[self.group.pk]["register_status"], "incomplete")
        self.assertEqual(groups[self.group.pk]["absent"], 1)
        self.assertEqual(groups[self.group.pk]["unrecorded"], 1)
        self.assertEqual(groups[self.unassigned_group.pk]["register_status"], "no_learners")

        filtered = self.get(
            f"attendance/overview/?session={self.session.pk}&date={attendance_date.isoformat()}&teacher={self.teacher_membership.pk}&subject={self.subject.pk}",
        )
        self.assertEqual(filtered.status_code, 200, filtered.data)
        self.assertEqual([row["group"] for row in filtered.data["groups"]], [self.group.pk])
        cross_tenant_group = self.get(
            f"attendance/overview/?session={self.session.pk}&group={self.foreign_group.pk}",
        )
        self.assertEqual(cross_tenant_group.status_code, 404)

        self.client.force_authenticate(self.teacher_user)
        teacher_response = self.get(f"attendance/overview/?session={self.session.pk}")
        self.assertEqual(teacher_response.status_code, 404)

    def test_student_cannot_read_institution_attendance(self):
        student = User.objects.create_user("operations-student@example.test")
        InstitutionMembership.objects.create(
            institution=self.institution, user=student, role=InstitutionMembership.Role.STUDENT,
        )
        self.client.force_authenticate(student)

        for path in (
            f"attendance/register/?group={self.group.pk}&session={self.session.pk}&date={timezone.localdate().isoformat()}",
            "attendance/history/",
            "attendance/overview/",
        ):
            response = self.get(path)
            self.assertIn(response.status_code, (403, 404), (path, response.data))

    def test_attendance_rate_excludes_excused_and_unrecorded_learners(self):
        attendance_date = timezone.localdate()
        AttendanceRecord.objects.create(
            institution=self.institution, candidate=self.candidate, group=self.group, session=self.session,
            period=self.period, attendance_date=attendance_date, status=AttendanceRecord.Status.PRESENT,
        )
        AttendanceRecord.objects.create(
            institution=self.institution, candidate=self.second_candidate, group=self.group, session=self.session,
            period=self.period, attendance_date=attendance_date, status=AttendanceRecord.Status.EXCUSED,
        )
        response = self.get(
            f"attendance/register/?group={self.group.pk}&session={self.session.pk}&period={self.period.pk}&date={attendance_date.isoformat()}",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["summary"]["attendance_rate"], 100)
        self.assertEqual(response.data["summary"]["attendance_rate_denominator"], 1)
        self.assertEqual(response.data["summary"]["unrecorded"], 0)

    def test_dashboard_returns_real_role_scoped_academic_and_daily_data(self):
        today = timezone.localdate()
        timetable = Timetable.objects.create(
            institution=self.institution, session=self.session, period=self.period, group=self.group, name="Year 8",
        )
        TimetableSlot.objects.create(
            timetable=timetable, day_of_week=today.weekday(), subject=self.subject,
            teacher=self.teacher_membership, start_time="08:30", end_time="09:15",
        )
        AttendanceRecord.objects.create(
            institution=self.institution, candidate=self.candidate, group=self.group, session=self.session,
            period=self.period, attendance_date=today, status=AttendanceRecord.Status.PRESENT,
        )
        response = self.get("dashboard/")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["active_students"], 2)
        self.assertEqual(response.data["active_staff"], 2)
        self.assertEqual(response.data["active_classes"], 3)
        self.assertEqual(len(response.data["lessons"]), 1)
        self.assertEqual(response.data["attendance"]["totals"]["present"], 1)
        self.assertEqual(response.data["attendance"]["totals"]["unrecorded"], 1)
        self.assertEqual(response.data["upcoming_assessments"], [])

        self.client.force_authenticate(self.teacher_user)
        teacher_response = self.get("dashboard/")
        self.assertEqual(teacher_response.status_code, 200, teacher_response.data)
        self.assertIsNone(teacher_response.data["active_staff"])
        self.assertEqual(teacher_response.data["active_classes"], 1)
        self.assertEqual(len(teacher_response.data["lessons"]), 1)

    def test_dashboard_handles_teacher_without_assigned_groups(self):
        teacher = User.objects.create_user("unassigned-teacher@example.test")
        InstitutionMembership.objects.create(
            institution=self.institution, user=teacher, role="teacher",
        )
        self.client.force_authenticate(teacher)

        response = self.get("dashboard/")

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["active_classes"], 0)
        self.assertEqual(response.data["attendance"]["groups"], [])
        self.assertEqual(
            response.data["attendance"]["totals"],
            {
                "present": 0, "late": 0, "absent": 0, "excused": 0, "recorded": 0,
                "unrecorded": 0, "enrolled": 0, "attendance_rate": None,
                "attendance_rate_denominator": 0,
            },
        )

    def test_attendance_history_is_tenant_scoped_and_paginated(self):
        AttendanceRecord.objects.create(
            institution=self.institution, candidate=self.candidate, group=self.group, session=self.session,
            period=self.period, attendance_date=timezone.localdate(), status=AttendanceRecord.Status.PRESENT,
        )
        response = self.get(f"attendance/history/?group={self.group.pk}")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["candidate_id"], self.candidate.candidate_id)

    def test_closed_session_cannot_receive_attendance(self):
        self.period.current_for = None
        self.period.save()
        self.session.current_for = None
        self.session.status = AcademicSession.Status.CLOSED
        self.session.save()
        with self.assertRaises(ModelValidationError):
            AttendanceRecord.objects.create(
                institution=self.institution, candidate=self.candidate, group=self.group, session=self.session,
                period=self.period, attendance_date=timezone.localdate(), status=AttendanceRecord.Status.PRESENT,
            )
