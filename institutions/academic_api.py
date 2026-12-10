from django.core.exceptions import ValidationError as ModelValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from audit.models import AuditEvent
from audit.services import record_event
from candidates.models import Candidate
from groups.models import Group
from subjects.models import Subject
from tenants.models import InstitutionMembership
from tenants.querysets import resolve_institution_context
from tenants.serializers import InstitutionMembershipSerializer
from tenants.views import InstitutionMembershipViewSet
from .models import Institution, AcademicSession, AcademicPeriod, Enrolment, TeachingAssignment
from .workspace_access import WorkspaceAccessMixin
from .teaching_access import is_institution_administrator, is_institution_teacher, teacher_assignments, teacher_enrolments


class CoreSerializer(serializers.ModelSerializer):
    def get_fields(self):
        fields = super().get_fields()
        institution = self.context['institution']
        for field in fields.values():
            if isinstance(field, serializers.PrimaryKeyRelatedField) and field.queryset is not None:
                field.queryset = field.queryset.filter(institution=institution)
        return fields

    def validate(self, attrs):
        if any(key in self.initial_data for key in ('institution', 'current_for', 'period_key', 'is_current')):
            raise serializers.ValidationError('Ownership and current designations are managed by the server.')
        return attrs


class SessionSerializer(CoreSerializer):
    is_current = serializers.SerializerMethodField()
    def get_is_current(self, obj):
        return obj.current_for_id is not None
    class Meta:
        model = AcademicSession
        fields = ('id', 'institution', 'name', 'start_date', 'end_date', 'status', 'is_current')
        read_only_fields = ('institution',)
        validators = []  # Model validation includes the server-resolved institution.


class PeriodSerializer(CoreSerializer):
    is_current = serializers.SerializerMethodField()
    session_name = serializers.CharField(source='session.name', read_only=True)
    def get_is_current(self, obj):
        return obj.current_for_id is not None
    class Meta:
        model = AcademicPeriod
        fields = ('id', 'institution', 'session', 'session_name', 'name', 'position', 'start_date', 'end_date', 'is_current')
        read_only_fields = ('institution',)
        validators = []


class EnrolmentSerializer(CoreSerializer):
    candidate_name = serializers.SerializerMethodField()
    group_name = serializers.CharField(source='group.name', read_only=True)
    session_name = serializers.CharField(source='session.name', read_only=True)
    period_name = serializers.CharField(source='period.name', read_only=True, allow_null=True)
    def get_candidate_name(self, obj):
        return f'{obj.candidate.candidate_id} · {obj.candidate.first_name} {obj.candidate.last_name}'
    class Meta:
        model = Enrolment
        fields = ('id', 'institution', 'candidate', 'candidate_name', 'group', 'group_name', 'session', 'session_name', 'period', 'period_name', 'start_date', 'end_date', 'status')
        read_only_fields = ('institution',)
        validators = []


class AssignmentSerializer(CoreSerializer):
    teacher_email = serializers.CharField(source='teacher.user.email', read_only=True)
    subject_name = serializers.CharField(source='subject.name', read_only=True)
    group_name = serializers.CharField(source='group.name', read_only=True)
    session_name = serializers.CharField(source='session.name', read_only=True)
    period_name = serializers.CharField(source='period.name', read_only=True, allow_null=True)
    class Meta:
        model = TeachingAssignment
        fields = ('id', 'institution', 'teacher', 'teacher_email', 'subject', 'subject_name', 'group', 'group_name', 'session', 'session_name', 'period', 'period_name', 'is_active')
        read_only_fields = ('institution',)
        validators = []


class ClassSerializer(CoreSerializer):
    class Meta:
        model = Group
        fields = ('id', 'institution', 'name', 'code', 'group_type', 'is_active')
        read_only_fields = ('institution',)
        validators = []


class CoreViewSet(WorkspaceAccessMixin, viewsets.ModelViewSet):
    workspace_module = 'institution'
    permission_classes = (IsAuthenticated,)
    http_method_names = ('get', 'post', 'patch', 'head', 'options')

    def get_institution(self):
        if not hasattr(self, '_institution'):
            roles = {'institution_admin'} if self.request.method not in ('GET', 'HEAD', 'OPTIONS') else {'institution_admin', 'teacher', 'examiner'}
            self._institution = resolve_institution_context(self.request, roles)
        return self._institution

    def get_queryset(self):
        institution = self.get_institution()
        queryset = self.model.objects.filter(institution=institution)
        if self.request.user.is_authenticated and is_institution_teacher(self.request.user, institution):
            if self.model is AcademicSession:
                queryset = queryset.filter(
                    pk__in=teacher_assignments(self.request.user, institution).values("session_id")
                )
            elif self.model is AcademicPeriod:
                assignments = teacher_assignments(self.request.user, institution)
                queryset = queryset.filter(
                    Q(
                        pk__in=assignments.exclude(period__isnull=True).values("period_id")
                    ) | Q(
                        session_id__in=assignments.filter(period__isnull=True).values("session_id")
                    )
                )
            elif self.model is Group:
                queryset = queryset.filter(
                    pk__in=teacher_assignments(self.request.user, institution).values("group_id")
                )
            elif self.model is Enrolment:
                queryset = teacher_enrolments(self.request.user, institution)
            elif self.model is TeachingAssignment:
                queryset = queryset.filter(teacher__user=self.request.user)
        return queryset.order_by('-pk')

    def get_serializer_context(self):
        return {**super().get_serializer_context(), 'institution': self.get_institution()}

    def persist(self, serializer):
        try:
            with transaction.atomic():
                institution = self.get_institution()
                Institution.objects.select_for_update().get(pk=institution.pk)
                instance = serializer.save(institution=institution)
                if isinstance(instance, Group):
                    instance.full_clean()
                record_event(institution=institution, actor=self.request.user,
                             event_type=AuditEvent.Type.INSTITUTION_CORE_CHANGED, resource=instance,
                             metadata={'action': 'updated' if self.action == 'partial_update' else 'created'})
        except ModelValidationError as error:
            raise ValidationError(getattr(error, 'message_dict', None) or error.messages)
        except IntegrityError:
            raise ValidationError('A matching record already exists. Refresh and review the existing record.')

    perform_create = persist
    perform_update = persist


class SessionViewSet(CoreViewSet):
    model = AcademicSession
    serializer_class = SessionSerializer

    @action(detail=True, methods=['post'], url_path='set-current')
    def set_current(self, request, pk=None):
        with transaction.atomic():
            institution = self.get_institution()
            Institution.objects.select_for_update().get(pk=institution.pk)
            session = self.get_object()
            if session.status == 'closed':
                raise ValidationError('A closed session cannot be made current.')
            AcademicPeriod.objects.filter(institution=institution).exclude(session=session).update(current_for=None)
            AcademicSession.objects.filter(institution=institution).update(current_for=None)
            session.current_for = institution
            session.status = 'active'
            session.save()
            record_event(institution=institution, actor=request.user, event_type=AuditEvent.Type.INSTITUTION_CORE_CHANGED,
                         resource=session, metadata={'action': 'session_selected'})
        return Response(self.get_serializer(session).data)


class PeriodViewSet(CoreViewSet):
    model = AcademicPeriod
    serializer_class = PeriodSerializer

    @action(detail=True, methods=['post'], url_path='set-current')
    def set_current(self, request, pk=None):
        with transaction.atomic():
            institution = self.get_institution()
            Institution.objects.select_for_update().get(pk=institution.pk)
            period = self.get_object()
            if not AcademicSession.objects.filter(pk=period.session_id, current_for=institution).exists():
                raise ValidationError('Make this period’s session current first.')
            AcademicPeriod.objects.filter(session_id=period.session_id).update(current_for=None)
            period.current_for_id = period.session_id
            period.save()
            record_event(institution=institution, actor=request.user, event_type=AuditEvent.Type.INSTITUTION_CORE_CHANGED,
                         resource=period, metadata={'action': 'period_selected'})
        return Response(self.get_serializer(period).data)


class ClassViewSet(CoreViewSet):
    model = Group
    serializer_class = ClassSerializer


class EnrolmentViewSet(CoreViewSet):
    model = Enrolment
    serializer_class = EnrolmentSerializer
    def get_queryset(self):
        queryset = super().get_queryset().select_related('candidate', 'session', 'group')
        for field in ('candidate', 'session', 'group'):
            value = self.request.query_params.get(field)
            if value:
                if not value.isdigit():
                    raise ValidationError({field: 'Select a valid record.'})
                queryset = queryset.filter(**{f'{field}_id': value})
        return queryset


class AssignmentViewSet(CoreViewSet):
    model = TeachingAssignment
    serializer_class = AssignmentSerializer
    def get_queryset(self):
        return super().get_queryset().select_related('teacher__user', 'subject', 'group', 'session')


class StaffSerializer(InstitutionMembershipSerializer):
    user_first_name = serializers.CharField(source='user.first_name', read_only=True)
    user_last_name = serializers.CharField(source='user.last_name', read_only=True)
    user_active = serializers.BooleanField(source='user.is_active', read_only=True)

    class Meta(InstitutionMembershipSerializer.Meta):
        fields = (*InstitutionMembershipSerializer.Meta.fields, 'user_first_name', 'user_last_name', 'user_active')

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if attrs.get('role', getattr(self.instance, 'role', None)) == 'student':
            raise serializers.ValidationError({'role': 'Manage learners through Candidates.'})
        return attrs


class StaffViewSet(InstitutionMembershipViewSet):
    serializer_class = StaffSerializer
    def get_queryset(self):
        return super().get_queryset().exclude(role='student')


class SetupViewSet(WorkspaceAccessMixin, viewsets.GenericViewSet):
    """Admin-only setup summary and small, tenant-checked relation pickers."""
    http_method_names = ('get', 'head', 'options')
    workspace_module = 'institution'
    permission_classes = (IsAuthenticated,)
    def get_institution(self):
        return resolve_institution_context(self.request, {'institution_admin'})

    def list(self, request):
        institution = self.get_institution()
        sessions = AcademicSession.objects.filter(institution=institution)
        periods = AcademicPeriod.objects.filter(institution=institution)
        groups = Group.objects.filter(institution=institution, is_active=True)
        subjects = Subject.objects.filter(institution=institution, is_active=True)
        staff = InstitutionMembership.objects.filter(institution=institution, is_active=True, user__is_active=True, role__in=('teacher', 'examiner'))
        current = sessions.filter(current_for=institution).first()
        checks = {
            'sessions': current is not None,
            'periods': periods.filter(current_for=current).exists() if current else False,
            'classes': groups.exists(), 'subjects': subjects.exists(), 'staff': staff.exists(),
            'assignments': TeachingAssignment.objects.filter(institution=institution, session=current, is_active=True,
                teacher__role='teacher', teacher__is_active=True, teacher__user__is_active=True,
                subject__is_active=True, group__is_active=True).exists() if current else False,
            'enrolments': Enrolment.objects.filter(institution=institution, session=current, status='active',
                candidate__status='active', group__is_active=True).exists() if current else False,
        }
        return Response({'institution': institution.pk, 'checks': checks, 'completed': sum(checks.values()),
                         'current_session': current.pk if current else None})

    @action(detail=False, methods=['get'])
    def options_data(self, request):
        institution = self.get_institution()
        return Response({'institution': institution.pk,
            'teachers': list(InstitutionMembership.objects.filter(institution=institution, role='teacher', is_active=True, user__is_active=True).values('id', 'user__email')),
            'subjects': list(Subject.objects.filter(institution=institution, is_active=True).values('id', 'name')),
            'candidates': list(Candidate.objects.filter(institution=institution, status='active').values('id', 'candidate_id', 'first_name', 'last_name'))})
