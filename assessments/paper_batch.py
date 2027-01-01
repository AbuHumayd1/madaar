"""Set-based validation for new, text-only Quick Exam papers.

The general question revision writer handles editable and shared content. Here the
entire set is created inside one transaction in a new, locked intake. No existing
question IDs, revisions, subjects, actors or marks come from the upload.
"""
from decimal import Decimal
from types import SimpleNamespace

from django.core.exceptions import ValidationError
from django.db import transaction
from rest_framework.exceptions import PermissionDenied

from audit.models import AuditEvent
from institutions.permissions import is_platform_administrator
from institutions.workspace_access import enforce_workspace_mode
from questions.models import Question, QuestionOption
from questions.tenancy import APPROVE_ROLES, has_question_role
from subjects.access import visible_subjects


def validate_rows(exam, questions, *, draft=False):
    """Read and lock the actual options, including on first-registration scheduling."""
    if not questions or exam.subject.institution_id != exam.institution_id:
        raise ValidationError("Missing paper or class subject.")
    if (not exam.created_by.is_active or not has_question_role(exam.created_by, exam.institution_id, APPROVE_ROLES)
            or exam.subject.owner_scope != "institution"):
        raise ValidationError("Paper ownership is no longer active.")
    grouped = {q.pk: [] for q in questions}
    for o in QuestionOption.objects.select_for_update().filter(question_id__in=grouped).order_by("question_id", "order"):
        grouped[o.question_id].append(o)
    for q in questions:
        if (q.owner_scope != "institution" or q.institution_id != exam.institution_id
                or q.subject_id != exam.subject_id or q.topic_id or q.revision_number != 1
                or q.created_by_id != exam.created_by_id or q.marks != Decimal("1.00")
                or not q.text.strip() or q.question_type not in ("multiple_choice", "multiple_select")
                or (draft and (q.content_locked or q.status != "draft" or q.reviewed_by_id))
                or (not draft and (not q.is_deliverable_revision or q.reviewed_by_id != exam.created_by_id))):
            raise ValidationError("Invalid Quick Exam revision.")
        options = grouped[q.pk]
        correct = sum(o.is_correct for o in options)
        if (not 2 <= len(options) <= 5 or not correct or (q.question_type == "multiple_choice" and correct != 1)
                or any(o.order != i or not o.text.strip() for i, o in enumerate(options, 1))
                or len({o.text.strip().casefold() for o in options}) != len(options)):
            raise ValidationError("Invalid Quick Exam answer key.")


@transaction.atomic
def attach_new_paper(exam, actor, items, *, preserve_sections=False):
    from .models import Assessment, AssessmentQuestion
    exam = Assessment.objects.select_for_update().get(pk=exam.pk)
    institution = exam.institution
    if (not actor.is_active or exam.created_by_id != actor.pk or not exam.is_combined
            or not exam.uses_quick_delivery or exam.status != "draft" or exam.attempts.exists()
            or exam.assessment_questions.exists() or Question.objects.filter(subject=exam.subject).exists()
            or not has_question_role(actor, institution.pk, APPROVE_ROLES)
            or not visible_subjects(actor, institution).filter(pk=exam.subject_id).exists()):
        raise PermissionDenied()
    enforce_workspace_mode(SimpleNamespace(user=actor, headers={"X-Institution-ID": str(institution.pk)},
                                           query_params={}, method="POST"), "questions")
    questions = [Question(institution=institution, subject=exam.subject, created_by=actor, source="Quick Exam",
                          source_metadata={"dic_section": item["section"]} if preserve_sections and item.get("section") else {},
                          text=item["text"], question_type="multiple_select" if len(item["answers"]) > 1
                          else "multiple_choice") for item in items]
    # Only fresh revision families, with database-enforced unique revision 1.
    # Generic bulk_create invokes save per row, including a separate family lock per option.
    Question._base_manager.bulk_create(questions)
    options = [QuestionOption(question=q, order=i+1, text=o, is_correct=i in item["answers"])
               for q, item in zip(questions, items) for i, o in enumerate(item["options"])]
    QuestionOption._base_manager.bulk_create(options)
    ids = [q.pk for q in questions]
    fresh = Question._base_manager.filter(pk__in=ids, institution=institution, subject=exam.subject,
                                          revision_number=1, content_locked=False, created_by=actor)
    locked = list(fresh.select_for_update().order_by("pk"))
    if len(locked) != len(items):
        raise ValidationError("Incomplete paper.")
    validate_rows(exam, locked, draft=True)
    events = []
    context = {"management_context": "platform"} if is_platform_administrator(actor) else {}

    def log(resource, action, **details):
        events.append(AuditEvent(institution=institution, actor=actor, event_type=action,
            resource_type=resource._meta.label_lower, resource_id=str(resource.pk), metadata={**context, **details}))

    for previous, status, fields in (("draft", "review", {}),
                                      ("review", "approved", {"content_locked": True, "reviewed_by": actor})):
        if fresh.filter(status=previous).update(status=status, **fields) != len(ids):
            raise ValidationError("Paper changed during review.")
        for q in questions:
            log(q, "question_workflow_changed", revision_number=1, status=status)
    approved = Question.objects.in_bulk(ids)
    links = [AssessmentQuestion(assessment=exam, question=approved[pk], marks=approved[pk].marks, order=i)
             for i, pk in enumerate(ids, 1)]
    if any(link.question.status != "approved" or not link.question.available_for_new_assessments for link in links):
        raise ValidationError("Unavailable revision.")
    exam.validate_configuration([dict(question=row.question, marks=row.marks, order=row.order)
                                 for row in links], require_questions=True)
    AssessmentQuestion._base_manager.bulk_create(links)
    for link in links:
        log(link, "assessment_question_attached", assessment_id=exam.pk, question_id=link.question_id)
    AuditEvent.objects.bulk_create(events)
