"""Read-only analytics over stored results. Nothing here marks or publishes.

A participant counts once: their most recent marked attempt. Aggregation is done
in the database so large cohorts are not loaded row by row.
"""
from collections import defaultdict
from statistics import median, pstdev

from django.db.models import Count, Exists, OuterRef, Q, Sum

from attempts.models import AnswerSelection, Attempt
from questions.models import QuestionOption
from results.models import Result, ResultQuestion
from .models import GradingAdjustment

MINIMUM_SAMPLE = 10          # below this, question flags are withheld as noise
HARD_BELOW = 0.30
EASY_ABOVE = 0.90
WEAK_GAP_BELOW = 50.0
RARE_DISTRACTOR = 0.05
GROUP_SHARE = 0.27           # conventional upper/lower group for discrimination
BANDS = ((0, 40), (40, 45), (45, 50), (50, 60), (60, 70), (70, 101))


def latest_results(assessments):
    newer = Result.objects.filter(
        candidate_id=OuterRef("candidate_id"), assessment_id=OuterRef("assessment_id"),
        attempt__attempt_number__gt=OuterRef("attempt__attempt_number"),
    )
    return Result.objects.filter(
        assessment__in=assessments, attempt__status__in=(Attempt.Status.SUBMITTED, Attempt.Status.EXPIRED),
    ).filter(~Exists(newer))


def rate(part, whole):
    return round(100 * part / whole, 1) if whole else None


def score_summary(results):
    rows = list(results.values_list("percentage", "passed", "grade"))
    scores = [float(row[0]) for row in rows]
    grades = defaultdict(int)
    for row in rows:
        grades[row[2]] += 1
    return {
        "participants": len(rows),
        "average": round(sum(scores) / len(scores), 1) if scores else None,
        "median": round(median(scores), 1) if scores else None,
        "spread": round(pstdev(scores), 1) if len(scores) > 1 else None,
        "highest": max(scores) if scores else None,
        "lowest": min(scores) if scores else None,
        "pass_rate": rate(sum(row[1] for row in rows), len(rows)),
        "distribution": [{"from": low, "to": min(high, 100), "count": sum(low <= s < high for s in scores)}
                         for low, high in BANDS],
        "grades": {grade: grades[grade] for grade in "ABCDEF"},
    }


def _extreme_groups(results):
    ordered = list(results.order_by("-percentage", "pk").values_list("pk", flat=True))
    size = round(len(ordered) * GROUP_SHARE)
    if len(ordered) < MINIMUM_SAMPLE or size < 2:
        return None
    return set(ordered[:size]), set(ordered[-size:]), size


def question_analysis(assessment, results, *, include_key=True):
    detail = ResultQuestion.objects.filter(result__in=results)
    totals = {row["attempt_question__question_id"]: row for row in detail.values(
        "attempt_question__question_id",
    ).annotate(
        responses=Count("pk"), obtained=Sum("marks_obtained"), available=Sum("marks_available"),
        correct=Count("pk", filter=Q(status=ResultQuestion.Status.CORRECT)),
        unanswered=Count("pk", filter=Q(status=ResultQuestion.Status.UNANSWERED)),
        invalid=Count("pk", filter=Q(status=ResultQuestion.Status.INVALID)),
    ).order_by()}
    groups = _extreme_groups(results)
    upper_correct, lower_correct = {}, {}
    if groups:
        for ids, target in ((groups[0], upper_correct), (groups[1], lower_correct)):
            for row in ResultQuestion.objects.filter(result_id__in=ids).values("attempt_question__question_id").annotate(
                    obtained=Sum("marks_obtained"), available=Sum("marks_available")).order_by():
                if row["available"]:
                    target[row["attempt_question__question_id"]] = float(row["obtained"] / row["available"])

    selections = AnswerSelection.objects.filter(answer__attempt__result__in=results)
    count_by_option = lambda queryset: dict(queryset.values_list("option_id").annotate(n=Count("pk")).order_by())
    chosen = count_by_option(selections)
    upper_chosen = count_by_option(selections.filter(answer__attempt__result__pk__in=groups[0])) if groups else {}
    lower_chosen = count_by_option(selections.filter(answer__attempt__result__pk__in=groups[1])) if groups else {}

    options = defaultdict(list)
    for option in QuestionOption.objects.filter(question_id__in=totals).order_by("order", "id"):
        options[option.question_id].append(option)

    corrections = {}
    for item in assessment.grading_adjustments.filter(
            status=GradingAdjustment.Status.APPLIED, attempt=None).order_by("decided_at", "pk"):
        corrections[item.question_id] = item
    rows = []
    links = assessment.assessment_questions.select_related("question", "question__topic").order_by("order", "id")
    for link in links:
        question = link.question
        total = totals.get(question.pk)
        if total is None:
            continue
        responses = total["responses"]
        score = float(total["obtained"] / total["available"]) if total["available"] else None
        discrimination = None
        if groups and question.pk in upper_correct and question.pk in lower_correct:
            discrimination = round(upper_correct[question.pk] - lower_correct[question.pk], 2)
        correction = corrections.get(question.pk)
        key = {option.pk for option in options[question.pk] if option.is_correct}
        if correction and correction.kind == GradingAdjustment.Kind.ANSWER_KEY:
            key = set(correction.option_ids)
        elif correction and correction.kind == GradingAdjustment.Kind.ALSO_ACCEPT:
            key |= set(correction.option_ids)
        choices = [{
            "id": option.pk, "text": option.text, "is_correct": option.pk in key,
            "selected": chosen.get(option.pk, 0), "rate": rate(chosen.get(option.pk, 0), responses),
            "upper": upper_chosen.get(option.pk, 0), "lower": lower_chosen.get(option.pk, 0),
        } for option in options[question.pk]]
        flags = ["corrected"] if correction else []
        if total["invalid"]:
            flags.append("invalid_answers")
        full_marks = correction and correction.kind == GradingAdjustment.Kind.FULL_MARKS
        if responses >= MINIMUM_SAMPLE and score is not None and not full_marks:
            if score < HARD_BELOW:
                flags.append("very_hard")
            elif score > EASY_ABOVE:
                flags.append("very_easy")
            if discrimination is not None and discrimination < 0:
                flags.append("negative_discrimination")
            best_key = max((c["upper"] for c in choices if c["is_correct"]), default=0)
            if any(not c["is_correct"] and c["upper"] > best_key for c in choices):
                flags.append("check_answer_key")
            if any(not c["is_correct"] and c["selected"] < responses * RARE_DISTRACTOR for c in choices):
                flags.append("weak_distractor")
            if total["unanswered"] >= responses * 0.2:
                flags.append("often_skipped")
        row = {
            "question": question.pk, "order": link.order, "text": question.text,
            "type": question.question_type, "set_difficulty": question.difficulty,
            "topic": question.topic.name if question.topic else None,
            "objective": question.learning_objective or None,
            "responses": responses, "correct_rate": rate(total["correct"], responses),
            "score_index": None if score is None else round(score, 2),
            "observed_difficulty": None if score is None or responses < MINIMUM_SAMPLE else
                "hard" if score < 0.4 else "easy" if score > 0.75 else "medium",
            "unanswered": total["unanswered"], "discrimination": discrimination, "flags": flags,
            "options": choices,
        }
        if not include_key:
            # Keep aggregate performance, never the key or anything derived from it.
            row["options"] = []
            row["flags"] = [f for f in flags if f not in {"check_answer_key", "weak_distractor"}]
        rows.append(row)
    return rows


def learning_gaps(detail):
    """Weakest topics and objectives first, from any set of result rows."""
    output = {}
    for name, field in (("topics", "attempt_question__question__topic__name"),
                        ("objectives", "attempt_question__question__learning_objective")):
        rows = detail.values(field, "result__assessment__subject__name").annotate(
            responses=Count("pk"), obtained=Sum("marks_obtained"), available=Sum("marks_available"),
        ).order_by()
        items = [{"name": row[field], "subject": row["result__assessment__subject__name"],
                  "responses": row["responses"], "score": rate(float(row["obtained"]), float(row["available"]))}
                 for row in rows if row[field] and row["available"]]
        output[name] = sorted(items, key=lambda item: (item["score"], item["name"]))[:20]
    return output


def insights(summary, questions, gaps, unmarked):
    """Codes plus values; the interface words them in English and Arabic."""
    items = []
    if unmarked:
        items.append({"code": "unmarked", "severity": "high", "count": unmarked})
    keys = [q["order"] for q in questions if "check_answer_key" in q["flags"] or "negative_discrimination" in q["flags"]]
    if keys:
        items.append({"code": "review_questions", "severity": "high", "questions": keys})
    hard = [q["order"] for q in questions if "very_hard" in q["flags"]]
    if hard:
        items.append({"code": "hard_questions", "severity": "medium", "questions": hard})
    for gap in gaps["topics"][:3]:
        if gap["score"] < WEAK_GAP_BELOW:
            items.append({"code": "weak_topic", "severity": "medium", "name": gap["name"], "score": gap["score"]})
    if summary["participants"] >= MINIMUM_SAMPLE and summary["pass_rate"] < 50:
        items.append({"code": "low_pass_rate", "severity": "medium", "score": summary["pass_rate"]})
    if 0 < summary["participants"] < MINIMUM_SAMPLE:
        items.append({"code": "small_sample", "severity": "info", "count": summary["participants"]})
    return items


def cohort_breakdown(results, field, name_field):
    rows = results.values(field, name_field).annotate(
        participants=Count("pk"), passed_count=Count("pk", filter=Q(passed=True)),
        total=Sum("percentage"), learners=Count("candidate_id", distinct=True),
        exams=Count("assessment_id", distinct=True),
    ).order_by()
    return sorted(({
        "id": row[field], "name": row[name_field], "results": row["participants"],
        "learners": row["learners"], "exams": row["exams"],
        "average": round(float(row["total"]) / row["participants"], 1),
        "pass_rate": rate(row["passed_count"], row["participants"]),
    } for row in rows), key=lambda item: item["average"])
