"""SELECT-only fixture inspection; does not initialize or override settings."""
def inspect_r0003():
    import json
    from pathlib import Path
    from django.conf import settings
    from assessments.models import Assessment
    from attempts.models import Attempt
    from results.models import Result

    code = "CAPACITY-V1-050-R0003"
    exams = list(Assessment.objects.filter(
        institution__slug="madaar-capacity-benchmark-v1",
        quick_configuration__exam_code=code)[:2])
    if len(exams) > 1:
        raise ValueError("ambiguous_fixture")
    exam = exams[0] if exams else None
    path = Path(settings.BASE_DIR).resolve() / "benchmarks/.capacity/quick_exam_50_r0003.json"
    safe = not any(p.is_symlink() for p in (path, path.parent, path.parent.parent))
    exists = safe and path.is_file()
    rows = None
    valid = safe
    size = path.stat().st_size if exists else None
    if exists:
        valid = False
        try:
            with path.open("rb") as stream:
                raw = stream.read(65537)
            if len(raw) <= 65536:
                material = json.loads(raw)
                rows = len(material) if isinstance(material, list) else None
                valid = rows == 50 and all(isinstance(row, dict) and row.get("exam_code") == code
                                          for row in material)
        except (OSError, ValueError, TypeError):
            pass
    report = {
        "r0003_exists": exam is not None,
        "assessment_id": exam.pk if exam else None,
        "candidate_count": exam.candidate_assignments.count() if exam else 0,
        "question_count": exam.assessment_questions.count() if exam else 0,
        "attempt_count": Attempt.objects.filter(assessment=exam).count() if exam else 0,
        "result_count": Result.objects.filter(assessment=exam).count() if exam else 0,
        "remote_manifest_exists": exists,
        "remote_manifest_row_count": rows,
        "remote_manifest_bytes": size,
    }
    pristine = (report["candidate_count"] == 50 and report["question_count"] == 100
                and report["attempt_count"] == report["result_count"] == 0 and valid)
    status = ("R0003_REMOTE_ABSENT" if exam is None else
              "R0003_PRISTINE_RECOVERY_SAFE" if pristine else "R0003_NOT_PRISTINE_STOP")
    return report, status
