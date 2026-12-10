"""Institutional configuration and longitudinal records, separate from exam attempts."""
from django.core.exceptions import ValidationError
from django.db import models, transaction


class AcademicRecord(models.Model):
    institution = models.ForeignKey('institutions.Institution', on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True

    def clean(self):
        if self.pk:
            original = type(self).objects.get(pk=self.pk)
            protected = ('institution_id',) + getattr(self, 'identity_fields', ())
            if any(getattr(original, key) != getattr(self, key) for key in protected):
                raise ValidationError('Historical record ownership and relationships cannot be reassigned.')

    @transaction.atomic
    def save(self, *args, **kwargs):
        from .models import Institution
        Institution.objects.select_for_update().get(pk=self.institution_id)
        self.full_clean()
        return super().save(*args, **kwargs)


class AcademicSession(AcademicRecord):
    class Status(models.TextChoices):
        PLANNED = 'planned', 'Planned'
        ACTIVE = 'active', 'Active'
        CLOSED = 'closed', 'Closed'
    name = models.CharField(max_length=100)
    start_date = models.DateField()
    end_date = models.DateField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PLANNED)
    # Nullable unique FK works on MySQL as well as SQLite; no conditional index.
    current_for = models.OneToOneField('institutions.Institution', null=True, blank=True,
                                      on_delete=models.PROTECT, related_name='current_academic_session', editable=False)

    class Meta:
        ordering = ('-start_date', '-pk')
        constraints = [models.UniqueConstraint(fields=['institution', 'name'], name='academic_session_name_unique'),
                       models.CheckConstraint(condition=models.Q(end_date__gte=models.F('start_date')), name='academic_session_dates'),
                       models.CheckConstraint(condition=models.Q(current_for__isnull=True) | models.Q(current_for=models.F('institution')), name='academic_session_current_owner')]

    def clean(self):
        super().clean()
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValidationError({'end_date': 'End date must follow the start date.'})
        if self.current_for_id and (self.current_for_id != self.institution_id or self.status != self.Status.ACTIVE):
            raise ValidationError({'status': 'The current session must be active and belong to this institution.'})
        if self.pk and self.start_date and self.end_date:
            previous = type(self).objects.get(pk=self.pk)
            if self.enrolments.exists() and (self.start_date != previous.start_date or self.end_date != previous.end_date):
                raise ValidationError('Session dates are fixed once enrolment history exists.')
            if self.periods.filter(models.Q(start_date__lt=self.start_date) | models.Q(end_date__gt=self.end_date)).exists():
                raise ValidationError('Session dates must contain every existing period.')
            if self.enrolments.filter(models.Q(start_date__lt=self.start_date) | models.Q(end_date__gt=self.end_date)).exists():
                raise ValidationError('Session dates must contain enrolment history.')


class AcademicPeriod(AcademicRecord):
    identity_fields = ('session_id',)
    session = models.ForeignKey(AcademicSession, on_delete=models.PROTECT, related_name='periods')
    name = models.CharField(max_length=100)
    position = models.PositiveSmallIntegerField(default=1)
    start_date = models.DateField()
    end_date = models.DateField()
    current_for = models.OneToOneField(AcademicSession, null=True, blank=True, on_delete=models.PROTECT,
                                      related_name='current_period', editable=False)

    class Meta:
        ordering = ('session_id', 'position', 'pk')
        constraints = [models.UniqueConstraint(fields=['session', 'name'], name='academic_period_name_unique'),
                       models.UniqueConstraint(fields=['session', 'position'], name='academic_period_order_unique'),
                       models.CheckConstraint(condition=models.Q(position__gte=1), name='academic_period_positive_order'),
                       models.CheckConstraint(condition=models.Q(end_date__gte=models.F('start_date')), name='academic_period_dates'),
                       models.CheckConstraint(condition=models.Q(current_for__isnull=True) | models.Q(current_for=models.F('session')), name='academic_period_current_owner')]

    def clean(self):
        super().clean()
        if self.session_id:
            if self.session.institution_id != self.institution_id:
                raise ValidationError({'session': 'Select a session in this institution.'})
            if self.current_for_id and (self.current_for_id != self.session_id or self.session.current_for_id != self.institution_id):
                raise ValidationError('The current period must belong to the current session.')
            if self.start_date and self.end_date:
                if self.pk:
                    previous = type(self).objects.get(pk=self.pk)
                    if self.enrolments.exists() and (self.start_date != previous.start_date or self.end_date != previous.end_date):
                        raise ValidationError('Period dates are fixed once enrolment history exists.')
                if not self.session.start_date <= self.start_date <= self.end_date <= self.session.end_date:
                    raise ValidationError({'end_date': 'Period dates must fit within its session.'})
                if type(self).objects.filter(session=self.session).exclude(pk=self.pk).filter(start_date__lte=self.end_date, end_date__gte=self.start_date).exists():
                    raise ValidationError('Academic periods in a session cannot overlap.')
                if self.pk and self.enrolments.filter(models.Q(start_date__lt=self.start_date) | models.Q(end_date__gt=self.end_date)).exists():
                    raise ValidationError('Period dates must contain its enrolment history.')


class Enrolment(AcademicRecord):
    class Status(models.TextChoices):
        ACTIVE = 'active', 'Active'
        COMPLETED = 'completed', 'Completed'
        TRANSFERRED = 'transferred', 'Transferred'
        GRADUATED = 'graduated', 'Graduated'
        WITHDRAWN = 'withdrawn', 'Withdrawn'
    identity_fields = ('candidate_id', 'session_id', 'period_id', 'group_id', 'start_date')
    candidate = models.ForeignKey('candidates.Candidate', on_delete=models.PROTECT, related_name='enrolments')
    session = models.ForeignKey(AcademicSession, on_delete=models.PROTECT, related_name='enrolments')
    period = models.ForeignKey(AcademicPeriod, null=True, blank=True, on_delete=models.PROTECT, related_name='enrolments')
    group = models.ForeignKey('groups.Group', on_delete=models.PROTECT, related_name='enrolments')
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)

    class Meta:
        ordering = ('-start_date', '-pk')
        constraints = [models.CheckConstraint(condition=models.Q(end_date__isnull=True) | models.Q(end_date__gte=models.F('start_date')), name='enrolment_dates'),
                       models.UniqueConstraint(fields=['candidate', 'session', 'start_date'], name='enrolment_candidate_start_unique')]

    def clean(self):
        super().clean()
        validate_relations(self, ('candidate', 'session', 'period', 'group'))
        if self.status == self.Status.ACTIVE and ((self.candidate_id and self.candidate.status != 'active') or (self.group_id and not self.group.is_active)):
            raise ValidationError('An active enrolment requires an active learner and class.')
        if self.period_id and self.period.session_id != self.session_id:
            raise ValidationError({'period': 'Select a period from this session.'})
        if self.status != self.Status.ACTIVE and not self.end_date:
            raise ValidationError({'end_date': 'Record an end date when closing an enrolment.'})
        if self.pk:
            previous = type(self).objects.get(pk=self.pk)
            if previous.status != self.Status.ACTIVE and (self.end_date != previous.end_date or self.status != previous.status):
                raise ValidationError('Closed enrolment history cannot be rewritten. Create a new enrolment.')
        if self.session_id and self.start_date:
            scope = self.period if self.period_id else self.session
            end = self.end_date or scope.end_date
            if not scope.start_date <= self.start_date <= end <= scope.end_date:
                raise ValidationError({'start_date': 'Enrolment dates must fit the academic session or period.'})
            overlaps = type(self).objects.filter(candidate_id=self.candidate_id, session_id=self.session_id).exclude(pk=self.pk)
            if overlaps.filter(start_date__lte=end).filter(models.Q(end_date__isnull=True) | models.Q(end_date__gte=self.start_date)).exists():
                raise ValidationError('Close the existing enrolment before starting an overlapping placement.')


class TeachingAssignment(AcademicRecord):
    identity_fields = ('teacher_id', 'subject_id', 'group_id', 'session_id', 'period_id')
    teacher = models.ForeignKey('tenants.InstitutionMembership', on_delete=models.PROTECT, related_name='teaching_assignments')
    subject = models.ForeignKey('subjects.Subject', on_delete=models.PROTECT, related_name='teaching_assignments')
    group = models.ForeignKey('groups.Group', on_delete=models.PROTECT, related_name='teaching_assignments')
    session = models.ForeignKey(AcademicSession, on_delete=models.PROTECT, related_name='teaching_assignments')
    period = models.ForeignKey(AcademicPeriod, null=True, blank=True, on_delete=models.PROTECT)
    period_key = models.PositiveBigIntegerField(default=0, editable=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ('-pk',)
        constraints = [models.UniqueConstraint(fields=['teacher', 'subject', 'group', 'session', 'period_key'], name='teaching_assignment_unique'),
                       models.CheckConstraint(condition=models.Q(period__isnull=True, period_key=0) | models.Q(period__isnull=False, period_key=models.F('period')), name='teaching_assignment_period_key')]

    def clean(self):
        super().clean()
        self.period_key = self.period_id or 0
        validate_relations(self, ('teacher', 'subject', 'group', 'session', 'period'))
        if self.is_active and ((self.group_id and not self.group.is_active) or (self.subject_id and not self.subject.is_active)):
            raise ValidationError('Active teaching assignments require an active subject and class.')
        if self.period_id and self.period.session_id != self.session_id:
            raise ValidationError({'period': 'Select a period from this session.'})
        if self.teacher_id and self.is_active and (self.teacher.role != 'teacher' or not self.teacher.is_active or not self.teacher.user.is_active):
            raise ValidationError({'teacher': 'Select an active teacher membership.'})


def validate_relations(instance, fields):
    for field in fields:
        if getattr(instance, f'{field}_id') and getattr(instance, field).institution_id != instance.institution_id:
            raise ValidationError({field: 'This record must belong to the selected institution.'})
