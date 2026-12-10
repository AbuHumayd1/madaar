import unicodedata
from django.core.exceptions import ValidationError
from django.db import models, transaction
from .ownership import OwnedContent, ownership_constraint, validate_content_owner

def normalized_subject_name(value):
    return ' '.join(unicodedata.normalize('NFKC', value).split()).casefold()


class Subject(OwnedContent):
    institution = models.ForeignKey("institutions.Institution", null=True, blank=True, on_delete=models.CASCADE, related_name="subjects")
    name = models.CharField(max_length=160)
    code = models.CharField(max_length=64)
    # Nullable unique key gives MySQL platform-code uniqueness without partial indexes.
    platform_code = models.CharField(max_length=64, null=True, blank=True, unique=True, editable=False)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["institution", "code"], name="unique_subject_code_per_institution"), ownership_constraint('subject_owner_shape'), models.CheckConstraint(condition=(models.Q(owner_scope='institution', platform_code__isnull=True) | models.Q(owner_scope='platform', platform_code__isnull=False, platform_code=models.F('code'))), name='subject_platform_code_shape')]
    @transaction.atomic
    def save(self, *args, **kwargs):
        # Serialize every normal institution subject writer before checking names.
        # Existing duplicate rows prevent adding a unique constraint immediately.
        if self.institution_id:
            from institutions.models import Institution
            Institution.objects.select_for_update().get(pk=self.institution_id)
        self.platform_code = self.code if self.owner_scope == 'platform' else None
        if kwargs.get('update_fields') is not None:
            kwargs['update_fields'] = set(kwargs['update_fields']) | {'platform_code'}
        return super().save(*args, **kwargs)
    def clean(self):
        validate_content_owner(self)
        self.platform_code = self.code if self.owner_scope == 'platform' else None
        if self.owner_scope != 'institution':
            return
        identity = normalized_subject_name(self.name)
        if not identity:
            raise ValidationError({'name': 'Enter a subject name.'})
        original = type(self).objects.filter(pk=self.pk).first() if self.pk else None
        # Legacy duplicates may still be edited/deactivated without renaming them.
        if original and normalized_subject_name(original.name) == identity:
            return
        subjects = type(self).objects.filter(institution_id=self.institution_id).exclude(pk=self.pk).only('name', 'code').order_by('pk')
        if transaction.get_connection().in_atomic_block:
            # Current locking reads also avoid stale snapshots under MySQL REPEATABLE READ.
            subjects = subjects.select_for_update()
        for subject in subjects:
            if normalized_subject_name(subject.name) == identity:
                raise ValidationError({'name': f'{subject.name} already exists ({subject.code}). Use the existing subject or edit it.'})
    def __str__(self):
        return f"{self.name} ({self.code})"
