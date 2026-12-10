from django.core.cache import cache
from rest_framework.test import APITestCase

from accounts.models import User
from audit.models import AuditEvent
from tenants.models import InstitutionMembership
from .models import Institution


class StaffAccountVisibilityTests(APITestCase):
    root = '/api/v1/institution-core/staff/'

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.school = Institution.objects.create(name='Staff visibility school')
        self.other = Institution.objects.create(name='Other visibility school')
        self.admin = User.objects.create_user('visibility-admin@example.test')
        InstitutionMembership.objects.create(user=self.admin, institution=self.school, role='institution_admin')
        self.teacher = User.objects.create_user('visibility-teacher@example.test', 'Visibility test password 871!')
        self.membership = InstitutionMembership.objects.create(user=self.teacher, institution=self.school, role='teacher')
        self.client.force_authenticate(self.admin)
        self.client.credentials(HTTP_X_INSTITUTION_ID=str(self.school.pk))

    def test_created_teacher_email_and_status_match_stored_account_and_list(self):
        response = self.client.post(self.root + 'teachers/', {
            'full_name': 'Direct Teacher', 'email': ' Direct.Teacher@Example.test ',
            'initial_password': 'Initial teacher test password 871!',
        }, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        user = User.objects.get(pk=response.data['user']['id'])
        membership = InstitutionMembership.objects.get(pk=response.data['membership']['id'])
        self.assertEqual(membership.user_id, user.pk)
        self.assertEqual(response.data['user']['email'], user.email)
        self.assertEqual(user.email, 'direct.teacher@example.test')
        self.assertTrue(user.check_password(response.data['initial_password']))
        self.assertNotEqual(user.password, response.data['initial_password'])
        rows = self.client.get(self.root)
        self.assertEqual(rows.status_code, 200, rows.data)
        row = next(row for row in rows.data if row['id'] == membership.pk)
        self.assertEqual(row['user_email'], user.email)
        self.assertTrue(row['user_active'])
        self.assertTrue(row['is_active'])
        self.assertNotIn(response.data['initial_password'], str(rows.data))
        self.assertNotIn(user.password, str(rows.data))

    def test_connected_account_exposes_stored_email_without_changing_identity(self):
        user = User(email='Stored.Case@Example.test')
        user.set_password('Existing staff test password 871!')
        user.save()
        response = self.client.post(self.root, {'email': user.email.lower(), 'role': 'examiner'}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        detail = self.client.get(f"{self.root}{response.data['id']}/")
        self.assertEqual(detail.status_code, 200, detail.data)
        self.assertEqual(detail.data['user_email'], user.email)
        self.assertTrue(detail.data['user_active'])
        self.assertNotIn(user.password, str(detail.data))

    def test_account_status_is_distinct_from_membership_status(self):
        self.teacher.is_active = False
        self.teacher.save(update_fields=['is_active'])
        response = self.client.get(f'{self.root}{self.membership.pk}/')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data['is_active'])
        self.assertFalse(response.data['user_active'])

    def test_membership_edit_cannot_change_linked_email_or_global_account_status(self):
        response = self.client.patch(f'{self.root}{self.membership.pk}/', {
            'email': 'replacement@example.test', 'user_email': 'replacement@example.test',
            'user_active': False, 'job_title': 'Teacher',
        }, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.teacher.refresh_from_db()
        self.assertEqual(self.teacher.email, 'visibility-teacher@example.test')
        self.assertTrue(self.teacher.is_active)
        self.assertEqual(response.data['user_email'], self.teacher.email)

    def test_membership_retirement_preserves_account_other_memberships_and_audit_history(self):
        other = InstitutionMembership.objects.create(user=self.teacher, institution=self.other, role='teacher')
        old_hash = self.teacher.password
        response = self.client.patch(f'{self.root}{self.membership.pk}/', {'is_active': False}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(response.data['is_active'])
        self.assertTrue(response.data['user_active'])
        self.teacher.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual(self.teacher.password, old_hash)
        self.assertTrue(other.is_active)
        self.assertTrue(InstitutionMembership.objects.filter(pk=self.membership.pk).exists())
        self.assertTrue(AuditEvent.objects.filter(resource_type='tenants.institutionmembership',
            resource_id=str(self.membership.pk), metadata__action='deactivated').exists())

    def test_staff_list_and_detail_are_admin_only_and_tenant_scoped(self):
        for role in ('teacher', 'examiner', 'student'):
            actor = User.objects.create_user(f'visibility-{role}-actor@example.test')
            InstitutionMembership.objects.create(user=actor, institution=self.school, role=role)
            self.client.force_authenticate(actor)
            for path in (self.root, f'{self.root}{self.membership.pk}/'):
                response = self.client.get(path)
                self.assertIn(response.status_code, (403, 404), response.data)
                self.assertNotIn(self.teacher.email, str(response.data))
        self.client.force_authenticate(self.admin)
        self.client.credentials(HTTP_X_INSTITUTION_ID=str(self.other.pk))
        self.assertEqual(self.client.get(self.root).status_code, 404)
