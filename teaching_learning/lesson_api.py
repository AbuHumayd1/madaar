"""Strict, institution-scoped lesson endpoints."""
from django.core.exceptions import ValidationError as ModelValidationError
from django.db import IntegrityError
from django.db.models import Q
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response

from institutions.academic_models import TeachingAssignment
from institutions.teaching_access import is_institution_administrator
from . import lesson_services as services
from .models import SchemeOfWork, LessonPlan, LessonDelivery
from .serializers import StrictInput
from .services import visible_allocations
from .views import LearningAccessMixin


class ObjectivesInput(StrictInput):
    objectives = serializers.ListField(child=serializers.IntegerField(min_value=1), allow_empty=False, max_length=500)


class SchemeItemInput(ObjectivesInput):
    id = serializers.IntegerField(min_value=1, required=False)
    title = serializers.CharField(max_length=200)
    target_date = serializers.DateField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True, default='')


class SchemeInput(StrictInput):
    allocation = serializers.IntegerField(min_value=1, required=False)
    teacher = serializers.IntegerField(min_value=1, required=False)
    version = serializers.IntegerField(min_value=1, required=False)
    title = serializers.CharField(max_length=200)
    items = SchemeItemInput(many=True, max_length=500)


class PlanInput(ObjectivesInput):
    allocation = serializers.IntegerField(min_value=1, required=False)
    teacher = serializers.IntegerField(min_value=1, required=False)
    version = serializers.IntegerField(min_value=1, required=False)
    scheme_item = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    intended_date = serializers.DateField()
    title = serializers.CharField(max_length=200)
    learning_intentions = serializers.CharField(required=False, allow_blank=True, default='')
    activities = serializers.CharField(required=False, allow_blank=True, default='')
    resource_notes = serializers.CharField(required=False, allow_blank=True, default='')
    assessment_approach = serializers.CharField(required=False, allow_blank=True, default='')


class DeliveryInput(ObjectivesInput):
    allocation = serializers.IntegerField(min_value=1, required=False)
    teacher = serializers.IntegerField(min_value=1, required=False)
    plan = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    delivery_date = serializers.DateField()
    start_time = serializers.TimeField(required=False, allow_null=True)
    end_time = serializers.TimeField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True, default='')
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default='')


class VersionInput(StrictInput):
    version = serializers.IntegerField(min_value=1)


class RevisionInput(VersionInput):
    reason = serializers.CharField(max_length=500)


class ReasonInput(StrictInput):
    reason = serializers.CharField(max_length=500)


class ItemOutput(serializers.ModelSerializer):
    objectives = serializers.SerializerMethodField()

    def get_objectives(self, obj):
        return list(obj.objective_links.values_list('objective_id', flat=True))

    class Meta:
        from .models import SchemeItem
        model = SchemeItem
        fields = ('id', 'position', 'title', 'target_date', 'notes', 'objectives')


class TeachingOutput(serializers.ModelSerializer):
    objectives = serializers.SerializerMethodField()
    teacher_name = serializers.CharField(source='teacher.user.get_full_name', read_only=True)
    can_manage = serializers.SerializerMethodField()

    def get_objectives(self, obj):
        return list(obj.objective_links.values_list('objective_id', flat=True))

    def get_can_manage(self, obj):
        actor, institution = self.context['actor'], self.context['institution']
        admin = is_institution_administrator(actor, institution)
        if not admin and obj.teacher.user_id != actor.pk:
            return False
        if isinstance(obj, LessonDelivery):
            return (admin or obj.allocation.session.status != 'closed') and not obj.voided and not LessonDelivery.objects.filter(previous=obj).exists()
        return obj.allocation.session.status != 'closed' and obj.allocation.group.is_active and obj.allocation.curriculum.subject.is_active


class SchemeOutput(TeachingOutput):
    objectives = None
    items = ItemOutput(many=True, read_only=True)

    class Meta:
        model = SchemeOfWork
        fields = ('id', 'institution', 'allocation', 'teacher', 'teacher_name', 'created_by', 'created_at', 'updated_at', 'title', 'status', 'version', 'items', 'can_manage')


class PlanOutput(TeachingOutput):
    used = serializers.SerializerMethodField()
    has_next_revision = serializers.SerializerMethodField()

    def get_used(self, obj):
        return obj.deliveries.exists()

    def get_has_next_revision(self, obj):
        return LessonPlan.objects.filter(previous=obj).exists()

    class Meta:
        model = LessonPlan
        fields = ('id', 'institution', 'allocation', 'teacher', 'teacher_name', 'created_by', 'family', 'revision', 'previous',
            'revision_by', 'revision_reason', 'created_at', 'updated_at', 'ready_at', 'version', 'scheme_item', 'intended_date',
            'title', 'learning_intentions', 'activities', 'resource_notes', 'assessment_approach', 'status', 'objectives', 'used', 'has_next_revision', 'can_manage')


class DeliveryOutput(TeachingOutput):
    effective = serializers.SerializerMethodField()

    def get_effective(self, obj):
        return not obj.voided and not LessonDelivery.objects.filter(previous=obj).exists()

    class Meta:
        model = LessonDelivery
        fields = ('id', 'institution', 'allocation', 'teacher', 'teacher_name', 'recorded_by', 'plan', 'delivery_date', 'start_time',
            'end_time', 'notes', 'reason', 'created_at', 'previous', 'voided', 'effective', 'objectives', 'can_manage')


class LessonAccessMixin(LearningAccessMixin):
    # Unlike curriculum management, lesson authorship is available to teachers.
    def initial(self, request, *args, **kwargs):
        from rest_framework.views import APIView
        from tenants.querysets import resolve_institution_context
        APIView.initial(self, request, *args, **kwargs)
        self.institution = resolve_institution_context(request, {'institution_admin', 'teacher'})
        services.require_curriculum_access(request.user, self.institution)

    def get_serializer_context(self):
        return {**super().get_serializer_context(), 'actor': self.request.user, 'institution': self.institution}

    def run(self, service, *args, **kwargs):
        try:
            return service(self.request.user, self.institution, *args, **kwargs)
        except ModelValidationError as error:
            raise ValidationError(getattr(error, 'message_dict', None) or error.messages)
        except IntegrityError:
            raise services.Conflict()

    def output(self, row, status=200):
        return Response(self.get_serializer(row).data, status=status)

    def input(self, serializer_class, *, update=False, correction=False):
        serializer = serializer_class(data=self.request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if update:
            forbidden = {'allocation', 'teacher'} & data.keys()
            if forbidden:
                raise ValidationError({field: 'Ownership and allocation cannot change.' for field in forbidden})
            if 'version' not in data:
                raise ValidationError({'version': 'Supply the loaded version.'})
        elif correction:
            if {'allocation', 'teacher'} & data.keys():
                raise ValidationError('Correction cannot reassign allocation or teacher.')
        else:
            if 'allocation' not in data:
                raise ValidationError({'allocation': 'This field is required.'})
            if 'version' in data:
                raise ValidationError({'version': 'Server generated on creation.'})
        return data


class TeachingViewSet(LessonAccessMixin, viewsets.ReadOnlyModelViewSet):
    http_method_names = ('get', 'post', 'put', 'head', 'options')

    def get_queryset(self):
        rows = services.visible_records(self.model, self.request.user, self.institution)
        allocation = self.request.query_params.get('allocation')
        if allocation:
            if not allocation.isdecimal():
                raise ValidationError({'allocation': 'Choose a valid allocation.'})
            rows = rows.filter(allocation_id=allocation)
        return rows.select_related('teacher__user', 'allocation__session', 'allocation__group', 'allocation__curriculum__subject')


class SchemeViewSet(TeachingViewSet):
    model = SchemeOfWork
    serializer_class = SchemeOutput

    def create(self, request):
        return self.output(self.run(services.save_scheme, self.input(SchemeInput)), 201)

    def update(self, request, pk=None):
        return self.output(self.run(services.save_scheme, self.input(SchemeInput, update=True), pk=pk))

    @action(detail=True, methods=['post'])
    def ready(self, request, pk=None):
        values = VersionInput(data=request.data)
        values.is_valid(raise_exception=True)
        return self.output(self.run(services.ready_scheme, pk, **values.validated_data))


class PlanViewSet(TeachingViewSet):
    model = LessonPlan
    serializer_class = PlanOutput

    def create(self, request):
        return self.output(self.run(services.save_plan, self.input(PlanInput)), 201)

    def update(self, request, pk=None):
        return self.output(self.run(services.save_plan, self.input(PlanInput, update=True), pk=pk))

    @action(detail=True, methods=['post'])
    def ready(self, request, pk=None):
        values = VersionInput(data=request.data)
        values.is_valid(raise_exception=True)
        return self.output(self.run(services.ready_plan, pk, **values.validated_data))

    @action(detail=True, methods=['post'])
    def revise(self, request, pk=None):
        values = RevisionInput(data=request.data)
        values.is_valid(raise_exception=True)
        return self.output(self.run(services.revise_plan, pk, **values.validated_data), 201)


class DeliveryViewSet(TeachingViewSet):
    model = LessonDelivery
    serializer_class = DeliveryOutput
    http_method_names = ('get', 'post', 'head', 'options')

    def create(self, request):
        return self.output(self.run(services.record_delivery, self.input(DeliveryInput)), 201)

    @action(detail=True, methods=['post'])
    def correct(self, request, pk=None):
        return self.output(self.run(services.record_delivery, self.input(DeliveryInput, correction=True), pk=pk), 201)

    @action(detail=True, methods=['post'])
    def void(self, request, pk=None):
        values = ReasonInput(data=request.data)
        values.is_valid(raise_exception=True)
        return self.output(self.run(services.record_delivery, values.validated_data, pk=pk, void=True), 201)


class LearningContextViewSet(LessonAccessMixin, viewsets.ViewSet):
    def list(self, request):
        allocations = visible_allocations(request.user, self.institution).select_related('group', 'session', 'period', 'curriculum__subject')
        admin = is_institution_administrator(request.user, self.institution)
        result = []
        for row in allocations:
            teachers = TeachingAssignment.objects.filter(institution=self.institution, session=row.session,
                group=row.group, subject=row.curriculum.subject, teacher__role='teacher')
            teachers = teachers.filter(Q(period__isnull=True) | Q(period=row.period)) if row.period_id else teachers.filter(period__isnull=True)
            if not admin:
                teachers = teachers.filter(teacher__user=request.user, is_active=True, teacher__is_active=True, teacher__user__is_active=True)
            choices = {}
            for assignment in teachers.select_related('teacher__user'):
                teacher = assignment.teacher
                choice = choices.setdefault(teacher.pk, {'teacher_id': teacher.pk,
                    'teacher__user__first_name': teacher.user.first_name,
                    'teacher__user__last_name': teacher.user.last_name, 'operational': False})
                choice['operational'] |= assignment.is_active and teacher.is_active and teacher.user.is_active
            result.append({'id': row.pk, 'institution': self.institution.pk, 'session': row.session_id,
                'session_name': row.session.name, 'session_status': row.session.status, 'period': row.period_id,
                'period_name': row.period.name if row.period_id else '', 'group': row.group_id, 'group_name': row.group.name,
                'subject': row.curriculum.subject_id, 'subject_name': row.curriculum.subject.name, 'curriculum': row.curriculum_id,
                'curriculum_title': row.curriculum.title, 'revision': row.curriculum.revision,
                'operational': row.session.status != 'closed' and row.group.is_active and row.curriculum.subject.is_active,
                'periods': list(row.session.periods.filter(**({'pk': row.period_id} if row.period_id else {})).values('id', 'name')),
                'teachers': list(choices.values()),
                'objectives': list(row.curriculum.objectives.values('id', 'title', 'code'))})
        return Response({'institution': self.institution.pk, 'administrator': admin, 'allocations': result})


class CoverageViewSet(LessonAccessMixin, viewsets.ViewSet):
    def retrieve(self, request, pk=None):
        return Response(self.run(services.coverage, pk, request.query_params.get('period'), request.query_params.get('scheme')))
