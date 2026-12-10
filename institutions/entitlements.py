"""Institution access, independent of memberships. Unknown capabilities fail closed."""
from django.db import transaction
from rest_framework.exceptions import PermissionDenied, ValidationError

from audit.models import AuditEvent
from audit.services import record_event
from tenants.querysets import can_manage_institution
from .models import Institution
from .permissions import is_platform_administrator

CORE = 'institution_core'
PORTAL = 'student_portal_provisioning'
OPERATIONAL_CORE = frozenset({'timetable', 'attendance'})
# Future module names are reserved, not implementations or commercial promises.
FUTURE = frozenset({'timetable', 'attendance', 'curriculum', 'assignments', 'resources',
                    'parent_portal', 'learner_intelligence', 'finance', 'communications',
                    'automation', 'ai_agent', 'advanced_assessment', 'advanced_integrity',
                    'report_cards', 'student_portal', 'intervention', 'external_exam_readiness',
                    'offline_cbt', 'advanced_proctoring'})
CAPABILITIES = frozenset({CORE, PORTAL}) | FUTURE
PLAN_CAPABILITIES = {plan: {CORE: True} for plan in Institution.Plan.values}
for capabilities in PLAN_CAPABILITIES.values():
    capabilities.update({capability: True for capability in OPERATIONAL_CORE})
PLAN_CAPABILITIES['starter'].update({PORTAL: False, 'automation': False, 'ai_agent': False})


_UNLOADED = object()


def capability_decision(institution, capability, *, _subscription=_UNLOADED):
    if capability not in CAPABILITIES:
        return {'allowed': False, 'reason': 'unknown_capability'}
    if institution.workspace_mode == Institution.WorkspaceMode.MANAGED_EXAM:
        return {'allowed': capability in {CORE, PORTAL}, 'reason': 'managed_service'}
    if institution.access_state == Institution.AccessState.LEGACY:
        return {'allowed': capability in {CORE, PORTAL, *OPERATIONAL_CORE}, 'reason': 'existing_access'}
    from .models import InstitutionSubscription
    from .subscriptions import subscription_allows_access
    subscription = InstitutionSubscription.objects.filter(institution=institution).first() if _subscription is _UNLOADED else _subscription
    if subscription and not subscription_allows_access(subscription):
        return {'allowed': False, 'reason': 'subscription_inactive'}
    if institution.access_state != Institution.AccessState.ACTIVE:
        return {'allowed': False, 'reason': 'activation_required' if institution.access_state == 'pending' else 'access_suspended'}
    rules = PLAN_CAPABILITIES.get(institution.plan, {})
    # Agreed Starter restrictions cannot be overridden by an accidental grant.
    value = rules.get(capability)
    if value is not False:
        value = institution.capability_grants.get(capability, value)
    return {'allowed': value is True, 'reason': 'included' if value is True else 'plan_restricted' if value is False else 'not_configured'}


def access_summary(institution):
    from .models import InstitutionSubscription
    subscription = InstitutionSubscription.objects.filter(institution=institution).first()
    return {'plan': None if institution.workspace_mode == Institution.WorkspaceMode.MANAGED_EXAM else institution.plan or None, 'state': institution.access_state,
            'subscription': {'status': subscription.status, 'active_plan': subscription.active_plan, 'simulated': subscription.simulated,
                             'current_period_end': subscription.current_period_end} if subscription else None,
            'requested_plan': institution.requested_plan or None,
            'managed_service': institution.workspace_mode == Institution.WorkspaceMode.MANAGED_EXAM,
            'capabilities': {key: capability_decision(institution, key, _subscription=subscription) for key in sorted(CAPABILITIES)}}


def require_capability(institution, capability):
    decision = capability_decision(institution, capability)
    if not decision['allowed']:
        raise PermissionDenied({'code': 'institution_access_denied', 'reason': decision['reason'],
                                'detail': 'Complete checkout to activate institution access.' if decision['reason'] == 'activation_required'
                                else "This capability is not available with your institution’s current access."})


def require_access(actor, institution, capability, roles):
    if not can_manage_institution(actor, institution.pk, roles):
        raise PermissionDenied({'code': 'role_denied', 'detail': "You don't have permission to perform this action."})
    require_capability(institution, capability)


@transaction.atomic
def configure_access(actor, institution, data):
    if not is_platform_administrator(actor):
        raise PermissionDenied('Only platform administrators can configure institution access.')
    if not isinstance(data, dict) or set(data) != {'plan', 'state', 'capability_grants'}:
        raise ValidationError('Provide plan, state and capability_grants only.')
    plan, state, grants = data['plan'], data['state'], data['capability_grants']
    if not isinstance(plan, str) or not isinstance(state, str) or plan not in ['', *Institution.Plan.values] or state not in {'pending', 'active', 'suspended'}:
        raise ValidationError('Choose a valid plan and access state.')
    if state == 'active' and not plan:
        raise ValidationError('Active subscription access requires a plan.')
    if not isinstance(grants, dict) or any(k not in CAPABILITIES or type(v) is not bool for k, v in grants.items()):
        raise ValidationError('Capability grants must contain known capabilities and boolean values.')
    institution = Institution.objects.select_for_update().get(pk=institution.pk)
    if institution.workspace_mode == Institution.WorkspaceMode.MANAGED_EXAM:
        raise ValidationError('Managed Examination is a separate transactional service, not a subscription plan.')
    institution.plan, institution.access_state, institution.capability_grants = plan, state, grants
    institution.save(update_fields=['plan', 'access_state', 'capability_grants', 'updated_at'])
    # Exceptional operator recovery is explicit and audited; never available to ordinary admins.
    from .models import InstitutionSubscription
    from django.utils import timezone
    sub = InstitutionSubscription.objects.filter(institution=institution).first()
    if sub:
        if sub.provider == 'paystack' and sub.subscription_code:
            raise ValidationError('Reconcile the provider subscription before applying an exceptional override.')
        sub.provider, sub.mode, sub.active_plan = 'manual', 'manual', plan
        sub.status = 'active' if state == 'active' else 'pending_checkout'
        sub.current_period_end = None
        sub.activated_at = timezone.now() if state == 'active' else sub.activated_at
        sub.save()
    record_event(institution=institution, actor=actor, event_type=AuditEvent.Type.INSTITUTION_PROFILE_UPDATED,
                 resource=institution, metadata={'action': 'access_configured', 'plan': plan, 'state': state, 'capabilities': sorted(grants)})
    return institution
