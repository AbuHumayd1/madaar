"""Exercise generic approval through the real assessment picker and attachment APIs."""
from io import StringIO
import json

from django.core.exceptions import ValidationError
from django.core.management import call_command
from rest_framework.test import APITestCase

from accounts.models import User
from audit.models import AuditEvent
from institutions.models import Institution
from questions.models import Question, QuestionOption
from questions.revisions import create_question_revision
from subjects.models import Subject
from tenants.models import InstitutionMembership
from .models import Assessment, AssessmentQuestion


class QuestionApprovalPickerTests(APITestCase):
    def setUp(self):
        self.institution = Institution.objects.create(name='New picker institution')
        self.admin = User.objects.create_user('picker-admin@example.test')
        InstitutionMembership.objects.create(user=self.admin, institution=self.institution, role='institution_admin')
        self.subject = Subject.objects.create(institution=self.institution, name='Shared subject name', code='SUBJECT')
        # Equal display names must never substitute for exact subject IDs.
        self.other_subject = Subject.objects.create(institution=self.institution, name='Other subject', code='OTHER')
        # Reproduce a pre-fix legacy duplicate without bypassing production guards.
        from django.db import connection
        with connection.cursor() as cursor:
            cursor.execute('UPDATE subjects_subject SET name = %s WHERE id = %s', [self.subject.name, self.other_subject.pk])
        self.other_subject.refresh_from_db()
        self.exam = Assessment.objects.create(institution=self.institution, subject=self.subject,
            created_by=self.admin, title='Picker regression', assessment_type='test', duration_minutes=30)
        self.client.force_authenticate(self.admin)
        self.client.credentials(HTTP_X_INSTITUTION_ID=str(self.institution.pk))

    def create_draft(self, subject=None):
        response = self.client.post('/api/v1/questions/', {
            'subject': (subject or self.subject).pk, 'text': 'Import-equivalent objective question',
            'question_type': 'multiple_choice', 'options': [
                {'text': 'First', 'order': 1, 'is_correct': True},
                {'text': 'Second', 'order': 2, 'is_correct': False}]}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['status'], 'draft')
        return Question.objects.get(pk=response.data['id'])

    def transition(self, question, action):
        response = self.client.post(f'/api/v1/questions/{question.pk}/{action}/', {}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        question.refresh_from_db()
        return response

    def approve(self, question):
        self.transition(question, 'submit-for-review')
        self.transition(question, 'approve')

    def picker(self):
        response = self.client.get('/api/v1/assessments/question-options/',
            {'subject': self.subject.pk, 'assessment': self.exam.pk})
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def attach(self, ids):
        return self.client.post(f'/api/v1/assessments/{self.exam.pk}/questions/add/',
            {'questions': ids}, format='json')

    def test_individual_draft_review_approve_picker_attach_preserves_revision(self):
        question = self.create_draft()
        family = question.revision_family
        self.assertEqual(self.picker()['count'], 0)
        self.transition(question, 'submit-for-review')
        self.assertEqual(self.picker()['count'], 0)
        self.transition(question, 'approve')
        self.assertTrue(question.content_locked)
        self.assertTrue(question.available_for_new_assessments)
        self.assertEqual(question.institution_id, self.institution.pk)
        self.assertEqual(question.subject_id, self.subject.pk)
        self.assertEqual(question.revision_family, family)
        self.assertEqual(question.revision_number, 1)
        self.assertEqual([row['id'] for row in self.picker()['results']], [question.pk])
        response = self.attach([question.pk])
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self.exam.assessment_questions.get().question_id, question.pk)
        self.assertEqual(self.picker()['available_count'], 0)
        question.text = 'Blocked rewrite'
        with self.assertRaises(ValidationError):
            question.save()

    def test_bulk_approval_results_appear_and_attach_through_same_picker(self):
        questions = [self.create_draft() for _ in range(3)]
        self.transition(questions[1], 'submit-for-review')
        ids = [q.pk for q in questions]
        response = self.client.post('/api/v1/questions/bulk-approve/', {'question_ids': ids}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self.picker()['available_count'], 3)
        self.assertEqual([row['id'] for row in self.picker()['results']], ids)
        response = self.attach(ids)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['added_count'], 3)
        for question in questions:
            question.refresh_from_db()
            self.assertTrue(question.content_locked)
            self.assertEqual(question.status, 'approved')

    def test_same_name_other_subject_and_foreign_institution_are_excluded(self):
        own = self.create_draft()
        wrong_subject = self.create_draft(self.other_subject)
        self.approve(own)
        self.approve(wrong_subject)
        foreign_institution = Institution.objects.create(name='Foreign picker institution')
        foreign_subject = Subject.objects.create(institution=foreign_institution, name=self.subject.name, code='SUBJECT')
        foreign_admin = User.objects.create_user('foreign-picker@example.test')
        InstitutionMembership.objects.create(user=foreign_admin, institution=foreign_institution, role='institution_admin')
        foreign = Question.objects.create(institution=foreign_institution, subject=foreign_subject,
            created_by=foreign_admin, text='Foreign question', question_type='multiple_choice')
        QuestionOption.objects.bulk_create([QuestionOption(question=foreign, text=str(order), order=order,
            is_correct=order == 1) for order in (1, 2)])
        from questions.workflow import bulk_approve_questions
        bulk_approve_questions(question_ids=[foreign.pk], institution=foreign_institution, actor=foreign_admin)
        self.assertEqual([row['id'] for row in self.picker()['results']], [own.pk])
        self.assertEqual(self.attach([wrong_subject.pk]).status_code, 400)
        self.assertEqual(self.attach([foreign.pk]).status_code, 400)

    def test_archived_and_superseded_revisions_are_excluded_but_pins_survive(self):
        root = self.create_draft()
        self.approve(root)
        self.assertEqual(self.attach([root.pk]).status_code, 200)
        revision = create_question_revision(root.pk, actor=self.admin, institution=self.institution)
        # An unapproved newer draft does not hide the current approved revision.
        self.assertEqual([row['id'] for row in self.picker()['results']], [root.pk])
        self.approve(revision)
        self.assertEqual([row['id'] for row in self.picker()['results']], [revision.pk])
        root.refresh_from_db()
        self.assertTrue(root.content_locked)
        self.assertFalse(root.available_for_new_assessments)
        self.assertEqual(self.exam.assessment_questions.get().question_id, root.pk)
        self.transition(revision, 'archive')
        self.assertEqual(self.picker()['count'], 0)
        self.assertEqual(self.attach([revision.pk]).status_code, 400)

    def test_approved_unavailable_revision_is_not_offered_or_attachable(self):
        question = self.create_draft()
        self.approve(question)
        question.available_for_new_assessments = False
        question.save(update_fields=['available_for_new_assessments'])
        self.assertEqual(self.picker()['count'], 0)
        self.assertEqual(self.attach([question.pk]).status_code, 400)

    def test_picker_rejects_wrong_assessment_subject_context(self):
        response = self.client.get('/api/v1/assessments/question-options/',
            {'subject': self.other_subject.pk, 'assessment': self.exam.pk})
        self.assertEqual(response.status_code, 404)

    def test_subject_only_api_patch_unblocks_picker_without_rewriting_exam(self):
        question = self.create_draft()
        self.approve(question)
        self.exam.subject = self.other_subject
        self.exam.save(update_fields=['subject'])
        before = Assessment.objects.filter(pk=self.exam.pk).values().get()
        self.assertFalse(self.exam.assessment_questions.exists())
        response = self.client.patch(f'/api/v1/assessments/{self.exam.pk}/',
            {'subject': self.subject.pk}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        after = Assessment.objects.filter(pk=self.exam.pk).values().get()
        for field in before:
            if field not in {'subject_id', 'updated_at'}:
                self.assertEqual(after[field], before[field], field)
        self.assertEqual([row['id'] for row in self.picker()['results']], [question.pk])
        self.assertFalse(self.exam.assessment_questions.exists())
        self.assertTrue(AuditEvent.objects.filter(event_type='assessment_edited',
            resource_id=str(self.exam.pk), metadata__fields=['subject']).exists())

    def test_diagnostic_is_read_only_and_identifies_subject_id_mismatch(self):
        wrong_subject = self.create_draft(self.other_subject)
        self.approve(wrong_subject)
        before = list(Question.objects.order_by('pk').values())
        events = AuditEvent.objects.count()
        output = StringIO()
        call_command('inspect_question_picker', assessment_id=self.exam.pk,
            institution_id=self.institution.pk, stdout=output)
        report = json.loads(output.getvalue())
        self.assertEqual(report['eligible_count'], 0)
        self.assertEqual(report['approved_in_other_subjects'], 1)
        self.assertEqual(report['question_state_counts'][0]['subject_id'], self.other_subject.pk)
        self.assertEqual(list(Question.objects.order_by('pk').values()), before)
        self.assertEqual(AuditEvent.objects.count(), events)
        self.assertFalse(AssessmentQuestion.objects.exists())
