"""One-shot isolated-staging harness wrapper. No Django or third-party dependencies."""
import argparse
import base64
import binascii
import gzip
import io
import json
import os
import tempfile
import time
import uuid
import zlib
from pathlib import Path

from . import quick_exam_capacity as harness
from .benchmark_grants import validate_policy

TARGET = "https://madaar-staging.example.invalid/api/v1"
MANIFEST_ENV = "CAPACITY_MANIFEST_GZIP_B64"
AUTHORIZATION_ENV = "CAPACITY_AUTHORIZATION_GZIP_B64"
MAX_ENCODED_BYTES = 32768
MANIFEST_LIMIT = 65536
AUTHORIZATION_LIMIT = 256000


class MaterialRejected(ValueError):
    """Only caller-selected, fixed diagnostic codes may reach stdout."""

    def __init__(self, reason):
        self.reason = reason
        super().__init__("Runtime material rejected.")


def encode_material(raw, limit):
    if not raw or len(raw) > limit:
        raise ValueError("Runtime material exceeds its bound.")
    encoded = base64.b64encode(gzip.compress(raw, mtime=0)).decode("ascii")
    if len(encoded) > MAX_ENCODED_BYTES:
        raise ValueError("Encoded runtime material exceeds its bound.")
    return encoded


def decode_material(encoded, limit):
    if not isinstance(encoded, str) or not encoded.strip():
        raise MaterialRejected("material_missing")
    if len(encoded) > MAX_ENCODED_BYTES + 2:
        raise MaterialRejected("material_encoded_oversized")
    encoded = encoded.strip()  # Native CLI stdin pipelines may append CRLF.
    if not encoded or len(encoded) > MAX_ENCODED_BYTES:
        raise MaterialRejected("material_encoded_oversized")
    try:
        compressed = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise MaterialRejected("material_invalid_base64") from None
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(compressed)) as stream:
            raw = stream.read(limit + 1)
    except (OSError, EOFError, zlib.error):
        raise MaterialRejected("material_invalid_gzip") from None
    if not raw or len(raw) > limit:
        raise MaterialRejected("material_empty_or_decompressed_oversized")
    return raw


def runtime_policy(raw):
    try:
        bundle = json.loads(raw)
    except (ValueError, UnicodeError):
        raise MaterialRejected("authorization_invalid_json") from None
    if not isinstance(bundle, dict) or "policy" not in bundle:
        raise MaterialRejected("authorization_missing_policy")
    policy = bundle["policy"]
    try:
        return validate_policy(policy)
    except ValueError:
        # Validate the entire policy at its own issuance time before attributing
        # failure to a clock boundary. This never accepts it for execution.
        try:
            validate_policy(policy, now=policy["iat"])
        except (ValueError, TypeError, KeyError):
            raise MaterialRejected("authorization_invalid_policy") from None
        reason = "authorization_expired" if time.time() >= policy["exp"] else "authorization_not_yet_valid"
        raise MaterialRejected(reason) from None


def private_write(path, raw):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(raw)


def pack(manifest, authorization, output_directory):
    """Offline packing only; no signatures issued and no HTTP requests."""
    credentials = harness.load_manifest(manifest)
    harness.validate_cli_cohort(credentials)
    harness.load_authorization(authorization, TARGET, credentials)
    encoded = []
    for path, limit in ((manifest, MANIFEST_LIMIT), (authorization, AUTHORIZATION_LIMIT)):
        with Path(path).open("rb") as stream:
            encoded.append(encode_material(stream.read(limit + 1), limit))
    directory = Path(output_directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name, value in zip(("manifest.env-value", "authorization.env-value"), encoded):
        private_write(directory / name, value.encode("ascii"))
    return {"manifest_encoded_bytes": len(encoded[0]), "authorization_encoded_bytes": len(encoded[1])}


def validate_deployment(environ, policy):
    if (environ.get("RAILWAY_ENVIRONMENT_NAME", "").casefold() != "staging"
            or environ.get("RAILWAY_SERVICE_NAME") != "capacity-runner"
            or environ.get("CAPACITY_RUNNER_ACKNOWLEDGE_STAGING") != "1"
            or environ.get("RAILWAY_PROJECT_ID") != policy["deployment"]["project"]
            or environ.get("RAILWAY_ENVIRONMENT_ID") != policy["deployment"]["environment"]):
        raise ValueError("Runner must be an explicitly authorized sibling staging service.")
    service = environ.get("CAPACITY_RUNNER_EXPECTED_SERVICE_ID", "")
    if (str(uuid.UUID(service)) != service or environ.get("RAILWAY_SERVICE_ID") != service
            or service == policy["deployment"]["service"]):
        raise ValueError("Runner must have its own explicitly selected service.")


def run(environ=None):
    environ = os.environ if environ is None else environ
    # Consume secret-bearing inputs; do not forward them to any subprocess.
    manifest_value = environ.pop(MANIFEST_ENV, None)
    authorization_value = environ.pop(AUTHORIZATION_ENV, None)
    stage = "configuration"
    try:
        target = environ.get("CAPACITY_TARGET", TARGET)
        if target != TARGET:
            raise ValueError("Only the fixed public HTTPS staging target is supported.")
        cohort = int(environ.get("CAPACITY_COHORT_SIZE", "50"))
        profile = environ.get("CAPACITY_PROFILE", "development")
        execute = environ.get("CAPACITY_RUNNER_EXECUTE", "0")
        if cohort not in (50, 100) or profile not in {"development", "realistic"} or execute not in {"0", "1"}:
            raise ValueError("Invalid runner configuration.")
        interval = harness.bounded_number(environ.get("CAPACITY_ADMISSION_INTERVAL", "0.2"), 0, 120)
        timeout = harness.bounded_number(environ.get("CAPACITY_TIMEOUT", "15"), 1, 60)
        stage = "runtime_material"
        manifest_raw = decode_material(manifest_value, MANIFEST_LIMIT)
        authorization_raw = decode_material(authorization_value, AUTHORIZATION_LIMIT)
        policy = runtime_policy(authorization_raw)
        stage = "deployment_guard"
        validate_deployment(environ, policy)
        stage = "preflight"
        # /tmp in the Linux image; Windows' temp directory for local wrapper tests.
        with tempfile.TemporaryDirectory(prefix="madaar-capacity-", dir="/tmp" if os.name == "posix" else None) as directory:
            manifest = Path(directory) / "manifest.json"
            authorization = Path(directory) / "authorization.json"
            private_write(manifest, manifest_raw)
            private_write(authorization, authorization_raw)
            credentials = harness.load_manifest(manifest)
            harness.validate_cli_cohort(credentials, cohort)
            harness.load_authorization(authorization, target, credentials)
            arguments = ["--target", target, "--manifest", str(manifest), "--cohort-size", str(cohort),
                         "--profile", profile, "--admission-interval", str(interval), "--timeout", str(timeout),
                         "--benchmark-authorization", str(authorization), "--acknowledge-isolated-staging"]
            if execute == "1":
                arguments.append("--execute-benchmark-with-synthetic-candidates")
            stage = "harness"
            return harness.main(arguments)
    except KeyboardInterrupt:
        print(json.dumps({"result": "FAIL", "runner_error": "interrupted"}))
        return 130
    except MaterialRejected as exc:
        print(json.dumps({"result": "NOT RUN", "runner_error": stage + "_rejected",
                          "reason": exc.reason}))
        return 2
    except (Exception, SystemExit):
        # No traceback, exception message, environment dump or credential output.
        print(json.dumps({"result": "NOT RUN" if stage != "harness" else "FAIL",
                          "runner_error": stage + "_rejected"}))
        return 2


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command")
    pack_parser = commands.add_parser("pack", help="Offline: write bounded compressed values to private files.")
    pack_parser.add_argument("--manifest", required=True)
    pack_parser.add_argument("--authorization", required=True)
    pack_parser.add_argument("--output-directory", required=True)
    args = parser.parse_args(argv)
    if args.command == "pack":
        try:
            print(json.dumps(pack(args.manifest, args.authorization, args.output_directory)))
            return 0
        except Exception:
            print(json.dumps({"result": "NOT RUN", "runner_error": "packing_rejected"}))
            return 2
    return run()


if __name__ == "__main__":
    raise SystemExit(main())
