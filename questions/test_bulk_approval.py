"""Bulk approval uses isolated fixtures, existing model guards and transactional audit."""
from unittest.mock import patch

from django.core.exceptions import ValidationError as ModelValidationError
from rest_framework.exceptions import ValidationError
from rest_framework.test import APITestCase

from accounts.models import User
from assessments.eligibility import eligible_subject_questions
from audit.models import AuditEvent
from institutions.models import Institution
from subjects.models import Subject
from tenants.models import InstitutionMembership
from .models import Question, QuestionOption
from .revisions import create_question_revision
from . import workflow


class BulkApprovalTests(APITestCase):
    def setUp(self):
        self.school = Institution.objects.create(name='Bulk school')
        self.other = Institution.objects.create(name='Other bulk school')
        self.subject = Subject.objects.create(institution=self.school, name='Subject', code='BULK')
        self.other_subject = Subject.objects.create(institution=self.other, name='Subject', code='BULK')
        self.admin = self.actor('bulk-admin@example.test', 'institution_admin', self.school)
        self.teacher = self.actor('bulk-teacher@example.test', 'teacher', self.school)
        self.examiner = self.actor('bulk-examiner@example.test', 'examiner', self.school)
        self.client.force_authenticate(self.admin)

    def actor(self, email, role, school):
        actor = User.objects.create_user(email)
        InstitutionMembership.objects.create(user=actor, institution=school, role=role)
        return actor

    def question(self, state='draft', valid=True, other=False):
        school, subject = (self.other, self.other_subject) if other else (self.school, self.subject)
        actor = self.actor('foreign-bulk@example.test', 'institution_admin', school) if other else self.admin
        q = Question.objects.create(institution=school, subject=subject, created_by=actor,
            text='Objective question', question_type='multiple_choice')
        if valid:
            QuestionOption.objects.bulk_create([
                QuestionOption(question=q, text='Correct', is_correct=True, order=1),
                QuestionOption(question=q, text='Incorrect', order=2)])
        if state != 'draft':
            q = workflow.transition_question(q, actor=actor, allowed_from={'draft'}, to_status='review')
        if state in {'approved', 'archived'}:
            q = workflow.transition_question(q, actor=actor, allowed_from={'review'}, to_status='approved', set_reviewer=True)
        if state == 'archived':
            q = workflow.transition_question(q, actor=actor, allowed_from={'approved'}, to_status='archived')
        return q

    def post(self, ids, school=None):
        return self.client.post('/api/v1/questions/bulk-approve/', {'question_ids': ids}, format='json',
            HTTP_X_INSTITUTION_ID=str((school or self.school).pk))

    def statuses(self, questions):
        for q in questions:
            q.refresh_from_db()
        return [q.status for q in questions]

    def test_admin_approves_multiple_drafts_through_review_with_audits(self):
        questions = [self.question(), self.question()]
        response = self.post([q.pk for q in questions])
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data, {'requested': 2, 'approved': 2, 'already_approved': 0, 'failed': 0})
        self.assertEqual(self.statuses(questions), ['approved', 'approved'])
        for q in questions:
            self.assertTrue(q.content_locked)
            self.assertEqual(q.reviewed_by_id, self.admin.pk)
            events = AuditEvent.objects.filter(resource_id=str(q.pk), event_type='question_workflow_changed').order_by('pk')
            self.assertEqual([e.metadata['status'] for e in events], ['review', 'approved'])
            self.assertTrue(all(e.actor_id == self.admin.pk and e.institution_id == self.school.pk for e in events))
            self.assertTrue(all(set(e.metadata) == {'status', 'revision_number'} for e in events))
        self.assertNotIn('options', response.data)

    def test_review_questions_approve_without_repeated_submission(self):
        questions = [self.question('review'), self.question('review')]
        before = AuditEvent.objects.count()
        self.assertEqual(self.post([q.pk for q in questions]).status_code, 200)
        self.assertEqual(AuditEvent.objects.count() - before, 2)
        self.assertEqual(self.statuses(questions), ['approved', 'approved'])

    def test_mixed_draft_review_and_approved_batch_is_idempotent(self):
        questions = [self.question(), self.question('review'), self.question('approved')]
        response = self.post([q.pk for q in questions])
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['approved'], 2)
        self.assertEqual(response.data['already_approved'], 1)
        before = AuditEvent.objects.count()
        again = self.post([q.pk for q in questions])
        self.assertEqual(again.data, {'requested': 3, 'approved': 0, 'already_approved': 3, 'failed': 0})
        self.assertEqual(AuditEvent.objects.count(), before)

    def test_teacher_cannot_bulk_approve(self):
        q = self.question()
        self.client.force_authenticate(self.teacher)
        self.assertEqual(self.post([q.pk]).status_code, 403)
        self.assertEqual(self.statuses([q]), ['draft'])

    def test_examiner_cannot_bulk_approve(self):
        q = self.question('review')
        self.client.force_authenticate(self.examiner)
        self.assertEqual(self.post([q.pk]).status_code, 403)
        self.assertEqual(self.statuses([q]), ['review'])

    def test_cross_tenant_batch_rejected_without_any_changes(self):
        own, foreign = self.question(), self.question(other=True)
        response = self.post([own.pk, foreign.pk])
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.statuses([own, foreign]), ['draft', 'draft'])
        self.assertEqual(AuditEvent.objects.count(), 0)
        self.assertIn(str(foreign.pk), str(response.data['unavailable_question_ids']))

    def test_selecting_an_unauthorized_institution_is_forbidden(self):
        foreign = self.question(other=True)
        self.assertEqual(self.post([foreign.pk], self.other).status_code, 403)

    def test_approval_in_another_membership_does_not_grant_selected_tenant_authority(self):
        InstitutionMembership.objects.create(user=self.teacher, institution=self.other, role='institution_admin')
        self.client.force_authenticate(self.teacher)
        self.assertEqual(self.post([self.question().pk]).status_code, 403)

    def test_platform_superuser_can_approve_selected_institution(self):
        actor = User.objects.create_superuser('bulk-platform@example.test', 'test-password')
        self.client.force_authenticate(actor)
        q = self.question()
        response = self.post([q.pk])
        self.assertEqual(response.status_code, 200, response.data)
        q.refresh_from_db()
        self.assertEqual(q.reviewed_by_id, actor.pk)
        self.assertEqual(AuditEvent.objects.latest('pk').metadata['management_context'], 'platform')

    def test_active_platform_membership_supported(self):
        actor = self.actor('bulk-platform-member@example.test', 'platform_admin', self.other)
        self.client.force_authenticate(actor)
        self.assertEqual(self.post([self.question().pk]).status_code, 200)

    def test_platform_requires_explicit_selected_institution(self):
        actor = User.objects.create_superuser('bulk-no-selection@example.test', 'test-password')
        self.client.force_authenticate(actor)
        response = self.client.post('/api/v1/questions/bulk-approve/', {'question_ids': [self.question().pk]}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_managed_client_member_cannot_prepare_questions(self):
        self.school.workspace_mode = Institution.WorkspaceMode.MANAGED_EXAM
        self.school.save(update_fields=['workspace_mode'])
        q = self.question()
        self.assertEqual(self.post([q.pk]).status_code, 403)
        actor = User.objects.create_superuser('bulk-managed-platform@example.test', 'test-password')
        self.client.force_authenticate(actor)
        self.assertEqual(self.post([q.pk]).status_code, 200)

    def test_invalid_question_prevalidated_before_any_transition(self):
        valid, invalid = self.question(), self.question(valid=False)
        with patch('questions.workflow.apply_transition', wraps=workflow.apply_transition) as transition:
            response = self.post([valid.pk, invalid.pk])
            transition.assert_not_called()
        self.assertEqual(response.status_code, 400)
        self.assertIn(str(invalid.pk), str(response.data['blocking_questions']))
        self.assertEqual(self.statuses([valid, invalid]), ['draft', 'draft'])
        self.assertEqual(AuditEvent.objects.count(), 0)

    def test_archived_question_blocks_entire_batch(self):
        valid, archived = self.question(), self.question('archived')
        before = AuditEvent.objects.count()
        self.assertEqual(self.post([valid.pk, archived.pk]).status_code, 400)
        self.assertEqual(self.statuses([valid, archived]), ['draft', 'archived'])
        self.assertEqual(AuditEvent.objects.count(), before)

    def test_late_transition_failure_rolls_back_questions_and_audits(self):
        questions = [self.question(), self.question()]
        original = workflow.apply_transition
        def fail_late(question, **kwargs):
            if question.pk == questions[1].pk and kwargs['to_status'] == 'approved':
                raise ValidationError('Late validation failure')
            return original(question, **kwargs)
        with patch('questions.workflow.apply_transition', side_effect=fail_late):
            response = self.post([q.pk for q in questions])
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.statuses(questions), ['draft', 'draft'])
        self.assertTrue(all(not q.content_locked for q in questions))
        self.assertEqual(AuditEvent.objects.count(), 0)

    def test_audit_failure_rolls_back_without_suppressing_error(self):
        q = self.question()
        with patch('questions.workflow.record_event', side_effect=RuntimeError('Audit unavailable')):
            with self.assertRaises(RuntimeError):
                self.post([q.pk])
        self.assertEqual(self.statuses([q]), ['draft'])
        self.assertEqual(AuditEvent.objects.count(), 0)

    def test_approved_revision_remains_immutable_and_picker_eligible(self):
        q = self.question()
        self.assertEqual(self.post([q.pk]).status_code, 200)
        q.refresh_from_db()
        self.assertTrue(eligible_subject_questions(self.school, self.subject).filter(pk=q.pk).exists())
        q.text = 'Forbidden rewrite'
        with self.assertRaises(ModelValidationError):
            q.save()

    def test_revision_approval_keeps_historical_root_locked_and_superseded(self):
        root = self.question('approved')
        revision = create_question_revision(root.pk, actor=self.admin, institution=self.school)
        response = self.post([root.pk, revision.pk])
        self.assertEqual(response.status_code, 200, response.data)
        root.refresh_from_db()
        revision.refresh_from_db()
        self.assertTrue(root.content_locked)
        self.assertFalse(root.available_for_new_assessments)
        self.assertEqual(root.text, revision.text)
        self.assertTrue(revision.content_locked)
        self.assertTrue(revision.available_for_new_assessments)

    def test_individual_submit_and_approve_still_work(self):
        q = self.question()
        for action, expected in [('submit-for-review', 'review'), ('approve', 'approved')]:
            response = self.client.post(f'/api/v1/questions/{q.pk}/{action}/', {}, format='json', HTTP_X_INSTITUTION_ID=str(self.school.pk))
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(response.data['status'], expected)

    def test_individual_approve_does_not_skip_review(self):
        q = self.question()
        response = self.client.post(f'/api/v1/questions/{q.pk}/approve/', {}, format='json', HTTP_X_INSTITUTION_ID=str(self.school.pk))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.statuses([q]), ['draft'])

    def test_empty_and_malformed_ids_rejected(self):
        for ids in ([], None, '1', [True], [0], [-1], [1.5], ['1'], [{}], [9223372036854775808]):
            with self.subTest(ids=ids):
                self.assertEqual(self.post(ids).status_code, 400)

    def test_unknown_request_fields_rejected(self):
        response = self.client.post('/api/v1/questions/bulk-approve/', {'question_ids': [self.question().pk], 'status': 'approved'}, format='json', HTTP_X_INSTITUTION_ID=str(self.school.pk))
        self.assertEqual(response.status_code, 400)

    def test_duplicate_ids_processed_once(self):
        q = self.question()
        response = self.post([q.pk, q.pk])
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['requested'], 1)
        self.assertEqual(AuditEvent.objects.count(), 2)

    def test_nonexistent_ids_reject_without_partial_approval(self):
        q = self.question()
        self.assertEqual(self.post([q.pk, 9223372036854775807]).status_code, 400)
        self.assertEqual(self.statuses([q]), ['draft'])
        self.assertEqual(AuditEvent.objects.count(), 0)

    def test_batch_limit_is_explicit(self):
        self.assertEqual(self.post(list(range(1, 2002))).status_code, 400)

    def test_direct_service_call_cannot_bypass_tenant_permissions(self):
        from rest_framework.exceptions import PermissionDenied
        with self.assertRaises(PermissionDenied):
            workflow.bulk_approve_questions(question_ids=[self.question().pk], institution=self.school, actor=self.teacher)

    def test_multiple_manageable_institutions_require_explicit_selection(self):
        InstitutionMembership.objects.create(user=self.admin, institution=self.other, role='institution_admin')
        q = self.question()
        response = self.client.post('/api/v1/questions/bulk-approve/', {'question_ids': [q.pk]}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.statuses([q]), ['draft'])
        self.assertEqual(AuditEvent.objects.count(), 0)
        self.assertEqual(self.post([q.pk]).status_code, 200)

    def test_inactive_membership_cannot_approve(self):
        q = self.question()
        membership = self.admin.institution_memberships.get(institution=self.school)
        membership.is_active = False
        membership.save(update_fields=['is_active'])
        self.assertEqual(self.post([q.pk]).status_code, 403)
        self.assertEqual(self.statuses([q]), ['draft'])
        self.assertEqual(AuditEvent.objects.count(), 0)

    def test_django_staff_flag_does_not_grant_final_approval(self):
        q = self.question()
        self.teacher.is_staff = True
        self.teacher.save(update_fields=['is_staff'])
        self.client.force_authenticate(self.teacher)
        self.assertEqual(self.post([q.pk]).status_code, 403)
        self.assertEqual(self.statuses([q]), ['draft'])

    def test_inactive_institution_cannot_be_approved_by_platform_admin(self):
        q = self.question()
        self.school.is_active = False
        self.school.save(update_fields=['is_active'])
        actor = User.objects.create_superuser('bulk-inactive-platform@example.test', 'test-password')
        self.client.force_authenticate(actor)
        self.assertEqual(self.post([q.pk]).status_code, 400)
        self.assertEqual(self.statuses([q]), ['draft'])
        self.assertEqual(AuditEvent.objects.count(), 0)
