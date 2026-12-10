from datetime import date

from django.core.exceptions import ValidationError
from rest_framework.test import APITestCase

from accounts.models import User
from audit.models import AuditEvent
from groups.models import Group
from institutions.academic_models import AcademicPeriod, AcademicSession, TeachingAssignment
from institutions.models import Institution
from questions.models import Topic
from subjects.models import Subject
from tenants.models import InstitutionMembership
from .models import CurriculumVersion, CurriculumObjective, CurriculumAllocation


class CurriculumAPITests(APITestCase):
    root = '/api/v1/teaching-learning/'

    def setUp(self):
        # Explicit test-only grant; no production plan allocation is changed.
        self.school = Institution.objects.create(name='Curriculum school', plan='growth',
            access_state='active', capability_grants={'curriculum': True})
        self.other = Institution.objects.create(name='Other curriculum school', plan='growth',
            access_state='active', capability_grants={'curriculum': True})
        self.admin = User.objects.create_user('curriculum-admin@example.test')
        self.teacher = User.objects.create_user('curriculum-teacher@example.test')
        self.examiner = User.objects.create_user('curriculum-examiner@example.test')
        self.student = User.objects.create_user('curriculum-student@example.test')
        InstitutionMembership.objects.create(user=self.admin, institution=self.school, role='institution_admin')
        self.membership = InstitutionMembership.objects.create(user=self.teacher, institution=self.school, role='teacher')
        InstitutionMembership.objects.create(user=self.examiner, institution=self.school, role='examiner')
        InstitutionMembership.objects.create(user=self.student, institution=self.school, role='student')
        self.session = AcademicSession.objects.create(institution=self.school, name='2026',
            start_date=date(2026, 1, 1), end_date=date(2026, 12, 31), status='active')
        self.period = AcademicPeriod.objects.create(institution=self.school, session=self.session,
            name='Term', start_date=date(2026, 1, 1), end_date=date(2026, 6, 30))
        self.group = Group.objects.create(institution=self.school, name='Class', code='C')
        self.other_group = Group.objects.create(institution=self.school, name='Other class', code='O')
        self.subject = Subject.objects.create(institution=self.school, name='Science', code='SCI')
        self.foreign_subject = Subject.objects.create(institution=self.other, name='Foreign', code='F')
        self.topic = Topic.objects.create(institution=self.school, subject=self.subject, name='Plants')
        self.assignment = TeachingAssignment.objects.create(institution=self.school, teacher=self.membership,
            session=self.session, group=self.group, subject=self.subject)
        self.select(self.admin)

    def select(self, actor):
        self.client.force_authenticate(actor)
        self.client.credentials(HTTP_X_INSTITUTION_ID=str(self.school.pk))

    def payload(self):
        return {'title': 'Science curriculum', 'subject': self.subject.pk, 'objectives': [
            {'code': 'SCI-1', 'title': 'Describe plants', 'description': 'Identify plant parts.',
             'topic': self.topic.pk, 'position': 1}]}

    def create(self):
        response = self.client.post(self.root + 'curriculum/', self.payload(), format='json')
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    def publish(self):
        row = self.create()
        response = self.client.post(self.root + f"curriculum/{row['id']}/publish/", {}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def link(self, curriculum, **overrides):
        data = {'curriculum': curriculum['id'], 'session': self.session.pk, 'group': self.group.pk}
        data.update(overrides)
        return self.client.post(self.root + 'class-curriculum/', data, format='json')

    def test_publication_revision_and_edit_preserve_history(self):
        published = self.publish()
        self.assertEqual(published['status'], 'published')
        self.assertEqual(published['objectives'][0]['topic_name'], 'Plants')
        path = self.root + f"curriculum/{published['id']}/"
        self.assertEqual(self.client.put(path, self.payload(), format='json').status_code, 400)
        revised = self.client.post(path + 'revise/', {}, format='json')
        self.assertEqual(revised.status_code, 201, revised.data)
        self.assertEqual(revised.data['family'], published['family'])
        self.assertEqual(revised.data['revision'], 2)
        changed = self.payload()
        changed['objectives'][0]['title'] = 'Explain plant growth'
        edit = self.client.put(self.root + f"curriculum/{revised.data['id']}/", changed, format='json')
        self.assertEqual(edit.status_code, 200, edit.data)
        self.assertEqual(edit.data['objectives'][0]['title'], 'Explain plant growth')
        self.assertEqual(self.client.get(path).data['objectives'][0]['title'], 'Describe plants')
        self.topic.name = 'Renamed topic'
        self.topic.save()
        self.assertEqual(self.client.get(path).data['objectives'][0]['topic_name'], 'Plants')
        self.assertTrue(AuditEvent.objects.filter(metadata__action='curriculum_published').exists())
        self.assertNotIn('Identify plant parts.', str(list(AuditEvent.objects.values_list('metadata', flat=True))))

    def test_teacher_visibility_requires_publication_allocation_and_exact_assignment(self):
        published = self.publish()
        draft = self.create()
        self.select(self.teacher)
        self.assertEqual(self.client.get(self.root + f"curriculum/{published['id']}/").status_code, 404)
        self.select(self.admin)
        allocated = self.link(published)
        self.assertEqual(allocated.status_code, 201, allocated.data)
        other = self.link(published, group=self.other_group.pk)
        self.assertEqual(other.status_code, 201, other.data)
        self.select(self.teacher)
        visible = self.client.get(self.root + 'curriculum/')
        self.assertEqual(visible.status_code, 200, visible.data)
        self.assertEqual([row['id'] for row in visible.data['results']], [published['id']])
        links = self.client.get(self.root + 'class-curriculum/')
        self.assertEqual([row['id'] for row in links.data['results']], [allocated.data['id']])
        self.assertEqual(self.client.get(self.root + f"curriculum/{draft['id']}/").status_code, 404)
        self.assignment.is_active = False
        self.assignment.save()
        self.assertEqual(self.client.get(self.root + f"curriculum/{published['id']}/").status_code, 404)

    def test_closed_session_is_hidden_from_teachers_but_preserved_for_admin(self):
        published = self.publish()
        self.assertEqual(self.link(published).status_code, 201)
        self.session.status = 'closed'
        self.session.save()
        self.select(self.teacher)
        self.assertEqual(self.client.get(self.root + 'curriculum/').data['results'], [])
        self.select(self.admin)
        self.assertEqual(self.client.get(self.root + f"curriculum/{published['id']}/").status_code, 200)

    def test_roles_cannot_grant_themselves_authoring_or_entitlements(self):
        for actor in (self.teacher, self.examiner, self.student):
            self.select(actor)
            self.assertIn(self.client.post(self.root + 'curriculum/', self.payload(), format='json').status_code, (403, 404))
        for actor in (self.examiner, self.student):
            self.select(actor)
            self.assertIn(self.client.get(self.root + 'curriculum/').status_code, (403, 404))
        self.select(self.admin)
        self.school.capability_grants = {}
        self.school.save(update_fields=['capability_grants'])
        response = self.client.get(self.root + 'curriculum/')
        self.assertEqual(response.status_code, 403, response.data)
        self.assertEqual(str(response.data['code']), 'institution_access_denied')

    def test_foreign_ids_and_client_workflow_fields_are_rejected(self):
        fields = self.payload()
        fields['subject'] = self.foreign_subject.pk
        response = self.client.post(self.root + 'curriculum/', fields, format='json')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('subject', response.data)
        for field, value in (('institution', self.other.pk), ('status', 'published'), ('revision', 9)):
            fields = self.payload()
            fields[field] = value
            response = self.client.post(self.root + 'curriculum/', fields, format='json')
            self.assertEqual(response.status_code, 400, response.data)
            self.assertIn(field, response.data)
        self.client.credentials(HTTP_X_INSTITUTION_ID=str(self.other.pk))
        self.assertEqual(self.client.get(self.root + 'curriculum/').status_code, 404)

    def test_invalid_objectives_roll_back_entire_creation(self):
        wrong_topic = Topic.objects.create(institution=self.other, subject=self.foreign_subject, name='Foreign')
        fields = self.payload()
        fields['objectives'][0]['topic'] = wrong_topic.pk
        response = self.client.post(self.root + 'curriculum/', fields, format='json')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('objectives', response.data)
        fields = self.payload()
        fields['objectives'].append(dict(fields['objectives'][0], position=2))
        response = self.client.post(self.root + 'curriculum/', fields, format='json')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(CurriculumVersion.objects.exists())
        self.assertFalse(CurriculumObjective.objects.exists())

    def test_published_records_reject_direct_and_bulk_writes(self):
        row = self.publish()
        version = CurriculumVersion.objects.get(pk=row['id'])
        objective = version.objectives.first()
        version.title = 'Tampered'
        with self.assertRaises(ValidationError):
            version.save()
        with self.assertRaises(ValidationError):
            objective.save()
        with self.assertRaises(ValidationError):
            objective.delete()
        with self.assertRaises(ValidationError):
            CurriculumObjective.objects.filter(pk=objective.pk).update(title='Tampered')
        with self.assertRaises(ValidationError):
            CurriculumVersion.objects.filter(pk=version.pk).delete()

    def test_draft_and_duplicate_links_are_rejected(self):
        draft = self.create()
        response = self.link(draft)
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('curriculum', response.data)
        published = self.publish()
        self.assertEqual(self.link(published).status_code, 201)
        self.assertEqual(self.link(published).status_code, 400)
        self.assertEqual(CurriculumAllocation.objects.count(), 1)

    def test_multiple_institutions_require_selection_and_cannot_leak_records(self):
        row = self.publish()
        InstitutionMembership.objects.create(user=self.admin, institution=self.other, role='institution_admin')
        self.client.credentials()
        self.assertEqual(self.client.get(self.root + 'curriculum/').status_code, 400)
        self.client.credentials(HTTP_X_INSTITUTION_ID=str(self.other.pk))
        self.assertEqual(self.client.get(self.root + f"curriculum/{row['id']}/").status_code, 404)
        self.assertEqual(self.client.get(self.root + 'curriculum/').data['results'], [])
        response = self.link(row)
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('curriculum', response.data)

    def test_same_tenant_wrong_subject_topic_and_wrong_session_period_are_rejected(self):
        other_subject = Subject.objects.create(institution=self.school, name='Arabic', code='ARA')
        topic = Topic.objects.create(institution=self.school, subject=other_subject, name='Letters')
        fields = self.payload()
        fields['objectives'][0]['topic'] = topic.pk
        response = self.client.post(self.root + 'curriculum/', fields, format='json')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('topic', response.data)
        published = self.publish()
        session = AcademicSession.objects.create(institution=self.school, name='2027',
            start_date=date(2027, 1, 1), end_date=date(2027, 12, 31))
        response = self.link(published, session=session.pk, period=self.period.pk)
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('period', response.data)

    def test_period_assignment_does_not_grant_whole_session_curriculum(self):
        self.assignment.is_active = False
        self.assignment.save()
        TeachingAssignment.objects.create(institution=self.school, teacher=self.membership,
            session=self.session, group=self.group, subject=self.subject, period=self.period)
        whole = self.publish()
        period = self.publish()
        self.assertEqual(self.link(whole).status_code, 201)
        self.assertEqual(self.link(period, period=self.period.pk).status_code, 201)
        self.select(self.teacher)
        rows = self.client.get(self.root + 'curriculum/').data['results']
        self.assertEqual([row['id'] for row in rows], [period['id']])
