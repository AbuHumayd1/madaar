"""Read-only R0003 inspection. Never calls prepare/reset, issues grants or sends HTTP."""
import json
import base64
import hashlib
import os
import re
import shutil
import subprocess
import sys
import zlib
from pathlib import Path

from .prepare_r0003 import CODE, ssh_command
from benchmarks.quick_exam_capacity import load_manifest

# Omit --service so Railway uses the operator's current linked service. Remote
# guards reject anything other than the staging Django web service before DB reads.
READ_SCOPE = ("--project", "considerate-alignment", "--environment", "staging")


REMOTE_DIAGNOSTIC = r'''
import contextlib, hashlib, io, json, logging, os, re, sys
from pathlib import Path
logging.disable(logging.CRITICAL)
phase = "deployment_guard"
try:
    if not __debug__:
        raise ValueError()
    assert os.environ.get("RAILWAY_ENVIRONMENT_NAME") == "staging"
    assert os.environ.get("RAILWAY_SERVICE_NAME") == "school-assessment-platform"
    assert os.environ.get("RAILWAY_PUBLIC_DOMAIN") == "madaar-staging.example.invalid"
    from benchmarks.benchmark_grants import forbidden
    opt_in = os.environ.get("MADAAR_CAPACITY_FIXTURES_ALLOWED", "").lower() in ("1", "true", "yes")
    dedicated = os.environ.get("DJANGO_SETTINGS_MODULE") == "config.settings.benchmark_staging"
    identity_enabled = os.environ.get("MADAAR_BENCHMARK_IDENTITY_ENABLED") == "1"
    os.environ.pop("MADAAR_BENCHMARK_IDENTITY_ENABLED", None)
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.production"
    phase = "django_startup"
    import django
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        django.setup()
    from django.conf import settings
    assert settings.DEBUG is False and settings.SECURE_SSL_REDIRECT
    assert settings.ALLOWED_HOSTS == ["madaar-staging.example.invalid"]
    db = settings.DATABASES["default"]
    for field in ("HOST", "NAME"):
        assert not forbidden(str(db[field]))
        fingerprint = os.environ.get("MADAAR_PRODUCTION_DATABASE_" + field)
        assert not fingerprint or str(db[field]) != fingerprint
    assert db["ENGINE"] == "django.db.backends.mysql"
    from django.db import connection, transaction
    from assessments.models import Assessment, QuickExamCredential, QuickExamSession
    from attempts.models import Attempt, Answer, AttemptGradingJob
    from results.models import Result
    from benchmarks.quick_exam_capacity import load_manifest
    from django.contrib.auth.hashers import check_password
    from assessments.quick_services import _credential_valid
    from django.utils import timezone
    phase = "read_only_fixture_inspection"
    # Enforce a read-only MySQL transaction as well as using only ORM reads.
    with connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION READ ONLY")
    with transaction.atomic():
        history_rows = list(Assessment.objects.filter(institution__slug="madaar-capacity-benchmark-v1",
            title__startswith="Madaar Capacity V1 / 050 / ").order_by("pk").values("id", "title"))
        history = [{"id": row["id"], "generation": row["title"][-5:]
            if re.fullmatch(r"Madaar Capacity V1 / 050 / R[0-9]{4}", row["title"]) else "unexpected"}
            for row in history_rows]
        matches = list(Assessment.objects.filter(institution__slug="madaar-capacity-benchmark-v1",
            title="Madaar Capacity V1 / 050 / R0003").select_related("quick_configuration"))
        assert len(matches) <= 1
        report = {"latest_generation": history[-1]["generation"] if history else None,
                  "history": history, "r0003_exists": bool(matches), "fixture_opt_in": opt_in,
                  "dedicated_settings": dedicated,
                  "benchmark_identity_enabled": identity_enabled}
        report |= {k: None for k in ("assessment_id", "exam_code", "candidate_count", "question_count",
            "attempt_count", "result_count", "answer_count", "grading_job_count", "session_count", "pristine")}
        private = Path(settings.BASE_DIR).resolve() / "benchmarks/.capacity"
        path = private / "quick_exam_50_r0003.json"
        safe_path = not private.is_symlink() and not private.parent.is_symlink() and not path.is_symlink()
        report["remote_manifest_exists"] = path.is_file() if safe_path else None
        report["remote_manifest_readable"] = False
        report["remote_manifest_bytes"] = path.stat().st_size if report["remote_manifest_exists"] else None
        report["remote_manifest_row_count"] = None
        report["local_manifest_metadata_match"] = None
        report["local_remote_manifest_bytes_match"] = None
        report["remote_manifest_matches_credentials"] = None
        report["remote_authorization_file_count"] = None
        try:
            if safe_path and private.is_dir():
                report["remote_authorization_file_count"] = sum(1 for p in private.iterdir()
                    if p.name.startswith("locust50-r0003-") and p.name.endswith("-grants.json") and p.is_file())
        except OSError:
            pass
        if matches:
            exam = matches[0]
            configuration = getattr(exam, "quick_configuration", None)
            safe_code = configuration.exam_code if configuration and re.fullmatch(
                r"CAPACITY-V1-050-R[0-9]{4}", configuration.exam_code) else None
            report |= dict(assessment_id=exam.pk, exam_code=safe_code,
                candidate_count=exam.candidate_assignments.count(), question_count=exam.assessment_questions.count(),
                attempt_count=Attempt.objects.filter(assessment=exam).count(),
                result_count=Result.objects.filter(assessment=exam).count(),
                answer_count=Answer.objects.filter(attempt__assessment=exam).count(),
                grading_job_count=AttemptGradingJob.objects.filter(attempt__assessment=exam).count(),
                session_count=QuickExamSession.objects.filter(credential__configuration=configuration).count()
                    if configuration else None)
            credentials = {c.candidate.candidate_id: c for c in QuickExamCredential.objects.filter(
                configuration=configuration).select_related("candidate", "configuration__assessment__institution")}
            report["configuration_enabled"] = bool(configuration and configuration.enabled)
            report["credential_count"] = len(credentials)
            public_rows = [[safe_code, candidate_id] for candidate_id in exam.candidate_assignments
                .order_by("candidate__candidate_id").values_list("candidate__candidate_id", flat=True)]
            public_digest = hashlib.sha256(json.dumps(public_rows, separators=(",", ":")).encode()).hexdigest()
            report["local_manifest_metadata_match"] = public_digest == globals().get("LOCAL_PUBLIC_DIGEST")
            report["pristine"] = (report["candidate_count"] == 50 and report["question_count"] == 100
                and report["attempt_count"] == 0 and report["result_count"] == 0
                and report["session_count"] == 0 and report["exam_code"] == "CAPACITY-V1-050-R0003"
                and report["configuration_enabled"] and len(credentials) == 50
                and all(_credential_valid(c, timezone.now()) for c in credentials.values()))
            if report["remote_manifest_exists"]:
                try:
                    rows = load_manifest(path)
                    report["remote_manifest_row_count"] = len(rows)
                    report["local_remote_manifest_bytes_match"] = hashlib.sha256(path.read_bytes()).hexdigest() == globals().get("LOCAL_FILE_DIGEST")
                    report["remote_manifest_readable"] = True
                    report["remote_manifest_matches_credentials"] = (len(rows) == len(credentials) == 50
                        and [r.candidate_id for r in rows] == [f"CAP{i:04d}" for i in range(1,51)]
                        and all(r.exam_code == report["exam_code"] and r.candidate_id in credentials
                            and check_password(r.pin, credentials[r.candidate_id].pin_hash) for r in rows))
                except Exception:
                    report["remote_manifest_matches_credentials"] = False
    if not report["r0003_exists"]:
        report["status"] = "R0003_REMOTE_ABSENT"
    elif (not report["pristine"] or not report["local_manifest_metadata_match"]
          or report["remote_manifest_exists"] and (not report["remote_manifest_matches_credentials"]
                                                  or not report["local_remote_manifest_bytes_match"])):
        report["status"] = "R0003_NOT_PRISTINE_STOP"
    else:
        report["status"] = "R0003_PRISTINE_RECOVERY_SAFE"
    # Recovery-safe means existing fixture metadata is pristine and corresponds
    # to the local copy. It is not permission to issue grants or start a load.
    keys = ("status", "r0003_exists", "assessment_id", "exam_code", "candidate_count", "question_count",
        "attempt_count", "result_count", "remote_manifest_exists", "remote_manifest_bytes",
        "remote_manifest_row_count", "local_manifest_metadata_match", "local_remote_manifest_bytes_match",
        "configuration_enabled", "credential_count", "session_count")
    print("MADAAR_DIAGNOSTIC:" + json.dumps({k: report.get(k) for k in keys}, separators=(",", ":")))
except BaseException as exc:
    safe_errors = {"AssertionError", "ImportError", "ModuleNotFoundError", "OperationalError", "ProgrammingError",
                   "PermissionError", "FileNotFoundError", "ValueError", "TypeError", "KeyError"}
    kind = type(exc).__name__
    print("MADAAR_DIAGNOSTIC:" + json.dumps({"inspection_failed": phase,
        "error_category": kind if kind in safe_errors else "remote_inspection_error", "r0003_exists": None}))
'''


def local_metadata(root):
    """Read manifests internally, return only allowlisted non-secret metadata."""
    parent = root / "benchmarks/.capacity"
    result = {"inspection": "available", "r0003_manifests": [], "preparation_directories": 0}
    try:
        if parent.is_symlink() or (parent.exists() and parent.resolve() != parent):
            raise OSError()
        entries = list(os.scandir(parent))
        candidates = []
        for item in entries:
            if item.is_symlink():
                continue
            if item.name == "quick_exam_50_r0003.json" and item.is_file(follow_symlinks=False):
                candidates.append(Path(item.path))
            if item.name.startswith("locust50-r0003-") and item.is_dir(follow_symlinks=False):
                result["preparation_directories"] += 1
                with os.scandir(item.path) as children:
                    for child in children:
                        if child.name == "manifest.json" and child.is_file(follow_symlinks=False):
                            candidates.append(Path(child.path))
        for path in candidates:
            metadata = {"path": str(path.relative_to(root)), "bytes": path.stat().st_size}
            try:
                rows = load_manifest(path)
                metadata.update(row_count=len(rows), matches_r0003=len(rows) == 50
                                and all(row.exam_code == CODE for row in rows))
            except Exception:
                metadata["matches_r0003"] = False
            result["r0003_manifests"].append(metadata)
    except FileNotFoundError:
        result["inspection"] = "directory_absent"
    except OSError:
        result["inspection"] = "access_denied_or_unavailable"
    return result


def infer(remote, local):
    if remote.get("r0003_exists") is None:
        return "remote_state_unknown_no_recovery_authorized"
    if not remote["r0003_exists"]:
        return "no_committed_r0003_creation_or_transport_failed_before_commit"
    if not remote.get("pristine"):
        return "existing_r0003_not_pristine_stop"
    if not remote.get("remote_manifest_exists"):
        if any(item.get("matches_r0003") for item in local["r0003_manifests"]):
            return "local_r0003_material_requires_db_credential_validation_no_reseed"
        return "existing_fixture_manifest_missing_no_pin_reconstruction_or_reset"
    if not remote.get("remote_manifest_matches_credentials"):
        return "existing_manifest_unverified_stop"
    if any(item.get("matches_r0003") for item in local["r0003_manifests"]):
        return "existing_r0003_local_material_present_validate_before_authorization"
    return "existing_r0003_recoverable_by_existing_manifest_transfer_only"


def direct_payload(root=None):
    """Source plus non-secret fingerprints only; no PINs are sent in argv."""
    root = root or Path(__file__).resolve().parents[2]
    path = root / "benchmarks/.capacity/quick_exam_50_r0003.json"
    if path.is_symlink() or path.parent.is_symlink() or path.parent.resolve() != path.parent:
        raise ValueError("Local manifest path rejected.")
    rows = load_manifest(path)
    expected = [f"CAP{i:04d}" for i in range(1, 51)]
    if len(rows) != 50 or [r.candidate_id for r in rows] != expected or any(r.exam_code != CODE for r in rows):
        raise ValueError("Local R0003 metadata rejected.")
    with path.open("rb") as stream:
        raw = stream.read(65537)
    if len(raw) > 65536:
        raise ValueError("Local manifest bound rejected.")
    public = [[row.exam_code, row.candidate_id] for row in rows]
    digest = hashlib.sha256(json.dumps(public, separators=(",", ":")).encode()).hexdigest()
    source = ("LOCAL_PUBLIC_DIGEST = " + repr(digest) + "\nLOCAL_FILE_DIGEST = "
              + repr(hashlib.sha256(raw).hexdigest()) + "\n" + REMOTE_DIAGNOSTIC)
    return base64.b64encode(zlib.compress(source.encode(), 9)).decode()


def failure_reason(output, exit_code):
    """Classify, never echo, CLI/SSH output (which can include private paths)."""
    text = re.sub(r"\s+", " ", re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", output)).lower()
    cases = ((r"unable to get home directory", "railway_home_directory_unavailable"),
             (r"no registered ssh keys|no ssh keys registered|ssh key.{0,80}not registered", "ssh_key_not_registered"),
             (r"no ssh keys found|could not find.{0,40}ssh key", "ssh_key_unavailable"),
             (r"host key verification failed|remote host identification has changed", "ssh_host_key_verification_failed"),
             (r"permission denied \(publickey|authentication failed.{0,30}publickey", "ssh_public_key_authentication_failed"),
             (r"command line is too long|winerror 206|filename or extension is too long", "windows_command_length_failure"),
             (r"syntax of the command is incorrect|not recognized as an internal or external command|"
              r"not recognized as the name of a cmdlet|filename, directory name, or volume label syntax|"
              r"system cannot find the (?:file|path) specified|not a valid win32 application|access is denied", "windows_invocation_or_argument_failure"),
             (r"unexpected argument|unrecognized (?:option|argument|subcommand)|unknown (?:option|flag|command)|"
              r"invalid value.{0,80}(?:--|-s|-e|-p)|required arguments? (?:were|was) not provided|"
              r"found argument.{0,100}wasn't expected|a value is required for", "railway_cli_invocation_or_flag_error"),
             (r"(?:project|environment|service)(?: id)?[^.;]{0,100}(?:not found|does not exist|could not be found)|"
              r"(?:could not|cannot|unable to|failed to) (?:find|resolve|select|parse).{0,100}(?:project|environment|service)|"
              r"not linked to (?:a |any )?(?:project|environment|service)|no (?:project|environment|service) (?:linked|selected)|"
              r"no linked (?:project|environment|service)",
              "railway_target_resolution_failed"),
             (r"no active deployment|no running (?:deployment|instance|service)|no deployments? found|"
              r"service.{0,80}(?:not running|is stopped)|deployment.{0,80}(?:not running|is stopped)|"
              r"no (?:active |available )?deployment instance|no deployment found|service has no deployments|"
              r"service.{0,60}not deployed|deployment not found", "staging_active_instance_unavailable"),
             (r"ssh.{0,100}(?:not (?:available|supported|enabled)|unavailable|disabled)|"
              r"(?:does not|doesn't) support ssh", "staging_ssh_unavailable"),
             (r"python(?:3(?:\.\d+)?)?: (?:not found|command not found)|python.{0,30}no such file or directory", "remote_python_unavailable"),
             (r"syntaxerror|unterminated quoted string|unexpected eof|unexpected token|unmatched.{0,20}quote", "remote_command_or_python_syntax_error"),
             (r"traceback \(most recent call last\)|modulenotfounderror|importerror|nameerror|indexerror|"
              r"binascii\.error|zlib\.error", "remote_python_command_failed"),
             (r"could not resolve|failed to resolve|failed to lookup|dns error|name resolution|"
              r"getaddrinfo|no such host is known", "network_dns_failure"),
             (r"certificate verify failed|invalid peer certificate|tls handshake|ssl certificate", "network_tls_failure"),
             (r"connection timed out|operation timed out|connect timeout", "ssh_connection_timeout"),
             (r"connection refused", "ssh_connection_refused"),
             (r"connection reset|network is unreachable|network unreachable|error sending request|"
              r"failed to connect|connection closed|connection aborted", "network_connection_failure"),
             (r"unauthori[sz]ed|not authorized|not authenticated|not logged in|please log ?in|login required|"
              r"invalid (?:api )?token|token.{0,30}expired|authentication (?:failed|required)|forbidden", "railway_api_authentication_required"),
             (r"failed to (?:execute|spawn).{0,30}ssh|ssh executable.{0,30}not found", "local_ssh_launch_failed"),
             (r"permission denied", "access_denied_unspecified"))
    for pattern, reason in cases:
        if re.search(pattern, text):
            return reason
    return "ssh_returned_no_diagnostic_marker" if exit_code == 0 else "railway_or_ssh_failed_unclassified"


def sanitized_failure(output, exit_code):
    """Reparse captured text only. Diagnostic prose is fixed, never extracted."""
    category = failure_reason(output, exit_code)
    descriptions = {
        "railway_api_authentication_required": "Railway reported an authentication or access denial.",
        "railway_target_resolution_failed": "Railway could not resolve the selected project, environment or service.",
        "staging_active_instance_unavailable": "No running service/deployment instance was available.",
        "staging_ssh_unavailable": "SSH is unavailable or unsupported for the selected target.",
        "remote_command_or_python_syntax_error": "The remote shell or Python rejected command syntax.",
        "remote_python_command_failed": "Remote Python reported an execution/import/decoding failure.",
        "remote_python_unavailable": "The requested remote Python executable was unavailable.",
        "windows_invocation_or_argument_failure": "Windows could not invoke or parse the command/path.",
        "windows_command_length_failure": "Windows rejected the command length.",
        "network_dns_failure": "Host-name resolution failed.",
        "network_tls_failure": "TLS certificate verification or negotiation failed.",
        "network_connection_failure": "A network connection failed or closed unexpectedly.",
        "ssh_connection_timeout": "The connection timed out.",
        "ssh_connection_refused": "The remote connection was refused.",
        "railway_cli_invocation_or_flag_error": "Railway rejected command arguments, flags or usage.",
        "ssh_key_not_registered": "Railway did not find a registered SSH key.",
        "ssh_key_unavailable": "No usable local SSH key was found.",
        "ssh_host_key_verification_failed": "SSH host-key verification failed; no trust setting was changed.",
        "ssh_public_key_authentication_failed": "SSH public-key authentication failed.",
        "local_ssh_launch_failed": "The local SSH executable could not be launched.",
        "access_denied_unspecified": "Access was denied; the capture does not identify which permission boundary failed.",
        "railway_home_directory_unavailable": "Railway could not access its local home/config directory.",
        "ssh_returned_no_diagnostic_marker": "SSH returned success without the expected inspection output.",
        "railway_or_ssh_failed_unclassified": "Captured output still does not match a recognized error signature.",
    }
    return {"category": category, "diagnostic": descriptions[category],
            "railway_exit_code": exit_code, "r0003_exists": None}


def parse_direct_output(output, exit_code):
    cleaned = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", output)
    lines = [line.removeprefix("MADAAR_DIAGNOSTIC:") for line in cleaned.splitlines()
             if line.startswith("MADAAR_DIAGNOSTIC:")]
    unavailable = {"status": "R0003_INSPECTION_UNAVAILABLE", "r0003_exists": None,
                   "railway_exit_code": exit_code}
    if len(lines) != 1 or len(lines[0]) > 16384:
        return {**unavailable, "reason": failure_reason(output, exit_code)}
    try:
        report = json.loads(lines[0])
        allowed = {"status", "r0003_exists", "assessment_id", "exam_code", "candidate_count", "question_count",
            "attempt_count", "result_count", "remote_manifest_exists", "remote_manifest_bytes",
            "remote_manifest_row_count", "local_manifest_metadata_match", "local_remote_manifest_bytes_match",
            "configuration_enabled", "credential_count", "session_count", "inspection_failed", "error_category"}
        if not isinstance(report, dict) or not set(report) <= allowed:
            raise ValueError()
        if report.get("r0003_exists") is None:
            phases = {"deployment_guard", "django_startup", "read_only_fixture_inspection"}
            kinds = {"AssertionError", "ImportError", "ModuleNotFoundError", "OperationalError", "ProgrammingError",
                     "PermissionError", "FileNotFoundError", "ValueError", "TypeError", "KeyError", "remote_inspection_error"}
            if report.get("inspection_failed") not in phases or report.get("error_category") not in kinds:
                raise ValueError()
            return {**unavailable, "reason": report["inspection_failed"] + ":" + report["error_category"]}
        if exit_code or report.get("status") not in {"R0003_REMOTE_ABSENT", "R0003_NOT_PRISTINE_STOP", "R0003_PRISTINE_RECOVERY_SAFE"}:
            raise ValueError()
        return report
    except (ValueError, TypeError):
        return {**unavailable, "reason": "diagnostic_response_invalid"}


def print_direct_output(output, exit_code):
    report = parse_direct_output(output, exit_code)
    print(json.dumps(report, sort_keys=True))
    return 2 if report.get("r0003_exists") is None else 0


def main():
    try:
        cli = shutil.which("railway.cmd") or shutil.which("railway")
        if not cli:
            raise ValueError()
        encoded = direct_payload()
        bootstrap = "import sys,base64,zlib;exec(zlib.decompress(base64.b64decode(sys.argv[1])))"
        import shlex
        command = [cli, "ssh", *READ_SCOPE, "--", shlex.join(["python", "-B", "-c", bootstrap, encoded])]
        if str(cli).lower().endswith((".cmd", ".bat")) and len(subprocess.list2cmdline(command)) + 512 >= 8191:
            raise ValueError()
        # Closed stdin prevents automatic interactive key registration. Read-only.
        result = subprocess.run(command, input="", capture_output=True, text=True, timeout=180)
        return print_direct_output(result.stdout + "\n" + result.stderr, result.returncode)
    except subprocess.TimeoutExpired:
        print(json.dumps({"status": "R0003_INSPECTION_UNAVAILABLE", "reason": "ssh_command_timeout", "r0003_exists": None}))
    except Exception:
        print(json.dumps({"status": "R0003_INSPECTION_UNAVAILABLE", "reason": "local_manifest_or_cli_setup_failed", "r0003_exists": None}))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
