from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.core.cache import cache
from rest_framework.test import APIClient
from accounts.models import User
from .models import Institution
from .entitlements import CORE, PORTAL, capability_decision, configure_access


@override_settings(MADAAR_PUBLIC_WORKSPACE_CREATION_ENABLED=True)
class RequestedPlanTests(TestCase):
    def setUp(self):
        cache.clear()
        self.owner = User.objects.create_user('plan-owner@example.test', 'Distinct-local-password-937!')
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.fields = {'name': 'Requested institution', 'institution_type': 'ngo', 'timezone': 'Africa/Lagos'}

    def test_every_valid_request_stays_pending_without_approved_access(self):
        for plan in Institution.Plan.values:
            response = self.client.post('/api/v1/institutions/create-workspace/', {**self.fields, 'requested_plan': plan}, format='json')
            self.assertEqual(response.status_code, 201, response.data)
            institution = Institution.objects.get(pk=response.data['id'])
            self.assertEqual(institution.requested_plan, plan)
            self.assertEqual(institution.plan, '')
            self.assertEqual(institution.access_state, 'pending')
            self.assertEqual(institution.capability_grants, {})
            for capability in [CORE, PORTAL]:
                self.assertFalse(capability_decision(institution, capability)['allowed'])
            profile = self.client.get(f'/api/v1/institutions/{institution.pk}/', HTTP_X_INSTITUTION_ID=str(institution.pk))
            self.assertEqual(profile.data['requested_plan'], plan)
            context = self.client.get('/api/v1/auth/context/')
            selected = next(row for row in context.data['workspaces'] if row['institution']['id'] == institution.pk)
            self.assertEqual(selected['institution']['access']['requested_plan'], plan)

    def test_invalid_requests_and_privilege_injection_fail_without_creation(self):
        for value in ['free', 'trial', 'managed_exam', 'Growth', 'unknown', ['growth', 'starter'], None]:
            response = self.client.post('/api/v1/institutions/create-workspace/', {**self.fields, 'requested_plan': value}, format='json')
            self.assertEqual(response.status_code, 400, (value, response.data))
        for field, value in [('plan', 'enterprise'), ('access_state', 'active'), ('capability_grants', {PORTAL: True})]:
            response = self.client.post('/api/v1/institutions/create-workspace/', {**self.fields, 'requested_plan': 'enterprise', field: value}, format='json')
            self.assertEqual(response.status_code, 400)
        self.assertFalse(Institution.objects.exists())

    def test_database_rejects_invalid_requested_plan(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Institution.objects.create(name='Invalid', requested_plan='free')

    def test_request_cannot_override_platform_assignment_or_starter_restrictions(self):
        response = self.client.post('/api/v1/institutions/create-workspace/', {**self.fields, 'requested_plan': 'enterprise'}, format='json')
        institution = Institution.objects.get(pk=response.data['id'])
        operator = User.objects.create_superuser('plan-operator@example.test', 'Distinct-local-password-732!')
        institution = configure_access(operator, institution, {'plan': 'starter', 'state': 'active', 'capability_grants': {PORTAL: True}})
        self.assertEqual(institution.requested_plan, 'enterprise')
        self.assertEqual(institution.plan, 'starter')
        self.assertTrue(capability_decision(institution, CORE)['allowed'])
        self.assertFalse(capability_decision(institution, PORTAL)['allowed'])
        response = self.client.patch(f'/api/v1/institutions/{institution.pk}/access/', {'plan': 'enterprise', 'state': 'active', 'capability_grants': {}}, format='json')
        self.assertEqual(response.status_code, 403)

    def test_existing_no_preference_onboarding_is_preserved(self):
        response = self.client.post('/api/v1/institutions/create-workspace/', self.fields, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['requested_plan'], '')
