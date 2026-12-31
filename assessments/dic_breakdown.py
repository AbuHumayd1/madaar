"""Private question-level evidence for the signed DIC assessment roster.

The external programme maps canonical paper questions to its own subjects.
Randomized attempt order and current answer selections never drive that mapping.
"""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

from rest_framework.exceptions import ValidationError

from attempts.models import AttemptQuestion
from results.grading import grade_for_percentage
from results.models import ResultQuestion


def canonical_questions(exam):
    links = list(exam.assessment_questions.select_related("question__subject").order_by("order", "pk"))
    ids, numbers = set(), set()
    questions = []
    for link in links:
        question = link.question
        if (question.institution_id != exam.institution_id or question.subject.institution_id != exam.institution_id or
                (not exam.is_combined and question.subject_id != exam.subject_id) or
                not question.is_deliverable_revision or link.marks <= 0 or link.order <= 0 or
                question.pk in ids or link.order in numbers):
            raise ValidationError("The exam question breakdown cannot be reconciled.")
        ids.add(question.pk)
        numbers.add(link.order)
        row = {"id": question.pk, "number": link.order, "text": question.text, "total": str(link.marks)}
        metadata = question.source_metadata
        if isinstance(metadata, dict):
            section = metadata.get("dic_section")
            if isinstance(section, str) and section.strip() and len(section) <= 200:
                row["section"] = section.strip()
        questions.append(row)
    return questions


def reconciled_question_marks(questions, graded):
    """Return complete, authoritative details per Result or omit that breakdown.

    Batched queries read the attempt snapshots and accepted result details. Reject missing,
    duplicate, cross-attempt or invalid details, wrong snapshot maxima, and
    mismatches with the graded aggregate; never fabricate zero marks.
    """
    if not questions or not graded:
        return {}
    expected = {q["id"]: Decimal(q["total"]) for q in questions}
    snapshots = defaultdict(list)
    for attempt_id, question_id, marks in AttemptQuestion.objects.filter(
            attempt_id__in=[result.attempt_id for result in graded.values()]
    ).order_by().values_list("attempt_id", "question_id", "marks_available"):
        snapshots[attempt_id].append((question_id, marks))
    grouped = defaultdict(list)
    details = ResultQuestion.objects.filter(result_id__in=graded).order_by().values_list(
        "result_id", "attempt_question__attempt_id", "attempt_question__question_id",
        "attempt_question__marks_available", "marks_available", "marks_obtained", "status"
    )
    for result_id, *detail in details:
        grouped[result_id].append(detail)
    output = {}
    for result_id, result in graded.items():
        snapshot = snapshots[result.attempt_id]
        if len(snapshot) != len(expected) or dict(snapshot) != expected:
            continue
        percentage = (result.marks_obtained * 100 / result.total_marks).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP)
        if result.percentage != percentage or result.grade != grade_for_percentage(percentage):
            continue
        by_question = {}
        valid = True
        for attempt_id, question_id, snapshot_total, total, marks, state in grouped[result_id]:
            if (attempt_id != result.attempt_id or question_id not in expected or question_id in by_question or
                    snapshot_total != expected[question_id] or total != snapshot_total or not 0 <= marks <= total or
                    state not in (ResultQuestion.Status.CORRECT, ResultQuestion.Status.INCORRECT, ResultQuestion.Status.UNANSWERED) or
                    marks != (total if state == ResultQuestion.Status.CORRECT else Decimal("0.00"))):
                valid = False
                break
            by_question[question_id] = {"id": question_id, "marks": str(marks), "total": str(total)}
        if (not valid or set(by_question) != set(expected) or
                sum(Decimal(row["total"]) for row in by_question.values()) != result.total_marks or
                sum(Decimal(row["marks"]) for row in by_question.values()) != result.marks_obtained):
            continue
        output[result_id] = [by_question[q["id"]] for q in questions]
    return output
