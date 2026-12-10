"""Read-only metadata diagnostic; never print questions, options, answers or credentials."""
import json

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count, Exists, OuterRef

from assessments.eligibility import eligible_subject_questions
from assessments.models import Assessment
from questions.models import Question


class Command(BaseCommand):
    help = 'Report question picker eligibility for an explicitly selected assessment and institution. Read-only.'

    def add_arguments(self, parser):
        parser.add_argument('--assessment-id', type=int, required=True)
        parser.add_argument('--institution-id', type=int, required=True)

    def handle(self, **options):
        try:
            exam = Assessment.objects.select_related('institution', 'subject').get(
                pk=options['assessment_id'], institution_id=options['institution_id'])
        except Assessment.DoesNotExist:
            raise CommandError('Assessment is unavailable in the selected institution.')
        questions = Question.objects.filter(institution_id=exam.institution_id)
        matching = questions.filter(subject_id=exam.subject_id)
        approved = matching.filter(status=Question.Status.APPROVED)
        eligible = eligible_subject_questions(exam.institution, exam.subject)
        attached = exam.assessment_questions.values_list('question_id', flat=True)
        higher_locked = Question.objects.filter(revision_family=OuterRef('revision_family'),
            revision_number__gt=OuterRef('revision_number'), content_locked=True)
        states = list(questions.values('subject_id', 'subject__name', 'subject__code', 'owner_scope',
            'status', 'content_locked', 'available_for_new_assessments', 'revision_number')
            .annotate(count=Count('pk')).order_by('subject_id', 'status', 'revision_number',
                'content_locked', 'available_for_new_assessments', 'owner_scope'))
        self.stdout.write(json.dumps({
            'assessment_id': exam.pk, 'assessment_status': exam.status,
            'institution_id': exam.institution_id, 'institution_active': exam.institution.is_active,
            'workspace_mode': exam.institution.workspace_mode,
            'subject_id': exam.subject_id, 'subject_name': exam.subject.name,
            'subject_code': exam.subject.code, 'subject_active': exam.subject.is_active,
            'eligible_count': eligible.count(),
            'available_count': eligible.exclude(pk__in=attached).count(),
            'approved_in_other_subjects': questions.filter(status=Question.Status.APPROVED)
                .exclude(subject_id=exam.subject_id).count(),
            'matching_approved_unlocked': approved.filter(content_locked=False).count(),
            'matching_approved_unavailable': approved.filter(available_for_new_assessments=False).count(),
            'matching_superseded_selectable': approved.filter(available_for_new_assessments=True)
                .annotate(has_newer_locked=Exists(higher_locked)).filter(has_newer_locked=True).count(),
            'question_state_counts': states,
        }, indent=2, ensure_ascii=False))
