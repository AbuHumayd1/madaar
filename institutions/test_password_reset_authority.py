from django.core.cache import cache
from rest_framework.test import APITestCase

from accounts.models import User
from audit.models import AuditEvent
from tenants.models import InstitutionMembership
from .models import Institution


class PasswordResetAuthorityTests(APITestCase):
    def setUp(self):
        # Database rollbacks do not clear DRF's per-user throttle history.
        # Match the isolation used by candidate provisioning/onboarding tests.
        cache.clear()
        self.addCleanup(cache.clear)
        self.school = Institution.objects.create(name='Reset authority school')
        self.other = Institution.objects.create(name='Other authority school')
        self.admin = User.objects.create_user('reset-admin@example.test', 'old admin password 291!')
        self.teacher = User.objects.create_user('reset-teacher@example.test', 'old teacher password 291!')
        InstitutionMembership.objects.create(user=self.admin, institution=self.school, role='institution_admin')
        self.membership = InstitutionMembership.objects.create(user=self.teacher, institution=self.school, role='teacher')
        self.path = f'/api/v1/institution-core/staff/{self.membership.pk}/reset-password/'
        self.client.force_authenticate(self.admin)
        self.client.credentials(HTTP_X_INSTITUTION_ID=str(self.school.pk))

    def assert_blocked(self, teacher=None, membership=None):
        teacher = teacher if teacher is not None else self.teacher
        membership = membership if membership is not None else self.membership
        old_hash = User.objects.get(pk=teacher.pk).password
        old_active = teacher.is_active
        old_membership_active = membership.is_active
        events = AuditEvent.objects.count()
        path = f'/api/v1/institution-core/staff/{membership.pk}/reset-password/'
        response = self.client.post(path, {'reactivate': True}, format='json')
        self.assertEqual(response.status_code, 403, response.data)
        teacher.refresh_from_db()
        membership.refresh_from_db()
        self.assertEqual(teacher.password, old_hash)
        self.assertEqual(teacher.is_active, old_active)
        self.assertEqual(membership.is_active, old_membership_active)
        self.assertNotIn('temporary_password', response.data)
        self.assertEqual(AuditEvent.objects.count(), events)

    def test_other_memberships_including_inactive_and_elevated_are_protected(self):
        for role in ('teacher', 'student', 'examiner', 'institution_admin', 'platform_admin'):
            for active in (True, False):
                with self.subTest(role=role, active=active):
                    # Each case is independent, even if a preceding assertion fails.
                    # Reset the request window, not the production throttle policy.
                    cache.clear()
                    teacher = User.objects.create_user(
                        f'reset-{role}-{int(active)}@example.test', 'old teacher password 291!')
                    local = InstitutionMembership.objects.create(user=teacher,
                        institution=self.school, role='teacher')
                    membership = InstitutionMembership.objects.create(user=teacher,
                        institution=self.other, role=role, is_active=active)
                    self.assert_blocked(teacher=teacher, membership=local)
                    membership.refresh_from_db()
                    self.assertEqual(membership.role, role)
                    self.assertEqual(membership.is_active, active)
                    self.assertEqual(teacher.institution_memberships.count(), 2)
                    self.assertTrue(teacher.check_password('old teacher password 291!'))

    def test_django_staff_and_superusers_are_protected(self):
        for field in ('is_staff', 'is_superuser'):
            User.objects.filter(pk=self.teacher.pk).update(**{field: True})
            self.assert_blocked()
            User.objects.filter(pk=self.teacher.pk).update(**{field: False})

    def test_permitted_local_reset_is_hashed_private_and_audited(self):
        response = self.client.post(self.path, {}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.teacher.refresh_from_db()
        self.assertTrue(self.teacher.check_password(response.data['temporary_password']))
        self.assertNotEqual(self.teacher.password, response.data['temporary_password'])
        self.assertFalse(self.teacher.check_password('old teacher password 291!'))
        self.assertIn('no-store', response['Cache-Control'])
        self.assertIn('no-cache', response['Pragma'])
        event = AuditEvent.objects.get(resource_type='tenants.institutionmembership',
            resource_id=str(self.membership.pk), metadata__action='teacher_password_reset')
        self.assertEqual(event.actor_id, self.admin.pk)
        self.assertEqual(event.institution_id, self.school.pk)
        self.assertNotIn(response.data['temporary_password'], str(list(AuditEvent.objects.values_list('metadata', flat=True))))

    def test_cross_tenant_reset_is_not_found(self):
        self.client.credentials(HTTP_X_INSTITUTION_ID=str(self.other.pk))
        self.assertEqual(self.client.post(self.path, {}, format='json').status_code, 404)

    def test_platform_authority_can_reset_shared_account_without_changing_memberships(self):
        other = InstitutionMembership.objects.create(user=self.teacher, institution=self.other, role='teacher')
        self.admin.is_superuser = True
        self.admin.save(update_fields=['is_superuser'])
        response = self.client.post(self.path, {}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        other.refresh_from_db()
        self.assertTrue(other.is_active)
        self.assertEqual(other.role, 'teacher')
        self.assertEqual(self.teacher.institution_memberships.count(), 2)
