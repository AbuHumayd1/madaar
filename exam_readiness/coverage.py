"""Institution-level descriptive coverage; no individual results or predictions."""
from django.db.models import Count, F, Q
from questions.models import Question, Topic
from assessments.models import AssessmentQuestion
from results.models import ResultQuestion
from .services import valid_profiles, released_results


def coverage_entries(institution, version, entries):
    ids = [e.local_topic_id for e in entries if e.local_topic_id]
    topics = set(Topic.objects.filter(institution=institution,subject_id=version.subject_id,is_active=True,
                                      pk__in=ids).values_list("pk",flat=True))
    bank = Question.objects.filter(institution=institution,subject_id=version.subject_id,
        topic_id__in=topics,status=Question.Status.APPROVED,content_locked=True,available_for_new_assessments=True)
    counts = dict(bank.order_by().values("topic_id").annotate(n=Count("pk")).values_list("topic_id","n"))
    profiles = valid_profiles(institution).filter(is_active=True,board=version.board).filter(Q(assessment__is_combined=False, assessment__subject_id=version.subject_id) | Q(assessment__is_combined=True, assessment__assessment_questions__question__subject_id=version.subject_id, assessment__assessment_questions__question__institution_id=institution.pk))
    attached = AssessmentQuestion.objects.filter(assessment_id__in=profiles.values("assessment_id"),
        question__institution=institution,question__subject_id=version.subject_id,question__topic_id__in=topics)
    scheduled = dict(attached.order_by().values("question__topic_id").annotate(n=Count("question_id",distinct=True)).values_list("question__topic_id","n"))
    evidence = ResultQuestion.objects.filter(result__in=released_results(institution,profiles),
        attempt_question__attempt_id=F("result__attempt_id"),attempt_question__question__institution=institution,
        attempt_question__question__subject_id=version.subject_id,attempt_question__question__topic_id__in=topics,
        status__in=("correct","incorrect","unanswered")).order_by().values("attempt_question__question__topic_id").annotate(
            observations=Count("pk"), learners=Count("result__candidate_id",distinct=True))
    facts = {r["attempt_question__question__topic_id"]:r for r in evidence}
    rows = []
    for e in entries:
        topic = e.local_topic_id
        mapped = topic in topics
        approved = counts.get(topic,0) if mapped else 0
        attached_count = scheduled.get(topic,0) if mapped else 0
        row = facts.get(topic, {}) if mapped else {}
        state = "unmapped" if not mapped else "no_approved_bank" if not approved else "not_assessed" if not attached_count else "no_released_evidence" if not row else "evidence_available"
        rows.append({"code":e.code,"label":e.label,"mapped":mapped,"approved_questions":approved,
                     "attached_questions":attached_count,"observations":row.get("observations",0),
                     "learners":row.get("learners",0),"state":state})
    return rows
