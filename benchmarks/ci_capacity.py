"""Real HTTP smoke/capacity progression, strictly on disposable loopback CI.

Uses the existing 100-candidate ceiling, actual PINs, cookies, CSRF,
PostgreSQL, Redis, Gunicorn and asynchronous grading. No public target option.
"""
import json
import math
from decimal import Decimal, ROUND_HALF_UP
import os
import time
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "benchmarks.ci_capacity_settings")
if os.environ["DJANGO_SETTINGS_MODULE"] != "benchmarks.ci_capacity_settings":
    raise SystemExit("Refusing non-capacity CI settings.")
django.setup()

from django.conf import settings
from django.core.management import call_command
from django.db import connection
from assessments.models import Assessment
from attempts.models import Attempt, AttemptQuestion, AttemptQuestionOption, Answer, AnswerSelection, AttemptGradingJob
from results.models import Result, ResultQuestion
from questions.models import QuestionOption
from benchmarks.quick_exam_capacity import load_manifest, run_benchmark, Profile

TARGET = "http://127.0.0.1:8765/api/v1"
COHORTS = (10, 50, 100)
SEED = 1729
QUESTIONS = 100


def check(condition, label):
    if not condition:
        raise RuntimeError(label)


@contextmanager
def workload_window(cohort):
    """Numeric HTTP-only interval shared with the role CPU sampler, not seed/reconcile."""
    affinity = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count()
    try:
        quota, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()
        cpu_quota = float(quota) / float(period) if quota != "max" else None
    except (OSError, ValueError, ZeroDivisionError):
        cpu_quota = None
    start, start_cpu = time.perf_counter_ns(), time.process_time_ns()
    print(json.dumps({"http_window": "begin", "cohort": cohort, "monotonic_ns": start,
                      "affinity_cpus": affinity, "quota_cores": cpu_quota}), flush=True)
    try:
        yield
    finally:
        end, end_cpu = time.perf_counter_ns(), time.process_time_ns()
        print(json.dumps({"http_window": "end", "cohort": cohort, "monotonic_ns": end,
                          "elapsed_seconds": round((end - start) / 1e9, 6),
                          "generator_cpu_seconds": round((end_cpu - start_cpu) / 1e9, 6)}), flush=True)


def reconcile(assessment, credentials, report):
    count = len(credentials)
    attempts = list(Attempt.objects.filter(assessment=assessment).select_related("candidate"))
    check(len(attempts) == count, "attempt count mismatch")
    by_candidate = {a.candidate.candidate_id: a for a in attempts}
    check(len(by_candidate) == count, "duplicate candidate attempt")
    check(all(a.status == Attempt.Status.SUBMITTED and a.institution_id == assessment.institution_id
              and a.candidate.institution_id == assessment.institution_id for a in attempts), "attempt ownership/status mismatch")
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        completed = AttemptGradingJob.objects.filter(attempt__assessment=assessment, state=AttemptGradingJob.State.COMPLETED).count()
        if completed == count:
            break
        time.sleep(2)
    check(completed == count, "grading jobs incomplete")
    check(AttemptGradingJob.objects.filter(attempt__assessment=assessment).count() == count, "grading job count mismatch")
    results = Result.objects.filter(assessment=assessment)
    check(results.count() == count, "result count mismatch")
    check(ResultQuestion.objects.filter(result__assessment=assessment).count() == count * QUESTIONS, "result question count mismatch")
    completion_times = list(AttemptGradingJob.objects.filter(attempt__assessment=assessment).values_list(
        "attempt__submitted_at", "completed_at", "attempt_count"))
    check(len(completion_times) == count and all(start and end and end >= start and tries >= 1
        for start, end, tries in completion_times), "grading completion evidence mismatch")
    grade_delay_ms = sorted((end - start).total_seconds() * 1000 for start, end, _ in completion_times)
    # Independent answer-key evidence from the immutable assessment question
    # revisions, never from candidate HTTP or the grading implementation.
    correct_options = defaultdict(set)
    for question_id, option_id in QuestionOption.objects.filter(
            question_id__in=assessment.assessment_questions.values_list("question_id", flat=True),
            is_correct=True).values_list("question_id", "pk"):
        correct_options[question_id].add(option_id)

    check(Answer.objects.filter(attempt__assessment=assessment).count() == count * QUESTIONS, "answer count mismatch")
    check(AttemptQuestion.objects.filter(attempt__assessment=assessment).count() == count * QUESTIONS, "attempt question count mismatch")
    # Keep reconciliation memory bounded even for 500,000 answers.
    for offset in range(0, count, 100):
        slots = list(enumerate(credentials[offset:offset + 100], start=offset))
        attempt_ids = [by_candidate[c.candidate_id].pk for _, c in slots]
        questions = defaultdict(list)
        for q in AttemptQuestion.objects.filter(attempt_id__in=attempt_ids).select_related("question").order_by("attempt_id", "order"):
            questions[q.attempt_id].append(q)
        offered = defaultdict(list)
        for qid, oid in AttemptQuestionOption.objects.filter(attempt_question__attempt_id__in=attempt_ids).order_by("attempt_question_id", "order").values_list("attempt_question_id", "option_id"):
            offered[qid].append(oid)
        answers = {(aid, qid): pk for aid, qid, pk in Answer.objects.filter(attempt_id__in=attempt_ids).values_list("attempt_id", "question_id", "pk")}
        selections = defaultdict(set)
        for aid, oid in AnswerSelection.objects.filter(answer__attempt_id__in=attempt_ids).values_list("answer_id", "option_id"):
            selections[aid].add(oid)
        detailed = {(attempt_id, row_id): (state, offered_marks, obtained) for attempt_id, row_id, state, offered_marks, obtained in
            ResultQuestion.objects.filter(result__attempt_id__in=attempt_ids).values_list(
                "result__attempt_id", "attempt_question_id", "status", "marks_available", "marks_obtained")}
        marked = {attempt_id: (candidate, tenant, exam, total, obtained, pass_mark, percentage, passed)
            for attempt_id, candidate, tenant, exam, total, obtained, pass_mark, percentage, passed in
            results.filter(attempt_id__in=attempt_ids).values_list("attempt_id", "candidate_id", "institution_id",
                "assessment_id", "total_marks", "marks_obtained", "pass_mark", "percentage", "passed")}
        for index, credential in slots:
            a = by_candidate[credential.candidate_id]
            check(report["candidate_results"][index]["attempt_id"] == a.pk, "candidate identity mismatch")
            check(len(questions[a.pk]) == QUESTIONS, "candidate question count mismatch")
            total_marks = Decimal("0.00")
            expected_marks = Decimal("0.00")
            for ordinal, q in enumerate(questions[a.pk]):
                ids = offered[q.pk]
                pos = (SEED + index + ordinal) % len(ids)
                selected = [ids[pos]]
                if q.question.question_type == "multiple_select":
                    selected.append(ids[(pos+1) % len(ids)])
                if ordinal % 23 == 11:
                    selected = selected[:1] if len(selected) > 1 else [ids[(pos+1) % len(ids)]]
                check(selections[answers[(a.pk, q.question_id)]] == set(selected), "persisted selection mismatch")
                key = correct_options[q.question_id]
                check(bool(key) and key.issubset(ids), "invalid immutable answer key")
                correct = set(selected) == key
                expected_value = q.marks_available if correct else Decimal("0.00")
                check(detailed.get((a.pk, q.pk)) == (
                    ResultQuestion.Status.CORRECT if correct else ResultQuestion.Status.INCORRECT,
                    q.marks_available, expected_value), "persisted question grade mismatch")
                total_marks += q.marks_available
                expected_marks += expected_value
            expected_percentage = (expected_marks * 100 / total_marks).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            check(marked.get(a.pk) == (a.candidate_id, a.institution_id, a.assessment_id,
                total_marks, expected_marks, a.pass_mark_snapshot, expected_percentage,
                expected_marks >= a.pass_mark_snapshot), "persisted aggregate grade mismatch")
    return {"attempts": count, "exact_answers": count * QUESTIONS, "graded_results": results.count(),
            "exact_result_questions": count * QUESTIONS,
            "grading_completion_ms": {"p50": round(grade_delay_ms[math.ceil(count*.50)-1], 3),
                "p95": round(grade_delay_ms[math.ceil(count*.95)-1], 3), "max": round(grade_delay_ms[-1], 3)},
            "grading_retries": sum(tries - 1 for _, _, tries in completion_times)}


def main():
    # No user-supplied endpoint, fixture, identity or database arguments.
    check(settings.SETTINGS_MODULE == "benchmarks.ci_capacity_settings", "invalid settings")
    check(connection.settings_dict["HOST"] == "127.0.0.1" and connection.settings_dict["NAME"] == "madaar_capacity_ci", "invalid database")
    check(not Assessment.objects.exists(), "database is not empty")
    for cohort in COHORTS:
        print(f"BEGIN cohort={cohort} questions={QUESTIONS}", flush=True)
        call_command("seed_capacity_benchmark", cohort_size=cohort, verbosity=0)
        manifest = Path(settings.BASE_DIR) / "benchmarks" / ".capacity" / f"quick_exam_{cohort}.json"
        try:
            credentials = load_manifest(manifest)
            check(len(credentials) == cohort, "manifest cohort mismatch")
            # Accelerated workload, not a two-hour endurance simulation.
            profile = Profile("development", 0.5, 1.0, 10, 120, QUESTIONS, 60)
            with workload_window(cohort):
                report = run_benchmark(TARGET, credentials, profile, seed=SEED, admission_interval=0.2, timeout=30)
            aggregate = {name: {k: row[k] for k in ("requests", "p50_ms", "p95_ms", "p99_ms", "unexpected_failures", "timeouts", "stage_timings_ms")}
                         for name, row in report["operations"].items()}
            print(json.dumps({"cohort": cohort, "scope": "loopback HTTP, accelerated", "operations": aggregate,
                              "correctness": {k: v for k, v in report["correctness"].items() if k != "server_db_checks"},
                              "spike_windows_seconds": report["spike_windows_seconds"],
                              "primary_cohort_metrics": report["primary_cohort_metrics"],
                              "failed_http_status_counts": {
                                  str(code): sum(row["http_status"] == code for row in report["candidate_results"])
                                  for code in sorted({row["http_status"] for row in report["candidate_results"] if row["http_status"] is not None})
                              }}, sort_keys=True), flush=True)
            # If all submissions were acknowledged, reconcile even when a
            # separate client or latency gate fails. Never advance on failure.
            if report["correctness"]["submissions_completed"] == cohort:
                assessment = Assessment.objects.get(quick_configuration__exam_code=credentials[0].exam_code)
                print(json.dumps({"cohort": cohort, "db_reconciliation": reconcile(assessment, credentials, report)}, sort_keys=True), flush=True)
            check(report["correctness"]["client_result"] == "PASS", "HTTP correctness/performance gate failed")
            check(aggregate["answer_save"]["p95_ms"] <= 500, "answer save p95 exceeds 500ms")
            check(aggregate["question_retrieve"]["p95_ms"] <= 1000, "question retrieval p95 exceeds 1000ms")
            check(aggregate["quick_verify"]["p95_ms"] <= 3000, "verification p95 exceeds 3000ms")
            check(report["primary_cohort_metrics"]["attempt_start"]["p95_ms"] <= 3000, "primary start p95 exceeds 3000ms")
            check(report["primary_cohort_metrics"]["attempt_submit"]["p95_ms"] <= 2000, "submit p95 exceeds 2000ms")
            print(f"PASS cohort={cohort}", flush=True)
        finally:
            manifest.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
