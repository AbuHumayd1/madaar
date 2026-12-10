"""Offline, stdlib-only grants for the isolated synthetic capacity fixture."""
import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

HEADER = "X-Madaar-Benchmark-Token"
FIXTURE = "madaar-capacity-benchmark-v1"
PRODUCTION_HOSTS = {"madaar.pages.dev", "madaar-production.example.invalid"}
MAX_LIFETIME = 3600


def forbidden(value):
    value = value.lower().rstrip(".")
    return (value in PRODUCTION_HOSTS or value.endswith(".madaar.pages.dev")
            or bool(re.search(r"(^|[._-])(prod|production|activus|masar)([._-]|$)", value)))


def validate_policy(policy, now=None):
    """Strict, finite policy; callers receive only fixed diagnostic text."""
    try:
        if set(policy) != {"run", "audience", "deployment", "database", "fixture", "exam_code", "candidates", "iat", "exp"}:
            raise ValueError()
        if str(uuid.UUID(policy["run"])) != policy["run"]:
            raise ValueError()
        origin = urlsplit(policy["audience"])
        if (origin.scheme != "https" or not origin.hostname or origin.username or origin.password
                or origin.path or origin.query or origin.fragment or origin.port is not None
                or origin.netloc != origin.hostname or forbidden(origin.hostname)):
            raise ValueError()
        if set(policy["deployment"]) != {"project", "environment", "service"}:
            raise ValueError()
        if any(str(uuid.UUID(value)) != value for value in policy["deployment"].values()):
            raise ValueError()
        if set(policy["database"]) != {"host", "name"} or any(
            not isinstance(value, str) or not value or forbidden(value) for value in policy["database"].values()
        ):
            raise ValueError()
        candidates = policy["candidates"]
        if (policy["fixture"] != FIXTURE or not isinstance(candidates, list) or len(candidates) not in (10, 50, 100)
                or candidates != [f"CAP{slot:04d}" for slot in range(1, len(candidates) + 1)]
                or not re.fullmatch(rf"CAPACITY-V1-{len(candidates):03d}-R[0-9]{{4}}", policy["exam_code"])):
            raise ValueError()
        now = time.time() if now is None else now
        if (type(policy["iat"]) is not int or type(policy["exp"]) is not int
                or not 0 < policy["exp"] - policy["iat"] <= MAX_LIFETIME
                or not policy["iat"] <= now < policy["exp"]):
            raise ValueError()
    except (ValueError, TypeError, KeyError, AttributeError):
        raise ValueError("Invalid benchmark policy.") from None
    return policy


def signing_key(secret):
    if not isinstance(secret, str) or len(secret.encode()) < 32:
        raise ValueError("A dedicated benchmark signing key of at least 32 bytes is required.")
    return secret.encode()


def payload_for(policy, slot):
    if type(slot) is not int or not 1 <= slot <= len(policy["candidates"]):
        raise ValueError("Invalid benchmark authorization.")
    return {"policy": hashlib.sha256(json.dumps(policy, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
            "run": policy["run"], "slot": slot, "candidate": policy["candidates"][slot - 1],
            "audience": policy["audience"], "iat": policy["iat"], "exp": policy["exp"]}


def issue_grant(policy, slot, secret):
    validate_policy(policy)
    raw = json.dumps(payload_for(policy, slot), sort_keys=True, separators=(",", ":")).encode()
    encoded = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    signature = hmac.new(signing_key(secret), encoded.encode(), hashlib.sha256).hexdigest()
    return encoded + "." + signature


def read_payload(token):
    try:
        if not isinstance(token, str) or len(token) > 2048:
            raise ValueError()
        encoded, signature = token.split(".")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", encoded) or not re.fullmatch(r"[0-9a-f]{64}", signature):
            raise ValueError()
        payload = json.loads(base64.b64decode(encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True))
        if not isinstance(payload, dict):
            raise ValueError()
        return encoded, signature, payload
    except (ValueError, TypeError, UnicodeError):
        raise ValueError("Invalid benchmark authorization.") from None


def validate_grant(token, policy, secret):
    validate_policy(policy)
    encoded, signature, payload = read_payload(token)
    expected = hmac.new(signing_key(secret), encoded.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected) or payload != payload_for(policy, payload.get("slot")):
        raise ValueError("Invalid benchmark authorization.")
    return payload


def load_authorization(path, target, credentials):
    """Harness checks binding/expiry, never receives the signing key."""
    try:
        with Path(path).open("rb") as stream:
            raw = stream.read(256001)
        if len(raw) > 256000:
            raise ValueError()
        bundle = json.loads(raw)
        if set(bundle) != {"policy", "grants"}:
            raise ValueError()
        policy = validate_policy(bundle["policy"])
        if (target != policy["audience"] + "/api/v1" or len(credentials) != len(policy["candidates"])
                or len(bundle["grants"]) != len(credentials)):
            raise ValueError()
        for slot, (credential, grant) in enumerate(zip(credentials, bundle["grants"]), 1):
            if (credential.exam_code != policy["exam_code"] or credential.candidate_id != policy["candidates"][slot - 1]
                    or read_payload(grant)[2] != payload_for(policy, slot)):
                raise ValueError()
        return bundle["grants"]
    except (OSError, ValueError, TypeError, KeyError, UnicodeError):
        raise ValueError("Benchmark authorization file is invalid or unavailable.") from None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--audience", required=True, help="Exact HTTPS staging origin, no trailing slash.")
    for name in ("project", "environment", "service", "database-host", "database-name"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--policy-output", required=True)
    parser.add_argument("--authorization-output", required=True)
    parser.add_argument("--lifetime-seconds", type=int, default=3600)
    args = parser.parse_args(argv)
    try:
        if __package__:
            from .quick_exam_capacity import load_manifest
        else:
            from quick_exam_capacity import load_manifest
        rows = load_manifest(args.manifest)
        now = int(time.time())
        policy = {"run": str(uuid.uuid4()), "audience": args.audience,
                  "deployment": {name: getattr(args, name) for name in ("project", "environment", "service")},
                  "database": {"host": args.database_host, "name": args.database_name},
                  "fixture": FIXTURE, "exam_code": rows[0].exam_code,
                  "candidates": [row.candidate_id for row in rows], "iat": now, "exp": now + args.lifetime_seconds}
        validate_policy(policy)
        secret = os.environ.get("MADAAR_BENCHMARK_SIGNING_KEY", "")
        if secret == os.environ.get("DJANGO_SECRET_KEY"):
            raise ValueError()
        grants = [issue_grant(policy, slot, secret) for slot in range(1, len(rows) + 1)]
        # Exclusive creation; never overwrite another run's authorization.
        for path, data in ((args.policy_output, policy),
                           (args.authorization_output, {"policy": policy, "grants": grants})):
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(data, stream, separators=(",", ":"))
    except (OSError, ValueError, TypeError, KeyError):
        parser.error("Benchmark authorization generation failed; inspect configuration and output files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
