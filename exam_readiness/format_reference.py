"""Verified historical/proposed paper metadata, never an official score conversion."""
from django.db.models import Count, Q
from assessments.models import AssessmentQuestion
from .advanced_services import mock_profiles
from .paper_catalogue import objective_references, session_references
from rest_framework.exceptions import ValidationError
from .paper_specifications import specifications, spec_data

JAMB = "https://jamb.gov.ng/PDFs/2026/2026%20TRAINING%20MANUAL%20%20final.pdf"
WAEC = "https://www.waecnigeria.org/sites/default/files/2026-03/FINAL%20TIMETABLE%20WASSCE%20%28SC%29%202026%20-%20NIGERIA.pdf"
NECO = "https://neco.gov.ng/2027%20SSCE%20INTERNAL%20TIMETABLE.pdf"

FORMATS = {
    "jamb-english": {"board":"jamb","edition":"2026 UTME","label":"Use of English section","questions":60,"minutes":None,"options":4,"source":JAMB,"subject_kind":"english","other_components":[]},
    "jamb-other": {"board":"jamb","edition":"2026 UTME","label":"Other UTME subject section","questions":40,"minutes":None,"options":4,"source":JAMB,"subject_kind":"other","other_components":[]},
    "waec-maths": {"board":"waec","edition":"2026 WASSCE (school)","label":"General Mathematics · objective","questions":None,"minutes":90,"options":None,"source":WAEC,"subject_kind":"maths","other_components":[{"label":"Essay","minutes":150}]},
    "waec-english": {"board":"waec","edition":"2026 WASSCE (school)","label":"English Language · objective","questions":None,"minutes":60,"options":None,"source":WAEC,"subject_kind":"english","other_components":[{"label":"Essay","minutes":120},{"label":"Oral","minutes":45}]},
    "neco-maths": {"board":"neco","edition":"2027 SSCE Internal (proposed)","label":"General Mathematics · objective","questions":None,"minutes":105,"options":None,"source":NECO,"subject_kind":"maths","other_components":[{"label":"Essay","minutes":150}]},
    "neco-english": {"board":"neco","edition":"2027 SSCE Internal (proposed)","label":"English Language · objective","questions":None,"minutes":60,"options":None,"source":NECO,"subject_kind":"english","other_components":[{"label":"Essay","minutes":105},{"label":"Orals","minutes":45}]},
}

# Additional source-verified timings. NECO combined durations are not treated
# as individual objective-paper durations.
FORMATS.update(objective_references(WAEC, NECO))
FORMATS["jamb-sitting"] = {"board":"jamb","edition":"2026 UTME","label":"Complete UTME mock · shared timer","questions":180,"minutes":120,"options":4,"source":JAMB,"subject_kind":"combined","other_components":[]}

ENGLISH = {"english","english language","use of english"}
MATHS = {"math","maths","mathematics","general mathematics","core mathematics"}


def format_references():
    return [{"id":key,**value} for key,value in FORMATS.items()]


def subject_matches(exam, kind):
    name = " ".join(exam.subject.name.casefold().split())
    return name in ENGLISH if kind=="english" else name in MATHS if kind=="maths" else name not in ENGLISH if kind=="other" else name in kind.split("|")


def check_paper(profile, spec):
    exam = profile.assessment
    if spec["subject_kind"] == "combined":
        return check_utme_sitting(profile, spec)
    rows = AssessmentQuestion.objects.filter(assessment=exam, question__institution=exam.institution,
        question__subject=exam.subject).annotate(n_options=Count("question__options"))
    actual = rows.count()
    invalid = rows.exclude(question__question_type="multiple_choice").count()
    wrong_options = rows.exclude(n_options=spec["options"]).count() if spec["options"] is not None else None
    checks = {
        "subject_label_matches": exam.subject_id==spec["subject_id"] if "subject_id" in spec else subject_matches(exam,spec["subject_kind"]),
        "questions_match": actual==spec["questions"] if spec["questions"] is not None else None,
        "duration_matches": exam.duration_minutes==spec["minutes"] if spec["minutes"] is not None else None,
        "objective_only": not invalid and actual>0 and actual==exam.assessment_questions.count(),
        "options_match": wrong_options==0 if wrong_options is not None else None,
    }
    return {"profile":profile.pk,"title":exam.title,"subject":exam.subject.name,"actual_questions":actual,
            "actual_minutes":exam.duration_minutes,"checks":checks,
            "known_fields_match":all(v is not False for v in checks.values()),"reference":spec,
            "official_equivalence":False}


def check_utme_sitting(profile, spec):
    """Check one existing timed assessment, not a sum of independent timers."""
    exam = profile.assessment
    rows = AssessmentQuestion.objects.filter(assessment=exam,
        question__institution=exam.institution,question__subject__institution=exam.institution,
        question__content_locked=True,question__status__in=("approved","archived"))
    sections = list(rows.order_by().values("question__subject_id","question__subject__name").annotate(questions=Count("pk")))
    english = [r for r in sections if " ".join(r["question__subject__name"].casefold().split()) in ENGLISH]
    others = [r for r in sections if r not in english]
    actual = rows.count()
    names = {" ".join(r["question__subject__name"].casefold().split()) for r in sections}
    checks = {
        "combined_exam": bool(getattr(exam,"is_combined",False)),
        "four_distinct_subjects":len(sections)==4 and len(names)==4,
        "one_english":len(english)==1 and english[0]["questions"]==60,
        "section_checks":len(others)==3 and all(r["questions"]==40 for r in others),
        "total_questions":actual==180 and actual==exam.assessment_questions.count(),
        "total_duration":exam.duration_minutes==120,
        "objective_only":actual>0 and not rows.exclude(question__question_type="multiple_choice").exists(),
        "options_match":actual>0 and not rows.annotate(n_options=Count("question__options")).exclude(n_options=4).exists(),
    }
    return {"profile":profile.pk,"title":exam.title,"subject":exam.subject.name,"actual_questions":actual,
            "actual_minutes":exam.duration_minutes,"checks":checks,"sections":sections,
            "known_fields_match":all(checks.values()),"reference":spec,
            "single_timer":checks["combined_exam"] and checks["total_duration"],"official_equivalence":False}


def check_format(institution, profile_id, format_id):
    from django.shortcuts import get_object_or_404
    spec = FORMATS.get(format_id)
    if format_id.startswith("local-") and format_id[6:].isdigit() and len(format_id[6:])<=18:
        spec=spec_data(get_object_or_404(specifications(institution),pk=int(format_id[6:])))
    if not spec:
        raise ValidationError({"reference":"Choose a verified reference."})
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
