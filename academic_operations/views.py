from datetime import date

from django.core.exceptions import ValidationError as ModelValidationError
from django.core.paginator import EmptyPage, Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, Exists, OuterRef, Q
from django.utils import timezone
from rest_framework import viewsets
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from assessments.models import Assessment
from audit.models import AuditEvent
from audit.services import record_event
from candidates.models import Candidate
from groups.models import Group
from institutions.academic_models import AcademicPeriod, AcademicSession, Enrolment, TeachingAssignment
from institutions.entitlements import require_capability
from institutions.models import Institution
from institutions.permissions import is_platform_administrator
from institutions.workspace_access import WorkspaceAccessMixin
from subjects.models import Subject
from tenants.models import InstitutionMembership
from tenants.querysets import resolve_institution_context

from .models import AttendanceRecord, Timetable, TimetableSlot
from .serializers import (
    AttendanceRegisterInputSerializer,
    TimetableSerializer,
    TimetableSlotSerializer,
)
from .services import (
    attendance_counts,
    current_academic_context,
    daily_attendance_summary,
    eligible_enrolments,
    institution_today,
    slots_for_date,
    teacher_can_manage_group,
)


class OperationsAccessMixin(WorkspaceAccessMixin):
    permission_classes = (IsAuthenticated,)
    workspace_module = None
    capability = None
    read_roles = {"institution_admin", "teacher"}
    write_roles = {"institution_admin"}

    def get_institution(self, *, write=False):
        if not hasattr(self, "_institution"):
            roles = self.write_roles if write else self.read_roles
            self._institution = resolve_institution_context(self.request, roles)
            require_capability(self._institution, self.capability)
        return self._institution

    def initial(self, request, *args, **kwargs):
        self.workspace_module = self.capability
        super().initial(request, *args, **kwargs)


def _integer_filter(request, name):
    raw = request.query_params.get(name)
    if raw in (None, ""):
        return None
    if not raw.isdigit():
        raise ValidationError({name: "Select a valid record."})
    return int(raw)


class TimetableViewSet(OperationsAccessMixin, viewsets.ModelViewSet):
    capability = "timetable"
    serializer_class = TimetableSerializer
    http_method_names = ("get", "post", "patch", "head", "options")

    def get_institution(self, *, write=None):
        return super().get_institution(write=self.request.method not in ("GET", "HEAD", "OPTIONS"))

    def get_queryset(self):
        institution = self.get_institution()
        queryset = Timetable.objects.filter(institution=institution).select_related(
            "session", "period", "group",
        ).annotate(slot_count=Count("slots", filter=Q(slots__status=TimetableSlot.Status.SCHEDULED)))
        if self.request.user.institution_memberships.filter(
            institution=institution, is_active=True, role="teacher",
        ).exists() and not self.request.user.institution_memberships.filter(
            institution=institution, is_active=True, role__in=("institution_admin", "platform_admin"),
        ).exists():
            queryset = queryset.filter(
                slots__teacher__user=self.request.user,
                slots__status=TimetableSlot.Status.SCHEDULED,
            )
        for field in ("session", "period", "group"):
            value = _integer_filter(self.request, field)
            if value is not None:
                queryset = queryset.filter(**{f"{field}_id": value})
        return queryset.distinct()

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "institution": self.get_institution()}

    def perform_create(self, serializer):
        institution = self.get_institution(write=True)
        try:
            with transaction.atomic():
                Institution.objects.select_for_update().get(pk=institution.pk)
                timetable = serializer.save(institution=institution, created_by=self.request.user, updated_by=self.request.user)
                record_event(
                    institution=institution,
                    actor=self.request.user,
                    event_type=AuditEvent.Type.INSTITUTION_CORE_CHANGED,
                    resource=timetable,
                    metadata={"action": "timetable_created"},
                )
        except ModelValidationError as error:
            raise ValidationError(getattr(error, "message_dict", None) or error.messages)
        except IntegrityError:
            raise ValidationError("A timetable already exists for this class and academic period.")

    def perform_update(self, serializer):
        institution = self.get_institution(write=True)
        try:
            with transaction.atomic():
                Institution.objects.select_for_update().get(pk=institution.pk)
                timetable = serializer.save(updated_by=self.request.user)
                record_event(
                    institution=institution,
                    actor=self.request.user,
                    event_type=AuditEvent.Type.INSTITUTION_CORE_CHANGED,
                    resource=timetable,
                    metadata={"action": "timetable_updated"},
                )
        except ModelValidationError as error:
            raise ValidationError(getattr(error, "message_dict", None) or error.messages)
        except IntegrityError:
            raise ValidationError("A timetable already exists for this class and academic period.")


class TimetableSlotViewSet(OperationsAccessMixin, viewsets.ModelViewSet):
    capability = "timetable"
    serializer_class = TimetableSlotSerializer
    http_method_names = ("get", "post", "patch", "head", "options")

    def get_institution(self, *, write=None):
        return super().get_institution(write=self.request.method not in ("GET", "HEAD", "OPTIONS"))

    def get_queryset(self):
        institution = self.get_institution()
        queryset = TimetableSlot.objects.filter(timetable__institution=institution, timetable__is_active=True).select_related(
            "timetable__institution", "timetable__session", "timetable__period",
            "timetable__group", "subject", "teacher__user",
        )
        if self.request.user.institution_memberships.filter(
            institution=institution, is_active=True, role="teacher",
        ).exists() and not self.request.user.institution_memberships.filter(
            institution=institution, is_active=True, role__in=("institution_admin", "platform_admin"),
        ).exists():
            queryset = queryset.filter(teacher__user=self.request.user)
        for field, query_name in (
            ("timetable__session_id", "session"),
            ("timetable__period_id", "period"),
            ("timetable__group_id", "group"),
            ("teacher_id", "teacher"),
            ("subject_id", "subject"),
            ("day_of_week", "day"),
        ):
            value = _integer_filter(self.request, query_name)
            if value is not None:
                queryset = queryset.filter(**{field: value})
        status = self.request.query_params.get("status", TimetableSlot.Status.SCHEDULED)
        if status not in TimetableSlot.Status.values:
            raise ValidationError({"status": "Select a valid schedule status."})
        return queryset.filter(status=status)

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "institution": self.get_institution()}

    def perform_create(self, serializer):
        institution = self.get_institution(write=True)
        try:
            with transaction.atomic():
                Institution.objects.select_for_update().get(pk=institution.pk)
                slot = serializer.save(created_by=self.request.user, updated_by=self.request.user)
                record_event(
                    institution=institution,
                    actor=self.request.user,
                    event_type=AuditEvent.Type.INSTITUTION_CORE_CHANGED,
                    resource=slot,
                    metadata={"action": "timetable_slot_created"},
                )
        except ModelValidationError as error:
            raise ValidationError(getattr(error, "message_dict", None) or error.messages)
        except IntegrityError:
            raise ValidationError("The schedule conflicts with another lesson. Refresh and review the timetable.")

    def perform_update(self, serializer):
        institution = self.get_institution(write=True)
        try:
            with transaction.atomic():
                Institution.objects.select_for_update().get(pk=institution.pk)
                slot = serializer.save(updated_by=self.request.user)
                record_event(
                    institution=institution,
                    actor=self.request.user,
                    event_type=AuditEvent.Type.INSTITUTION_CORE_CHANGED,
                    resource=slot,
                    metadata={"action": "timetable_slot_cancelled" if slot.status == "cancelled" else "timetable_slot_updated"},
                )
        except ModelValidationError as error:
            raise ValidationError(getattr(error, "message_dict", None) or error.messages)
        except IntegrityError:
            raise ValidationError("The schedule conflicts with another lesson. Refresh and review the timetable.")


class OperationsOptionsView(OperationsAccessMixin, APIView):
    capability = "timetable"

    def initial(self, request, *args, **kwargs):
        module = request.query_params.get("module", "timetable")
        if module not in {"timetable", "attendance"}:
            raise ValidationError({"module": "Select timetable or attendance options."})
        self.capability = module
        super().initial(request, *args, **kwargs)

    def get(self, request):
        institution = self.get_institution()
        session_id = _integer_filter(request, "session")
        session, current_period = current_academic_context(institution)
        sessions = AcademicSession.objects.filter(institution=institution).exclude(status=AcademicSession.Status.CLOSED)
        selected_session = sessions.filter(pk=session_id).first() if session_id else session
        if session_id and selected_session is None:
            raise NotFound("Academic session not found.")
        periods = AcademicPeriod.objects.filter(institution=institution, session=selected_session) if selected_session else AcademicPeriod.objects.none()
        groups = Group.objects.filter(institution=institution, is_active=True)
        assignments = TeachingAssignment.objects.filter(
            institution=institution,
            is_active=True,
            session=selected_session,
            teacher__role="teacher",
            teacher__is_active=True,
            teacher__user__is_active=True,
            group__is_active=True,
            subject__is_active=True,
        ).select_related("teacher__user", "group", "subject", "period")
        if request.user.institution_memberships.filter(institution=institution, is_active=True, role="teacher").exists() and not request.user.institution_memberships.filter(
            institution=institution, is_active=True, role__in=("institution_admin", "platform_admin"),
        ).exists():
            assignments = assignments.filter(teacher__user=request.user)
            groups = groups.filter(pk__in=assignments.values("group_id"))
        return Response({
            "institution": institution.pk,
            "today": institution_today(institution).isoformat(),
            "sessions": list(sessions.values("id", "name", "start_date", "end_date", "status")),
            "session": selected_session.pk if selected_session else None,
            "period": current_period.pk if current_period and selected_session and current_period.session_id == selected_session.pk else None,
            "periods": list(periods.values("id", "name", "start_date", "end_date", "position")),
            "groups": list(groups.order_by("name").values("id", "name", "code")),
            "assignments": [
                {
                    "id": assignment.pk,
                    "teacher": assignment.teacher_id,
                    "teacher_name": assignment.teacher.user.get_full_name() or assignment.teacher.user.email,
                    "group": assignment.group_id,
                    "group_name": assignment.group.name,
                    "subject": assignment.subject_id,
                    "subject_name": assignment.subject.name,
                    "period": assignment.period_id,
                    "period_name": assignment.period.name if assignment.period_id else None,
                }
                for assignment in assignments
            ],
        })


class AttendanceRegisterView(OperationsAccessMixin, APIView):
    capability = "attendance"
    write_roles = {"teacher"}

    def _context(self, request, *, write=False):
        institution = self.get_institution(write=write)
        group_id = _integer_filter(request, "group") if request.method == "GET" else request.data.get("group")
        session_id = _integer_filter(request, "session") if request.method == "GET" else request.data.get("session")
        period_id = _integer_filter(request, "period") if request.method == "GET" else request.data.get("period")
        try:
            group = Group.objects.get(pk=group_id, institution=institution, is_active=True)
            session = AcademicSession.objects.get(pk=session_id, institution=institution)
            period = AcademicPeriod.objects.get(pk=period_id, institution=institution, session=session) if period_id else None
        except (Group.DoesNotExist, AcademicSession.DoesNotExist, AcademicPeriod.DoesNotExist, TypeError, ValueError):
            raise ValidationError("Select a valid class, academic session and period.")
        return institution, group, session, period

    def _ensure_teacher_scope(self, request, institution, group, session, period, *, write=False):
        if write:
            if not teacher_can_manage_group(
                user=request.user, institution=institution, group=group, session=session, period=period,
            ):
                raise PermissionDenied("Attendance can only be recorded by a teacher assigned to this class and session.")
            return
        is_admin = is_platform_administrator(request.user) or request.user.institution_memberships.filter(
            institution=institution, is_active=True, role__in=("institution_admin", "platform_admin"),
        ).exists()
        if not is_admin and not teacher_can_manage_group(
            user=request.user, institution=institution, group=group, session=session, period=period,
        ):
            raise PermissionDenied("You can only manage attendance for a class assigned to you.")

    def get(self, request):
        institution, group, session, period = self._context(request)
        raw_date = request.query_params.get("date") or institution_today(institution).isoformat()
        try:
            attendance_date = date.fromisoformat(raw_date)
        except (TypeError, ValueError):
            raise ValidationError({"date": "Enter a valid date in YYYY-MM-DD format."})
        self._ensure_teacher_scope(request, institution, group, session, period)
        self._validate_attendance_date(session, period, attendance_date)
        return self._register_response(institution, group, session, period, attendance_date)

    def _validate_attendance_date(self, session, period, attendance_date):
        if not session.start_date <= attendance_date <= session.end_date:
            raise ValidationError({"date": "Choose a date within the academic session."})
        if period and not period.start_date <= attendance_date <= period.end_date:
            raise ValidationError({"date": "Choose a date within the academic period."})

    def _register_response(self, institution, group, session, period, attendance_date):
        enrolments = eligible_enrolments(
            institution=institution, group=group, session=session, period=period, attendance_date=attendance_date,
        )
        learners = list(enrolments)
        eligible_ids = [enrolment.candidate_id for enrolment in learners]
        records = AttendanceRecord.objects.filter(
            institution=institution, group=group, session=session, period=period,
            attendance_date=attendance_date, candidate_id__in=eligible_ids,
        ).select_related("candidate")
        record_map = {record.candidate_id: record for record in records}
        rows = []
        for enrolment in learners:
            record = record_map.get(enrolment.candidate_id)
            rows.append({
                "candidate": enrolment.candidate_id,
                "candidate_id": enrolment.candidate.candidate_id,
                "name": f"{enrolment.candidate.first_name} {enrolment.candidate.last_name}".strip(),
                "status": record.status if record else None,
                "note": record.note if record else "",
                "record_id": record.pk if record else None,
            })
        counts = attendance_counts(records=list(record_map.values()), enrolled_count=len(rows))
        return Response({
            "institution": institution.pk,
            "group": group.pk,
            "group_name": group.name,
            "session": session.pk,
            "session_name": session.name,
            "period": period.pk if period else None,
            "period_name": period.name if period else None,
            "attendance_date": attendance_date.isoformat(),
            "register_status": "not_started" if counts["recorded"] == 0 else "saved" if counts["unrecorded"] == 0 else "incomplete",
            "summary": counts,
            "learners": rows,
        })

    def post(self, request):
        institution = self.get_institution(write=True)
        serializer = AttendanceRegisterInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            group = Group.objects.get(pk=data["group"], institution=institution, is_active=True)
            session = AcademicSession.objects.get(pk=data["session"], institution=institution)
            period = AcademicPeriod.objects.get(pk=data["period"], institution=institution, session=session) if data.get("period") else None
        except (Group.DoesNotExist, AcademicSession.DoesNotExist, AcademicPeriod.DoesNotExist):
            raise ValidationError("Select a valid class, academic session and period.")
        self._ensure_teacher_scope(request, institution, group, session, period, write=True)
        self._validate_attendance_date(session, period, data["attendance_date"])
        enrolments = eligible_enrolments(
            institution=institution,
            group=group,
            session=session,
            period=period,
            attendance_date=data["attendance_date"],
        )
        eligible_ids = {enrolment.candidate_id for enrolment in enrolments}
        submitted_ids = {row["candidate"] for row in data["records"]}
        if not submitted_ids.issubset(eligible_ids):
            raise ValidationError({"records": "Only currently enrolled learners in this class can be recorded."})
        try:
            with transaction.atomic():
                Institution.objects.select_for_update().get(pk=institution.pk)
                for row in data["records"]:
                    existing = AttendanceRecord.objects.filter(
                        candidate_id=row["candidate"], group=group, attendance_date=data["attendance_date"],
                    ).first()
                    if existing and (existing.session_id != session.pk or existing.period_id != (period.pk if period else None)):
                        raise ValidationError({"records": "An existing learner register uses a different academic context."})
                    if existing:
                        existing.status = row["status"]
                        existing.note = row.get("note", "")
                        existing.updated_by = request.user
                        existing.save()
                    else:
                        AttendanceRecord.objects.create(
                            institution=institution,
                            candidate_id=row["candidate"],
                            group=group,
                            session=session,
                            period=period,
                            attendance_date=data["attendance_date"],
                            status=row["status"],
                            note=row.get("note", ""),
                            recorded_by=request.user,
                            updated_by=request.user,
                        )
                event_record = AttendanceRecord.objects.filter(
                    institution=institution,
                    group=group,
                    session=session,
                    attendance_date=data["attendance_date"],
                    candidate_id__in=submitted_ids,
                ).first()
                record_event(
                    institution=institution,
                    actor=request.user,
                    event_type=AuditEvent.Type.INSTITUTION_CORE_CHANGED,
                    resource=event_record,
                    metadata={
                        "action": "attendance_register_saved",
                        "group_id": group.pk,
                        "attendance_date": data["attendance_date"].isoformat(),
                        "changed_records": len(data["records"]),
                    },
                )
        except ModelValidationError as error:
            raise ValidationError(getattr(error, "message_dict", None) or error.messages)
        except IntegrityError:
            raise ValidationError({"records": "The register changed while saving. Reload and review it."})
        return self._register_response(institution, group, session, period, data["attendance_date"])


class AttendanceHistoryView(OperationsAccessMixin, APIView):
    capability = "attendance"

    def get(self, request):
        institution = self.get_institution()
        queryset = AttendanceRecord.objects.filter(institution=institution).select_related(
            "candidate", "group", "session", "period", "recorded_by", "updated_by",
        )
        for field, parameter in (
            ("group_id", "group"),
            ("candidate_id", "candidate"),
            ("session_id", "session"),
            ("period_id", "period"),
        ):
            value = _integer_filter(request, parameter)
            if value is not None:
                queryset = queryset.filter(**{field: value})
        for parameter, lookup in (("from", "attendance_date__gte"), ("to", "attendance_date__lte")):
            raw = request.query_params.get(parameter)
            if raw:
                try:
                    queryset = queryset.filter(**{lookup: date.fromisoformat(raw)})
                except ValueError:
                    raise ValidationError({parameter: "Enter a valid date in YYYY-MM-DD format."})
        role_admin = is_platform_administrator(request.user) or request.user.institution_memberships.filter(
            institution=institution, is_active=True, role__in=("institution_admin", "platform_admin"),
        ).exists()
        if not role_admin:
            queryset = queryset.filter(
                Exists(TeachingAssignment.objects.filter(
                    institution=institution,
                    teacher__user=request.user,
                    teacher__is_active=True,
                    teacher__user__is_active=True,
                    is_active=True,
                    session_id=OuterRef("session_id"),
                    group_id=OuterRef("group_id"),
                ).filter(Q(period__isnull=True) | Q(period_id=OuterRef("period_id"))))
            )
            if not request.query_params.get("group") and not request.query_params.get("candidate"):
                raise ValidationError({"group": "Select a class or learner to view attendance history."})
        page = request.query_params.get("page", "1")
        if not page.isdigit():
            raise ValidationError({"page": "Select a valid page."})
        pager = Paginator(queryset.order_by("-attendance_date", "group__name", "candidate__last_name"), 50)
        try:
            result_page = pager.page(int(page))
        except EmptyPage:
            result_page = pager.page(pager.num_pages or 1)
        return Response({
            "count": pager.count,
            "page": result_page.number,
            "page_size": 50,
            "results": [{
                "id": record.pk,
                "candidate": record.candidate_id,
                "candidate_id": record.candidate.candidate_id,
                "learner_name": f"{record.candidate.first_name} {record.candidate.last_name}".strip(),
                "group": record.group_id,
                "group_name": record.group.name,
                "session": record.session_id,
                "session_name": record.session.name,
                "period": record.period_id,
                "period_name": record.period.name if record.period_id else None,
                "attendance_date": record.attendance_date.isoformat(),
                "status": record.status,
                "note": record.note,
                "updated_at": record.updated_at,
            } for record in result_page.object_list],
        })


class AttendanceOverviewView(OperationsAccessMixin, APIView):
    capability = "attendance"
    read_roles = {"institution_admin"}

    def get(self, request):
        institution = self.get_institution()
        session_id = _integer_filter(request, "session")
        session, _ = current_academic_context(institution)
        if session_id is not None:
            session = AcademicSession.objects.filter(pk=session_id, institution=institution).first()
            if session is None:
                raise NotFound("Academic session not found.")
        if session is None:
            return Response({
                "institution": institution.pk, "session": None, "attendance_date": None,
                "summary": None, "groups": [],
            })

        raw_date = request.query_params.get("date") or institution_today(institution).isoformat()
        try:
            attendance_date = date.fromisoformat(raw_date)
        except (TypeError, ValueError):
            raise ValidationError({"date": "Enter a valid date in YYYY-MM-DD format."})
        if not session.start_date <= attendance_date <= session.end_date:
            raise ValidationError({"date": "Choose a date within the academic session."})

        groups = Group.objects.filter(institution=institution, is_active=True)
        group_id = _integer_filter(request, "group")
        if group_id is not None:
            if not groups.filter(pk=group_id).exists():
                raise NotFound("Class not found.")
            groups = groups.filter(pk=group_id)

        teacher_id = _integer_filter(request, "teacher")
        subject_id = _integer_filter(request, "subject")
        assignments = TeachingAssignment.objects.filter(
            institution=institution, session=session, is_active=True,
            teacher__role="teacher", teacher__is_active=True, teacher__user__is_active=True,
            subject__is_active=True, group__is_active=True,
        )
        if teacher_id is not None:
            assignments = assignments.filter(teacher_id=teacher_id)
        if subject_id is not None:
            assignments = assignments.filter(subject_id=subject_id)
        if teacher_id is not None or subject_id is not None:
            groups = groups.filter(pk__in=assignments.values("group_id")).distinct()

        report = daily_attendance_summary(
            institution=institution, selected_date=attendance_date, session=session, groups=groups,
        )
        for row in report["groups"]:
            row["register_status"] = (
                "no_learners" if row["enrolled"] == 0 else
                "not_started" if row["recorded"] == 0 else
                "saved" if row["unrecorded"] == 0 else "incomplete"
            )
        return Response({
            "institution": institution.pk, "session": session.pk,
            "attendance_date": attendance_date.isoformat(),
            "summary": report["totals"], "groups": report["groups"],
        })


class OperationsDashboardView(OperationsAccessMixin, APIView):
    capability = "attendance"

    def get(self, request):
        institution = self.get_institution()
        today = institution_today(institution)
        session, period = current_academic_context(institution)
        teacher_role = not is_platform_administrator(request.user) and request.user.institution_memberships.filter(
            institution=institution, is_active=True, role="teacher",
        ).exists() and not request.user.institution_memberships.filter(
            institution=institution, is_active=True, role__in=("institution_admin", "platform_admin"),
        ).exists()
        assignments = TeachingAssignment.objects.filter(
            institution=institution,
            session=session,
            is_active=True,
            teacher__is_active=True,
            teacher__user__is_active=True,
            group__is_active=True,
        ) if session else TeachingAssignment.objects.none()
        if teacher_role:
            assignments = assignments.filter(teacher__user=request.user)
        if period:
            assignments = assignments.filter(Q(period__isnull=True) | Q(period=period))
        elif session:
            assignments = assignments.filter(period__isnull=True)
        groups = Group.objects.filter(institution=institution, is_active=True)
        if teacher_role:
            groups = groups.filter(pk__in=assignments.values("group_id"))
        groups = list(groups.order_by("name"))
        if session:
            enrolments = Enrolment.objects.filter(
                institution=institution,
                session=session,
                group_id__in=[group.pk for group in groups],
                status=Enrolment.Status.ACTIVE,
                candidate__status="active",
                start_date__lte=today,
            ).filter(Q(end_date__isnull=True) | Q(end_date__gte=today)).filter(
                Q(period__isnull=True) | Q(period__start_date__lte=today, period__end_date__gte=today),
            )
            student_count = enrolments.values("candidate_id").distinct().count()
        else:
            student_count = None
        staff_count = None if teacher_role else InstitutionMembership.objects.filter(
            institution=institution, is_active=True, user__is_active=True, role__in=("teacher", "examiner"),
        ).count()
        attendance = daily_attendance_summary(
            institution=institution, selected_date=today, session=session, groups=groups,
        ) if session else None
        lessons = slots_for_date(
            institution=institution,
            selected_date=today,
            group_ids=[group.pk for group in groups],
            teacher_user=request.user if teacher_role else None,
            session=session,
        )
        assessments = Assessment.objects.filter(
            institution=institution,
            status=Assessment.Status.SCHEDULED,
            start_at__gte=timezone.now(),
        ).filter(Q(end_at__isnull=True) | Q(end_at__gte=timezone.now()))
        if teacher_role:
            assessments = assessments.filter(group_id__in=[group.pk for group in groups])
        assessments = assessments.select_related("group", "subject").order_by("start_at", "pk")[:10]
        return Response({
            "institution": institution.pk,
            "institution_name": institution.name,
            "timezone": institution.timezone,
            "today": today.isoformat(),
            "academic_session": {
                "id": session.pk, "name": session.name,
                "start_date": session.start_date.isoformat(), "end_date": session.end_date.isoformat(),
            } if session else None,
            "academic_period": {"id": period.pk, "name": period.name} if period else None,
            "active_students": student_count,
            "active_staff": staff_count,
            "active_classes": len(groups),
            "attendance": attendance,
            "lessons": [{
                "id": slot.pk,
                "group": slot.timetable.group.name,
                "subject": slot.subject.name,
                "teacher": slot.teacher.user.get_full_name() or slot.teacher.user.email,
                "start_time": slot.start_time.isoformat(),
                "end_time": slot.end_time.isoformat(),
                "room": slot.room,
            } for slot in lessons],
            "upcoming_assessments": [{
                "id": assessment.pk,
                "title": assessment.title,
                "group": assessment.group.name if assessment.group_id else None,
                "subject": assessment.subject.name,
                "start_at": assessment.start_at,
            } for assessment in assessments],
        })


class DailyOperationsView(OperationsDashboardView):
    pass
