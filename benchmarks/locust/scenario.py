"""Small, transport-independent Quick Exam journey and runtime fixture adapter."""
import json
import hashlib
import math
import random
import tempfile
import time
import uuid
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from benchmarks.benchmark_grants import HEADER, load_authorization, validate_policy
from benchmarks.quick_exam_capacity import load_manifest
from benchmarks.railway_runner import (decode_material, private_write, MANIFEST_ENV,
                                      AUTHORIZATION_ENV, MANIFEST_LIMIT, AUTHORIZATION_LIMIT)

HOST = "https://madaar-staging.example.invalid"
API = "/api/v1/"
COUNTS = (50, 100, 250, 500, 1000)


class Rejected(ValueError):
    """Never include server bodies, credentials or raw exceptions in failures."""


@dataclass(frozen=True)
class Config:
    users: int = 50
    spawn_rate: float = 5
    duration: float = 600
    host: str = HOST
    mode: str = "normal"
    exam_seconds: float = 300
    timeout: float = 15
    poll_seconds: float = 5
    poll_limit: int = 24
    spike_at: float = 360
    spike_window: float = 5

    def validate(self):
        values = (self.spawn_rate, self.duration, self.exam_seconds, self.timeout,
                  self.poll_seconds, self.spike_at, self.spike_window)
        if (self.host != HOST or self.users not in COUNTS or self.mode not in ("normal", "submission-spike")
                or any(not math.isfinite(x) or x <= 0 for x in values)
                or not 0.1 <= self.spawn_rate <= 50 or not 1 <= self.timeout <= 60
                or not 240 <= self.exam_seconds <= 420 or not 5 <= self.poll_seconds <= 30
                or not 1 <= self.poll_limit <= 36 or not 1 <= self.spike_window <= 15):
            raise Rejected("configuration_rejected")
        ramp = self.users / self.spawn_rate
        finish = (self.spike_at + self.spike_window if self.mode == "submission-spike"
                  else ramp + self.exam_seconds)
        if (self.mode == "submission-spike" and self.spike_at < ramp + self.exam_seconds + 15
                or not finish + self.poll_seconds * self.poll_limit + self.timeout < self.duration <= 900):
            raise Rejected("duration_budget_rejected")
        return self


class Fixture:
    """Single-process allocation: pop once, never recycle an identity."""

    def __init__(self, config, manifest, authorization, acknowledged=False, now=None):
        self.config = config.validate()
        if not acknowledged:
            raise Rejected("staging_acknowledgement_required")
        try:
            rows = load_manifest(manifest)
            tokens = load_authorization(authorization, config.host + API.rstrip("/"), rows)
            with Path(authorization).open("rb") as stream:
                policy = validate_policy(json.loads(stream.read(256001))["policy"])
            clock = time.time() if now is None else now
            if len(rows) != config.users or policy["exp"] - clock < config.duration + 60:
                raise ValueError()
        except Exception:
            raise Rejected("fixture_authorization_or_expiry_rejected") from None
        self.available = list(zip(rows, tokens))
        self.policy = policy
        self.counts = Counter()
        self.attempts = set()

    @classmethod
    def runtime(cls, config, acknowledged, environ):
        """Local files or existing bounded packed inputs; never signing keys."""
        try:
            manifest = environ.get("MADAAR_LOAD_MANIFEST")
            authorization = environ.get("MADAAR_LOAD_AUTHORIZATION")
            packed_manifest = environ.pop(MANIFEST_ENV, None)
            packed_authorization = environ.pop(AUTHORIZATION_ENV, None)
            if manifest or authorization:
                require(not packed_manifest and not packed_authorization)
                result = cls(config, manifest, authorization, acknowledged)
            else:
                with tempfile.TemporaryDirectory(prefix="madaar-locust-") as directory:
                    manifest_path, authorization_path = Path(directory) / "manifest", Path(directory) / "authorization"
                    private_write(manifest_path, decode_material(packed_manifest, MANIFEST_LIMIT))
                    private_write(authorization_path, decode_material(packed_authorization, AUTHORIZATION_LIMIT))
                    result = cls(config, manifest_path, authorization_path, acknowledged)
            if any(key.startswith("RAILWAY_") for key in environ):
                deployment = result.policy["deployment"]
                service = environ.get("MADAAR_LOAD_EXPECTED_SERVICE_ID", "")
                require(environ.get("RAILWAY_ENVIRONMENT_NAME") == "staging"
                    and environ.get("RAILWAY_SERVICE_NAME") == "capacity-locust"
                    and environ.get("RAILWAY_PROJECT_ID") == deployment["project"]
                    and environ.get("RAILWAY_ENVIRONMENT_ID") == deployment["environment"]
                    and str(uuid.UUID(service)) == service
                    and environ.get("RAILWAY_SERVICE_ID") == service
                    and service != deployment["service"])
            return result
        except Exception:
            raise Rejected("runtime_material_or_deployment_rejected") from None

    def allocate(self):
        if not self.available:
            raise Rejected("credential_pool_exhausted")
        self.counts["assigned"] += 1
        return self.available.pop()


def require(value, reason="invalid_response"):
    if not value:
        raise Rejected(reason)


def save_digest(saved):
    """Compare acknowledged saves to durable selections without exporting answers."""
    rows = [[int(q), sorted(options)] for q, options in saved.items()]
    return hashlib.sha256(json.dumps(sorted(rows), separators=(",", ":")).encode()).hexdigest()


def evidence_digest(evidence):
    """Bind the complete per-attempt save map in a bounded SSH argument."""
    import hashlib
    import json
    return hashlib.sha256(json.dumps(evidence,sort_keys=True,separators=(",", ":")).encode()).hexdigest()


class Journey:
    def __init__(self, fixture, request, sleep, started_at, clock=time.monotonic, rng=None):
        self.fixture, self.request, self.sleep = fixture, request, sleep
        self.config, self.started_at, self.clock = fixture.config, started_at, clock
        self.rng = rng or random.Random()
        self.credential, self.grant = fixture.allocate()
        self.csrf = None
        self.done = False
        self.attempt_id = None
        self.saved = {}
        if not hasattr(fixture, "save_evidence"):
            fixture.save_evidence = {}

    def call(self, label, path, method="GET", body=None, validate=lambda data: True):
        headers = {"Origin": self.config.host, "Referer": self.config.host + "/"}
        if self.csrf:
            headers["X-CSRFToken"] = self.csrf
        if label in ("csrf_bootstrap", "quick_verify"):
            headers[HEADER] = self.grant
        return self.request(label, API + path, method, body, headers, validate)

    def run(self):
        counters = self.fixture.counts
        counters["candidates_started"] += 1
        try:
            self.execute()
            counters["candidates_completed"] += 1
            self.done = True
        except Rejected as exc:
            reasons = {"duplicate_attempt": "duplicate_attempts", "answer_recovery_failed": "answer_recovery_failures",
                       "grading_poll_limit": "grading_timeouts", "spike_readiness_missed": "spike_misses",
                       "spike_cohort_incomplete": "spike_misses"}
            counters["candidate_failures"] += 1
            if str(exc) in reasons:
                counters[reasons[str(exc)]] += 1
            self.done = True
        except Exception:
            counters["candidate_failures"] += 1
            self.done = True
        finally:
            if self.attempt_id is not None:
                self.fixture.save_evidence[str(self.attempt_id)] = {
                    "count": len(self.saved), "digest": save_digest(self.saved)}
            if not self.done:
                counters["candidates_interrupted"] += 1

    def execute(self):
        c, counts, cfg = self.credential, self.fixture.counts, self.config
        csrf = self.call("csrf_bootstrap", "auth/csrf/", validate=lambda d: isinstance(d.get("csrfToken"), str))
        self.csrf = csrf["csrfToken"]
        self.call("quick_verify", "quick-exam/verify/", "POST",
                  {"exam_code": c.exam_code, "candidate_id": c.candidate_id, "pin": c.pin},
                  lambda d: d.get("verified") is True)
        session = self.call("quick_session", "quick-exam/session/")
        require(session.get("availability", {}).get("state") == "available", "fixture_not_fresh")
        start = self.call("exam_start", "quick-exam/start/", "POST", {},
                          lambda d: type(d.get("id")) is int and d.get("status") == "in_progress")
        attempt = start["id"]
        self.attempt_id = attempt
        require(attempt not in self.fixture.attempts, "duplicate_attempt")
        self.fixture.attempts.add(attempt)
        counts["attempts_started"] += 1
        base = f"quick-exam/attempt/{attempt}/"
        rows = self.call("navigation", base + "questions/", validate=lambda d: isinstance(d, list) and 0 < len(d) <= 100)
        ids = [r["id"] for r in rows]
        require(len(set(ids)) == len(ids))
        began = self.clock()
        last_poll = began
        for index, question in enumerate(ids):
            data = self.call("question_retrieve", base + f"questions/{question}/")
            require(data.get("id") == question and isinstance(data.get("options"), list))
            options = data["options"]
            require(bool(options))
            # Only public options are available. Never request or infer answer keys.
            selected = [self.rng.choice(options)["id"]]
            self.sleep(self.rng.uniform(0.8, 1.2) * cfg.exam_seconds / len(ids))
            self.call("answer_save", base + f"questions/{question}/answer/", "PUT",
                      {"selected_options": selected},
                      lambda d: d.get("question") == question and d.get("selected_options") == selected)
            counts["answer_saves_accepted"] += 1
            self.saved[question] = selected
            if index == 0:
                self.call("exam_start", "quick-exam/start/", "POST", {},
                          lambda d: d.get("id") == attempt and d.get("expires_at") == start.get("expires_at")
                          and d.get("status") == "in_progress")
            if index % 10 == 0:
                self.call("navigation", base + "questions/")
                recovered = self.call("question_retrieve", base + f"questions/{question}/")
                require(recovered.get("selected_options") == selected, "answer_recovery_failed")
                counts["answer_saves_recovered"] += 1
            if index % 20 == 0:
                self.call("mark_review", base + f"questions/{question}/review/", "PATCH", {"marked_for_review": True})
            if self.clock() - last_poll >= 20:
                self.call("status_poll", base)
                self.call("integrity_event", base + "integrity/", "POST", {"signal": "window_focus"})
                last_poll = self.clock()
        self.sleep(max(0, began + cfg.exam_seconds - self.clock()))
        if cfg.mode == "submission-spike":
            release = self.started_at + cfg.spike_at
            require(self.clock() <= release, "spike_readiness_missed")
            self.sleep(max(0, release - self.clock()) + self.rng.uniform(0, cfg.spike_window))
            require(counts["attempts_started"] == cfg.users, "spike_cohort_incomplete")
        counts["submissions_attempted"] += 1
        submitted = self.call("submit", base + "submit/", "POST", {},
                              lambda d: d.get("id") == attempt and d.get("status") == "submitted")
        counts["submissions_accepted"] += 1
        for _ in range(cfg.poll_limit):
            if submitted.get("grading_status") == "complete":
                counts["grading_completed"] += 1
                return
            self.sleep(cfg.poll_seconds)
            submitted = self.call("result_poll", base, validate=lambda d:
                                  d.get("id") == attempt and d.get("status") == "submitted")
        require(submitted.get("grading_status") == "complete", "grading_poll_limit")
        counts["grading_completed"] += 1
