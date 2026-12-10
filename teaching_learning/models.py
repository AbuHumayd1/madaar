"""Structured curriculum, separate from question-bank and CBT content."""
import uuid

from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.core.validators import MinValueValidator


class CurriculumQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError('Use curriculum services to preserve published history.')

    def delete(self):
        raise ValidationError('Curriculum history cannot be bulk deleted.')

    def bulk_create(self, *args, **kwargs):
        raise ValidationError('Use validated curriculum services.')

    def bulk_update(self, *args, **kwargs):
        raise ValidationError('Use validated curriculum services.')


class CurriculumRecord(models.Model):
    institution = models.ForeignKey('institutions.Institution', on_delete=models.PROTECT)
    objects = CurriculumQuerySet.as_manager()

    class Meta:
        abstract = True

    @transaction.atomic
    def save(self, *args, **kwargs):
        from institutions.models import Institution
        Institution.objects.select_for_update().get(pk=self.institution_id)
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Keep curriculum records for teaching history.')


class CurriculumVersion(CurriculumRecord):
    family = models.UUIDField(default=uuid.uuid4, editable=False)
    revision = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)])
    subject = models.ForeignKey('subjects.Subject', on_delete=models.PROTECT)
    title = models.CharField(max_length=200)
    status = models.CharField(max_length=16, choices=[('draft', 'Draft'), ('published', 'Published')], default='draft')
    published_at = models.DateTimeField(null=True, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('title', '-revision', 'pk')
        constraints = [models.UniqueConstraint(fields=('family', 'revision'), name='curriculum_family_revision'),
            models.CheckConstraint(condition=models.Q(revision__gte=1), name='curriculum_revision_positive'),
            models.CheckConstraint(condition=models.Q(status='draft', published_at__isnull=True) |
                models.Q(status='published', published_at__isnull=False), name='curriculum_publish_shape')]

    def clean(self):
        if self.subject_id and (self.subject.institution_id != self.institution_id or self.subject.owner_scope != 'institution'):
            raise ValidationError({'subject': 'Choose a subject in this institution.'})
        if type(self).objects.filter(family=self.family).exclude(
            institution_id=self.institution_id, subject_id=self.subject_id,
        ).exists():
            raise ValidationError('A curriculum version family belongs to one institution and subject.')
        previous = type(self).objects.filter(pk=self.pk).first() if self.pk else None
        if previous:
            if (previous.institution_id, previous.subject_id, previous.family, previous.revision) != (
                self.institution_id, self.subject_id, self.family, self.revision):
                raise ValidationError('Curriculum ownership and version identity cannot change.')
            if previous.status == 'published':
                raise ValidationError('Published curriculum is immutable. Create a new revision.')
        elif self.status != 'draft':
            raise ValidationError('Create a draft before publishing.')
        if self.status == 'published' and not self.objectives.exists():
            raise ValidationError('Add at least one learning objective before publishing.')


class CurriculumObjective(CurriculumRecord):
    curriculum = models.ForeignKey(CurriculumVersion, on_delete=models.PROTECT, related_name='objectives')
    code = models.CharField(max_length=64)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    topic = models.ForeignKey('questions.Topic', null=True, blank=True, on_delete=models.PROTECT)
    topic_name = models.CharField(max_length=160, blank=True, editable=False)
    position = models.PositiveIntegerField(validators=[MinValueValidator(1)])

    class Meta:
        ordering = ('position', 'pk')
        constraints = [models.UniqueConstraint(fields=('curriculum', 'code'), name='curriculum_objective_code'),
            models.UniqueConstraint(fields=('curriculum', 'position'), name='curriculum_objective_order')]

    def clean(self):
        curriculum = CurriculumVersion.objects.get(pk=self.curriculum_id)
        if curriculum.institution_id != self.institution_id:
            raise ValidationError({'curriculum': 'Choose curriculum in this institution.'})
        if curriculum.status != 'draft':
            raise ValidationError('Published learning objectives cannot change.')
        previous = type(self).objects.filter(pk=self.pk).first() if self.pk else None
        if previous and (previous.institution_id, previous.curriculum_id) != (self.institution_id, self.curriculum_id):
            raise ValidationError('Learning objectives cannot be reassigned.')
        if self.topic_id and (self.topic.institution_id != self.institution_id or self.topic.subject_id != curriculum.subject_id):
            raise ValidationError({'topic': 'Choose a topic in the curriculum subject and institution.'})

    @transaction.atomic
    def delete(self, *args, **kwargs):
        from institutions.models import Institution
        Institution.objects.select_for_update().get(pk=self.institution_id)
        if CurriculumVersion.objects.get(pk=self.curriculum_id).status != 'draft':
            raise ValidationError('Published learning objectives cannot be deleted.')
        return models.Model.delete(self, *args, **kwargs)


class CurriculumAllocation(CurriculumRecord):
    curriculum = models.ForeignKey(CurriculumVersion, on_delete=models.PROTECT, related_name='allocations')
    session = models.ForeignKey('institutions.AcademicSession', on_delete=models.PROTECT)
    period = models.ForeignKey('institutions.AcademicPeriod', null=True, blank=True, on_delete=models.PROTECT)
    period_key = models.PositiveBigIntegerField(default=0, editable=False)
    group = models.ForeignKey('groups.Group', on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=('curriculum', 'session', 'group', 'period_key'), name='curriculum_allocation_unique'),
            models.CheckConstraint(condition=models.Q(period__isnull=True, period_key=0) |
                models.Q(period__isnull=False, period_key=models.F('period')), name='curriculum_period_key')]

    def clean(self):
        self.period_key = self.period_id or 0
        if self.curriculum.institution_id != self.institution_id or self.curriculum.status != 'published':
            raise ValidationError({'curriculum': 'Choose published curriculum in this institution.'})
        for field in ('session', 'group', 'period'):
            related = getattr(self, field)
            if related and related.institution_id != self.institution_id:
                raise ValidationError({field: 'Choose a record in this institution.'})
        if self.period_id and self.period.session_id != self.session_id:
            raise ValidationError({'period': 'Choose a period in this session.'})
        if self.session.status == 'closed' or not self.group.is_active or not self.curriculum.subject.is_active:
            raise ValidationError('Use an open session and active class and subject.')
        if self.pk:
            raise ValidationError('Curriculum class links are historical records and cannot be rewritten.')


from .lesson_models import (SchemeOfWork, SchemeItem, SchemeItemObjective, LessonPlan,
    LessonPlanObjective, LessonDelivery, LessonDeliveryObjective)  # noqa: E402,F401
