"""Run with python -m locust -f benchmarks/locust/locustfile.py (see README)."""
import json
import os
import re
import time

import gevent
from locust import HttpUser, events, task
from locust.runners import LocalRunner

from benchmarks.locust.scenario import Config, Fixture, Journey, Rejected


@events.init_command_line_parser.add_listener
def arguments(parser):
    parser.add_argument("--exam-mode", choices=("normal", "submission-spike"), default="normal")
    parser.add_argument("--exam-seconds", type=float, default=300)
    parser.add_argument("--request-timeout", type=float, default=15)
    parser.add_argument("--spike-at", type=float, default=360)
    parser.add_argument("--spike-window", type=float, default=5)
    parser.add_argument("--acknowledge-isolated-staging", action="store_true")


@events.test_start.add_listener
def initialize(environment, **kwargs):
    try:
        # No unsafe per-worker credential duplication. Distributed allocation is
        # deliberately gated until global sharding/aggregation is implemented.
        if not isinstance(environment.runner, LocalRunner) or not environment.parsed_options.headless:
            raise Rejected("only_headless_single_process_supported")
        args = environment.parsed_options
        duration = args.run_time
        if isinstance(duration, str):
            match = re.fullmatch(r"([0-9]+)([sm]?)", duration)
            if not match:
                raise Rejected("duration_rejected")
            duration = int(match[1]) * (60 if match[2] == "m" else 1)
        config = Config(users=args.num_users, spawn_rate=args.spawn_rate,
                        duration=duration, host=environment.host, mode=args.exam_mode,
                        exam_seconds=args.exam_seconds, timeout=args.request_timeout,
                        spike_at=args.spike_at, spike_window=args.spike_window)
        environment.madaar_fixture = Fixture.runtime(config, args.acknowledge_isolated_staging, os.environ)
        environment.madaar_started_at = time.monotonic()
    except Exception:
        print(json.dumps({"result": "NOT RUN", "reason": "load_configuration_or_material_rejected"}))
        environment.process_exit_code = 2
        environment.runner.quit()


class Candidate(HttpUser):
    """One finite candidate per virtual user; terminal users park, never recycle."""
    @task
    def examination(self):
        fixture = getattr(self.environment, "madaar_fixture", None)
        if fixture is None:
            gevent.sleep(3600)
            return
        try:
            journey = Journey(fixture, self.safe_request, gevent.sleep, self.environment.madaar_started_at)
            journey.run()
        except Exception:
            fixture.counts["candidate_failures"] += 1
        gevent.event.Event().wait()

    def safe_request(self, label, path, method, body, headers, validate):
        failed = False
        with self.client.request(method, path, name=label, json=body, headers=headers,
                timeout=self.environment.madaar_fixture.config.timeout,
                allow_redirects=False, catch_response=True) as response:
            # Override all HTTP/transport exceptions with fixed messages before
            # Locust exports failure statistics. Never export response bodies.
            try:
                if response.status_code not in (200, 201):
                    raise Rejected("request_failed")
                data = response.json()
                if not validate(data):
                    raise Rejected("response_rejected")
            except Exception:
                code = response.status_code or 0
                reason = "transport_failure" if code == 0 else f"http_or_response_failure_{code}"
                if code == 0:
                    self.environment.madaar_fixture.counts["transport_failures"] += 1
                    from requests.exceptions import Timeout
                    if isinstance(response.error, Timeout):
                        self.environment.madaar_fixture.counts["request_timeouts"] += 1
                elif code == 429:
                    self.environment.madaar_fixture.counts["http_429"] += 1
                elif code >= 500:
                    self.environment.madaar_fixture.counts["unexpected_5xx"] += 1
                response.failure(reason)
                failed = True
            if not failed:
                response.success()
        if failed:
            raise Rejected("request_failed") from None
        return data


def metric(entry):
    return {"requests": entry.num_requests, "failures": entry.num_failures,
            "failure_percent": 100 * entry.num_failures / max(1, entry.num_requests),
            "requests_per_second": entry.total_rps,
            "p50_ms": entry.get_response_time_percentile(0.50),
            "p95_ms": entry.get_response_time_percentile(0.95),
            "p99_ms": entry.get_response_time_percentile(0.99), "max_ms": entry.max_response_time}


SLO_POLICY = "cold-bootstrap-v1"


def latency_limits(name):
    if name == "csrf_bootstrap":
        return 2500, 3500
    return (2000, None) if name == "submit" else (1000, 2000)


@events.quitting.add_listener
def summarize(environment, **kwargs):
    fixture = getattr(environment, "madaar_fixture", None)
    if fixture is None:
        return
    operations = {entry.name: metric(entry) for entry in environment.stats.entries.values()}
    counts = dict(fixture.counts)
    for key in ("candidates_started", "attempts_started", "candidates_completed", "candidate_failures",
                "candidates_interrupted", "submissions_attempted", "submissions_accepted", "grading_completed",
                "grading_timeouts", "duplicate_attempts", "answer_saves_accepted", "answer_saves_recovered",
                "answer_recovery_failures", "transport_failures", "unexpected_5xx", "http_429", "request_timeouts"):
        counts.setdefault(key, 0)
    failed = (environment.stats.total.num_failures > 0 or counts.get("candidate_failures", 0) > 0
              or counts.get("candidates_completed", 0) != fixture.config.users
              or counts.get("grading_completed", 0) != fixture.config.users)
    violations = []
    for name, stats in operations.items():
        if stats["requests"]:
            p95, p99 = latency_limits(name)
            for percentile, limit in (("p95_ms", p95), ("p99_ms", p99)):
                if limit is not None and (stats[percentile] or 0) > limit:
                    violations.append({"operation":name,"metric":percentile,
                                       "measured_ms":stats[percentile],"limit_ms":limit})
    failed |= bool(violations)
    print(json.dumps({"result": "PERFORMANCE_NOT_MET" if failed else "PERFORMANCE_MET",
        "slo_policy":SLO_POLICY,"latency_violations":violations,
        "correctness": "SERVER_RECONCILIATION_REQUIRED", "candidates": counts,
        "save_evidence": getattr(fixture, "save_evidence", {}),
        "total": metric(environment.stats.total), "operations": operations}, sort_keys=True))
    if failed:
        environment.process_exit_code = 1
