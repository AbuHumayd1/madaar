from datetime import date

from django.test import TestCase
from rest_framework.exceptions import PermissionDenied, ValidationError

from accounts.models import User
from candidates.models import Candidate
from groups.models import Group
from subjects.models import Subject
from tenants.models import InstitutionMembership
from .academic_models import AcademicPeriod, AcademicSession, Enrolment, TeachingAssignment
from .learning_context import validate_learning_context
from .models import Institution


class LearningContextTests(TestCase):
    def setUp(self):
        self.school = Institution.objects.create(name='Context school')
        self.other = Institution.objects.create(name='Other context school')
        self.teacher = User.objects.create_user('context-teacher@example.test')
        self.admin = User.objects.create_user('context-admin@example.test')
        self.membership = InstitutionMembership.objects.create(user=self.teacher, institution=self.school, role='teacher')
        InstitutionMembership.objects.create(user=self.admin, institution=self.school, role='institution_admin')
        self.session = AcademicSession.objects.create(institution=self.school, name='2026',
            start_date=date(2026, 1, 1), end_date=date(2026, 12, 31), status='active')
        self.period = AcademicPeriod.objects.create(institution=self.school, session=self.session,
            name='Period one', start_date=date(2026, 1, 1), end_date=date(2026, 6, 30))
        self.group = Group.objects.create(institution=self.school, name='Cohort', code='C')
        self.subject = Subject.objects.create(institution=self.school, name='Subject', code='S')
        self.assignment = TeachingAssignment.objects.create(institution=self.school, teacher=self.membership,
            session=self.session, group=self.group, subject=self.subject)
        self.learner = Candidate.objects.create(institution=self.school, candidate_id='L', first_name='Learner', last_name='One')
        self.enrolment = Enrolment.objects.create(institution=self.school, candidate=self.learner,
            session=self.session, period=self.period, group=self.group, start_date=date(2026, 1, 1))

    def validate(self, **overrides):
        fields = dict(actor=self.teacher, institution=self.school, session=self.session,
            group=self.group, subject=self.subject, period=self.period)
        fields.update(overrides)
        return validate_learning_context(**fields)

    def test_valid_context_accepts_ids_and_resolves_learner_enrolment(self):
        context = self.validate(session=self.session.pk, assignment=self.assignment.pk,
            learner=self.learner.pk, enrolment=self.enrolment.pk)
        self.assertEqual(context.assignment, self.assignment)
        self.assertEqual(context.learner, self.learner)
        self.assertEqual(context.enrolment, self.enrolment)
        self.assertEqual(self.validate(enrolment=self.enrolment.pk).learner, self.learner)

    def test_foreign_objects_are_rejected_for_every_relation(self):
        foreign_session = AcademicSession.objects.create(institution=self.other, name='Other',
            start_date=date(2026, 1, 1), end_date=date(2026, 12, 31))
        foreign_period = AcademicPeriod.objects.create(institution=self.other, session=foreign_session,
            name='Other period', start_date=date(2026, 1, 1), end_date=date(2026, 6, 30))
        foreign_group = Group.objects.create(institution=self.other, name='Other', code='O')
        foreign_subject = Subject.objects.create(institution=self.other, name='Other', code='O')
        foreign_learner = Candidate.objects.create(institution=self.other, candidate_id='O', first_name='Other', last_name='Learner')
        foreign_membership = InstitutionMembership.objects.create(user=self.teacher, institution=self.other, role='teacher')
        foreign_assignment = TeachingAssignment.objects.create(institution=self.other, teacher=foreign_membership,
            session=foreign_session, group=foreign_group, subject=foreign_subject)
        foreign_enrolment = Enrolment.objects.create(institution=self.other, candidate=foreign_learner,
            session=foreign_session, group=foreign_group, start_date=date(2026, 1, 1))
        for field, value in dict(session=foreign_session, period=foreign_period, group=foreign_group,
            subject=foreign_subject, learner=foreign_learner, assignment=foreign_assignment,
            enrolment=foreign_enrolment).items():
            with self.subTest(field=field), self.assertRaises(ValidationError):
                self.validate(**{field: value})

    def test_period_assignment_does_not_authorise_whole_session_or_another_period(self):
        self.assignment.is_active = False
        self.assignment.save()
        TeachingAssignment.objects.create(institution=self.school, teacher=self.membership,
            session=self.session, group=self.group, subject=self.subject, period=self.period)
        self.assertIsNotNone(self.validate().assignment)
        with self.assertRaises(PermissionDenied):
            self.validate(period=None)
        second = AcademicPeriod.objects.create(institution=self.school, session=self.session, position=2,
            name='Period two', start_date=date(2026, 7, 1), end_date=date(2026, 12, 31))
        with self.assertRaises(PermissionDenied):
            self.validate(period=second)

    def test_unassigned_subject_and_revoked_membership_are_denied(self):
        other_subject = Subject.objects.create(institution=self.school, name='Unassigned', code='U')
        with self.assertRaises(PermissionDenied):
            self.validate(subject=other_subject)
        self.membership.is_active = False
        self.membership.save()
        with self.assertRaises(PermissionDenied):
            self.validate()

    def test_closed_session_requires_explicit_administrator_history(self):
        self.session.status = 'closed'
        self.session.save()
        for actor in (self.teacher, self.admin):
            with self.assertRaises(ValidationError):
                self.validate(actor=actor)
        with self.assertRaises(PermissionDenied):
            self.validate(historical=True)
        self.assertEqual(self.validate(actor=self.admin, historical=True).session, self.session)

    def test_inactive_assignment_and_ineligible_learner_are_denied(self):
        self.assignment.is_active = False
        self.assignment.save()
        with self.assertRaises(PermissionDenied):
            self.validate()
        self.assignment.is_active = True
        self.assignment.save()
        self.learner.status = 'inactive'
        self.learner.save()
        with self.assertRaises(ValidationError):
            self.validate(learner=self.learner)

    def test_wrong_local_enrolment_and_period_are_rejected(self):
        other_learner = Candidate.objects.create(institution=self.school, candidate_id='X', first_name='Other', last_name='One')
        with self.assertRaises(ValidationError):
            self.validate(learner=other_learner, enrolment=self.enrolment)
        other_session = AcademicSession.objects.create(institution=self.school, name='2027',
            start_date=date(2027, 1, 1), end_date=date(2027, 12, 31))
        period = AcademicPeriod.objects.create(institution=self.school, session=other_session,
            name='Wrong session', start_date=date(2027, 1, 1), end_date=date(2027, 6, 30))
        with self.assertRaises(ValidationError):
            self.validate(period=period)

    def test_foreign_institution_and_non_teaching_roles_are_denied(self):
        with self.assertRaises(PermissionDenied):
            self.validate(actor=self.admin, institution=self.other)
        self.membership.role = 'examiner'
        self.membership.save()
        with self.assertRaises(PermissionDenied):
            self.validate()
