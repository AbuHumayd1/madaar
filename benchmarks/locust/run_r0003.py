"""One explicitly authorized staging preparation/run/reconciliation. No retries of load or seed."""
import argparse
import inspect
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from types import SimpleNamespace

from . import prepare_r0003 as prep
from .scenario import Config, Fixture, HOST, save_digest, evidence_digest

PHASE = "startup"


def marker(output, prefix):
    lines = [line[len(prefix):] for line in output.splitlines() if line.startswith(prefix)]
    if len(lines) != 1:
        raise ValueError("remote_output_rejected")
    return json.loads(lines[0])


def deploy_policy(cli, policy):
    previous = prep.latest(cli)["id"]
    prep.checked([cli, "variable", "set", "MADAAR_BENCHMARK_POLICY", "--stdin", "--skip-deploys"], data=policy)
    prep.checked([cli, "redeploy", "--yes"], timeout=300)
    deadline = time.monotonic() + 900
    while time.monotonic() < deadline:
        deployment = prep.latest(cli)
        if deployment["id"] != previous:
            if deployment["status"] == "SUCCESS":
                return
            if deployment["status"] in ("FAILED", "CRASHED", "REMOVED", "SKIPPED"):
                raise ValueError("deployment_failed")
        time.sleep(5)
    raise ValueError("deployment_timeout")


def ensure_boot(cli):
    from config.benchmark_identity import activation_configuration_failures
    source = '''
import json,os,runpy,time,uuid
from urllib.parse import urlsplit
from benchmarks.benchmark_grants import forbidden,validate_policy
from config.benchmark_identity import SETTINGS_MODULE,activation_configuration
if (os.environ.get("RAILWAY_ENVIRONMENT_NAME") != "staging"
    or os.environ.get("RAILWAY_SERVICE_NAME") != "school-assessment-platform"
    or os.environ.get("DJANGO_SETTINGS_MODULE") != SETTINGS_MODULE):
    raise RuntimeError()
'''
    source += prep.INITIALIZATION_CLASSIFIER_SOURCE
    source += '''
values = None
try:
    values = runpy.run_module(SETTINGS_MODULE)
except Exception as error:
    category = django_initialization_failure(error, os.environ)
    if category != "fixture_preflight_benchmark_policy_expired":
        print("MADAAR_FAILURE:"+category, file=__import__("sys").stderr)
        raise SystemExit(2)
    frame = error.__traceback__
    while frame:
        if frame.tb_frame.f_code is activation_configuration.__code__:
            values = frame.tb_frame.f_locals.get("values")
            break
        frame = frame.tb_next
if values is None:
    raise RuntimeError()
failures = activation_configuration_failures(values,os.environ)
policy = None
if failures == ["benchmark_policy_expired"]:
    fresh = json.loads(os.environ["MADAAR_BENCHMARK_POLICY"])
    now = int(time.time())
    fresh = {**fresh,"run":str(uuid.uuid4()),"iat":now,"exp":now+3600}
    policy = json.dumps(fresh,separators=(",",":"))
    activation_configuration(values,{**os.environ,"MADAAR_BENCHMARK_POLICY":policy})
elif failures:
    raise RuntimeError()
else:
    activation_configuration(values)
print("BOOT:"+json.dumps({"policy":policy}))
'''
    policy = marker(prep.ssh(cli, source), "BOOT:")["policy"]
    if policy:
        deploy_policy(cli, policy)
    prep.checked([cli, "ssh", "python", "manage.py", "check"])


REMOTE_RECONCILE = '''
import json,os
if (os.environ.get("RAILWAY_ENVIRONMENT_NAME") != "staging"
    or os.environ.get("RAILWAY_SERVICE_NAME") != "school-assessment-platform"
    or os.environ.get("DJANGO_SETTINGS_MODULE") != "config.settings.benchmark_staging"):
    raise RuntimeError()
import django
django.setup()
from django.db.models import Count,F
from assessments.models import Assessment
from attempts.models import Attempt,Answer,AnswerSelection,AttemptGradingJob,AttemptQuestion,AttemptQuestionOption
from attempts.integrity import SUPPORTED_SIGNALS
from results.models import Result,ResultQuestion
from audit.models import AuditEvent
cohort = globals().get("COHORT",50)
code = globals().get("EXAM_CODE","CAPACITY-V1-050-R0003")
assert (cohort,code) in ((50,"CAPACITY-V1-050-R0003"),(100,"CAPACITY-V1-100-R0001"))
exam = Assessment.objects.get(institution__slug="madaar-capacity-benchmark-v1",
    quick_configuration__exam_code=code)
attempts = Attempt.objects.filter(assessment=exam)
ids = list(attempts.values_list("pk",flat=True))
answers = Answer.objects.filter(attempt__assessment=exam)
selections = AnswerSelection.objects.filter(answer__attempt__assessment=exam)
results = Result.objects.filter(assessment=exam)
jobs = AttemptGradingJob.objects.filter(attempt__assessment=exam)
expected = set(exam.candidate_assignments.values_list("candidate_id",flat=True))
report = {
 "attempt_count":attempts.count(),
 "duplicate_candidates":attempts.values("candidate_id").annotate(n=Count("id")).filter(n__gt=1).count(),
 "expected_candidates_match":set(attempts.values_list("candidate_id",flat=True)) == expected and len(expected)==cohort,
 "submitted_count":attempts.filter(status="submitted",submitted_at__isnull=False).count(),
 "answer_count":answers.count(),
 "selection_count":selections.count(),
 "attempts_with_100_answers":attempts.annotate(n=Count("answers")).filter(n=100).count(),
 "attempts_with_100_snapshots":attempts.annotate(n=Count("attempt_questions")).filter(n=100).count(),
 "answers_with_one_selection":answers.annotate(n=Count("selections")).filter(n=1).count(),
 "result_count":results.count(),
 "result_question_count":ResultQuestion.objects.filter(result__assessment=exam).count(),
 "results_with_100_questions":results.annotate(n=Count("questions")).filter(n=100).count(),
 "invalid_result_snapshots":ResultQuestion.objects.filter(result__assessment=exam).exclude(
      attempt_question__attempt_id=F("result__attempt_id")).count(),
 "completed_jobs":jobs.filter(state="completed",completed_at__isnull=False).count(),
 "unfinished_jobs":jobs.exclude(state="completed").count(),
 "invalid_result_ownership":results.exclude(candidate_id=F("attempt__candidate_id"),
      institution_id=F("attempt__institution_id"),assessment_id=F("attempt__assessment_id")).count(),
 "interruption_events":AuditEvent.objects.filter(institution=exam.institution,
      resource_type="attempts.attempt",resource_id__in=[str(i) for i in ids],
      event_type__in=["page_hidden","navigation_attempt"]).count(),
 "unexpected_integrity_events":AuditEvent.objects.filter(institution=exam.institution,
      resource_type="attempts.attempt",resource_id__in=[str(i) for i in ids],
      event_type__in=SUPPORTED_SIGNALS-{"window_focus"}).count(),
 "invalid_option_questions":selections.exclude(option__question_id=F("answer__question_id")).count(),
 "unexpected_attempt_tenants":attempts.exclude(institution_id=exam.institution_id).count(),
}
snapshots = set(AttemptQuestion.objects.filter(attempt__assessment=exam).values_list("attempt_id","question_id"))
report["answers_outside_snapshots"] = sum((a,q) not in snapshots
    for a,q in answers.values_list("attempt_id","question_id"))
option_snapshots = set(AttemptQuestionOption.objects.filter(attempt_question__attempt__assessment=exam)
    .values_list("attempt_question__attempt_id","attempt_question__question_id","option_id"))
report["selections_outside_snapshots"] = sum((a,q,o) not in option_snapshots for a,q,o in
    selections.values_list("answer__attempt_id","answer__question_id","option_id"))
stored = {}
for answer in answers.prefetch_related("selections"):
    stored.setdefault(str(answer.attempt_id),{})[answer.question_id] = [s.option_id for s in answer.selections.all()]
stored_evidence = {attempt:{"count":len(saved),"digest":save_digest(saved)} for attempt,saved in stored.items()}
expected_digest = globals().get("EXPECTED_SAVES_DIGEST")
expected_count = globals().get("EXPECTED_SAVE_COUNT")
if expected_digest is None:
    expected = globals().get("EXPECTED_SAVES",{})
    expected_digest,expected_count = evidence_digest(expected),len(expected)
report["acknowledged_save_mismatches"] = int(evidence_digest(stored_evidence) != expected_digest)
report["save_evidence_complete"] = expected_count == len(ids)
print("RECONCILIATION:"+json.dumps(report,sort_keys=True))
'''

REMOTE_RECONCILE = inspect.getsource(evidence_digest) + "\n" + REMOTE_RECONCILE


def reconciliation_source(summary, users, code):
    evidence = summary.get("save_evidence",{}) if summary else {}
    return ("import hashlib,json\n"+inspect.getsource(save_digest)
        + f"\nEXPECTED_SAVES_DIGEST={evidence_digest(evidence)!r}\nEXPECTED_SAVE_COUNT={len(evidence)}\n"
        + f"COHORT={users}\nEXAM_CODE={code!r}\n"+REMOTE_RECONCILE)


def classify(summary, server, users=50):
    if users not in (50,100):
        raise ValueError("Unsupported cohort.")
    prefix = f"CAPACITY_{users}"
    if not summary or not server:
        return prefix+"_ENVIRONMENT_FAIL"
    valid = (server["attempt_count"] == server["submitted_count"] == server["result_count"]
             == server["completed_jobs"] == server["attempts_with_100_answers"]
             == server["attempts_with_100_snapshots"] == server["results_with_100_questions"] == users
             and server["answer_count"] == server["selection_count"]
             == server["answers_with_one_selection"] == server["result_question_count"] == users*100
             and server["expected_candidates_match"]
             and not any(server[k] for k in ("duplicate_candidates", "unfinished_jobs",
                 "invalid_result_ownership", "interruption_events", "invalid_option_questions",
                 "unexpected_attempt_tenants", "answers_outside_snapshots", "acknowledged_save_mismatches",
                 "invalid_result_snapshots","unexpected_integrity_events","selections_outside_snapshots"))
             and server["save_evidence_complete"])
    if not valid or summary["candidates"].get("answer_saves_accepted") != server["answer_count"]:
        return prefix+"_CORRECTNESS_FAIL"
    return prefix+"_PASS" if summary["result"] == "PERFORMANCE_MET" else prefix+"_PERFORMANCE_FAIL"


def run(users=50, generation=3, run_label="r0003"):
    global PHASE
    prep.preparation_source(users,generation)
    if (users,run_label) not in ((50,"r0003"),(100,"r0004")):
        raise ValueError("Unsupported run.")
    config = Config(users=users)
    prefix = f"CAPACITY_{users}"
    cli = shutil.which("railway.cmd") or shutil.which("railway")
    if not cli:
        raise ValueError()
    PHASE = "staging_bootability"
    ensure_boot(cli)
    PHASE = "fixture_preparation"
    prepared = prep.prepare() if users==50 else prep.prepare(users,generation)
    PHASE = "local_material_validation"
    manifest = Path(prepared["manifest_path"])
    authorization = Path(prepared["authorization_path"])
    # All private runtime material lives in the ACL-protected directory. Replace
    # the stale canonical local manifest only after fresh transfer/validation.
    filename = f"quick_exam_{users}.json" if generation==1 else f"quick_exam_{users}_r{generation:04d}.json"
    canonical = Path(__file__).resolve().parents[2] / "benchmarks/.capacity" / filename
    if canonical.is_symlink():
        raise ValueError()
    if canonical.exists():
        canonical.replace(manifest.parent / f"stale-local-{run_label}.json")
    # Create empty first, restrict its ACL before writing any private bytes.
    with canonical.open("xb"):
        pass
    if os.name == "nt":
        import csv
        owner = next(csv.reader([prep.checked(["whoami", "/user", "/fo", "csv", "/nh"]).strip()]))[1]
        prep.checked(["icacls", str(canonical), "/inheritance:r", "/grant:r", "*"+owner+":F"])
    else:
        canonical.chmod(0o600)
    canonical.write_bytes(manifest.read_bytes())
    if canonical.read_bytes() != manifest.read_bytes():
        raise ValueError()
    Fixture(config, manifest, authorization, True)
    env = dict(os.environ, MADAAR_LOAD_MANIFEST=str(manifest), MADAAR_LOAD_AUTHORIZATION=str(authorization))
    Fixture.runtime(config, True, dict(env))
    command = [sys.executable, "-m", "locust", "-f", "benchmarks/locust/locustfile.py",
        "--headless", "--host", HOST, "--users", str(users), "--spawn-rate", "5", "--run-time", "10m",
        "--exam-mode", "normal", "--exam-seconds", "300", "--request-timeout", "15",
        "--acknowledge-isolated-staging", "--csv", str(manifest.parent / f"locust{users}"), "--csv-full-history"]
    # Capture raw engine output privately: export only the sanitized suite summary.
    PHASE = f"locust_{users}"
    print(json.dumps({"phase":PHASE,"run_label":run_label.upper(),"users":users,"spawn_rate":5,"duration_seconds":600}),flush=True)
    try:
        result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=780)
    except subprocess.TimeoutExpired as error:
        output = error.stdout or ""
        result = SimpleNamespace(stdout=output.decode(errors="replace") if isinstance(output,bytes) else output,
                                 returncode=124)
    summaries = []
    for line in result.stdout.splitlines():
        try:
            item = json.loads(line)
            if item.get("correctness") == "SERVER_RECONCILIATION_REQUIRED":
                summaries.append(item)
        except (ValueError, AttributeError):
            pass
    summary = summaries[-1] if summaries else None
    PHASE = "server_reconciliation"
    report = {"locust":summary,"server":None,"locust_exit_code":result.returncode,
              "classification":prefix+"_ENVIRONMENT_FAIL","run_label":run_label.upper(),
              "exam_code":prepared.get("exam_code"),"cohort":users,"question_count":100}
    artifact = manifest.parent / "report.json"
    artifact.write_text(json.dumps(report,sort_keys=True))
    reconciliation = reconciliation_source(summary,users,prepared.get("exam_code",prep.CODE))
    try:
        server = marker(prep.ssh(cli, reconciliation), "RECONCILIATION:")
        report["server"] = server
        report["classification"] = classify(summary, server,users)
    except Exception:
        pass  # Keep the Locust evidence even when authenticated reconciliation fails.
    if result.returncode and report["classification"] == prefix+"_PASS":
        report["classification"] = prefix+"_ENVIRONMENT_FAIL"
    artifact.write_text(json.dumps(report,sort_keys=True))
    print(json.dumps(report,sort_keys=True))
    print(report["classification"])
    return 0 if report["classification"] == prefix+"_PASS" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--acknowledge-create-and-run-staging-50", action="store_true", required=True)
    parser.parse_args()
    try:
        return run()
    except (Exception, KeyboardInterrupt) as error:
        reason = str(error) if isinstance(error,prep.PreparationError) and str(error) in prep.SAFE_FAILURES else "operation_failed"
        report = {"phase":PHASE,"preparation_phase":prep.PHASE,"reason":reason}
        if isinstance(error,prep.PreparationError) and hasattr(error,"metadata"):
            report["remote_state"] = error.metadata
        print(json.dumps(report))
        print("CAPACITY_50_ENVIRONMENT_FAIL")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
