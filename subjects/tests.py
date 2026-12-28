from django.db import IntegrityError, transaction
from django.test import TestCase, TransactionTestCase, skipUnlessDBFeature
from rest_framework.test import APITestCase
from audit.models import AuditEvent
from accounts.models import User
from institutions.models import Institution
from questions.models import Question, Topic
from tenants.models import InstitutionMembership
from .models import Subject

class SubjectTests(TestCase):
    def test_code_unique_per_institution(self):
        school = Institution.objects.create(name="School")
        other = Institution.objects.create(name="Other School")
        Subject.objects.create(institution=school, name="Math", code="MATH")
        Subject.objects.create(institution=other, name="Math", code="MATH")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Subject.objects.create(institution=school, name="Duplicate", code="MATH")


class ConcurrentSubjectTests(TransactionTestCase):
    @skipUnlessDBFeature('has_select_for_update')
    def test_concurrent_equivalent_names_create_only_one_record(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from django.core.exceptions import ValidationError
        from django.db import close_old_connections
        institution = Institution.objects.create(name='Concurrent subject tenant')
        barrier = Barrier(2)

        def create(index):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                try:
                    Subject.objects.create(institution_id=institution.pk,
                        name=('Seeroh', ' SEEROH ')[index], code=f'CODE-{index}')
                    return 'created'
                except ValidationError:
                    return 'duplicate'
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(executor.map(create, range(2)))
        self.assertCountEqual(outcomes, ['created', 'duplicate'])
        self.assertEqual(Subject.objects.filter(institution=institution).count(), 1)


class SubjectAPITests(APITestCase):
    def setUp(self):
        self.a = Institution.objects.create(name='Subject tenant A')
        self.b = Institution.objects.create(name='Subject tenant B')
        self.user = User.objects.create_user('subject-api@example.test', 'safe password')
        InstitutionMembership.objects.create(user=self.user, institution=self.a, role='institution_admin')
        self.client.force_authenticate(self.user)

    def test_normalized_duplicate_name_rejected_with_existing_identity(self):
        Subject.objects.create(institution=self.a, name='Seeroh', code='SER-101')
        for name in ('Seeroh', ' seeroh ', 'SEEROH', '\tSeeroh\n'):
            response = self.client.post('/api/v1/subjects/',
                {'institution': self.a.pk, 'name': name, 'code': 'OTHER'}, format='json')
            self.assertEqual(response.status_code, 400, response.data)
            self.assertIn('SER-101', str(response.data['name']))
        self.assertEqual(Subject.objects.filter(institution=self.a).count(), 1)

    def test_same_normalized_name_allowed_in_other_institution(self):
        Subject.objects.create(institution=self.b, name='Seeroh', code='SER-101')
        response = self.client.post('/api/v1/subjects/',
            {'institution': self.a.pk, 'name': ' seeroh ', 'code': 'SER-101'}, format='json')
        self.assertEqual(response.status_code, 201, response.data)

    def test_rename_cannot_create_duplicate_and_code_updates_are_validated(self):
        first = Subject.objects.create(institution=self.a, name='Seeroh', code='SER-101')
        second = Subject.objects.create(institution=self.a, name='Arabic', code='ARA')
        for fields, key in (({'name': ' SEEROH '}, 'name'), ({'code': first.code}, 'code')):
            response = self.client.patch(f'/api/v1/subjects/{second.pk}/', fields, format='json')
            self.assertEqual(response.status_code, 400, response.data)
            self.assertIn(key, response.data)
        second.refresh_from_db()
        self.assertEqual(second.name, 'Arabic')
        self.assertEqual(second.code, 'ARA')

    def test_direct_model_writer_also_rejects_equivalent_name(self):
        from django.core.exceptions import ValidationError
        Subject.objects.create(institution=self.a, name='Training   Course', code='ONE')
        with self.assertRaises(ValidationError):
            Subject.objects.create(institution=self.a, name=' training course ', code='TWO')

    def test_legacy_duplicate_can_be_deactivated_without_renaming(self):
        first = Subject.objects.create(institution=self.a, name='Seeroh', code='ONE')
        second = Subject.objects.create(institution=self.a, name='Other', code='TWO')
        from django.db import connection
        with connection.cursor() as cursor:
            cursor.execute('UPDATE subjects_subject SET name = %s WHERE id = %s', [first.name, second.pk])
        response = self.client.patch(f'/api/v1/subjects/{second.pk}/', {'is_active': False}, format='json')
        self.assertEqual(response.status_code, 200, response.data)

    def test_name_only_creation_assigns_unique_internal_codes(self):
        self.client.force_authenticate(self.user)
        results = [self.client.post('/api/v1/subjects/', {'institution': self.a.pk, 'name': name}, format='json')
                   for name in ('Combined studies', 'General knowledge')]
        for response in results:
            self.assertEqual(response.status_code, 201, response.data)
            self.assertTrue(response.data['code'].startswith('SUB-'))
        self.assertNotEqual(results[0].data['code'], results[1].data['code'])

    def test_creation_and_duplicate_code_return_normal_validation(self):
        fields = {'institution': self.a.pk, 'name': 'Test subject', 'code': 'CODE'}
        created = self.client.post('/api/v1/subjects/', fields, format='json')
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.data['institution'], self.a.pk)
        duplicate = self.client.post('/api/v1/subjects/', fields, format='json')
        self.assertEqual(duplicate.status_code, 400)
        self.assertIn('already exists', str(duplicate.data['code']))
        invalid = self.client.post('/api/v1/subjects/', {'institution': self.a.pk, 'name': '', 'code': ''}, format='json')
        self.assertEqual(invalid.status_code, 400)
        self.assertIn('name', invalid.data); self.assertIn('code', invalid.data)
        self.assertEqual(Subject.objects.count(), 1)

    def test_foreign_creation_and_nonstaff_access_remain_rejected(self):
        Subject.objects.create(institution=self.b, name='Private foreign subject', code='PRIVATE')
        denied = self.client.post('/api/v1/subjects/', {'institution': self.b.pk, 'name': 'Wrong tenant', 'code': 'WRONG'}, format='json')
        self.assertEqual(denied.status_code, 400)
        listed = self.client.get('/api/v1/subjects/')
        self.assertEqual(listed.data['results'] if isinstance(listed.data, dict) else listed.data, [])
        InstitutionMembership.objects.filter(user=self.user).update(role='student')
        self.assertEqual(self.client.post('/api/v1/subjects/', {'institution': self.a.pk, 'name': 'Denied', 'code': 'DENIED'}, format='json').status_code, 403)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.post('/api/v1/subjects/', {'institution': self.a.pk, 'name': 'Denied', 'code': 'DENIED'}, format='json').status_code, 403)
        self.assertEqual(Subject.objects.count(), 1)

    def test_duplicate_scope_is_per_institution(self):
        Subject.objects.create(institution=self.b, name='Foreign same code', code='SHARED')
        created = self.client.post('/api/v1/subjects/', {'institution': self.a.pk, 'name': 'Own same code', 'code': 'SHARED'}, format='json')
        self.assertEqual(created.status_code, 201)
        self.assertEqual(Subject.objects.count(), 2)

    def test_institution_admin_bootstraps_subject_and_lists_it_in_selected_workspace(self):
        InstitutionMembership.objects.filter(user=self.user).update(role='institution_admin')
        response = self.client.post('/api/v1/subjects/', {'institution': self.a.pk, 'name': 'First subject', 'code': 'FIRST'}, format='json', HTTP_X_INSTITUTION_ID=str(self.a.pk))
        self.assertEqual(response.status_code, 201, response.data)
        listed = self.client.get('/api/v1/subjects/', HTTP_X_INSTITUTION_ID=str(self.a.pk))
        self.assertEqual(listed.status_code, 200)
        rows = listed.data['results'] if isinstance(listed.data, dict) else listed.data
        self.assertEqual([row['id'] for row in rows], [response.data['id']])
        options = self.client.get('/api/v1/assessments/form-options/', HTTP_X_INSTITUTION_ID=str(self.a.pk))
        self.assertEqual(options.status_code, 200, options.data)
        self.assertEqual([row['id'] for row in options.data['subjects']], [response.data['id']])
        self.assertEqual(self.client.get('/api/v1/subjects/', HTTP_X_INSTITUTION_ID=str(self.b.pk)).status_code, 404)

    def test_platform_authority_can_bootstrap_managed_client_subjects(self):
        InstitutionMembership.objects.filter(user=self.user).update(role='platform_admin')
        self.b.workspace_mode = Institution.WorkspaceMode.MANAGED_EXAM
        self.b.save(update_fields=['workspace_mode'])
        response = self.client.post('/api/v1/subjects/', {'institution': self.b.pk, 'name': 'Managed subject', 'code': 'MANAGED'}, format='json', HTTP_X_INSTITUTION_ID=str(self.b.pk))
        self.assertEqual(response.status_code, 201, response.data)
        listed = self.client.get('/api/v1/subjects/', HTTP_X_INSTITUTION_ID=str(self.b.pk))
        self.assertEqual(listed.status_code, 200)
        rows = listed.data['results'] if isinstance(listed.data, dict) else listed.data
        self.assertEqual([row['id'] for row in rows], [response.data['id']])
        mismatch = self.client.post('/api/v1/subjects/', {'institution': self.a.pk, 'name': 'Wrong workspace', 'code': 'WRONG'}, format='json', HTTP_X_INSTITUTION_ID=str(self.b.pk))
        self.assertEqual(mismatch.status_code, 400)
        self.assertEqual(Subject.objects.count(), 1)

    def test_unused_subject_can_be_deleted_with_an_audit_event(self):
        subject = Subject.objects.create(institution=self.a, name='Unused subject', code='UNUSED')
        response = self.client.delete(f'/api/v1/subjects/{subject.pk}/?institution={self.a.pk}')
        self.assertEqual(response.status_code, 204, response.data)
        self.assertFalse(Subject.objects.filter(pk=subject.pk).exists())
        event = AuditEvent.objects.get(resource_type='subjects.subject', resource_id=str(subject.pk))
        self.assertEqual(event.metadata, {'action': 'subject_deleted', 'code': 'UNUSED'})
        self.assertEqual(event.actor_id, self.user.pk)

    def test_subject_with_topic_or_question_history_cannot_be_deleted(self):
        subject = Subject.objects.create(institution=self.a, name='Used subject', code='USED')
        Topic.objects.create(institution=self.a, subject=subject, name='Topic')
        for dependency in ('topic', 'question'):
            if dependency == 'question':
                Question.objects.create(
                    institution=self.a, subject=subject, created_by=self.user,
                    question_type='multiple_choice', text='Saved question',
                )
            response = self.client.delete(f'/api/v1/subjects/{subject.pk}/?institution={self.a.pk}')
            self.assertEqual(response.status_code, 409, response.data)
            self.assertEqual(response.data['code'], 'subject_has_academic_history')
            self.assertIn('Deactivate', response.data['detail'])
            self.assertTrue(Subject.objects.filter(pk=subject.pk).exists())

    def test_subject_delete_is_tenant_scoped_and_requires_management_role(self):
        foreign = Subject.objects.create(institution=self.b, name='Foreign', code='FOREIGN')
        self.assertEqual(self.client.delete(f'/api/v1/subjects/{foreign.pk}/').status_code, 404)
        own = Subject.objects.create(institution=self.a, name='Owned', code='OWNED')
        InstitutionMembership.objects.filter(user=self.user).update(role='student')
        self.assertEqual(self.client.delete(f'/api/v1/subjects/{own.pk}/').status_code, 403)
