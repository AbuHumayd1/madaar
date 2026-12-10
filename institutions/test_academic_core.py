from datetime import date
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from rest_framework.test import APITestCase
from accounts.models import User
from audit.models import AuditEvent
from candidates.models import Candidate
from groups.models import Group
from subjects.models import Subject
from tenants.models import InstitutionMembership
from .models import Institution, AcademicSession, AcademicPeriod, Enrolment, TeachingAssignment


class AcademicCoreTests(APITestCase):
    base = '/api/v1/institution-core/'

    def setUp(self):
        self.a = Institution.objects.create(name='Institution A')
        self.b = Institution.objects.create(name='Institution B')
        self.admin = User.objects.create_user('admin@school.test')
        self.teacher_user = User.objects.create_user('teacher@school.test')
        self.outsider = User.objects.create_user('outsider@school.test')
        self.admin_membership = InstitutionMembership.objects.create(institution=self.a, user=self.admin, role='institution_admin')
        self.teacher = InstitutionMembership.objects.create(institution=self.a, user=self.teacher_user, role='teacher')
        InstitutionMembership.objects.create(institution=self.b, user=self.outsider, role='institution_admin')
        self.session = AcademicSession.objects.create(institution=self.a, name='2026/2027', start_date=date(2026, 9, 1), end_date=date(2027, 7, 31))
        self.other = AcademicSession.objects.create(institution=self.b, name='2026/2027', start_date=date(2026, 9, 1), end_date=date(2027, 7, 31))
        self.group = Group.objects.create(institution=self.a, name='Arabic Cohort A', code='ARA')
        self.foreign_group = Group.objects.create(institution=self.b, name='Foreign', code='FOREIGN')
        self.subject = Subject.objects.create(institution=self.a, name='Chemistry', code='CHEM')
        self.candidate = Candidate.objects.create(institution=self.a, candidate_id='L001', first_name='Learner', last_name='One')
        self.client.force_authenticate(self.admin)

    def post(self, path, body=None):
        return self.client.post(self.base + path, body or {}, format='json', HTTP_X_INSTITUTION_ID=str(self.a.pk))

    def test_collections_and_objects_are_tenant_isolated(self):
        response = self.client.get(self.base + 'sessions/', HTTP_X_INSTITUTION_ID=str(self.a.pk))
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row['id'] for row in response.data], [self.session.pk])
        self.assertEqual(self.client.get(self.base + f'sessions/{self.other.pk}/').status_code, 404)
        self.assertEqual(self.client.get(self.base + 'sessions/', HTTP_X_INSTITUTION_ID=str(self.b.pk)).status_code, 404)

    def test_multiple_memberships_require_context(self):
        InstitutionMembership.objects.create(institution=self.b, user=self.admin, role='institution_admin')
        self.assertEqual(self.client.get(self.base + 'sessions/').status_code, 400)
        self.assertEqual(self.client.get(self.base + 'staff/').status_code, 400)
        self.assertEqual(self.client.get(self.base + 'setup/').status_code, 400)

    def test_teacher_read_permissions_never_grant_admin_mutations(self):
        self.client.force_authenticate(self.teacher_user)
        self.assertEqual(self.client.get(self.base + 'sessions/').status_code, 200)
        for endpoint in ('sessions/', 'periods/', 'classes/', 'assignments/', 'enrolments/', 'staff/'):
            self.assertIn(self.post(endpoint, {}).status_code, (403, 404), endpoint)
        self.assertEqual(self.client.get(self.base + 'setup/options_data/').status_code, 403)
        self.assertEqual(self.client.get('/api/v1/groups/').status_code, 200)
        self.assertEqual(self.client.patch(f'/api/v1/groups/{self.group.pk}/', {'name': 'Bypass'}, format='json').status_code, 403)
        self.assertEqual(self.client.post('/api/v1/groups/', {'institution': self.a.pk, 'name': 'Bypass', 'code': 'X'}, format='json').status_code, 403)

    def test_inactive_membership_and_institution_deny_collections(self):
        self.admin_membership.is_active = False
        self.admin_membership.save()
        self.assertEqual(self.client.get(self.base + 'sessions/').status_code, 403)
        self.admin_membership.is_active = True
        self.admin_membership.save()
        self.a.is_active = False
        self.a.save()
        self.assertEqual(self.client.get(self.base + 'sessions/').status_code, 403)

    def test_django_staff_flag_is_not_institution_admin(self):
        self.outsider.is_staff = True
        self.outsider.save()
        self.client.force_authenticate(self.outsider)
        self.assertEqual(self.client.get(self.base + 'classes/', HTTP_X_INSTITUTION_ID=str(self.a.pk)).status_code, 404)

    def test_dates_names_and_current_designation_are_validated(self):
        self.assertEqual(self.post('sessions/', {'name': 'Bad', 'start_date': '2027-01-01', 'end_date': '2026-01-01'}).status_code, 400)
        self.assertEqual(self.post('sessions/', {'name': self.session.name, 'start_date': '2026-09-01', 'end_date': '2027-07-31'}).status_code, 400)
        self.assertEqual(self.post('sessions/', {'institution': self.b.pk, 'name': 'Injected'}).status_code, 400)
        self.assertEqual(self.post('sessions/', {'is_current': True, 'name': 'Injected'}).status_code, 400)

    def test_current_session_and_period_switch_is_deterministic(self):
        period = AcademicPeriod.objects.create(institution=self.a, session=self.session, name='Semester 1', position=1, start_date=date(2026, 9, 1), end_date=date(2026, 12, 31))
        self.assertEqual(self.post(f'periods/{period.pk}/set-current/').status_code, 400)
        self.assertEqual(self.post(f'sessions/{self.session.pk}/set-current/').status_code, 200)
        self.assertEqual(self.post(f'periods/{period.pk}/set-current/').status_code, 200)
        next_session = AcademicSession.objects.create(institution=self.a, name='Next', start_date=date(2027, 9, 1), end_date=date(2028, 7, 31))
        self.assertEqual(self.post(f'sessions/{next_session.pk}/set-current/').status_code, 200)
        self.assertEqual(AcademicSession.objects.filter(current_for=self.a).get(), next_session)
        period.refresh_from_db()
        self.assertIsNone(period.current_for_id)
        self.session.refresh_from_db()
        self.assertIsNone(self.session.current_for_id)
        self.assertEqual(AuditEvent.objects.filter(event_type='institution_core_changed').count(), 3)

    def test_database_current_pointer_is_unique(self):
        self.session.status = 'active'
        self.session.current_for = self.a
        self.session.save()
        next_session = AcademicSession.objects.create(institution=self.a, name='Next', start_date=date(2027, 9, 1), end_date=date(2028, 7, 31))
        with self.assertRaises(IntegrityError), transaction.atomic():
            AcademicSession.objects.filter(pk=next_session.pk).update(current_for=self.a)

    def test_closed_session_cannot_be_selected(self):
        self.session.status = 'closed'
        self.session.save()
        self.assertEqual(self.post(f'sessions/{self.session.pk}/set-current/').status_code, 400)

    def test_period_rejects_cross_tenant_dates_overlap_and_order_duplicates(self):
        data = {'session': self.session.pk, 'name': 'First', 'position': 1, 'start_date': '2026-09-01', 'end_date': '2026-12-31'}
        self.assertEqual(self.post('periods/', {**data, 'session': self.other.pk}).status_code, 400)
        self.assertEqual(self.post('periods/', {**data, 'end_date': '2028-01-01'}).status_code, 400)
        self.assertEqual(self.post('periods/', data).status_code, 201)
        self.assertEqual(self.post('periods/', {**data, 'name': 'Duplicate order', 'start_date': '2027-01-01', 'end_date': '2027-04-01'}).status_code, 400)
        self.assertEqual(self.post('periods/', {**data, 'name': 'Overlap', 'position': 2}).status_code, 400)
        response = self.client.patch(self.base + f'sessions/{self.session.pk}/', {'start_date': '2026-10-01'}, format='json')
        self.assertEqual(response.status_code, 400)

    def enrolment_data(self):
        return {'candidate': self.candidate.pk, 'group': self.group.pk, 'session': self.session.pk, 'start_date': '2026-09-01', 'status': 'active'}

    def test_history_is_preserved_on_transfer_and_cannot_be_reassigned(self):
        response = self.post('enrolments/', self.enrolment_data())
        self.assertEqual(response.status_code, 201, response.data)
        pk = response.data['id']
        self.assertEqual(self.client.patch(self.base + f'enrolments/{pk}/', {'group': self.foreign_group.pk}, format='json').status_code, 400)
        new_group = Group.objects.create(institution=self.a, name='Arabic Cohort B', code='ARB')
        self.assertEqual(self.client.patch(self.base + f'enrolments/{pk}/', {'group': new_group.pk}, format='json').status_code, 400)
        self.assertEqual(self.client.patch(self.base + f'enrolments/{pk}/', {'status': 'transferred', 'end_date': '2026-12-31'}, format='json').status_code, 200)
        self.assertEqual(self.post('enrolments/', {**self.enrolment_data(), 'group': new_group.pk, 'start_date': '2027-01-01'}).status_code, 201)
        self.assertEqual(Enrolment.objects.filter(candidate=self.candidate).count(), 2)
        self.assertEqual(self.client.patch(self.base + f'enrolments/{pk}/', {'status': 'active'}, format='json').status_code, 400)
        with self.assertRaises(ProtectedError):
            self.candidate.delete()
        self.assertEqual(self.client.delete(self.base + f'enrolments/{pk}/').status_code, 405)
        self.assertEqual(self.client.delete(f'/api/v1/groups/{self.group.pk}/').status_code, 409)
        self.assertTrue(Group.objects.filter(pk=self.group.pk).exists())
        self.assertEqual(Enrolment.objects.filter(candidate=self.candidate).count(), 2)

    def test_enrolment_rejects_overlap_wrong_period_and_cross_institution(self):
        self.assertEqual(self.post('enrolments/', {**self.enrolment_data(), 'group': self.foreign_group.pk}).status_code, 400)
        next_session = AcademicSession.objects.create(institution=self.a, name='Next', start_date=date(2027, 9, 1), end_date=date(2028, 7, 31))
        wrong_period = AcademicPeriod.objects.create(institution=self.a, session=next_session, name='Semester', start_date=date(2027, 9, 1), end_date=date(2027, 12, 31))
        self.assertEqual(self.post('enrolments/', {**self.enrolment_data(), 'period': wrong_period.pk}).status_code, 400)
        self.assertEqual(self.post('enrolments/', self.enrolment_data()).status_code, 201)
        self.assertEqual(self.post('enrolments/', {**self.enrolment_data(), 'start_date': '2026-10-01'}).status_code, 400)

    def test_new_session_placement_preserves_previous_year(self):
        first = self.post('enrolments/', {**self.enrolment_data(), 'end_date': '2027-07-31', 'status': 'completed'})
        self.assertEqual(first.status_code, 201, first.data)
        next_session = AcademicSession.objects.create(institution=self.a, name='Next', start_date=date(2027, 9, 1), end_date=date(2028, 7, 31))
        second = self.post('enrolments/', {**self.enrolment_data(), 'session': next_session.pk, 'start_date': '2027-09-01'})
        self.assertEqual(second.status_code, 201, second.data)
        previous = Enrolment.objects.get(pk=first.data['id'])
        self.assertEqual(previous.session, self.session)
        self.assertEqual(previous.status, 'completed')
        self.assertEqual(Enrolment.objects.filter(candidate=self.candidate).count(), 2)

    def test_teaching_assignments_validate_scope_teacher_and_duplicates(self):
        data = {'teacher': self.teacher.pk, 'subject': self.subject.pk, 'group': self.group.pk, 'session': self.session.pk}
        self.assertEqual(self.post('assignments/', {**data, 'group': self.foreign_group.pk}).status_code, 400)
        foreign_subject = Subject.objects.create(institution=self.b, name='Other subject', code='OTHER')
        for key, value in [('subject', foreign_subject.pk), ('session', self.other.pk), ('teacher', InstitutionMembership.objects.get(user=self.outsider).pk)]:
            self.assertEqual(self.post('assignments/', {**data, key: value}).status_code, 400, key)
        self.assertEqual(self.post('assignments/', {**data, 'teacher': self.admin_membership.pk}).status_code, 400)
        result = self.post('assignments/', data)
        self.assertEqual(result.status_code, 201, result.data)
        self.assertEqual(self.post('assignments/', data).status_code, 400)
        self.assertEqual(self.client.patch(self.base + f"assignments/{result.data['id']}/", {'is_active': False}, format='json').status_code, 200)
        self.teacher.is_active = False
        self.teacher.save()
        with self.assertRaises(ValidationError):
            TeachingAssignment.objects.create(institution=self.a, teacher=self.teacher, subject=self.subject, group=self.group, session=self.session)

    def test_staff_uses_existing_accounts_with_no_privilege_escalation(self):
        account = User.objects.create_user('new-teacher@school.test')
        data = {'email': account.email, 'role': 'teacher', 'job_title': 'Head of Department', 'department': 'Science'}
        result = self.post('staff/', data)
        self.assertEqual(result.status_code, 201, result.data)
        membership = InstitutionMembership.objects.get(pk=result.data['id'])
        self.assertEqual(membership.user, account)
        self.assertEqual(membership.role, 'teacher')
        self.assertEqual(self.client.patch(self.base + f'staff/{membership.pk}/', {'role': 'institution_admin'}, format='json').status_code, 400)
        self.assertEqual(self.post('staff/', {**data, 'email': 'unknown@school.test'}).status_code, 400)
        self.assertEqual(self.post('staff/', {**data, 'role': 'platform_admin'}).status_code, 400)
        self.assertFalse(account.is_staff)

    def test_setup_counts_and_options_are_scoped(self):
        Candidate.objects.create(institution=self.b, candidate_id='B', first_name='Hidden', last_name='Learner')
        response = self.client.get(self.base + 'setup/options_data/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row['id'] for row in response.data['candidates']], [self.candidate.pk])
        response = self.client.get(self.base + 'setup/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['institution'], self.a.pk)
        self.assertFalse(response.data['checks']['sessions'])
        self.assertFalse(response.data['checks']['assignments'])

    def test_managed_workspace_blocks_core_management(self):
        self.a.workspace_mode = 'managed_exam'
        self.a.save()
        self.assertEqual(self.client.get(self.base + 'sessions/').status_code, 403)
