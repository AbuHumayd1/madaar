"""Verified historical/proposed paper metadata, never an official score conversion."""
from django.db.models import Count, Q
from assessments.models import AssessmentQuestion
from .advanced_services import mock_profiles
from .models import MockPaper
from rest_framework.exceptions import ValidationError

JAMB = "https://jamb.gov.ng/PDFs/2026/2026%20TRAINING%20MANUAL%20%20final.pdf"
WAEC = "https://www.waecnigeria.org/sites/default/files/2026-03/FINAL%20INTERNATIONAL%20TIMETABLE%20FOR%20WASSCE%20%28SC%29%202026%20-%20%28MARCH%2026%2C%202026%29.pdf"
NECO = "https://neco.gov.ng/2027%20SSCE%20INTERNAL%20TIMETABLE.pdf"

FORMATS = {
    "jamb-english": {"board":"jamb","edition":"2026 UTME","label":"Use of English section","questions":60,"minutes":None,"options":4,"source":JAMB,"subject_kind":"english","other_components":[]},
    "jamb-other": {"board":"jamb","edition":"2026 UTME","label":"Other UTME subject section","questions":40,"minutes":None,"options":4,"source":JAMB,"subject_kind":"other","other_components":[]},
    "waec-maths": {"board":"waec","edition":"2026 WASSCE (school)","label":"General Mathematics · objective","questions":None,"minutes":90,"options":None,"source":WAEC,"subject_kind":"maths","other_components":[{"label":"Essay","minutes":150}]},
    "waec-english": {"board":"waec","edition":"2026 WASSCE (school)","label":"English Language · objective","questions":None,"minutes":60,"options":None,"source":WAEC,"subject_kind":"english","other_components":[{"label":"Essay","minutes":120},{"label":"Oral","minutes":45}]},
    "neco-maths": {"board":"neco","edition":"2027 SSCE Internal (proposed)","label":"General Mathematics · objective","questions":None,"minutes":105,"options":None,"source":NECO,"subject_kind":"maths","other_components":[{"label":"Essay","minutes":150}]},
    "neco-english": {"board":"neco","edition":"2027 SSCE Internal (proposed)","label":"English Language · objective","questions":None,"minutes":60,"options":None,"source":NECO,"subject_kind":"english","other_components":[{"label":"Essay","minutes":105},{"label":"Orals","minutes":45}]},
}

ENGLISH = {"english","english language","use of english"}
MATHS = {"math","maths","mathematics","general mathematics","core mathematics"}


def format_references():
    return [{"id":key,**value} for key,value in FORMATS.items()]


def subject_matches(exam, kind):
    name = " ".join(exam.subject.name.casefold().split())
    return name in ENGLISH if kind=="english" else name in MATHS if kind=="maths" else name not in ENGLISH


def check_paper(profile, spec):
    exam = profile.assessment
    rows = AssessmentQuestion.objects.filter(assessment=exam, question__institution=exam.institution,
        question__subject=exam.subject).annotate(n_options=Count("question__options"))
    actual = rows.count()
    invalid = rows.exclude(question__question_type="multiple_choice").count()
    wrong_options = rows.exclude(n_options=spec["options"]).count() if spec["options"] is not None else None
    checks = {
        "subject_label_matches": subject_matches(exam,spec["subject_kind"]),
        "questions_match": actual==spec["questions"] if spec["questions"] is not None else None,
        "duration_matches": exam.duration_minutes==spec["minutes"] if spec["minutes"] is not None else None,
        "objective_only": not invalid and actual>0 and actual==exam.assessment_questions.count(),
        "options_match": wrong_options==0 if wrong_options is not None else None,
    }
    return {"profile":profile.pk,"title":exam.title,"subject":exam.subject.name,"actual_questions":actual,
            "actual_minutes":exam.duration_minutes,"checks":checks,
            "known_fields_match":all(v is not False for v in checks.values()),"reference":spec,
            "official_equivalence":False}


def check_format(institution, profile_id, format_id):
    spec = FORMATS.get(format_id)
    if not spec:
        raise ValidationError({"format":"Choose a verified reference."})
    from django.shortcuts import get_object_or_404
    profile = get_object_or_404(mock_profiles(institution).select_related("assessment__subject"),pk=profile_id,board=spec["board"])
    return check_paper(profile,spec)


def check_utme_programme(institution, programme):
    profiles = list(mock_profiles(institution).filter(board="jamb",mock_papers__programme=programme).select_related("assessment__subject"))
    papers = [check_paper(p,FORMATS["jamb-english" if subject_matches(p.assessment,"english") else "jamb-other"]) for p in profiles]
    english = sum(subject_matches(p.assessment,"english") for p in profiles)
    checks = {"four_distinct_subjects":len(profiles)==4 and len({p.assessment.subject_id for p in profiles})==4 and programme.papers.count()==4,
              "one_english":english==1,"total_questions":sum(p["actual_questions"] for p in papers)==180,
              "total_duration":sum(p["actual_minutes"] for p in papers)==120,"section_checks":all(p["known_fields_match"] for p in papers)}
    return {"checks":checks,"known_fields_match":all(checks.values()),"papers":papers,"source":JAMB,
            "edition":"2026 UTME","single_timer":False,"official_equivalence":False}
