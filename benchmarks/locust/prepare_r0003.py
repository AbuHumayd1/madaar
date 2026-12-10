"""Explicit, one-time staging administration. Never starts Locust HTTP users.

Run only from an authenticated operator terminal. All subprocess output that may
contain private material is captured, never echoed, including on errors.
"""
import argparse
import base64
import json
import inspect
import os
import shlex
import shutil
import subprocess
import sys
import time
import uuid
import zlib
from pathlib import Path

from .scenario import Config, Fixture, HOST

SCOPE = ()  # Use only the operator's current linked context; remote guards remain mandatory.
CODE = "CAPACITY-V1-050-R0003"
PHASE = "startup"


def django_initialization_failure(error, environ):
    """Classify types/validator results only; never stringify remote exceptions."""
    from django.core.exceptions import ImproperlyConfigured
    from django.db import OperationalError, ProgrammingError, InterfaceError
    from django.db.migrations.exceptions import InconsistentMigrationHistory, NodeNotFoundError
    from config.benchmark_identity import activation_configuration
    frame = error.__traceback__
    database_frame = False
    while frame:
        database_frame |= frame.tb_frame.f_globals.get("__name__", "").startswith("django.db.")
        if frame.tb_frame.f_code is activation_configuration.__code__:
            values = frame.tb_frame.f_locals.get("values")
            if isinstance(values, dict):
                failures = activation_configuration_failures(values, environ)
                if failures == ["benchmark_policy_expired"]:
                    return "fixture_preflight_benchmark_policy_expired"
                if "benchmark_policy_missing" in failures or "benchmark_policy_invalid" in failures:
                    return "fixture_preflight_benchmark_policy_invalid"
                if failures:
                    return "fixture_preflight_benchmark_activation_mismatch"
            return "fixture_preflight_settings_configuration_failed"
        frame = frame.tb_next
    if isinstance(error, (InconsistentMigrationHistory, NodeNotFoundError)):
        return "fixture_preflight_schema_mismatch"
    if isinstance(error, ImproperlyConfigured) and database_frame:
        return "fixture_preflight_database_configuration_failed"
    if isinstance(error, (OperationalError, ProgrammingError, InterfaceError)):
        if error.args and error.args[0] in (1054, 1146):
            return "fixture_preflight_schema_mismatch"
        return "fixture_preflight_database_connection_failed"
    if isinstance(error, (ImproperlyConfigured, ImportError, SyntaxError, ValueError, KeyError)):
        return "fixture_preflight_settings_configuration_failed"
    return "fixture_preflight_django_initialization_unexpected"


from config.benchmark_identity import activation_configuration_failures

INITIALIZATION_CLASSIFIER_SOURCE = ("from urllib.parse import urlsplit\n"
    + "from config.benchmark_identity import SETTINGS_MODULE\n"
    + "from benchmarks.benchmark_grants import forbidden, validate_policy\n"
    + inspect.getsource(activation_configuration_failures) + "\n"
    + inspect.getsource(django_initialization_failure) + "\n")


class PreparationError(ValueError):
    """Fixed, non-secret category only; never a raw remote exception."""


SAFE_FAILURES = frozenset({"fixture_preflight_failed", "fixture_creation_failed",
    "fixture_exists_manifest_validation_failed", "fixture_exists_authorization_failed",
    "fixture_exists_manifest_transfer_failed", "railway_command_failed_state_unknown",
    "ssh_command_too_long_not_executed", "local_manifest_validation_failed",
    "fixture_preflight_bootstrap_failed", "fixture_preflight_railway_context_invalid",
    "fixture_preflight_policy_invalid", "fixture_preflight_signing_key_invalid",
    "fixture_preflight_django_classifier_failed", "fixture_preflight_model_import_failed",
    "fixture_preflight_origins_invalid", "fixture_preflight_database_binding_invalid",
    "fixture_preflight_fixture_opt_in_missing", "fixture_preflight_safety_guard_rejected",
    "fixture_preflight_private_directory_invalid", "fixture_preflight_institution_missing_or_ambiguous",
    "fixture_preflight_fixture_history_invalid", "fixture_preflight_remote_manifest_conflict",
    "fixture_preflight_r0003_inconsistent", "fixture_preflight_r0003_not_pristine",
    "fixture_preflight_r0003_manifest_missing_or_invalid", "fixture_preflight_r0002_missing",
    "fixture_preflight_benchmark_policy_expired", "fixture_preflight_benchmark_policy_invalid",
    "fixture_preflight_benchmark_activation_mismatch", "fixture_preflight_settings_configuration_failed",
    "fixture_preflight_database_connection_failed", "fixture_preflight_schema_mismatch",
    "fixture_preflight_django_initialization_unexpected", "fixture_preflight_database_configuration_failed"})
SAFE_FAILURES |= frozenset(reason.replace("r0003","target").replace("r0002","previous_generation")
                          for reason in SAFE_FAILURES)

# Executes inside the explicitly selected staging web container. No key is
# transferred to the load generator/operator process. Only captured SSH stdout
# carries the private manifest/grants over the authenticated encrypted channel.
REMOTE_PREPARE = r'''
import base64, contextlib, io, json, logging, os, sys, uuid
from pathlib import Path
logging.disable(logging.CRITICAL)
class PreflightReady(Exception):
    pass
failure_category = "fixture_preflight_bootstrap_failed"
try:
    cohort, generation = globals().get("COHORT", 50), globals().get("GENERATION", 3)
    assert (cohort,generation) in ((50,3),(100,1))
    target = f"R{generation:04d}"
    code = f"CAPACITY-V1-{cohort:03d}-{target}"
    if not __debug__:
        raise ValueError("Optimized administrative Python is forbidden.")
    from benchmarks.benchmark_grants import validate_policy, signing_key, main as issue
    failure_category = "fixture_preflight_railway_context_invalid"
    assert os.environ.get("RAILWAY_ENVIRONMENT_NAME") == "staging"
    assert os.environ.get("RAILWAY_SERVICE_NAME") == "school-assessment-platform"
    assert os.environ.get("RAILWAY_PUBLIC_DOMAIN") == "madaar-staging.example.invalid"
    assert os.environ.get("DJANGO_SETTINGS_MODULE") == "config.settings.benchmark_staging"
    assert os.environ.get("MADAAR_BENCHMARK_IDENTITY_ENABLED") == "1"
    failure_category = "fixture_preflight_policy_invalid"
    previous = json.loads(os.environ["MADAAR_BENCHMARK_POLICY"])
    validate_policy(previous, now=previous["iat"])
    assert previous["audience"] == "https://madaar-staging.example.invalid"
    assert all(os.environ.get("RAILWAY_" + key.upper() + "_ID") == value
               for key, value in previous["deployment"].items())
    failure_category = "fixture_preflight_signing_key_invalid"
    signing_key(os.environ["MADAAR_BENCHMARK_SIGNING_KEY"])
    assert os.environ["MADAAR_BENCHMARK_SIGNING_KEY"] != os.environ.get("DJANGO_SECRET_KEY")
    failure_category = "fixture_preflight_django_initialization_unexpected"
    try:
        import django
        django.setup()
    except Exception as error:
        # Set a distinct fallback BEFORE invoking the classifier. Never hide a
        # classifier bug behind the original initialization category again.
        failure_category = "fixture_preflight_django_classifier_failed"
        try:
            failure_category = django_initialization_failure(error, os.environ)
        except Exception as classifier_error:
            safe_types = {"NameError", "ImportError", "ModuleNotFoundError", "AttributeError",
                "TypeError", "ValueError", "KeyError", "ImproperlyConfigured", "OperationalError",
                "ProgrammingError", "InterfaceError", "RuntimeError"}
            print("MADAAR_INITIALIZATION:" + json.dumps({
                "exception_class":type(error).__name__ if type(error).__name__ in safe_types else "Other",
                "classifier_exception_class":type(classifier_error).__name__
                    if type(classifier_error).__name__ in safe_types else "Other",
                "branch":"classifier_failed"}),file=sys.stderr)
            raise
        raise
    failure_category = "fixture_preflight_model_import_failed"
    from django.conf import settings
    from django.core.management import call_command
    from django.db import transaction
    from django.contrib.auth.hashers import check_password
    from assessments.models import Assessment, QuickExamCredential, QuickExamSession
    from assessments.management.commands.seed_capacity_benchmark import SLUG, PREFIX, MARKER, private_directory, safety_guard
    from assessments.quick_sessions import _credential_valid
    from institutions.models import Institution
    from attempts.models import Attempt, Answer, AttemptGradingJob
    from results.models import Result
    from django.utils import timezone
    from benchmarks.quick_exam_capacity import load_manifest
    failure_category = "fixture_preflight_origins_invalid"
    assert settings.DEBUG is False
    assert settings.ALLOWED_HOSTS == ["madaar-staging.example.invalid"]
    assert settings.SECURE_SSL_REDIRECT
    failure_category = "fixture_preflight_database_binding_invalid"
    assert all(str(settings.DATABASES["default"][field.upper()]) == value
               for field, value in previous["database"].items())
    # Inspect before any filesystem creation, seeding or grant issuance.
    failure_category = "fixture_preflight_private_directory_invalid"
    private = Path(settings.BASE_DIR).resolve() / "benchmarks/.capacity"
    filename = f"quick_exam_{cohort}.json" if generation == 1 else f"quick_exam_{cohort}_r{generation:04d}.json"
    manifest = private / filename
    assert not any(p.is_symlink() for p in (private.parent, private, manifest))
    with transaction.atomic():
        failure_category = "fixture_preflight_institution_missing_or_ambiguous"
        institution = Institution.objects.select_for_update().get(slug=SLUG)
        prefix = PREFIX + f" / {cohort:03d} / "
        titles = list(Assessment.objects.filter(institution=institution, title__startswith=prefix)
                      .order_by("pk").values_list("title", flat=True))
        expected = [prefix + f"R{i:04d}" for i in range(1,generation)]
        failure_category = "fixture_preflight_r0003_inconsistent"
        matches = list(Assessment.objects.filter(quick_configuration__exam_code=code)[:2])
        existing = titles == expected + [prefix + target]
        current = matches[0] if len(matches)==1 and matches[0].institution_id==institution.pk else None
        print("MADAAR_PREFLIGHT:" + json.dumps({("r0003_exists" if cohort==50 else "fixture_exists"):bool(matches) or prefix+target in titles,
            "assessment_id":current.pk if current else None,"history_count":len(titles),
            "candidate_count":current.candidate_assignments.count() if current else None,
            "question_count":current.assessment_questions.count() if current else None,
            "attempt_count":Attempt.objects.filter(assessment=current).count() if current else None,
            "result_count":Result.objects.filter(assessment=current).count() if current else None,
            "remote_manifest_exists":manifest.is_file(),
            "remote_manifest_bytes":manifest.stat().st_size if manifest.is_file() else None}))
        failure_category = ("fixture_preflight_r0002_missing" if generation == 3 and titles == expected[:1]
                            else "fixture_preflight_fixture_history_invalid")
        assert titles in (expected, expected + [prefix + target])
        failure_category = "fixture_preflight_r0003_inconsistent"
        assert (existing and len(matches)==1 and matches[0].institution_id==institution.pk
                and matches[0].title==prefix+target) or (not existing and not matches)
        if existing:
            failure_category = "fixture_preflight_r0003_not_pristine"
            candidate = matches[0]
            assert candidate.candidate_assignments.count()==cohort and candidate.assessment_questions.count()==100
            assert not Attempt.objects.filter(assessment=candidate).exists()
            assert not Result.objects.filter(assessment=candidate).exists()
            assert not Answer.objects.filter(attempt__assessment=candidate).exists()
            assert not AttemptGradingJob.objects.filter(attempt__assessment=candidate).exists()
            assert not QuickExamSession.objects.filter(credential__configuration=candidate.quick_configuration).exists()
            failure_category = "fixture_preflight_r0003_manifest_missing_or_invalid"
            assert manifest.is_file() and not manifest.is_symlink()
            # Full credential/PIN and manifest validation below precedes grants.
        else:
            failure_category = "fixture_preflight_remote_manifest_conflict"
            assert not manifest.exists()
            if globals().get("PREFLIGHT_ONLY", False):
                raise PreflightReady()
            # The acknowledged staging workflow opts in only for this command,
            # after locked remote-state checks. Never changes Railway variables.
            prior_opt_in = os.environ.get("MADAAR_CAPACITY_FIXTURES_ALLOWED")
            try:
                failure_category = "fixture_preflight_railway_context_invalid"
                assert os.environ.get("RAILWAY_ENVIRONMENT_NAME") == "staging"
                assert os.environ.get("RAILWAY_SERVICE_NAME") == "school-assessment-platform"
                os.environ["MADAAR_CAPACITY_FIXTURES_ALLOWED"] = "1"
                failure_category = "fixture_preflight_safety_guard_rejected"
                safety_guard()
                failure_category = "fixture_creation_failed"
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    call_command("seed_capacity_benchmark", cohort_size=cohort, reset=bool(expected),
                                 stdout=io.StringIO(), stderr=io.StringIO())
            finally:
                if prior_opt_in is None:
                    os.environ.pop("MADAAR_CAPACITY_FIXTURES_ALLOWED", None)
                else:
                    os.environ["MADAAR_CAPACITY_FIXTURES_ALLOWED"] = prior_opt_in
    # on_commit has now published the manifest; never reset again on retries.
    failure_category = ("fixture_preflight_r0003_manifest_missing_or_invalid" if existing
                        else "fixture_exists_manifest_validation_failed")
    exam = Assessment.objects.get(institution=institution, title=prefix + target)
    assert exam.description == MARKER and exam.subject.code == "MADAAR-CAPACITY-V1"
    configuration = exam.quick_configuration
    assert configuration.exam_code == code and configuration.enabled
    assert exam.assessment_questions.count() == 100 and exam.candidate_assignments.count() == cohort
    assert list(exam.candidate_assignments.order_by("candidate__candidate_id")
                .values_list("candidate__candidate_id", flat=True)) == [f"CAP{i:04d}" for i in range(1, cohort+1)]
    assert not Attempt.objects.filter(assessment=exam).exists()
    assert not Answer.objects.filter(attempt__assessment=exam).exists()
    assert not AttemptGradingJob.objects.filter(attempt__assessment=exam).exists()
    assert not Result.objects.filter(assessment=exam).exists()
    assert not QuickExamSession.objects.filter(credential__configuration=configuration).exists()
    assert manifest.is_file() and not manifest.is_symlink()
    rows = load_manifest(manifest)
    assert len(rows) == cohort and all(row.exam_code == configuration.exam_code for row in rows)
    credentials = list(QuickExamCredential.objects.filter(configuration=configuration)
                       .select_related("candidate", "configuration__assessment__institution"))
    assert len(credentials) == cohort
    by_id = {credential.candidate.candidate_id: credential for credential in credentials}
    assert [row.candidate_id for row in rows] == [f"CAP{i:04d}" for i in range(1, cohort+1)]
    for row in rows:
        credential = by_id[row.candidate_id]
        assert credential.candidate.first_name == "Capacity" and credential.candidate.user_id is None
        assert _credential_valid(credential, timezone.now()) and check_password(row.pin, credential.pin_hash)
    if globals().get("PREFLIGHT_ONLY", False):
        raise PreflightReady()
    failure_category = "fixture_exists_authorization_failed"
    stem = f"locust{cohort}-{target.lower()}-" + uuid.uuid4().hex
    policy, authorization = manifest.parent / (stem + "-policy.json"), manifest.parent / (stem + "-grants.json")
    args = ["--manifest", str(manifest), "--audience", previous["audience"],
            "--policy-output", str(policy), "--authorization-output", str(authorization),
            "--lifetime-seconds", "3600"]
    for key, value in previous["deployment"].items():
        args.extend(["--" + key, value])
    for key, value in previous["database"].items():
        args.extend(["--database-" + key, value])
    assert issue(args) == 0
    failure_category = "fixture_exists_manifest_transfer_failed"
    materials = {"manifest": base64.b64encode(manifest.read_bytes()).decode(),
                 "policy": base64.b64encode(policy.read_bytes()).decode(),
                 "authorization": base64.b64encode(authorization.read_bytes()).decode()}
    print("MADAAR_VERIFIED:" + json.dumps({"assessment_id":exam.pk,"candidate_count":cohort,
        "question_count":100,"attempt_count":0,"result_count":0,"remote_manifest_exists":True,
        "remote_manifest_row_count":len(rows),"remote_manifest_bytes":manifest.stat().st_size,
        "manifest_matches_credentials":True}))
    print("MADAAR_PRIVATE:" + json.dumps(materials, separators=(",", ":")))
except PreflightReady:
    print("MADAAR_PREFLIGHT_READY")
except BaseException:
    if globals().get("COHORT",50)==100:
        failure_category = failure_category.replace("r0003", "target").replace("r0002", "previous_generation")
    print("MADAAR_FAILURE:" + failure_category, file=sys.stderr)
    sys.exit(2)
'''

REMOTE_PREPARE = INITIALIZATION_CLASSIFIER_SOURCE + REMOTE_PREPARE

REMOTE_CHECK = r'''
import json, logging, os, sys
logging.disable(logging.CRITICAL)
try:
    if not __debug__:
        raise ValueError("Optimized administrative Python is forbidden.")
    assert os.environ.get("RAILWAY_ENVIRONMENT_NAME") == "staging"
    assert os.environ.get("RAILWAY_SERVICE_NAME") == "school-assessment-platform"
    assert os.environ.get("DJANGO_SETTINGS_MODULE") == "config.settings.benchmark_staging"
    import django
    django.setup()
    from django.conf import settings
    from django.core.management import call_command
    from assessments.models import Assessment, QuickExamSession
    from attempts.models import Attempt
    from results.models import Result
    cohort, generation = globals().get("COHORT",50), globals().get("GENERATION",3)
    assert (cohort,generation) in ((50,3),(100,1))
    code = f"CAPACITY-V1-{cohort:03d}-R{generation:04d}"
    assert settings.BENCHMARK_IDENTITY_POLICY["run"] == EXPECTED_RUN
    assert settings.BENCHMARK_IDENTITY_POLICY["exam_code"] == code
    exam = Assessment.objects.get(institution__slug="madaar-capacity-benchmark-v1",
                                 quick_configuration__exam_code=code)
    assert exam.assessment_questions.count() == 100 and exam.candidate_assignments.count() == cohort
    assert not Attempt.objects.filter(assessment=exam).exists()
    assert not Result.objects.filter(assessment=exam).exists()
    assert not QuickExamSession.objects.filter(credential__configuration=exam.quick_configuration).exists()
    call_command("check", verbosity=0)
    print("MADAAR_READY")
except BaseException:
    print("staging_readiness_rejected", file=sys.stderr)
    sys.exit(2)
'''


def checked(command, *, data=None, timeout=180):
    result = subprocess.run(command, input=data, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        categories = [line.removeprefix("MADAAR_FAILURE:") for line in result.stderr.splitlines()
                      if line.startswith("MADAAR_FAILURE:")]
        category = categories[-1] if categories and categories[-1] in SAFE_FAILURES else "railway_command_failed_state_unknown"
        error = PreparationError(category)
        # Preserve only this fixed metadata schema, never raw command output.
        fields = {"r0003_exists", "assessment_id", "history_count", "candidate_count", "question_count",
                  "attempt_count", "result_count", "remote_manifest_exists", "remote_manifest_bytes"}
        for line in result.stdout.splitlines():
            if not line.startswith("MADAAR_PREFLIGHT:"):
                continue
            try:
                state = json.loads(line[len("MADAAR_PREFLIGHT:"):])
                if (isinstance(state,dict) and set(state) in (fields,(fields-{"r0003_exists"})|{"fixture_exists"})
                    and all(v is None or type(v) is bool or type(v) is int and 0<=v<=10**12
                            for v in state.values())):
                    error.metadata = state
            except (ValueError, TypeError):
                pass
        raise error
    return result.stdout


def ssh_command(cli, script):
    # A base64-only script exceeded cmd.exe's 8191-character batch limit.
    # Compress source (never credentials), and reject an oversize batch command
    # before execution rather than truncating or changing execution semantics.
    encoded = base64.b64encode(zlib.compress(script.encode(), 9)).decode()
    # Keep the encoded payload in its own argv slot: embedded double quotes in
    # the shell line pass through both cmd.exe and the npm batch shim on Windows.
    bootstrap = "import sys,base64,zlib;exec(zlib.decompress(base64.b64decode(sys.argv[1])))"
    command = [cli, "ssh", "python", "-B", "-c", bootstrap, encoded]
    if str(cli).lower().endswith((".cmd", ".bat")) and len(subprocess.list2cmdline(command)) + 512 >= 8191:
        raise PreparationError("ssh_command_too_long_not_executed")
    return command


def ssh(cli, script):
    return checked(ssh_command(cli, script), timeout=1200)


def latest(cli):
    value = json.loads(checked([cli, "deployment", "list", *SCOPE, "--limit", "1", "--json"]))
    if not isinstance(value, list):
        value = value["deployments"]
    if not value or not isinstance(value[0].get("id"), str):
        raise ValueError("Deployment metadata rejected.")
    return value[0]


def private_directory(root, cohort=50, run_label="r0003"):
    parent = root / "benchmarks/.capacity"
    if parent.is_symlink() or (parent.exists() and parent.resolve() != parent):
        raise ValueError("Private directory rejected.")
    parent.mkdir(mode=0o700, exist_ok=True)
    directory = parent / (f"locust{cohort}-{run_label}-" + uuid.uuid4().hex)
    directory.mkdir(mode=0o700)
    if os.name == "nt":
        sid = checked(["whoami", "/user", "/fo", "csv", "/nh"])
        import csv
        owner = next(csv.reader([sid.strip()]))[1]
        checked(["icacls", str(directory), "/inheritance:r", "/grant:r", "*" + owner + ":(OI)(CI)F"])
    return directory


def preparation_source(cohort=50, generation=3, *, read_only=False):
    if (cohort,generation) not in ((50,3),(100,1)):
        raise ValueError("Unsupported fixture profile.")
    return f"COHORT={cohort}\nGENERATION={generation}\nPREFLIGHT_ONLY={read_only!r}\n" + REMOTE_PREPARE


def prepare(cohort=50, generation=3):
    global PHASE
    PHASE = "offline_native_listing"
    preparation_source(cohort,generation)  # Reject unsupported profiles before any subprocess.
    config = Config(users=cohort)
    code = f"CAPACITY-V1-{cohort:03d}-R{generation:04d}"
    root = Path(__file__).resolve().parents[2]
    cli = shutil.which("railway.cmd") or shutil.which("railway")
    if not cli:
        raise ValueError("Railway CLI unavailable.")
    # Offline only: listing never fires the test_start event or creates users.
    listing = checked([sys.executable, "-m", "locust", "-f", str(Path(__file__).with_name("locustfile.py")), "--list"])
    if "Candidate" not in listing:
        raise ValueError("Native Locust listing rejected.")
    PHASE = "authenticated_staging_deployment_lookup"
    before = latest(cli)["id"]
    PHASE = "private_local_directory"
    directory = private_directory(root) if cohort==50 else private_directory(root,100,"r0004")
    PHASE = "staging_fixture_creation_and_private_transfer"
    output = ssh(cli, preparation_source(cohort,generation))
    PHASE = "fixture_exists_manifest_transfer_failed"
    lines = [line.removeprefix("MADAAR_PRIVATE:") for line in output.splitlines()
             if line.startswith("MADAAR_PRIVATE:")]
    if len(lines) != 1 or len(lines[0]) > 600000:
        raise ValueError("Private transfer rejected.")
    bundle = json.loads(lines[0])
    if set(bundle) != {"manifest", "policy", "authorization"}:
        raise ValueError("Private transfer rejected.")
    metadata = [json.loads(line[len("MADAAR_VERIFIED:"):]) for line in output.splitlines()
                if line.startswith("MADAAR_VERIFIED:")]
    if len(metadata) != 1:
        raise ValueError("Fixture verification missing.")
    paths = {}
    for key, limit in (("manifest", 65536), ("policy", 16384), ("authorization", 256000)):
        raw = base64.b64decode(bundle[key], validate=True)
        if not raw or len(raw) > limit:
            raise ValueError("Private transfer bound rejected.")
        paths[key] = directory / (key + ".json")
        descriptor = os.open(paths[key], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(raw)
    PHASE = "local_manifest_validation_failed"
    fixture = Fixture(config, paths["manifest"], paths["authorization"], True)
    policy = json.loads(paths["policy"].read_bytes())
    if policy != fixture.policy or policy["exam_code"] != code:
        raise ValueError("R0003 material rejected.")
    PHASE = "staging_policy_activation"
    checked([cli, "variable", "set", "MADAAR_BENCHMARK_POLICY", "--stdin", "--skip-deploys", *SCOPE],
            data=paths["policy"].read_text())
    # Reuse the currently deployed source/image, NOT the GitHub source/parked tree.
    PHASE = "staging_redeployment"
    checked([cli, "redeploy", *SCOPE, "--yes"], timeout=300)
    deadline = time.monotonic() + 900
    while time.monotonic() < deadline:
        deployment = latest(cli)
        if deployment["id"] != before:
            if deployment["status"] in ("FAILED", "CRASHED", "REMOVED", "SKIPPED"):
                raise ValueError("Staging deployment failed.")
            if deployment["status"] == "SUCCESS":
                break
        time.sleep(5)
    else:
        raise ValueError("Staging deployment deadline exceeded.")
    PHASE = "deployed_policy_and_pristine_state_validation"
    check = f"COHORT={cohort}\nGENERATION={generation}\nEXPECTED_RUN = " + repr(policy["run"]) + "\n" + REMOTE_CHECK
    if "MADAAR_READY" not in ssh(cli, check).splitlines():
        raise ValueError("Staging readiness rejected.")
    Fixture(config, paths["manifest"], paths["authorization"], True)
    report = {"result": "READY_WITHOUT_LOAD", "exam_code": code,
        "fixture_verification": metadata[0],
        "manifest_path": str(paths["manifest"]), "authorization_path": str(paths["authorization"]),
        "deployment_id": deployment["id"], "users": cohort, "spawn_rate": 5,
        "duration_seconds": 600, "exam_seconds": 300, "mode": "normal", "timeout_seconds": 15}
    print(json.dumps(report))
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--acknowledge-staging-preparation", action="store_true", required=True)
    parser.parse_args(argv)
    try:
        prepare()
        return 0
    except (Exception, KeyboardInterrupt) as exc:
        # Do not echo subprocess output, paths to remote files, environment or keys.
        category = str(exc) if isinstance(exc, PreparationError) and str(exc) in SAFE_FAILURES else PHASE
        print("Staging preparation stopped during " + category + ". Private output withheld; no load started. "
              "Do not reset again blindly; inspect the existing R0003 state privately.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
