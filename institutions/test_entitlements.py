from django.test import TestCase, override_settings
from django.db import IntegrityError, transaction
from rest_framework.test import APIClient
from rest_framework.exceptions import PermissionDenied, ValidationError
from accounts.models import User
from candidates.models import Candidate
from tenants.models import InstitutionMembership
from .models import Institution
from .entitlements import CORE, PORTAL, capability_decision, configure_access, require_access


class EntitlementTests(TestCase):
    def test_database_rejects_invalid_plans_states_and_unassigned_active_access(self):
        for values in [{'plan': 'free'}, {'plan': 'pilot'}, {'access_state': 'trial'}, {'access_state': 'active', 'plan': ''}]:
            with self.subTest(values=values), self.assertRaises(IntegrityError), transaction.atomic():
                Institution.objects.create(name='Invalid access', slug='invalid-access', **values)

    def setUp(self):
        self.admin = User.objects.create_user('admin@example.test', 'Long-password-472!')
        self.teacher = User.objects.create_user('teacher@example.test', 'Long-password-472!')
        self.operator = User.objects.create_superuser('operator@example.test', 'Long-password-472!')
        self.institution = Institution.objects.create(name='School', plan='starter', access_state='active')
        for user, role in [(self.admin, 'institution_admin'), (self.teacher, 'teacher')]:
            InstitutionMembership.objects.create(user=user, institution=self.institution, role=role)
        self.client = APIClient()
        self.client.force_authenticate(self.admin)

    def test_roles_and_plan_are_independent(self):
        require_access(self.admin, self.institution, CORE, {'institution_admin'})
        with self.assertRaises(PermissionDenied) as error:
            require_access(self.teacher, self.institution, CORE, {'institution_admin'})
        self.assertEqual(str(error.exception.detail['code']), 'role_denied')
        with self.assertRaises(PermissionDenied) as error:
            require_access(self.admin, self.institution, PORTAL, {'institution_admin'})
        self.assertEqual(str(error.exception.detail['code']), 'institution_access_denied')

    def test_starter_restrictions_and_unresolved_higher_plan_decisions(self):
        for capability in [PORTAL, 'automation', 'ai_agent']:
            self.assertFalse(capability_decision(self.institution, capability)['allowed'])
        self.institution.capability_grants = {PORTAL: True}
        self.assertFalse(capability_decision(self.institution, PORTAL)['allowed'])
        self.institution.plan = 'growth'
        self.institution.capability_grants = {}
        self.assertEqual(capability_decision(self.institution, PORTAL)['reason'], 'not_configured')
        self.institution.capability_grants = {PORTAL: True}
        self.assertTrue(capability_decision(self.institution, PORTAL)['allowed'])
        self.assertFalse(capability_decision(self.institution, 'unknown')['allowed'])
        self.assertEqual(set(Institution.Plan.values), {'starter', 'growth', 'professional', 'enterprise'})

    def test_academic_operations_are_available_with_active_institution_access(self):
        for capability in ('timetable', 'attendance'):
            self.assertTrue(capability_decision(self.institution, capability)['allowed'])
        self.institution.workspace_mode = Institution.WorkspaceMode.MANAGED_EXAM
        self.assertFalse(capability_decision(self.institution, 'timetable')['allowed'])
        self.assertFalse(capability_decision(self.institution, 'attendance')['allowed'])

    def test_entitled_portal_endpoint_still_requires_role_and_preserves_runner_access(self):
        self.institution.plan = 'growth'
        self.institution.capability_grants = {PORTAL: True}
        self.institution.save()
        candidate = Candidate.objects.create(institution=self.institution, candidate_id='S2', first_name='Student', last_name='Two', email='student2@example.test')
        self.client.force_authenticate(self.teacher)
        url = f'/api/v1/candidates/{candidate.pk}/provision-access/'
        self.assertEqual(self.client.post(url, {}, format='json').status_code, 403)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.post(url, {}, format='json').status_code, 201)
        candidate.refresh_from_db()
        self.institution.plan = 'starter'
        self.institution.save()
        self.client.force_authenticate(candidate.user)
        self.assertEqual(self.client.get('/api/v1/candidate/me/').status_code, 200)

    def test_pending_collections_and_provisioning_are_server_enforced(self):
        candidate = Candidate.objects.create(institution=self.institution, candidate_id='S1', first_name='Student', last_name='One', email='student@example.test')
        response = self.client.post(f'/api/v1/candidates/{candidate.pk}/provision-access/', {}, format='json')
        self.assertEqual(response.status_code, 403, response.data)
        candidate.refresh_from_db()
        self.assertIsNone(candidate.user_id)
        self.institution.access_state = 'pending'
        self.institution.save()
        for route in ['institution-core/sessions/', 'groups/', 'candidates/', 'subjects/', 'questions/', 'users/']:
            response = self.client.get('/api/v1/' + route, HTTP_X_INSTITUTION_ID=str(self.institution.pk))
            self.assertEqual(response.status_code, 403, (route, response.data))
        response = self.client.post('/api/v1/candidates/', {'institution': self.institution.pk, 'candidate_id': 'BLOCKED', 'first_name': 'Blocked', 'last_name': 'Student'}, format='json')
        self.assertEqual(response.status_code, 403, response.data)
        response = self.client.post('/api/v1/subjects/', {'institution': self.institution.pk, 'code': 'BLOCKED', 'name': 'Blocked'}, format='json')
        self.assertEqual(response.status_code, 403, response.data)
        self.assertEqual(self.client.get(f'/api/v1/institutions/{self.institution.pk}/access/').status_code, 200)

    def test_only_platform_authority_can_assign_plan_with_audit(self):
        data = {'plan': 'growth', 'state': 'active', 'capability_grants': {PORTAL: True}}
        with self.assertRaises(PermissionDenied):
            configure_access(self.admin, self.institution, data)
        configured = configure_access(self.operator, self.institution, data)
        self.assertTrue(capability_decision(configured, PORTAL)['allowed'])
        from audit.models import AuditEvent
        self.assertTrue(AuditEvent.objects.filter(institution=self.institution, metadata__action='access_configured').exists())
        response = self.client.patch(f'/api/v1/institutions/{self.institution.pk}/access/', data, format='json')
        self.assertEqual(response.status_code, 403)
        other = Institution.objects.create(name='Other')
        self.assertEqual(self.client.get(f'/api/v1/institutions/{other.pk}/access/').status_code, 404)

    def test_existing_and_managed_access_survive_without_subscription_tiers(self):
        existing = Institution.objects.create(name='Existing')
        self.assertTrue(capability_decision(existing, PORTAL)['allowed'])
        existing.workspace_mode = 'managed_exam'
        existing.access_state = 'pending'
        existing.save()
        self.assertTrue(capability_decision(existing, PORTAL)['allowed'])
        with self.assertRaises(ValidationError):
            configure_access(self.operator, existing, {'plan': 'starter', 'state': 'active', 'capability_grants': {}})

    def test_invalid_or_invented_plan_configuration_has_no_side_effects(self):
        for change in [{'plan': 'free'}, {'plan': 'trial'}, {'plan': 'managed_exam'}, {'state': []},
                       {'plan': ''}, {'capability_grants': {'unknown': True}}, {'capability_grants': {PORTAL: 'yes'}}]:
            with self.subTest(change=change), self.assertRaises(ValidationError):
                configure_access(self.operator, self.institution, {'plan': 'starter', 'state': 'active', 'capability_grants': {}, **change})
        self.institution.refresh_from_db()
        self.assertEqual(self.institution.plan, 'starter')

    @override_settings(MADAAR_PUBLIC_REGISTRATION_ENABLED=True, MADAAR_PUBLIC_WORKSPACE_CREATION_ENABLED=True)
    def test_registration_to_pending_workspace_flow(self):
        client = APIClient(enforce_csrf_checks=True)
        token = client.get('/api/v1/auth/csrf/').data['csrfToken']
        response = client.post('/api/v1/auth/register/', {'first_name': 'New', 'last_name': 'Owner', 'email': 'NEW@example.test', 'password': 'Distinct-passphrase-372!', 'password_confirmation': 'Distinct-passphrase-372!'}, format='json', HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code, 201, response.data)
        token = response.data['csrfToken']
        response = client.post('/api/v1/institutions/create-workspace/', {'name': 'New school', 'institution_type': 'school', 'timezone': 'Africa/Lagos'}, format='json', HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code, 201, response.data)
        institution = Institution.objects.get(pk=response.data['id'])
        self.assertEqual(institution.access_state, 'pending')
        self.assertEqual(institution.plan, '')
        self.assertEqual(client.get('/api/v1/auth/context/').data['workspaces'][0]['institution']['access']['state'], 'pending')
