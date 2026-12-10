from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import User
from .models import Institution
from tenants.models import InstitutionMembership


class ProvisionedTeacherAuthenticationTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.institution = Institution.objects.create(name='Teacher login school')
        self.admin = User.objects.create_user('login-admin@example.test', 'Admin test password 901!')
        InstitutionMembership.objects.create(user=self.admin, institution=self.institution, role='institution_admin')
        self.client = APIClient()
        self.client.force_authenticate(self.admin)
        self.client.credentials(HTTP_X_INSTITUTION_ID=str(self.institution.pk))

    def provision(self, password=None):
        data = {'full_name': 'Teacher Login', 'email': ' Teacher.Login@Example.test '}
        if password is not None:
            data['initial_password'] = password
        response = self.client.post('/api/v1/institution-core/staff/teachers/', data, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    def login(self, credentials, password=None):
        client = APIClient(enforce_csrf_checks=True)
        token = client.get('/api/v1/auth/csrf/').data['csrfToken']
        response = client.post('/api/v1/auth/login/', {
            'email': credentials['user']['email'].upper(),
            'password': credentials['initial_password'] if password is None else password,
        }, format='json', HTTP_X_CSRFTOKEN=token)
        return client, response

    def assert_workspace_login(self, credentials):
        teacher = User.objects.get(pk=credentials['user']['id'])
        self.assertTrue(teacher.is_active)
        self.assertFalse(teacher.is_staff)
        membership = InstitutionMembership.objects.get(pk=credentials['membership']['id'])
        self.assertEqual(membership.user_id, teacher.pk)
        self.assertTrue(membership.is_active)
        self.assertIsNone(credentials['assignment'])
        staff = self.client.get(f'/api/v1/institution-core/staff/{membership.pk}/')
        self.assertEqual(staff.status_code, 200, staff.data)
        self.assertTrue(staff.data['user_active'])
        self.assertTrue(staff.data['is_active'])
        self.assertEqual(staff.data['user_email'], credentials['user']['email'])
        self.assertTrue(teacher.check_password(credentials['initial_password']))
        self.assertNotEqual(teacher.password, credentials['initial_password'])
        client, response = self.login(credentials)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIn('sessionid', client.cookies)
        self.assertEqual(client.get('/api/v1/auth/me/').data['id'], teacher.pk)
        context = client.get('/api/v1/auth/context/')
        self.assertEqual(context.status_code, 200, context.data)
        self.assertEqual([(row['institution']['id'], row['role']) for row in context.data['workspaces']],
                         [(self.institution.pk, 'teacher')])
        self.assertNotIn('password', str(response.data))

    def test_generated_password_authenticates_teacher_without_teaching_assignment(self):
        self.assert_workspace_login(self.provision())

    def test_supplied_password_preserves_whitespace_and_punctuation(self):
        self.assert_workspace_login(self.provision('  Teacher test +&%= password 901!  '))

    def test_wrong_password_is_generic_and_does_not_create_session(self):
        credentials = self.provision()
        client, response = self.login(credentials, password='Wrong test password 902!')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(response.data, {'detail': 'Email or password is incorrect.'})
        self.assertNotIn('_auth_user_id', client.session)

    def test_disabled_teacher_cannot_authenticate(self):
        credentials = self.provision()
        User.objects.filter(pk=credentials['user']['id']).update(is_active=False)
        client, response = self.login(credentials)
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(response.data, {'detail': 'Email or password is incorrect.'})
        self.assertNotIn('_auth_user_id', client.session)

    def test_inactive_membership_removes_workspace_without_changing_identity_authentication(self):
        credentials = self.provision()
        InstitutionMembership.objects.filter(pk=credentials['membership']['id']).update(is_active=False)
        client, response = self.login(credentials)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(client.get('/api/v1/auth/context/').data['workspaces'], [])

    def test_reactivation_requires_confirmation_and_replaces_password_before_login(self):
        credentials = self.provision('Original teacher test password 901!')
        teacher = User.objects.get(pk=credentials['user']['id'])
        teacher.is_active = False
        teacher.save(update_fields=['is_active'])
        original_hash = teacher.password
        path = f"/api/v1/institution-core/staff/{credentials['membership']['id']}/reset-password/"
        blocked = self.client.post(path, {}, format='json')
        self.assertEqual(blocked.status_code, 400, blocked.data)
        self.assertIn('reactivate', blocked.data)
        teacher.refresh_from_db()
        self.assertFalse(teacher.is_active)
        self.assertEqual(teacher.password, original_hash)
        issued = self.client.post(path, {'reactivate': True}, format='json')
        self.assertEqual(issued.status_code, 200, issued.data)
        self.assertTrue(issued.data['reactivated'])
        self.assertIn('no-store', issued['Cache-Control'])
        teacher.refresh_from_db()
        self.assertTrue(teacher.is_active)
        self.assertTrue(teacher.check_password(issued.data['temporary_password']))
        self.assertNotEqual(teacher.password, issued.data['temporary_password'])
        self.assertFalse(teacher.check_password(credentials['initial_password']))
        credentials['initial_password'] = issued.data['temporary_password']
        self.assert_workspace_login(credentials)
        from audit.models import AuditEvent
        events = AuditEvent.objects.filter(resource_type='tenants.institutionmembership',
            resource_id=str(credentials['membership']['id']))
        self.assertTrue(events.filter(metadata__action='teacher_reactivated_with_password_reset').exists())
        self.assertNotIn(issued.data['temporary_password'], str(list(events.values_list('metadata', flat=True))))
