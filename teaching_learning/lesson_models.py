"""Planning and actual delivery. Public writes go through lesson_services."""
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models, transaction
from django.db.models import Q, F

from .models import CurriculumRecord


class TeachingRecord(CurriculumRecord):
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True

    def clean(self):
        if self.pk:
            previous = type(self).objects.get(pk=self.pk)
            protected = ('institution_id', 'created_at') + self.identity_fields
            if any(getattr(previous, key) != getattr(self, key) for key in protected):
                raise ValidationError('Teaching record identity cannot change.')


def allocation_context(row):
    allocation = row.allocation
    if allocation.institution_id != row.institution_id or allocation.curriculum.status != 'published':
        raise ValidationError({'allocation': 'Choose published curriculum allocated in this institution.'})
    teacher = row.teacher
    if teacher.institution_id != row.institution_id or teacher.role != 'teacher':
        raise ValidationError({'teacher': 'Choose a teacher membership in this institution.'})


def academic_date(allocation, value):
    scope = allocation.period or allocation.session
    if not scope.start_date <= value <= scope.end_date:
        raise ValidationError({'date': 'The date must fall within the allocated academic context.'})


class SchemeOfWork(TeachingRecord):
    identity_fields = ('allocation_id', 'teacher_id', 'created_by_id')
    allocation = models.ForeignKey('teaching_learning.CurriculumAllocation', on_delete=models.PROTECT)
    teacher = models.ForeignKey('tenants.InstitutionMembership', on_delete=models.PROTECT)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    title = models.CharField(max_length=200)
    status = models.CharField(max_length=12, default='draft', choices=[('draft', 'Draft'), ('ready', 'Ready')])
    version = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('-pk',)
        indexes = [models.Index(fields=('institution', 'allocation', 'teacher'), name='scheme_scope_teacher')]
        constraints = [models.CheckConstraint(condition=Q(status__in=('draft', 'ready')), name='scheme_status_valid'),
                       models.CheckConstraint(condition=Q(version__gte=1), name='scheme_version_positive')]

    def clean(self):
        super().clean()
        allocation_context(self)
        if not self.pk and self.status != 'draft':
            raise ValidationError('Create a draft scheme before readiness.')
        if self.pk and type(self).objects.get(pk=self.pk).status == 'ready':
            raise ValidationError('Ready schemes are immutable; create a new scheme.')
        if self.status == 'ready' and (not self.pk or not self.items.exists()):
            raise ValidationError('A ready scheme needs ordered content.')


class SchemeItem(TeachingRecord):
    identity_fields = ('scheme_id',)
    scheme = models.ForeignKey(SchemeOfWork, on_delete=models.PROTECT, related_name='items')
    position = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    title = models.CharField(max_length=200)
    target_date = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ('position', 'pk')
        constraints = [models.UniqueConstraint(fields=('scheme', 'position'), name='scheme_item_order_unique'),
                       models.CheckConstraint(condition=Q(position__gte=1), name='scheme_item_order_positive')]

    def clean(self):
        super().clean()
        scheme = SchemeOfWork.objects.get(pk=self.scheme_id)
        if scheme.institution_id != self.institution_id or scheme.status != 'draft':
            raise ValidationError('Only draft scheme content in this institution can change.')
        if self.target_date:
            academic_date(scheme.allocation, self.target_date)

    @transaction.atomic
    def delete(self, *args, **kwargs):
        from institutions.models import Institution
        Institution.objects.select_for_update().get(pk=self.institution_id)
        if SchemeOfWork.objects.get(pk=self.scheme_id).status != 'draft' or self.lessonplan_set.exists():
            raise ValidationError('Referenced or ready scheme items cannot be removed.')
        for link in self.objective_links.all():
            link.delete()
        return models.Model.delete(self, *args, **kwargs)


class LessonPlan(TeachingRecord):
    identity_fields = ('allocation_id', 'teacher_id', 'created_by_id', 'family', 'revision', 'previous_id', 'revision_by_id', 'revision_reason')
    allocation = models.ForeignKey('teaching_learning.CurriculumAllocation', on_delete=models.PROTECT)
    teacher = models.ForeignKey('tenants.InstitutionMembership', on_delete=models.PROTECT)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    family = models.UUIDField(default=uuid.uuid4, editable=False)
    revision = models.PositiveIntegerField(default=1)
    previous = models.OneToOneField('self', null=True, blank=True, on_delete=models.PROTECT, related_name='next_revision')
    revision_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    revision_reason = models.CharField(max_length=500, blank=True)
    scheme_item = models.ForeignKey(SchemeItem, null=True, blank=True, on_delete=models.PROTECT)
    intended_date = models.DateField()
    title = models.CharField(max_length=200)
    learning_intentions = models.TextField(blank=True)
    activities = models.TextField(blank=True)
    resource_notes = models.TextField(blank=True)
    assessment_approach = models.TextField(blank=True)
    status = models.CharField(max_length=12, default='draft', choices=[('draft', 'Draft'), ('ready', 'Ready')])
    version = models.PositiveIntegerField(default=1)
    ready_at = models.DateTimeField(null=True, blank=True, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('-pk',)
        indexes = [models.Index(fields=('institution', 'allocation', 'intended_date'), name='lesson_plan_scope_date')]
        constraints = [models.UniqueConstraint(fields=('family', 'revision'), name='lesson_plan_revision_unique'),
            models.CheckConstraint(condition=Q(revision__gte=1, version__gte=1), name='lesson_plan_versions_positive'),
            models.CheckConstraint(condition=Q(status='draft', ready_at__isnull=True) | Q(status='ready', ready_at__isnull=False), name='lesson_plan_ready_shape'),
            models.CheckConstraint(condition=Q(previous__isnull=True, revision=1, revision_reason='') | (Q(previous__isnull=False, revision__gt=1) & ~Q(revision_reason='')), name='lesson_plan_revision_shape')]

    def clean(self):
        super().clean()
        allocation_context(self)
        academic_date(self.allocation, self.intended_date)
        if not self.pk and self.status != 'draft':
            raise ValidationError('Create a draft plan before readiness.')
        if self.scheme_item_id and (self.scheme_item.institution_id != self.institution_id or
                self.scheme_item.scheme.allocation_id != self.allocation_id or self.scheme_item.scheme.teacher_id != self.teacher_id):
            raise ValidationError({'scheme_item': 'Choose an item in this teacher’s allocated scheme.'})
        if self.previous_id:
            old = self.previous
            if (old.family, old.revision + 1, old.institution_id, old.allocation_id, old.teacher_id, old.created_by_id, old.status) != (
                    self.family, self.revision, self.institution_id, self.allocation_id, self.teacher_id, self.created_by_id, 'ready'):
                raise ValidationError('Invalid plan revision lineage.')
        if self.pk and type(self).objects.get(pk=self.pk).status == 'ready':
            raise ValidationError('Ready/used plan revisions are immutable.')
        if self.status == 'ready' and not all((self.learning_intentions.strip(), self.activities.strip(), self.assessment_approach.strip())):
            raise ValidationError('Ready plans need intentions, activities and an assessment approach.')
        if self.status == 'ready' and self.pk and not self.objective_links.exists():
            raise ValidationError('Ready plans need curriculum objectives.')


class LessonDelivery(TeachingRecord):
    identity_fields = ('allocation_id', 'teacher_id', 'recorded_by_id', 'plan_id', 'delivery_date', 'start_time', 'end_time', 'notes', 'reason', 'previous_id', 'voided')
    allocation = models.ForeignKey('teaching_learning.CurriculumAllocation', on_delete=models.PROTECT)
    teacher = models.ForeignKey('tenants.InstitutionMembership', on_delete=models.PROTECT)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    plan = models.ForeignKey(LessonPlan, null=True, blank=True, on_delete=models.PROTECT, related_name='deliveries')
    delivery_date = models.DateField()
    start_time = models.TimeField(null=True, blank=True)
    end_time = models.TimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    reason = models.CharField(max_length=500, blank=True)
    previous = models.OneToOneField('self', null=True, blank=True, on_delete=models.PROTECT, related_name='successor')
    voided = models.BooleanField(default=False)

    class Meta:
        ordering = ('-delivery_date', '-pk')
        indexes = [models.Index(fields=('institution', 'allocation', 'delivery_date'), name='lesson_delivery_scope_date')]
        constraints = [models.CheckConstraint(condition=Q(start_time__isnull=True, end_time__isnull=True) |
            Q(start_time__isnull=False, end_time__isnull=False, end_time__gt=F('start_time')), name='lesson_delivery_time_order'),
            models.CheckConstraint(condition=Q(previous__isnull=True, voided=False) | ~Q(reason=''), name='lesson_delivery_reason_required'),
            models.CheckConstraint(condition=Q(voided=False) | Q(previous__isnull=False), name='lesson_void_has_previous')]

    def clean(self):
        super().clean()
        allocation_context(self)
        academic_date(self.allocation, self.delivery_date)
        if self.pk:
            raise ValidationError('Delivery history is append-only.')
        if self.plan_id and (self.plan.institution_id != self.institution_id or self.plan.allocation_id != self.allocation_id or self.plan.status != 'ready' or self.plan.teacher_id != self.teacher_id):
            raise ValidationError({'plan': 'Choose a ready plan for this teacher and allocation.'})
        if self.previous_id:
            if (self.previous.institution_id, self.previous.allocation_id, self.previous.teacher_id) != (self.institution_id, self.allocation_id, self.teacher_id) or self.previous.voided:
                raise ValidationError('Invalid delivery correction lineage.')


class ObjectiveLink(TeachingRecord):
    objective = models.ForeignKey('teaching_learning.CurriculumObjective', on_delete=models.PROTECT)

    class Meta:
        abstract = True

    def clean(self):
        super().clean()
        writing = getattr(getattr(self, self.parent_field), '_writing_objectives', False)
        parent = {'item': SchemeItem, 'plan': LessonPlan, 'delivery': LessonDelivery}[self.parent_field].objects.get(pk=getattr(self, self.parent_field + '_id'))
        allocation = parent.scheme.allocation if self.parent_field == 'item' else parent.allocation
        if parent.institution_id != self.institution_id or self.objective.institution_id != self.institution_id or self.objective.curriculum_id != allocation.curriculum_id:
            raise ValidationError({'objective': 'Choose an objective from this exact allocated curriculum.'})
        if self.parent_field == 'item' and parent.scheme.status != 'draft' or self.parent_field == 'plan' and parent.status != 'draft':
            raise ValidationError('Ready objective links are immutable.')
        if self.parent_field == 'delivery' and not writing:
            raise ValidationError('Delivery objectives are written atomically by the recording service.')
        if self.pk:
            raise ValidationError('Replace draft links instead of rewriting them.')

    @transaction.atomic
    def delete(self, *args, **kwargs):
        from institutions.models import Institution
        Institution.objects.select_for_update().get(pk=self.institution_id)
        parent = {'item': SchemeItem, 'plan': LessonPlan, 'delivery': LessonDelivery}[self.parent_field].objects.get(pk=getattr(self, self.parent_field + '_id'))
        if self.parent_field == 'delivery' or self.parent_field == 'plan' and parent.status != 'draft' or self.parent_field == 'item' and parent.scheme.status != 'draft':
            raise ValidationError('Historical objective links cannot be deleted.')
        return models.Model.delete(self, *args, **kwargs)


class SchemeItemObjective(ObjectiveLink):
    parent_field = 'item'
    identity_fields = ('item_id', 'objective_id')
    item = models.ForeignKey(SchemeItem, on_delete=models.PROTECT, related_name='objective_links')

    class Meta:
        constraints = [models.UniqueConstraint(fields=('item', 'objective'), name='scheme_item_objective_unique')]


class LessonPlanObjective(ObjectiveLink):
    parent_field = 'plan'
    identity_fields = ('plan_id', 'objective_id')
    plan = models.ForeignKey(LessonPlan, on_delete=models.PROTECT, related_name='objective_links')

    class Meta:
        constraints = [models.UniqueConstraint(fields=('plan', 'objective'), name='lesson_plan_objective_unique')]


class LessonDeliveryObjective(ObjectiveLink):
    parent_field = 'delivery'
    identity_fields = ('delivery_id', 'objective_id')
    delivery = models.ForeignKey(LessonDelivery, on_delete=models.PROTECT, related_name='objective_links')

    class Meta:
        constraints = [models.UniqueConstraint(fields=('delivery', 'objective'), name='lesson_delivery_objective_unique')]
