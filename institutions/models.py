from django.conf import settings
from django.db import models
from django.utils.text import slugify

class Institution(models.Model):
    class Plan(models.TextChoices):
        STARTER = 'starter', 'Starter'
        GROWTH = 'growth', 'Growth'
        PROFESSIONAL = 'professional', 'Professional'
        ENTERPRISE = 'enterprise', 'Enterprise'

    class AccessState(models.TextChoices):
        LEGACY = 'legacy', 'Existing access — awaiting configuration'
        PENDING = 'pending', 'Awaiting approval'
        ACTIVE = 'active', 'Active'
        SUSPENDED = 'suspended', 'Suspended'

    class WorkspaceMode(models.TextChoices):
        FULL_WORKSPACE = "full_workspace", "Full Workspace"
        MANAGED_EXAM = "managed_exam", "Managed Exam"

    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True, blank=True)
    institution_type = models.CharField(max_length=40, default="other")
    logo = models.FileField(upload_to="institution-logos/", blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=32, blank=True)
    address = models.TextField(blank=True)
    timezone = models.CharField(max_length=64, default="Africa/Lagos")
    workspace_mode = models.CharField(max_length=20, choices=WorkspaceMode.choices, default=WorkspaceMode.FULL_WORKSPACE)
    can_release_candidate_results = models.BooleanField(default=False)
    plan = models.CharField(max_length=20, choices=Plan.choices, blank=True, default='')
    requested_plan = models.CharField(max_length=20, choices=Plan.choices, blank=True, default='')
    access_state = models.CharField(max_length=16, choices=AccessState.choices, default=AccessState.LEGACY)
    capability_grants = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(requested_plan__in=['', 'starter', 'growth', 'professional', 'enterprise']), name='institution_valid_requested_plan'),
            models.CheckConstraint(condition=models.Q(plan__in=['', 'starter', 'growth', 'professional', 'enterprise']), name='institution_valid_plan'),
            models.CheckConstraint(condition=models.Q(access_state__in=['legacy', 'pending', 'active', 'suspended']), name='institution_valid_access_state'),
            models.CheckConstraint(condition=~models.Q(access_state='active') | ~models.Q(plan=''), name='institution_active_requires_plan'),
        ]
    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)
    def __str__(self):
        return self.name

from .academic_models import AcademicSession, AcademicPeriod, Enrolment, TeachingAssignment  # noqa: E402,F401
from .staff_models import TeacherInvitation  # noqa: E402,F401
from .subscription_models import InstitutionSubscription, PaymentTransaction, SubscriptionEvent, SubscriptionInvoice  # noqa: E402,F401
