"""Versioned local mappings and ordered mock programmes, not official scoring."""
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Count, Exists, F, OuterRef, Q
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ValidationError

from audit.models import AuditEvent
from audit.services import record_event
from institutions.models import Institution
from institutions.entitlements import require_access
from questions.models import Topic
from subjects.models import Subject
from results.models import ResultQuestion
from .models import SyllabusVersion, SyllabusEntry, MockProgramme, MockPaper
from .services import CAPABILITY, STAFF, valid_profiles, eligible_profiles, released_results
from .source_directory import validate_syllabus_reference, is_nbais_historical_reference, is_provisional_soft_copy


def lock_institution(institution, actor):
    institution = get_object_or_404(Institution.objects.select_for_update(), pk=institution.pk, is_active=True)
    require_access(actor, institution, CAPABILITY, STAFF)
    return institution


def audit(institution, actor, resource, action):
    record_event(institution=institution, actor=actor, event_type=AuditEvent.Type.INSTITUTION_CORE_CHANGED,
                 resource=resource, metadata={"action": action})


def syllabuses(institution):
    return SyllabusVersion.objects.filter(institution=institution, subject__institution=institution)


def visible_syllabuses(candidate):
    eligible = eligible_profiles(candidate).filter(board=OuterRef("board")).filter(Q(assessment__is_combined=False, assessment__subject_id=OuterRef("subject_id")) | Q(assessment__is_combined=True, assessment__assessment_questions__question__subject_id=OuterRef("subject_id"), assessment__assessment_questions__question__institution_id=candidate.institution_id))
    return syllabuses(candidate.institution).filter(is_active=True).filter(Exists(eligible))


@transaction.atomic
def create_syllabus(institution, actor, data):
    institution = lock_institution(institution, actor)
    data = dict(data)
    rows = data.pop("entries")
    if data.get("outline_scope") == "reviewed_complete" and data.get("expected_entries") != len(rows):
        raise ValidationError("The reviewed outline count must match every imported entry.")
    validate_syllabus_reference(data["board"], data["source_url"])
    if is_provisional_soft_copy(data["board"], data["source_url"]) and data.get("outline_scope") == "reviewed_complete":
        raise ValidationError("The third-party copy is not a verified current edition. Use a provisional local outline.")
    if is_nbais_historical_reference(data["board"], data["source_url"]) and data.get("outline_scope") == "reviewed_complete":
        raise ValidationError("The 2024 NBAIS timetable is not a complete syllabus. Save a provisional local outline instead.")
    subject = get_object_or_404(Subject, pk=data.pop("subject"), institution=institution)
    entry_codes = [r["code"].upper() for r in rows]
    topic_ids = [r["local_topic"] for r in rows if r.get("local_topic") is not None]
    if len(entry_codes) != len(set(entry_codes)) or len(topic_ids) != len(set(topic_ids)):
        raise ValidationError("Outline codes and mapped local topics must be unique within this edition.")
    if Topic.objects.filter(institution=institution, subject=subject, is_active=True, pk__in=topic_ids).count() != len(topic_ids):
        raise ValidationError("Every mapped topic must be an active topic in the selected institution subject.")
    if syllabuses(institution).filter(subject=subject, board=data["board"], edition=data["edition"]).exists():
        raise ValidationError("This edition already exists. Use a new edition or local revision identifier.")
    version = SyllabusVersion.objects.create(institution=institution, subject=subject, created_by=actor, **data)
    SyllabusEntry.objects.bulk_create([SyllabusEntry(syllabus=version, code=r["code"].upper(),
        label=r["label"], local_topic_id=r.get("local_topic")) for r in rows])
    audit(institution, actor, version, "syllabus_created")
    return version


@transaction.atomic
def activate_syllabus(institution, actor, version_id, active):
    institution = lock_institution(institution, actor)
    version = get_object_or_404(syllabuses(institution).select_for_update(of=("self",)), pk=version_id)
    if version.is_active == active:
        return version
    if active:
        previous = syllabuses(institution).filter(subject=version.subject, board=version.board, is_active=True).exclude(pk=version.pk)
        for prior in previous.select_for_update(of=("self",)):
            prior.is_active = False
            prior.save(update_fields=("is_active",))
            audit(institution, actor, prior, "syllabus_retired")
    version.is_active = active
    version.save(update_fields=("is_active",))
    audit(institution, actor, version, "syllabus_activated" if active else "syllabus_retired")
    return version


def syllabus_data(version):
    return {"id": version.pk, "board": version.board, "subject": version.subject.name, "edition": version.edition,
            "source_url": version.source_url, "source_reference": version.source_reference, "active": version.is_active,
            "target_percentage": version.target_percentage, "minimum_questions": version.minimum_questions,
            "outline_scope":version.outline_scope,"expected_entries":version.expected_entries,
            "historical_reference":is_nbais_historical_reference(version.board, version.source_url),
            "provisional_copy":is_provisional_soft_copy(version.board,version.source_url)}


def evidence_for_entries(candidate, version, entries):
    profiles = eligible_profiles(candidate).filter(board=version.board).filter(Q(assessment__is_combined=False, assessment__subject_id=version.subject_id) | Q(assessment__is_combined=True, assessment__assessment_questions__question__subject_id=version.subject_id, assessment__assessment_questions__question__institution_id=candidate.institution_id))
    results = released_results(candidate.institution, profiles, candidate=candidate)
    # Only exact locally mapped topics, current same-tenant/subject ownership, and released result rows.
    ids = [entry.local_topic_id for entry in entries if entry.local_topic_id is not None]
    valid_topics = set(Topic.objects.filter(institution=candidate.institution, subject_id=version.subject_id,
                                            pk__in=ids,is_active=True).values_list("pk", flat=True))
    counts = ResultQuestion.objects.filter(result__in=results, attempt_question__attempt_id=F("result__attempt_id"),
        attempt_question__question__institution=candidate.institution,
        attempt_question__question__subject_id=version.subject_id,
        attempt_question__question__topic_id__in=valid_topics,
    ).order_by().values("attempt_question__question__topic_id").annotate(
        valid=Count("pk", filter=Q(status__in=("correct", "incorrect", "unanswered"))),
        correct=Count("pk", filter=Q(status="correct")),
        papers=Count("result__assessment_id", distinct=True, filter=Q(status__in=("correct", "incorrect", "unanswered"))),
        invalid=Count("pk", filter=Q(status="invalid")),
    )
    metrics = {row["attempt_question__question__topic_id"]: row for row in counts}
    output = []
    for entry in entries:
        mapped = entry.local_topic_id in valid_topics
        row = metrics.get(entry.local_topic_id, {"valid":0,"correct":0,"papers":0,"invalid":0})
        score = (Decimal(row["correct"])*100/Decimal(row["valid"])).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if row["valid"] else None
        if not mapped:
            state = "unmapped"
        elif row["valid"] < version.minimum_questions or row["papers"] < 2:
            state = "insufficient_evidence"
        else:
            state = "on_local_target" if score >= version.target_percentage else "review_recommended"
        output.append({"code":entry.code, "label":entry.label, "mapped":mapped, "valid_questions":row["valid"] if mapped else 0,
            "invalid_questions":row["invalid"] if mapped else 0, "assessments":row["papers"] if mapped else 0,
            "correct":row["correct"] if mapped else 0, "percentage":score if mapped else None, "state":state,
            "next_action":{"unmapped":"ask_for_mapping","insufficient_evidence":"collect_practice_evidence",
                "review_recommended":"revise_then_practise","on_local_target":"maintain_with_spaced_practice"}[state]})
    return output


def programmes(institution):
    return MockProgramme.objects.filter(institution=institution)


def mock_profiles(institution):
    return valid_profiles(institution).filter(is_active=True, purpose="mock")


def eligible_programmes(candidate):
    allowed = eligible_profiles(candidate).filter(purpose="mock")
    bad = MockPaper.objects.filter(programme_id=OuterRef("pk")).filter(
        ~Q(profile__in=allowed) | ~Q(profile__board=F("programme__board")))
    return programmes(candidate.institution).filter(is_active=True).annotate(paper_count=Count("papers")).filter(
        paper_count__gte=2, paper_count__lte=12).filter(~Exists(bad))


@transaction.atomic
def create_programme(institution, actor, data):
    institution = lock_institution(institution, actor)
    ids = data["profile_ids"]
    if len(ids) != len(set(ids)):
        raise ValidationError("Each paper must appear once.")
    profiles = list(mock_profiles(institution).filter(pk__in=ids, board=data["board"]).select_for_update(of=("self",)).order_by("pk"))
    if len(profiles) != len(ids):
        raise ValidationError("Every paper must be an active institution mock for this board.")
    if programmes(institution).filter(board=data["board"], title=data["title"]).exists():
        raise ValidationError("A programme with this title already exists.")
    programme = MockProgramme.objects.create(institution=institution, board=data["board"], title=data["title"], created_by=actor)
    MockPaper.objects.bulk_create([MockPaper(programme=programme, profile_id=pk, position=i) for i,pk in enumerate(ids,1)])
    audit(institution, actor, programme, "mock_programme_created")
    return programme


@transaction.atomic
def activate_programme(institution, actor, programme_id, active):
    institution = lock_institution(institution, actor)
    programme = get_object_or_404(programmes(institution).select_for_update(), pk=programme_id)
    if active:
        ids = list(programme.papers.values_list("profile_id", flat=True))
        if len(ids) < 2 or mock_profiles(institution).filter(board=programme.board, pk__in=ids).count() != len(ids):
            raise ValidationError("All papers must be active, same-board institution mocks.")
    if programme.is_active != active:
        programme.is_active = active
        programme.save(update_fields=("is_active",))
        audit(institution, actor, programme, "mock_programme_enabled" if active else "mock_programme_paused")
    return programme
