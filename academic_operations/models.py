from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import Q

from institutions.academic_models import (
    AcademicPeriod,
    AcademicSession,
    Enrolment,
    TeachingAssignment,
)


class Timetable(models.Model):
    institution = models.ForeignKey("institutions.Institution", on_delete=models.PROTECT, related_name="timetables")
    session = models.ForeignKey(AcademicSession, on_delete=models.PROTECT, related_name="timetables")
    period = models.ForeignKey(AcademicPeriod, null=True, blank=True, on_delete=models.PROTECT, related_name="timetables")
    period_key = models.PositiveBigIntegerField(default=0, editable=False)
    group = models.ForeignKey("groups.Group", on_delete=models.PROTECT, related_name="timetables")
    name = models.CharField(max_length=160)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="created_timetables")
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="updated_timetables")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("session__start_date", "group__name", "name", "pk")
        constraints = [
            models.UniqueConstraint(fields=("institution", "session", "group", "period_key"), name="timetable_scope_unique"),
            models.CheckConstraint(
                condition=Q(period__isnull=True, period_key=0) | Q(period__isnull=False, period_key=models.F("period")),
                name="timetable_period_key",
            ),
        ]
        indexes = [models.Index(fields=("institution", "session", "group"), name="op_timetable_scope_idx")]

    def clean(self):
        errors = {}
        self.period_key = self.period_id or 0
        if self.session_id and self.session.institution_id != self.institution_id:
            errors["session"] = "Select an academic session in this institution."
        if self.group_id and self.group.institution_id != self.institution_id:
            errors["group"] = "Select a class in this institution."
        if self.group_id and not self.group.is_active:
            errors["group"] = "Select an active class."
        if self.period_id:
            if self.period.institution_id != self.institution_id or self.period.session_id != self.session_id:
                errors["period"] = "Select an academic period in this session and institution."
        if self.is_active and self.session_id and self.session.status == AcademicSession.Status.CLOSED:
            errors["session"] = "Schedules cannot be created for a closed academic session."
        if self.pk:
            previous = type(self).objects.get(pk=self.pk)
            identity = ("institution_id", "session_id", "period_id", "group_id")
            if any(getattr(previous, field) != getattr(self, field) for field in identity):
                errors["non_field_errors"] = "Timetable ownership and academic context cannot be reassigned."
        if errors:
            raise ValidationError(errors)

    @transaction.atomic
    def save(self, *args, **kwargs):
        from institutions.models import Institution

        Institution.objects.select_for_update().get(pk=self.institution_id)
        self.full_clean()
        return super().save(*args, **kwargs)


class TimetableSlot(models.Model):
    class Day(models.IntegerChoices):
        MONDAY = 0, "Monday"
        TUESDAY = 1, "Tuesday"
        WEDNESDAY = 2, "Wednesday"
        THURSDAY = 3, "Thursday"
        FRIDAY = 4, "Friday"
        SATURDAY = 5, "Saturday"
        SUNDAY = 6, "Sunday"

    class Status(models.TextChoices):
        SCHEDULED = "scheduled", "Scheduled"
        CANCELLED = "cancelled", "Cancelled"

    timetable = models.ForeignKey(Timetable, on_delete=models.CASCADE, related_name="slots")
    day_of_week = models.PositiveSmallIntegerField(choices=Day.choices)
    subject = models.ForeignKey("subjects.Subject", on_delete=models.PROTECT, related_name="timetable_slots")
    teacher = models.ForeignKey("tenants.InstitutionMembership", on_delete=models.PROTECT, related_name="timetable_slots")
    start_time = models.TimeField()
    end_time = models.TimeField()
    room = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.SCHEDULED)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="created_timetable_slots")
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="updated_timetable_slots")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("day_of_week", "start_time", "pk")
        constraints = [
            models.CheckConstraint(condition=Q(end_time__gt=models.F("start_time")), name="timetable_slot_time_order"),
            models.CheckConstraint(condition=Q(day_of_week__gte=0, day_of_week__lte=6), name="timetable_slot_weekday_range"),
            models.CheckConstraint(condition=Q(status__in=("scheduled", "cancelled")), name="timetable_slot_status_valid"),
        ]
        indexes = [models.Index(fields=("timetable", "day_of_week", "status"), name="op_slot_day_status_idx")]

    def clean(self):
        errors = {}
        if self.start_time and self.end_time and self.end_time <= self.start_time:
            errors["end_time"] = "End time must be after start time."
        if self.timetable_id:
            timetable = self.timetable
            if timetable.session.status == AcademicSession.Status.CLOSED:
                errors["timetable"] = "Schedules cannot be changed for a closed academic session."
            if self.status == self.Status.SCHEDULED and self.subject_id and (
                self.subject.institution_id != timetable.institution_id or not self.subject.is_active
            ):
                errors["subject"] = "Select an active subject in this institution."
            if self.status == self.Status.SCHEDULED and self.teacher_id:
                teacher = self.teacher
                if (
                    teacher.institution_id != timetable.institution_id
                    or teacher.role != "teacher"
                    or not teacher.is_active
                    or not teacher.user.is_active
                ):
                    errors["teacher"] = "Select an active teacher in this institution."
            if self.status == self.Status.SCHEDULED and self.subject_id and self.teacher_id and timetable.group_id and timetable.session_id:
                assignments = TeachingAssignment.objects.filter(
                    institution_id=timetable.institution_id,
                    session_id=timetable.session_id,
                    group_id=timetable.group_id,
                    subject_id=self.subject_id,
                    teacher_id=self.teacher_id,
                    is_active=True,
                )
                if timetable.period_id:
                    assignments = assignments.filter(Q(period__isnull=True) | Q(period_id=timetable.period_id))
                else:
                    assignments = assignments.filter(period__isnull=True)
                if not assignments.exists():
                    errors["teacher"] = "The selected teacher is not assigned to this class and subject for this academic period."
            if self.status == self.Status.SCHEDULED and self.start_time and self.end_time and self.day_of_week is not None:
                for other in TimetableSlot.objects.filter(
                    timetable__institution_id=timetable.institution_id,
                    timetable__is_active=True,
                    day_of_week=self.day_of_week,
                    status=self.Status.SCHEDULED,
                    start_time__lt=self.end_time,
                    end_time__gt=self.start_time,
                ).exclude(pk=self.pk).select_related(
                    "timetable__session", "timetable__period", "timetable__group", "teacher",
                ):
                    other_timetable = other.timetable
                    own_start = timetable.period.start_date if timetable.period_id else timetable.session.start_date
                    own_end = timetable.period.end_date if timetable.period_id else timetable.session.end_date
                    other_start = other_timetable.period.start_date if other_timetable.period_id else other_timetable.session.start_date
                    other_end = other_timetable.period.end_date if other_timetable.period_id else other_timetable.session.end_date
                    if own_start > other_end or other_start > own_end:
                        continue
                    same_teacher = self.teacher_id and self.teacher_id == other.teacher_id
                    same_class = timetable.group_id == other_timetable.group_id
                    same_room = self.room.strip() and other.room.strip() and self.room.strip().casefold() == other.room.strip().casefold()
                    if same_teacher:
                        errors["teacher"] = "This teacher has another scheduled lesson during the selected time."
                    if same_class:
                        errors["timetable"] = "This class already has a lesson during the selected time."
                    if same_room:
                        errors["room"] = "This room is already booked during the selected time."
                    if errors:
                        break
        if errors:
            raise ValidationError(errors)

    @transaction.atomic
    def save(self, *args, **kwargs):
        from institutions.models import Institution

        institution_id = self.timetable.institution_id
        Institution.objects.select_for_update().get(pk=institution_id)
        self.room = self.room.strip()
        self.full_clean()
        return super().save(*args, **kwargs)


class AttendanceRecord(models.Model):
    class Status(models.TextChoices):
        PRESENT = "present", "Present"
        LATE = "late", "Late"
        ABSENT = "absent", "Absent"
        EXCUSED = "excused", "Excused"

    institution = models.ForeignKey("institutions.Institution", on_delete=models.PROTECT, related_name="attendance_records")
    candidate = models.ForeignKey("candidates.Candidate", on_delete=models.PROTECT, related_name="attendance_records")
    group = models.ForeignKey("groups.Group", on_delete=models.PROTECT, related_name="attendance_records")
    session = models.ForeignKey(AcademicSession, on_delete=models.PROTECT, related_name="attendance_records")
    period = models.ForeignKey(AcademicPeriod, null=True, blank=True, on_delete=models.PROTECT, related_name="attendance_records")
    attendance_date = models.DateField()
    status = models.CharField(max_length=12, choices=Status.choices)
    note = models.CharField(max_length=500, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="recorded_attendance")
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="updated_attendance")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("candidate__last_name", "candidate__first_name", "pk")
        constraints = [
            models.UniqueConstraint(fields=("candidate", "group", "attendance_date"), name="attendance_candidate_class_date_unique"),
            models.CheckConstraint(
                condition=Q(status__in=("present", "late", "absent", "excused")),
                name="attendance_status_valid",
            ),
        ]
        indexes = [
            models.Index(fields=("institution", "attendance_date", "group"), name="op_attendance_day_class_idx"),
            models.Index(fields=("institution", "candidate", "attendance_date"), name="op_attendance_student_day_idx"),
        ]

    def clean(self):
        errors = {}
        if self.pk:
            previous = type(self).objects.get(pk=self.pk)
            identity = ("institution_id", "candidate_id", "group_id", "session_id", "period_id", "attendance_date")
            if any(getattr(previous, field) != getattr(self, field) for field in identity):
                errors["non_field_errors"] = "Attendance history cannot be reassigned to another learner, class or date."
        if self.candidate_id and self.candidate.institution_id != self.institution_id:
            errors["candidate"] = "The learner must belong to this institution."
        if self.group_id and (self.group.institution_id != self.institution_id or not self.group.is_active):
            errors["group"] = "Select an active class in this institution."
        if self.session_id and self.session.institution_id != self.institution_id:
            errors["session"] = "Select an academic session in this institution."
        if self.period_id and (
            self.period.institution_id != self.institution_id or self.period.session_id != self.session_id
        ):
            errors["period"] = "Select an academic period in this session and institution."
        if self.session_id and self.attendance_date and not (
            self.session.start_date <= self.attendance_date <= self.session.end_date
        ):
            errors["attendance_date"] = "The attendance date must fall within the academic session."
        if self.period_id and self.attendance_date and not (
            self.period.start_date <= self.attendance_date <= self.period.end_date
        ):
            errors["attendance_date"] = "The attendance date must fall within the academic period."
        if self.session_id and self.session.status == AcademicSession.Status.CLOSED:
            errors["session"] = "Attendance cannot be changed for a closed academic session."
        if self.candidate_id and self.session_id and self.group_id and self.attendance_date:
            enrolments = Enrolment.objects.filter(
                institution_id=self.institution_id,
                candidate_id=self.candidate_id,
                group_id=self.group_id,
                session_id=self.session_id,
                status=Enrolment.Status.ACTIVE,
                candidate__status="active",
                group__is_active=True,
                start_date__lte=self.attendance_date,
            ).filter(Q(end_date__isnull=True) | Q(end_date__gte=self.attendance_date))
            if self.period_id:
                enrolments = enrolments.filter(Q(period__isnull=True) | Q(period_id=self.period_id))
            else:
                enrolments = enrolments.filter(period__isnull=True)
            if not enrolments.exists():
                errors["candidate"] = "The learner is not actively enrolled in this class and academic period on this date."
        if errors:
            raise ValidationError(errors)

    @transaction.atomic
    def save(self, *args, **kwargs):
        from institutions.models import Institution

        Institution.objects.select_for_update().get(pk=self.institution_id)
        self.note = self.note.strip()
        self.full_clean()
        return super().save(*args, **kwargs)
