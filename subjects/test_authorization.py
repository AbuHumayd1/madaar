from datetime import date

from rest_framework.test import APITestCase

from accounts.models import User
from groups.models import Group
from institutions.academic_models import AcademicSession, TeachingAssignment
from institutions.models import Institution
from tenants.models import InstitutionMembership
from .models import Subject


class SubjectAuthorizationTests(APITestCase):
    def setUp(self):
        self.school = Institution.objects.create(name='Learning school')
        self.other = Institution.objects.create(name='Other learning school')
        self.teacher = User.objects.create_user('subject-teacher@example.test')
        self.admin = User.objects.create_user('subject-admin@example.test')
        self.membership = InstitutionMembership.objects.create(user=self.teacher, institution=self.school, role='teacher')
        InstitutionMembership.objects.create(user=self.admin, institution=self.school, role='institution_admin')
        self.session = AcademicSession.objects.create(institution=self.school, name='2026',
            start_date=date(2026, 1, 1), end_date=date(2026, 12, 31), status='active')
        self.group = Group.objects.create(institution=self.school, name='Cohort', code='C')
        self.assigned = Subject.objects.create(institution=self.school, name='Assigned', code='A')
        self.unassigned = Subject.objects.create(institution=self.school, name='Unassigned', code='U')
        self.foreign = Subject.objects.create(institution=self.other, name='Foreign', code='F')
        self.assignment = TeachingAssignment.objects.create(institution=self.school, teacher=self.membership,
            subject=self.assigned, group=self.group, session=self.session)
        self.client.force_authenticate(self.teacher)
        self.client.credentials(HTTP_X_INSTITUTION_ID=str(self.school.pk))

    def rows(self):
        response = self.client.get('/api/v1/subjects/')
        self.assertEqual(response.status_code, 200, response.data)
        return response.data['results'] if isinstance(response.data, dict) else response.data

    def test_teacher_lists_and_retrieves_only_assigned_subjects(self):
        self.assertEqual([row['id'] for row in self.rows()], [self.assigned.pk])
        self.assertEqual(self.client.get(f'/api/v1/subjects/{self.assigned.pk}/').status_code, 200)
        for subject in (self.unassigned, self.foreign):
            self.assertEqual(self.client.get(f'/api/v1/subjects/{subject.pk}/').status_code, 404)
        filtered = self.client.get('/api/v1/subjects/', {'id': self.unassigned.pk})
        rows = filtered.data['results'] if isinstance(filtered.data, dict) else filtered.data
        self.assertNotIn(self.unassigned.pk, [row['id'] for row in rows])
        self.client.credentials(HTTP_X_INSTITUTION_ID=str(self.other.pk))
        self.assertEqual(self.client.get('/api/v1/subjects/').status_code, 404)

    def test_teacher_cannot_mutate_subjects(self):
        self.assertEqual(self.client.post('/api/v1/subjects/',
            {'institution': self.school.pk, 'name': 'New', 'code': 'N'}, format='json').status_code, 403)
        path = f'/api/v1/subjects/{self.assigned.pk}/'
        for fields in ({'name': 'Changed'}, {'is_active': False}, {'is_active': True}):
            self.assertEqual(self.client.patch(path, fields, format='json').status_code, 403)
        self.assertEqual(self.client.put(path, {'name': 'Changed', 'code': 'A'}, format='json').status_code, 403)
        self.assertEqual(self.client.delete(path).status_code, 403)
        self.assigned.refresh_from_db()
        self.assertEqual(self.assigned.name, 'Assigned')
        self.assertTrue(self.assigned.is_active)

    def test_admin_in_another_tenant_cannot_mutate_teacher_tenant(self):
        InstitutionMembership.objects.create(user=self.teacher, institution=self.other, role='institution_admin')
        self.assertEqual(self.client.patch(f'/api/v1/subjects/{self.assigned.pk}/',
            {'is_active': False}, format='json').status_code, 404)

    def test_picker_and_relation_fields_use_same_subject_scope(self):
        response = self.client.get('/api/v1/assessments/form-options/')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual([row['id'] for row in response.data['subjects']], [self.assigned.pk])
        self.assertEqual(self.client.get('/api/v1/assessments/question-options/',
            {'subject': self.unassigned.pk}).status_code, 404)
        from questions.serializers import TopicSerializer
        from assessments.serializers import AssessmentSerializer
        from types import SimpleNamespace
        context = {'request': SimpleNamespace(user=self.teacher), 'institution': self.school}
        for serializer in (TopicSerializer(context=context), AssessmentSerializer(context=context)):
            self.assertEqual(list(serializer.fields['subject'].queryset.values_list('pk', flat=True)), [self.assigned.pk])

    def test_inactive_or_closed_assignment_does_not_grant_subject_access(self):
        self.assignment.is_active = False
        self.assignment.save()
        self.assertEqual(self.rows(), [])
        self.assignment.is_active = True
        self.assignment.save()
        self.session.status = 'closed'
        self.session.save()
        self.assertEqual(self.rows(), [])

    def test_membership_revocation_removes_subject_and_picker_access(self):
        self.membership.is_active = False
        self.membership.save()
        self.assertEqual(self.client.get('/api/v1/subjects/').status_code, 403)
        self.assertIn(self.client.get('/api/v1/assessments/form-options/').status_code, (403, 404))

    def test_administrator_keeps_management_and_tenant_isolation(self):
        self.client.force_authenticate(self.admin)
        self.assertCountEqual([row['id'] for row in self.rows()], [self.assigned.pk, self.unassigned.pk])
        created = self.client.post('/api/v1/subjects/',
            {'institution': self.school.pk, 'name': 'New', 'code': 'N'}, format='json')
        self.assertEqual(created.status_code, 201, created.data)
        path = f"/api/v1/subjects/{created.data['id']}/"
        for fields in ({'name': 'Renamed'}, {'is_active': False}, {'is_active': True}):
            self.assertEqual(self.client.patch(path, fields, format='json').status_code, 200)
        self.assertEqual(self.client.delete(path).status_code, 204)
        self.assertEqual(self.client.delete(f'/api/v1/subjects/{self.foreign.pk}/').status_code, 404)

    def test_global_platform_authority_is_not_restricted_by_local_teacher_role(self):
        from institutions.teaching_access import is_institution_administrator, is_institution_teacher
        from tenants.querysets import can_manage_institution

        InstitutionMembership.objects.create(user=self.teacher, institution=self.other, role='platform_admin')
        self.assignment.is_active = False
        self.assignment.save()
        self.assertTrue(can_manage_institution(self.teacher, self.school.pk, {'institution_admin'}))
        self.assertTrue(is_institution_administrator(self.teacher, self.school))
        self.assertFalse(is_institution_teacher(self.teacher, self.school))
        self.assertCountEqual([row['id'] for row in self.rows()], [self.assigned.pk, self.unassigned.pk])
        options = self.client.get('/api/v1/assessments/form-options/')
        self.assertEqual(options.status_code, 200, options.data)
        self.assertCountEqual([row['id'] for row in options.data['subjects']], [self.assigned.pk, self.unassigned.pk])
        # Revoking global authority restores local teacher restrictions.
        InstitutionMembership.objects.filter(user=self.teacher, institution=self.other).update(is_active=False)
        self.assertTrue(is_institution_teacher(self.teacher, self.school))
        self.assertEqual(self.rows(), [])

    def test_administrator_membership_in_another_tenant_is_not_global_authority(self):
        InstitutionMembership.objects.create(user=self.teacher, institution=self.other, role='institution_admin')
        self.assertEqual([row['id'] for row in self.rows()], [self.assigned.pk])
