"""CAP-2: explicit, bounded Quick Exam HTTP harness. No Django imports.

Default invocation validates inputs and prints a plan WITHOUT HTTP requests.
Run unit tests: python -m unittest discover -s benchmarks -p test_quick_exam_capacity.py
No credentials/answers are written to disk or included in formatted reports.
"""
import argparse
import concurrent.futures
import datetime as dt
import http.cookiejar
import http.client
from http.client import HTTPException
import ipaddress
import json
import math
import random
import socket
import statistics
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

if __package__:
    from .benchmark_grants import HEADER as BENCHMARK_HEADER, load_authorization
else:
    from benchmark_grants import HEADER as BENCHMARK_HEADER, load_authorization

SUPPORTED_COHORT_SIZES = frozenset({10, 50, 100})
MAX_CANDIDATES = 100
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_SAMPLES = 500000  # Hard bound; accommodates 100-candidate media/recovery traffic.
PRODUCTION_HOSTS = frozenset({
    "madaar.pages.dev",
    "madaar-api.onrender.com",
    "madaar-production.example.invalid",
})
OPERATIONS = frozenset({
    "csrf_bootstrap", "quick_verify", "quick_session", "attempt_start",
    "attempt_summary", "attempt_navigation", "question_retrieve",
    "answer_save", "review_toggle", "integrity_event", "attempt_submit",
    "completion", "logout", "question_media",
})
PERFORMANCE_GATES = {
    "attempt_start": 3000, "answer_save": 1000, "attempt_summary": 1000,
    "attempt_navigation": 1000, "attempt_submit": 5000,
}
SERVER_CHECKS = [
    "tenant isolation and exact database candidate/attempt counts",
    "duplicate active attempts and duplicate results",
    "one finalization/marking side effect and correct result-question counts",
    "database answer reconciliation, including writes with ambiguous responses",
    "application crashes/restarts and database deadlocks",
]
FAILURE_CODES = frozenset({
    "http_failure", "contract_failure", "verification_failed", "identity_mismatch",
    "fixture_not_ready", "fixture_mismatch", "duplicate_start", "deadline_changed",
    "navigation_changed", "answer_recovery", "review_recovery", "save_failed",
    "integrity_failed", "submission_changed", "early_terminal", "phase_gate",
    "candidate_failure", "cancelled", "metric_limit", "spike_window", "expected_security_stop",
})


class HarnessError(Exception):
    """Only static codes, never response bodies or credentials."""
    def __init__(self, code):
        self.code = code if code in FAILURE_CODES else "candidate_failure"
        super().__init__(self.code)


class CandidateFailure(HarnessError):
    """Only allowlisted diagnostics, never exception text or request data."""
    def __init__(self, code, phase, operation=None, category=None, status=None):
        super().__init__(code)
        self.phase = phase if phase in {"VERIFY", "START", "NORMAL TRAFFIC", "RECONCILIATION", "SUBMISSION"} else None
        self.operation = operation if operation in OPERATIONS else None
        safe_categories = FAILURE_CODES | {"TIMEOUT", "UNEXPECTED_FAILURE", "UNEXPECTED_SECURITY_429",
            "EXPECTED_SECURITY_429", "URL_TIMEOUT", "URL_ERROR", "REMOTE_DISCONNECTED", "HTTP_PROTOCOL_ERROR",
            "CONNECTION_RESET", "CONNECTION_REFUSED", "CONNECTION_ABORTED", "BROKEN_PIPE", "OS_ERROR",
            "VALUE_ERROR", "BODY_DECODE_ERROR", "RESPONSE_TOO_LARGE"}
        self.category = category if category in safe_categories else self.code
        self.status = status if type(status) is int and 0 <= status <= 599 else None


def require(condition, code="contract_failure"):
    if not condition:
        raise HarnessError(code)


def positive_id(value):
    return type(value) is int and value > 0


@dataclass(repr=False, frozen=True)
class Credential:
    candidate_label: str
    exam_code: str
    candidate_id: str
    pin: str


def parse_manifest(data):
    if not isinstance(data, list) or not 1 <= len(data) <= MAX_CANDIDATES:
        raise ValueError("Manifest must contain 1-100 synthetic candidates.")
    credentials, labels, identities, codes = [], set(), set(), set()
    for row in data:
        if not isinstance(row, dict) or set(row) != {"candidate_label", "exam_code", "candidate_id", "pin"}:
            raise ValueError("Manifest fields must be candidate_label, exam_code, candidate_id, pin.")
        if any(not isinstance(value, str) or not value.strip() for value in row.values()):
            raise ValueError("Manifest values must be nonempty strings.")
        label, code, candidate = row["candidate_label"], row["exam_code"].strip(), row["candidate_id"].strip()
        if len(label) > 64 or len(code) > 32 or len(candidate) > 64 or len(row["pin"]) > 128:
            raise ValueError("Manifest field exceeds the API/input limit.")
        identity = (code.upper(), candidate)
        if label in labels or identity in identities:
            raise ValueError("Manifest contains duplicate candidates or labels.")
        labels.add(label)
        identities.add(identity)
        codes.add(code.upper())
        credentials.append(Credential(label, code, candidate, row["pin"]))
    if len(codes) != 1:
        raise ValueError("Capacity harness requires one examination for the synchronized cohort.")
    return credentials


def load_manifest(path):
    try:
        with Path(path).open("rb") as stream:
            data = stream.read(65537)
        if len(data) > 65536:
            raise ValueError("Manifest exceeds 64 KiB.")
        return parse_manifest(json.loads(data.decode("utf-8")))
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise ValueError("Manifest cannot be read as bounded UTF-8 JSON.") from None


def validate_target(value, acknowledge_staging=False):
    try:
        parsed = urllib.parse.urlsplit(value)
        host = (parsed.hostname or "").lower().rstrip(".")
        port = parsed.port
        if (not host or parsed.username is not None or parsed.password is not None
                or parsed.query or parsed.fragment or parsed.path.rstrip("/") != "/api/v1"
                or parsed.scheme not in {"http", "https"}):
            raise ValueError()
        if host in PRODUCTION_HOSTS or host.endswith(".madaar.pages.dev"):
            raise ValueError("Production targets are forbidden in the capacity harness.")
        try:
            local = ipaddress.ip_address(host).is_loopback
        except ValueError:
            local = host == "localhost"
        if not local and (parsed.scheme != "https" or not acknowledge_staging):
            raise ValueError("Remote targets require HTTPS and --acknowledge-isolated-staging.")
        # Rebuild to avoid keeping user-supplied URL credentials/query text.
        authority = "[" + host + "]" if ":" in host else host
        if port is not None:
            authority += ":" + str(port)
        return parsed.scheme + "://" + authority + "/api/v1"
    except ValueError as error:
        if str(error).startswith(("Production targets", "Remote targets")):
            raise
        raise ValueError("Use an explicit HTTP(S) origin followed by /api/v1, without credentials/query/fragment.") from None


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # No redirect may move credentials/cookies to a different target.
        return None


class IsolatedCookieJar(http.cookiejar.CookieJar):
    def __init__(self):
        super().__init__()
        self.lock = threading.RLock()

    def add_cookie_header(self, request):
        with self.lock:
            return super().add_cookie_header(request)

    def extract_cookies(self, response, request):
        with self.lock:
            return super().extract_cookies(response, request)


# CAP-4 diagnostics never retain exception messages or arbitrary class names.
MAX_DIAGNOSTIC_GROUPS = 32
SAFE_EXCEPTION_TYPES = (
    TimeoutError, OSError, ConnectionError, ConnectionResetError,
    ConnectionRefusedError, ConnectionAbortedError, BrokenPipeError,
    BlockingIOError, InterruptedError, PermissionError, ValueError,
    UnicodeError, UnicodeDecodeError, UnicodeEncodeError, json.JSONDecodeError,
    socket.gaierror, socket.herror, urllib.error.URLError, urllib.error.HTTPError,
    HTTPException, http.client.RemoteDisconnected, http.client.BadStatusLine,
    http.client.IncompleteRead, http.client.LineTooLong, http.client.InvalidURL,
    http.client.UnknownProtocol, http.client.NotConnected,
    http.client.ImproperConnectionState, http.client.CannotSendRequest,
    http.client.CannotSendHeader, http.client.ResponseNotReady,
)
SAFE_CLASS_NAMES = {kind: kind.__name__ for kind in SAFE_EXCEPTION_TYPES}


@dataclass(frozen=True)
class TransportDiagnostic:
    error_category: str
    exception_class: object
    reason_class: object
    errno: object
    winerror: object
    failure_stage: str


def safe_error_number(error, name):
    try:
        value = getattr(error, name, None)
    except Exception:
        return None
    return value if type(value) is int and -(2**31) <= value < 2**31 else None


def transport_diagnostic(error, stage):
    reason = error.reason if isinstance(error, urllib.error.URLError) else None
    if stage == "BODY_DECODE":
        category = "BODY_DECODE_ERROR"
    elif isinstance(error, (TimeoutError, socket.timeout)):
        category = "TIMEOUT"
    elif isinstance(error, urllib.error.URLError):
        category = "URL_TIMEOUT" if isinstance(reason, (TimeoutError, socket.timeout)) else "URL_ERROR"
    elif isinstance(error, http.client.RemoteDisconnected):
        category = "REMOTE_DISCONNECTED"
    elif isinstance(error, HTTPException):
        category = "HTTP_PROTOCOL_ERROR"
    elif isinstance(error, ConnectionResetError):
        category = "CONNECTION_RESET"
    elif isinstance(error, ConnectionRefusedError):
        category = "CONNECTION_REFUSED"
    elif isinstance(error, ConnectionAbortedError):
        category = "CONNECTION_ABORTED"
    elif isinstance(error, BrokenPipeError):
        category = "BROKEN_PIPE"
    elif isinstance(error, OSError):
        category = "OS_ERROR"
    else:
        category = "VALUE_ERROR"
    reason_class = None
    if isinstance(error, urllib.error.URLError):
        reason_class = {str: "str", bytes: "bytes", type(None): "NoneType"}.get(
            type(reason), SAFE_CLASS_NAMES.get(type(reason), "OTHER_REASON"))
    source = reason if isinstance(reason, OSError) else error
    return TransportDiagnostic(category, SAFE_CLASS_NAMES.get(type(error), "OTHER_EXCEPTION"),
                               reason_class, safe_error_number(source, "errno"),
                               safe_error_number(source, "winerror"), stage)


@dataclass(frozen=True)
class Reply:
    status: int
    data: object
    classification: str
    transport_error: object = None
    open_or_headers_ms: object = None
    body_read_decode_ms: object = None
    elapsed_ms: object = None


def classify(status, operation, timeout=False, known_verify_over_limit=False, retry_after=None, known_csrf_over_limit=False):
    if timeout:
        return "TIMEOUT"
    if status == 429:
        try:
            valid_retry = math.isfinite(float(retry_after)) and 0 < float(retry_after) <= 3600
        except (ValueError, TypeError):
            valid_retry = False
        known_scope = (operation == "quick_verify" and known_verify_over_limit) or (
            operation == "csrf_bootstrap" and known_csrf_over_limit)
        if known_scope and valid_retry:
            return "EXPECTED_SECURITY_429"
        return "UNEXPECTED_SECURITY_429"
    return "SUCCESS" if 200 <= status < 300 else "UNEXPECTED_FAILURE"


def percentile(values, fraction):
    """Nearest rank; p99 intentionally withheld for fewer than 100 samples."""
    if not values or (fraction == 0.99 and len(values) < 100):
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(fraction * len(ordered)) - 1)]


@dataclass(frozen=True)
class Sample:
    operation: str
    phase: str
    status: int
    elapsed_ms: float
    classification: str
    issued_at: float
    candidate_index: int = -1
    primary: bool = False
    transport_error: object = None
    open_or_headers_ms: object = None
    body_read_decode_ms: object = None
    ci_app_ms: object = None
    ci_outside_app_ms: object = None
    ci_entry_ms: object = None
    ci_thread_cpu_ms: object = None


class Metrics:
    def __init__(self):
        self.lock = threading.Lock()
        self.samples = []
        self.failures = Counter()
        self.admissions = []
        self.csrf_requests = []
        self.security_interrupted = False

    def verify_over_limit(self, configured_limit):
        now = time.monotonic()
        with self.lock:
            self.admissions = [stamp for stamp in self.admissions if now - stamp < 60]
            self.admissions.append(now)
            return configured_limit is not None and len(self.admissions) > configured_limit

    def csrf_over_limit(self, configured_limit):
        now = time.monotonic()
        with self.lock:
            self.csrf_requests = [stamp for stamp in self.csrf_requests if now - stamp < 3600]
            self.csrf_requests.append(now)
            return configured_limit is not None and len(self.csrf_requests) > configured_limit

    def add(self, sample):
        require(sample.operation in OPERATIONS)
        with self.lock:
            if len(self.samples) >= MAX_SAMPLES:
                self.failures["metric_limit"] += 1
                raise HarnessError("metric_limit")
            self.samples.append(sample)
            if sample.classification == "EXPECTED_SECURITY_429":
                self.security_interrupted = True

    def fail(self, code):
        with self.lock:
            self.failures[code if code in FAILURE_CODES else "candidate_failure"] += 1

    def transport_diagnostics(self):
        with self.lock:
            samples = list(self.samples)
        groups = Counter()
        total, overflow = 0, 0
        fields = ("error_category", "exception_class", "reason_class", "errno", "winerror", "failure_stage")
        for sample in samples:
            error = sample.transport_error
            if error is None:
                continue
            total += 1
            key = (sample.operation,) + tuple(getattr(error, name) for name in fields)
            if key in groups or len(groups) < MAX_DIAGNOSTIC_GROUPS:
                groups[key] += 1
            else:
                overflow += 1
        rows = []
        for key, count in sorted(groups.items(), key=lambda item: tuple(
                "" if value is None else str(value) for value in item[0])):
            rows.append(dict(zip(("operation",) + fields, key), count=count))
        return {"failure_count": total, "group_limit": MAX_DIAGNOSTIC_GROUPS,
                "groups": rows, "overflow_failure_count": overflow}


    def aggregate(self):
        groups = defaultdict(list)
        with self.lock:
            samples = list(self.samples)
        for sample in samples:
            groups[sample.operation].append(sample)
        result = {}
        for operation, rows in sorted(groups.items()):
            values = [row.elapsed_ms for row in rows]
            classes = Counter(row.classification for row in rows)
            result[operation] = {
                "requests": len(rows), "success": classes["SUCCESS"],
                "unexpected_failures": sum(v for k, v in classes.items()
                                           if k not in {"SUCCESS", "EXPECTED_SECURITY_429"}),
                "security_429": sum(row.status == 429 for row in rows),
                "expected_security_429": classes["EXPECTED_SECURITY_429"],
                "timeouts": classes["TIMEOUT"],
                "statuses": dict(Counter(str(row.status) for row in rows)),
                "min_ms": round(min(values), 3), "p50_ms": round(statistics.median(values), 3),
                "p95_ms": percentile(values, 0.95), "p99_ms": percentile(values, 0.99),
                "max_ms": round(max(values), 3),
            }
            result[operation]["stage_timings_ms"] = {}
            for field_name in ("open_or_headers_ms", "body_read_decode_ms", "ci_app_ms", "ci_outside_app_ms", "ci_entry_ms", "ci_thread_cpu_ms"):
                timings = [getattr(row, field_name) for row in rows if getattr(row, field_name) is not None]
                result[operation]["stage_timings_ms"][field_name] = {
                    "samples": len(timings),
                    "p50_ms": round(statistics.median(timings), 3) if timings else None,
                    "p95_ms": percentile(timings, 0.95),
                    "max_ms": max(timings) if timings else None,
                }
                if field_name == "ci_thread_cpu_ms" and timings:
                    total = math.fsum(timings)
                    result[operation]["stage_timings_ms"][field_name].update(
                        min_ms=round(min(timings), 3), total_ms=round(total, 3),
                        mean_ms=round(total / len(timings), 3),
                    )
            if operation in {"attempt_start", "attempt_submit"}:
                result[operation]["raw_ms"] = [round(value, 3) for value in values]
        return result


class Client:
    def __init__(self, target, metrics, timeout=15, confirmed_verify_ip_limit=None):
        self.target = validate_target(target, acknowledge_staging=True)
        self.candidate_index = -1
        self.origin = target.rsplit("/api/v1", 1)[0]
        self.metrics, self.timeout = metrics, timeout
        self.confirmed_verify_ip_limit = confirmed_verify_ip_limit
        self.confirmed_csrf_hourly_limit = None
        self.cookies = IsolatedCookieJar()
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
            urllib.request.HTTPCookieProcessor(self.cookies), NoRedirect())
        self.csrf = None
        self.token_lock = threading.Lock()
        self.benchmark_grant = None

    def request(self, operation, path, method="GET", body=None, phase="NORMAL TRAFFIC", binary=False, primary=False):
        require(operation in OPERATIONS)
        # Only internal fixed API paths constructed by this module.
        require(not path.startswith("/") and ".." not in path and
                not any(c in path for c in "?#:"))
        headers = {"Accept": "image/png" if binary else "application/json",
                   "Origin": self.origin, "Referer": self.origin + "/take-exam"}
        if self.benchmark_grant and path in {"auth/csrf/", "quick-exam/verify/", "quick-exam/logout/"}:
            headers[BENCHMARK_HEADER] = self.benchmark_grant
        encoded = None
        if method != "GET":
            with self.token_lock:
                token = self.csrf
            require(isinstance(token, str) and bool(token))
            headers["X-CSRFToken"] = token
            headers["Content-Type"] = "application/json"
            encoded = json.dumps(body if body is not None else {}).encode("utf-8")
        if self.target.rstrip("/") == "http://127.0.0.1:8765/api/v1":
            headers["X-Madaar-CI-Sent-Ns"] = str(time.perf_counter_ns())
        request = urllib.request.Request(self.target + "/" + path, data=encoded, headers=headers, method=method)
        issued = time.monotonic()
        started = time.perf_counter()
        status, data, outcome = 0, None, "UNEXPECTED_FAILURE"
        over_limit = self.metrics.verify_over_limit(self.confirmed_verify_ip_limit) if operation == "quick_verify" else False
        csrf_over_limit = self.metrics.csrf_over_limit(self.confirmed_csrf_hourly_limit) if operation == "csrf_bootstrap" else False
        stage, diagnostic = "OPEN_OR_HEADERS", None
        headers_at, body_completed_at = None, None
        app_ms = entry_ms = thread_cpu_ms = None
        try:
            try:
                response = self.opener.open(request, timeout=self.timeout)
            except urllib.error.HTTPError as error:
                response = error
            with response:
                status = response.code
                headers_at = time.perf_counter()
                if self.target.rstrip("/") == "http://127.0.0.1:8765/api/v1":
                    def read_timing(header):
                        try:
                            value = float(response.headers.get(header, ""))
                            if math.isfinite(value) and 0 <= value <= self.timeout * 1000:
                                return value
                        except (ValueError, TypeError):
                            pass
                        return None
                    app_ms = read_timing("X-Madaar-CI-App-Ms")
                    entry_ms = read_timing("X-Madaar-CI-Entry-Ms")
                    thread_cpu_ms = read_timing("X-Madaar-CI-Thread-CPU-Ms")
                stage = "HEADERS_PROCESSING"
                outcome = classify(status, operation, known_verify_over_limit=over_limit,
                                   retry_after=response.headers.get("Retry-After"), known_csrf_over_limit=csrf_over_limit)
                if outcome == "SUCCESS":
                    stage = "BODY_READ"
                    content = response.read(MAX_RESPONSE_BYTES + 1)
                    if len(content) > MAX_RESPONSE_BYTES:
                        outcome = "UNEXPECTED_FAILURE"
                        diagnostic = TransportDiagnostic("RESPONSE_TOO_LARGE", None, None, None, None, stage)
                    elif status == 204 or binary:
                        data = None
                    else:
                        stage = "BODY_DECODE"
                        try:
                            data = json.loads(content.decode("utf-8"))
                        except (ValueError, UnicodeError) as error:
                            outcome = "UNEXPECTED_FAILURE"
                            diagnostic = transport_diagnostic(error, stage)
                    body_completed_at = time.perf_counter()
                stage = "RESPONSE_CLOSE"
        except (TimeoutError, socket.timeout) as error:
            outcome = "TIMEOUT"
            diagnostic = transport_diagnostic(error, stage)
        except urllib.error.URLError as error:
            outcome = "TIMEOUT" if isinstance(error.reason, (TimeoutError, socket.timeout)) else "UNEXPECTED_FAILURE"
            diagnostic = transport_diagnostic(error, stage)
        except (OSError, ValueError, HTTPException) as error:
            outcome = "UNEXPECTED_FAILURE"
            diagnostic = transport_diagnostic(error, stage)
        finished = time.perf_counter()
        elapsed_ms = round((finished-started)*1000, 3)
        open_ms = round(((headers_at if headers_at is not None else finished)-started)*1000, 3)
        body_ms = None
        if headers_at is not None and (body_completed_at is not None or stage in {"BODY_READ", "BODY_DECODE"}):
            body_ms = round(((body_completed_at if body_completed_at is not None else finished)-headers_at)*1000, 3)
        self.metrics.add(Sample(operation, phase, status, elapsed_ms,
                                outcome, issued, self.candidate_index, primary, diagnostic, open_ms, body_ms,
                                app_ms, max(0.0, round(open_ms - app_ms, 3)) if app_ms is not None else None,
                                entry_ms, thread_cpu_ms))
        if operation == "csrf_bootstrap" and outcome == "SUCCESS":
            require(isinstance(data, dict) and isinstance(data.get("csrfToken"), str) and data["csrfToken"])
            with self.token_lock:
                self.csrf = data["csrfToken"]
        return Reply(status, data, outcome, diagnostic, open_ms, body_ms, elapsed_ms)

    def call(self, *args, **kwargs):
        reply = self.request(*args, **kwargs)
        if reply.classification == "EXPECTED_SECURITY_429":
            raise HarnessError("expected_security_stop")
        require(reply.classification == "SUCCESS", "http_failure")
        return reply.data

    def bootstrap(self, phase):
        return self.call("csrf_bootstrap", "auth/csrf/", phase=phase)


@dataclass(repr=False)
class Expected:
    attempt: int = 0
    deadline: str = ""
    order: tuple = ()
    answers: dict = field(default_factory=dict)
    reviews: dict = field(default_factory=dict)
    terminal: dict = field(default_factory=dict)
    recovered: int = 0
    completed: bool = False
    final_state: str = "NOT_STARTED"
    phase: str = "VERIFY"
    failure: object = None
    submission_attempted: bool = False
    submitted: bool = False
    final_polling_completed: bool = False
    stop: object = field(default_factory=threading.Event)
    lock: object = field(default_factory=threading.RLock)


def candidate_error(client, state, error):
    if isinstance(error, CandidateFailure):
        return error
    context = getattr(client, "_candidate_context", None)
    phase, operation, status = getattr(context, "value", (state.phase, None, None))
    code = error.code if isinstance(error, HarnessError) else "candidate_failure"
    category = transport_diagnostic(error, "OPEN_OR_HEADERS").error_category if isinstance(error, OSError) else code
    return CandidateFailure(code, phase, operation, category, status)


def track_candidate_requests(client, state, cancel):
    """Instrument each isolated client; thread-local context separates foreground/poll errors."""
    original = client.request
    client._candidate_context = threading.local()

    def request(operation, path, *args, **kwargs):
        phase = kwargs.get("phase", "NORMAL TRAFFIC")
        client._candidate_context.value = (phase, operation, None)
        if state.stop.is_set() or cancel.is_set():
            raise CandidateFailure("cancelled", phase, operation)
        if operation == "attempt_submit" and kwargs.get("primary"):
            state.submission_attempted = True
        try:
            reply = original(operation, path, *args, **kwargs)
        except Exception as error:
            raise candidate_error(client, state, error) from None
        client._candidate_context.value = (phase, operation, reply.status)
        if reply.classification != "SUCCESS":
            code = "expected_security_stop" if reply.classification == "EXPECTED_SECURITY_429" else "http_failure"
            category = reply.transport_error.error_category if reply.transport_error else reply.classification
            raise CandidateFailure(code, phase, operation, category, reply.status)
        return reply

    client.request = request


def stop_candidate(index, client, state, error, cancel, gates=None):
    failure = candidate_error(client, state, error)
    with state.lock:
        if state.final_state in {"FAILED", "CANCELLED"}:
            return
        global_stop = failure.code in {"expected_security_stop", "metric_limit", "phase_gate", "cancelled"}
        state.failure = failure
        state.final_state = "CANCELLED" if global_stop else "FAILED"
        state.stop.set()
        if failure.code not in {"expected_security_stop", "cancelled", "metric_limit"}:
            client.metrics.fail(failure.code)
    if global_stop:
        cancel.set()
        if gates is not None:
            gates.abort()
    elif gates is not None:
        gates.withdraw(index)


class CandidateCancellation:
    def __init__(self, global_stop, local_stop):
        self.global_stop, self.local_stop = global_stop, local_stop

    def is_set(self):
        return self.global_stop.is_set() or self.local_stop.is_set()

    def wait(self, timeout):
        deadline = time.monotonic() + timeout
        while not self.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            self.local_stop.wait(min(remaining, 0.1))
        return True


def choose_options(question, seed, ordinal):
    require(isinstance(question, dict) and isinstance(question.get("question"), dict))
    options = question.get("options")
    require(isinstance(options, list) and len(options) >= 2)
    ids = [option.get("id") for option in options if isinstance(option, dict)]
    require(len(ids) == len(options) and all(positive_id(value) for value in ids) and len(set(ids)) == len(ids))
    kind = question.get("question", {}).get("question_type")
    require(kind in {"multiple_choice", "multiple_select", "true_false"})
    require(kind != "true_false" or len(ids) == 2)
    position = (seed + ordinal) % len(ids)
    if kind == "multiple_select":
        return ids, [ids[position], ids[(position+1) % len(ids)]]
    return ids, [ids[position]]


def save_answer(client, state, question, selected):
    data = client.call("answer_save", f"quick-exam/attempt/{state.attempt}/questions/{question}/answer/",
                       method="PUT", body={"selected_options": selected})
    require(isinstance(data, dict) and data.get("question") == question and
            data.get("selected_options") == selected and data.get("answered") == bool(selected), "save_failed")
    # Never update the expected state on HTTP/acknowledgement failure.
    state.answers[question] = tuple(sorted(selected))


def terminal_signature(data):
    require(isinstance(data, dict) and positive_id(data.get("id")) and
            data.get("status") in {"submitted", "expired"} and isinstance(data.get("submitted_at"), str))
    # The submit response encodes UTC while the detail serializer may use
    # the configured local timezone. Compare the instant, not its spelling.
    try:
        submitted = dt.datetime.fromisoformat(data["submitted_at"].replace("Z", "+00:00"))
        require(submitted.utcoffset() is not None)
    except (ValueError, TypeError):
        raise HarnessError("contract_failure") from None
    return {"id": data["id"], "status": data["status"],
            "submitted_at": submitted.astimezone(dt.timezone.utc).isoformat(),
            "immediate_score": data.get("immediate_score")}


@dataclass(frozen=True)
class Profile:
    name: str
    interval_min: float
    interval_max: float
    poll_seconds: float
    submit_after: float
    expected_questions: object
    expected_duration: object

    @classmethod
    def create(cls, name):
        if name == "realistic":
            return cls(name, 25, 40, 20, 3480, 100, 60)
        return cls("development", 0.05, 0.08, 0.1, 8, None, None)

    def schedule(self, seed, index, count):
        rng = random.Random(seed + index * 1009)
        return [rng.uniform(self.interval_min, self.interval_max) for _ in range(count)]


def worker_plan(count):
    require(type(count) is int and 1 <= count <= MAX_CANDIDATES)
    # Blocking journey workers must all reach the same barriers. Auxiliary
    # workers execute finite HTTP calls; a single scheduler owns polling cadence.
    return {"candidate": count, "auxiliary": min(16, count), "poll_scheduler": 1}


def validate_cli_cohort(credentials, requested=None):
    count = len(credentials)
    if count not in SUPPORTED_COHORT_SIZES:
        raise ValueError("CLI cohort must contain exactly 10, 50 or 100 candidates.")
    if requested is not None and requested != count:
        raise ValueError("Requested cohort size must match the manifest.")
    return count


@dataclass
class PollEntry:
    function: object
    stop: object
    interval: float
    due: float
    handle: object = field(default_factory=concurrent.futures.Future)
    busy: bool = False


class AuxiliaryScheduler:
    """Finite auxiliary tasks, one scheduler, at most one outstanding poll/client."""
    def __init__(self, workers, metrics, cancel):
        require(type(workers) is int and 1 <= workers <= 16)
        self.executor = concurrent.futures.ThreadPoolExecutor(max_workers=workers)
        self.metrics, self.cancel = metrics, cancel
        self.entries = []
        self.lock = threading.RLock()
        self.wake, self.closed = threading.Event(), threading.Event()
        self.stats = {"poll_tasks_started": 0, "max_task_start_delay_ms": 0.0}
        self.thread = threading.Thread(target=self._schedule, name="capacity-poll-scheduler")

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exception):
        self.closed.set()
        self.wake.set()
        self.thread.join()
        self.executor.shutdown(wait=True)

    def submit(self, function, *args):
        return self.executor.submit(function, *args)

    def schedule_poll(self, function, stop, interval, first_due):
        require(interval > 0)
        with self.lock:
            require(not self.closed.is_set() and len(self.entries) < MAX_CANDIDATES)
            entry = PollEntry(function, stop, interval, first_due)
            self.entries.append(entry)
        self.wake.set()
        return entry.handle

    def _invoke(self, entry, due):
        if entry.stop.is_set() or self.cancel.is_set() or self.closed.is_set():
            return False
        with self.lock:
            self.stats["poll_tasks_started"] += 1
            delay = max(0.0, time.monotonic() - due) * 1000
            self.stats["max_task_start_delay_ms"] = round(max(self.stats["max_task_start_delay_ms"], delay), 3)
        return entry.function()

    def _complete(self, entry, future):
        with self.lock:
            entry.busy = False
            try:
                keep_polling = future.result()
            except Exception as error:
                entry.stop.set()
                entry.handle.set_exception(error)
            else:
                if not keep_polling or entry.stop.is_set() or self.cancel.is_set() or self.closed.is_set():
                    entry.handle.set_result(None)
                elif entry.due < time.monotonic():
                    # Skip missed intervals rather than issuing a catch-up burst.
                    entry.due = time.monotonic() + entry.interval
        self.wake.set()

    def _schedule(self):
        while not self.closed.is_set():
            with self.lock:
                now = time.monotonic()
                for entry in self.entries:
                    if entry.handle.done() or entry.busy:
                        continue
                    if entry.stop.is_set() or self.cancel.is_set():
                        entry.handle.set_result(None)
                    elif entry.due <= now:
                        due = entry.due
                        entry.due += entry.interval
                        entry.busy = True
                        future = self.executor.submit(self._invoke, entry, due)
                        future.add_done_callback(lambda result, item=entry: self._complete(item, result))
            self.wake.wait(0.01)
            self.wake.clear()
        with self.lock:
            for entry in self.entries:
                if not entry.handle.done() and not entry.busy:
                    entry.handle.set_result(None)

    def snapshot(self):
        with self.lock:
            return dict(self.stats)


class PhaseGates:
    def __init__(self, count, timeout):
        self.count = count
        self.condition = threading.Condition()
        self.arrivals = {"start": set(), "submit": set()}
        self.withdrawn, self.released = set(), set()
        self.aborted = False
        self.timeout = timeout

    def wait(self, phase, participant=None):
        participant = threading.get_ident() if participant is None else participant
        with self.condition:
            self.arrivals[phase].add(participant)
            self.condition.notify_all()
            deadline = time.monotonic() + self.timeout
            while True:
                if self.aborted:
                    raise HarnessError("phase_gate")
                if participant in self.withdrawn:
                    raise HarnessError("candidate_failure")
                if phase in self.released or len(self.arrivals[phase] - self.withdrawn) >= self.count - len(self.withdrawn):
                    self.released.add(phase)
                    self.condition.notify_all()
                    return
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self.abort()
                    raise HarnessError("phase_gate")
                self.condition.wait(remaining)

    def withdraw(self, participant):
        with self.condition:
            self.withdrawn.add(participant)
            self.condition.notify_all()

    def abort(self):
        with self.condition:
            self.aborted = True
            self.condition.notify_all()


def wait_until(deadline, cancel):
    if cancel.wait(max(0.0, deadline - time.monotonic())):
        raise HarnessError("cancelled")


def summary(client, state, phase="NORMAL TRAFFIC", active=True):
    data = client.call("attempt_summary", f"quick-exam/attempt/{state.attempt}/", phase=phase)
    require(isinstance(data, dict) and data.get("id") == state.attempt)
    require(data.get("expires_at") == state.deadline, "deadline_changed")
    if active:
        require(data.get("status") == "in_progress" and data.get("remaining_seconds", 0) > 0, "early_terminal")
    return data


def poll_status(client, state, submission_started):
    data = summary(client, state, phase="SUBMISSION" if submission_started else "NORMAL TRAFFIC", active=False)
    if data.get("status") == "in_progress":
        require(data.get("remaining_seconds", 0) > 0, "early_terminal")
        return True
    # An in-flight poll can observe the submit before its response reaches us.
    require(submission_started and data.get("status") == "submitted", "early_terminal")
    return False


def navigation(client, state, phase="NORMAL TRAFFIC"):
    rows = client.call("attempt_navigation", f"quick-exam/attempt/{state.attempt}/questions/", phase=phase)
    require(isinstance(rows, list) and 1 <= len(rows) <= 100)
    require(all(isinstance(row, dict) and positive_id(row.get("id")) and positive_id(row.get("order")) for row in rows))
    rows = sorted(rows, key=lambda row: row["order"])
    order = tuple(row["id"] for row in rows)
    require(len(set(order)) == len(order) and len({row["order"] for row in rows}) == len(rows))
    if state.order:
        require(state.order == order, "navigation_changed")
    else:
        state.order = order
    return rows


def retrieve(client, state, question, recover=False, phase="NORMAL TRAFFIC"):
    data = client.call("question_retrieve", f"quick-exam/attempt/{state.attempt}/questions/{question}/", phase=phase)
    require(isinstance(data, dict) and data.get("id") == question and isinstance(data.get("question"), dict))
    if recover:
        selected = data.get("selected_options")
        require(isinstance(selected, list) and all(positive_id(value) for value in selected))
        require(tuple(sorted(selected)) == state.answers[question], "answer_recovery")
        if question in state.reviews:
            require(data.get("marked_for_review") == state.reviews[question], "review_recovery")
        state.recovered += 1
    media = data["question"].get("media", [])
    require(isinstance(media, list) and len(media) <= 20)
    for asset in media:
        media_id = asset.get("id") if isinstance(asset, dict) else None
        require(isinstance(media_id, str) and len(media_id) <= 36 and
                all(character in "0123456789abcdef-" for character in media_id) and media_id)
        client.call("question_media", f"quick-exam/media/{media_id}/", phase=phase, binary=True)
    return data


def review(client, state, question, marked):
    data = client.call("review_toggle", f"quick-exam/attempt/{state.attempt}/questions/{question}/review/",
                       method="PATCH", body={"marked_for_review": marked})
    require(isinstance(data, dict) and data.get("question") == question and data.get("marked_for_review") is marked)
    state.reviews[question] = marked


def integrity(client, state, signal=None, phase="NORMAL TRAFFIC"):
    data = client.call("integrity_event", f"quick-exam/attempt/{state.attempt}/integrity/",
                       method="POST" if signal else "GET", body={"signal": signal} if signal else None, phase=phase)
    require(isinstance(data, dict) and data.get("attempt_status") == "in_progress", "integrity_failed")
    require(type(data.get("interruption_count")) is int and data["interruption_count"] == 0, "fixture_mismatch")
    return data


def admit(client, credential, profile):
    client.bootstrap("VERIFY")
    reply = client.request("quick_verify", "quick-exam/verify/", method="POST", phase="VERIFY",
                           body={"exam_code": credential.exam_code, "candidate_id": credential.candidate_id, "pin": credential.pin})
    if reply.classification == "EXPECTED_SECURITY_429":
        return False
    require(reply.classification == "SUCCESS" and isinstance(reply.data, dict) and reply.data.get("verified") is True,
            "verification_failed")
    context = client.call("quick_session", "quick-exam/session/", phase="VERIFY")
    require(isinstance(context, dict) and context.get("candidate", {}).get("candidate_id") == credential.candidate_id,
            "identity_mismatch")
    assessment, availability = context.get("assessment", {}), context.get("availability", {})
    require(positive_id(assessment.get("id")) and type(assessment.get("question_count")) is int and
            1 <= assessment["question_count"] <= 100 and positive_id(assessment.get("duration_minutes")), "fixture_mismatch")
    require(availability.get("can_start") is True and availability.get("active_attempt_id") is None and
            availability.get("attempts_remaining") == assessment.get("attempt_limit") == 1, "fixture_not_ready")
    if profile.expected_questions is not None:
        require(assessment["question_count"] == profile.expected_questions and
                assessment["duration_minutes"] == profile.expected_duration, "fixture_mismatch")
    return assessment["id"], assessment["question_count"]


def repeated_start(client, state):
    retry = client.call("attempt_start", "quick-exam/start/", method="POST", body={}, phase="START")
    require(isinstance(retry, dict) and retry.get("id") == state.attempt, "duplicate_start")
    require(retry.get("status") == "in_progress" and retry.get("expires_at") == state.deadline, "deadline_changed")


def candidate_journey(index, client, state, profile, seed, gates, aux_pool, cancel):
    stop_poll = threading.Event()
    submitting = threading.Event()
    poll_future = None
    pending_summary = None
    candidate_cancel = CandidateCancellation(cancel, state.stop)
    try:
        state.phase = "START"
        gates.wait("start", index)
        start = client.call("attempt_start", "quick-exam/start/", method="POST", body={}, phase="START", primary=True)
        if isinstance(start, dict) and positive_id(start.get("id")):
            state.attempt = start["id"]
        require(isinstance(start, dict) and positive_id(start.get("id")) and start.get("status") == "in_progress")
        require(isinstance(start.get("expires_at"), str))
        state.attempt, state.deadline = start["id"], start["expires_at"]
        began = time.monotonic()
        pending_summary = aux_pool.submit(summary, client, state, "START")
        rows = navigation(client, state, "START")
        pending_summary.result()
        require(start.get("total_questions") == len(rows), "fixture_mismatch")
        if index % 5 == 0:
            repeated_start(client, state)
        first_question = retrieve(client, state, rows[0]["id"], phase="START")
        client.bootstrap("START")
        integrity(client, state, phase="START")

        def poll_once():
            if candidate_cancel.is_set() or stop_poll.is_set():
                return False
            try:
                return poll_status(client, state, submitting.is_set())
            except Exception as error:
                failure = candidate_error(client, state, error)
                stop_candidate(index, client, state, failure, cancel, gates)
                raise failure from None

        state.phase = "NORMAL TRAFFIC"
        poll_future = aux_pool.schedule_poll(poll_once, stop_poll, profile.poll_seconds,
                                              began + profile.poll_seconds)
        for ordinal, (row, interval) in enumerate(zip(rows, profile.schedule(seed, index, len(rows)))):
            require(not candidate_cancel.is_set(), "cancelled")
            if poll_future.done():
                poll_future.result()
            question = first_question if ordinal == 0 else retrieve(client, state, row["id"])
            wait_until(time.monotonic()+interval, candidate_cancel)
            offered, selected = choose_options(question, seed+index, ordinal)
            save_answer(client, state, row["id"], selected)
            if ordinal % 23 == 11:
                # Immediate second save mirrors a changed selection/toggle.
                changed = selected[:1] if len(selected) > 1 else [offered[(offered.index(selected[0])+1) % len(offered)]]
                save_answer(client, state, row["id"], changed)
            if ordinal in {7, 41, 76}:
                review(client, state, row["id"], True)
                review(client, state, row["id"], False)
            if ordinal == 12:
                integrity(client, state, "copy_attempt")
            if ordinal == 45 and index % 5 == 0:
                # Recover acknowledged state with the same cookie; no reverify.
                client.call("quick_session", "quick-exam/session/")
                summary(client, state)
                navigation(client, state)
                retrieve(client, state, row["id"], recover=True)
        # No pending writes: saves are awaited serially as the runner flushes.
        require(len(state.answers) == len(rows), "save_failed")
        state.phase = "RECONCILIATION"
        for row in rows:
            retrieve(client, state, row["id"], recover=True, phase="RECONCILIATION")
        wait_until(began + profile.submit_after, candidate_cancel)
        gates.wait("submit", index)
        state.phase = "SUBMISSION"
        submitting.set()
        # Issue the primary request immediately; cleanup cannot widen the spike.
        submitted = client.call("attempt_submit", f"quick-exam/attempt/{state.attempt}/submit/",
                                method="POST", body={}, phase="SUBMISSION", primary=True)
        state.terminal = terminal_signature(submitted)
        require(state.terminal["id"] == state.attempt and state.terminal["status"] == "submitted", "early_terminal")
        state.submitted = True
        stop_poll.set()
        poll_future.result()
        if index % 5 == 0:
            repeat = client.call("attempt_submit", f"quick-exam/attempt/{state.attempt}/submit/",
                                 method="POST", body={}, phase="SUBMISSION")
            require(terminal_signature(repeat) == state.terminal, "submission_changed")
        client.call("quick_session", "quick-exam/session/", phase="SUBMISSION")
        complete = client.call("completion", "quick-exam/attempt/", phase="SUBMISSION")
        require(terminal_signature(complete) == state.terminal, "submission_changed")
        state.final_polling_completed = True
        client.bootstrap("SUBMISSION")
        client.call("logout", "quick-exam/logout/", method="POST", body={}, phase="SUBMISSION")
        state.completed = True
        state.final_state = "COMPLETED"
    except Exception as error:
        stop_candidate(index, client, state, error, cancel, gates)
    finally:
        stop_poll.set()
        if pending_summary is not None:
            try:
                pending_summary.result()
            except Exception:
                pass  # The journey records this error, or already failed elsewhere.
        if poll_future is not None:
            try:
                poll_future.result()
            except Exception:
                # Cleanup only: the candidate failure was already recorded.
                pass


def evaluate(metrics, states, profile):
    """Read-only evaluation: retries never stand in for primary cohort requests."""
    aggregate = metrics.aggregate()
    with metrics.lock:
        samples, failures = list(metrics.samples), Counter(metrics.failures)
    performance = {}
    for operation, target in PERFORMANCE_GATES.items():
        rows = [sample for sample in samples if sample.operation == operation]
        if operation in {"attempt_start", "attempt_submit"}:
            rows = [sample for sample in rows if sample.primary]
        p95 = percentile([sample.elapsed_ms for sample in rows], 0.95)
        performance[operation] = None if p95 is None else p95 <= target
    unexpected = sum(row["unexpected_failures"] for row in aggregate.values())
    expected_429 = sum(row["expected_security_429"] for row in aggregate.values())
    timeouts = sum(row["timeouts"] for row in aggregate.values())
    unexpected_5xx = sum(sample.status >= 500 for sample in samples)
    verified_ids = [state.attempt for state in states if state.attempt]
    duplicates = len(verified_ids) - len(set(verified_ids))
    complete = bool(states) and all(state.completed for state in states)
    spike_windows, primary_latency, primary_metrics = {}, {}, {}
    for operation in ("attempt_start", "attempt_submit"):
        primary = [sample for sample in samples if sample.operation == operation and sample.primary]
        counts = Counter(sample.candidate_index for sample in primary)
        valid = set(counts) == set(range(len(states))) and all(count == 1 for count in counts.values())
        primary_latency[operation] = [sample.elapsed_ms for sample in sorted(primary, key=lambda sample: sample.candidate_index)]
        values = primary_latency[operation]
        primary_metrics[operation] = {
            "scope": "primary_requests_only", "requests": len(values),
            "p50_ms": round(statistics.median(values), 3) if values else None,
            "p95_ms": percentile(values, 0.95), "p99_ms": percentile(values, 0.99),
            "max_ms": max(values) if values else None,
        }
        if not primary or not valid:
            spike_windows[operation] = None
            # Missing phases during refused admission/cancellation are incomplete,
            # not invented application-capacity failures.
            if complete or any(count > 1 for count in counts.values()):
                failures["spike_window"] += 1
            continue
        window = max(sample.issued_at for sample in primary) - min(sample.issued_at for sample in primary)
        spike_windows[operation] = round(window, 3)
        if window > 5.0:
            failures["spike_window"] += 1
    fail = bool(failures or unexpected or timeouts or duplicates or unexpected_5xx or
                any(value is False for value in performance.values()))
    covered = all(value is not None for value in performance.values()) and all(
        value is not None for value in spike_windows.values())
    client_result = "FAIL" if fail else "PASS" if complete and covered else "INCOMPLETE"
    candidate_results = []
    for index, state in enumerate(states):
        failure = state.failure
        candidate_results.append({
            "slot": index + 1, "final_state": "COMPLETED" if state.completed else state.final_state,
            "failed_phase": failure.phase if failure else None,
            "failed_operation": failure.operation if failure else None,
            "error_category": failure.category if failure else None,
            "http_status": failure.status if failure else None,
            "attempt_id": state.attempt or None,
            "submission_attempted": state.submission_attempted, "submission_completed": state.submitted,
            "final_polling_completed": state.final_polling_completed,
        })
    failed = [row for row in candidate_results if row["final_state"] == "FAILED"]
    completed_count = sum(state.completed for state in states)
    candidate_summary = {
        "cohort_size": len(states), "completed_candidates": completed_count,
        "failed_candidates": len(failed),
        "cancelled_candidates": sum(row["final_state"] == "CANCELLED" for row in candidate_results),
        "completion_rate_percent": round(100 * completed_count / len(states), 2) if states else 0.0,
        "candidate_failure_rate_percent": round(100 * len(failed) / len(states), 2) if states else 0.0,
        "failed_candidates_by_phase": dict(Counter(row["failed_phase"] for row in failed)),
        "failed_candidates_by_operation": dict(Counter(row["failed_operation"] or "UNKNOWN" for row in failed)),
        "failed_candidates_by_error_category": dict(Counter(row["error_category"] for row in failed)),
        "submissions_attempted": sum(state.submission_attempted for state in states),
        "submissions_completed": sum(state.submitted for state in states),
    }
    return {
        "operations": aggregate,
        "transport_diagnostics": metrics.transport_diagnostics(),
        "candidate_results": candidate_results,
        "correctness": {"client_result": client_result, **candidate_summary,
                        "client_observed_duplicate_attempt_ids": duplicates,
                        "acknowledged_questions": sum(len(s.answers) for s in states),
                        "recovered_question_checks": sum(s.recovered for s in states),
                        "failures": dict(failures),
                        "server_db_checks": {check: "SERVER VERIFICATION REQUIRED" for check in SERVER_CHECKS}},
        "initial_performance_gates": performance,
        "spike_windows_seconds": spike_windows, "primary_cohort_latency_ms": primary_latency,
        "primary_cohort_metrics": primary_metrics,
        "operation_aggregate_scope": "All requests, including legitimate retries; primary gates use primary_cohort_metrics.",
        "expected_security_429s": expected_429, "unexpected_failures": unexpected,
        "unexpected_5xx": unexpected_5xx, "timeouts": timeouts,
        "result": "FAIL" if fail else "INCOMPLETE",
        "acceptance_profile": profile.name == "realistic",
        "interpretation": "HTTP-only evidence; server/DB reconciliation and human acceptance are required.",
        "percentile_note": "Nearest-rank p95; p99 omitted below 100 samples. Development is not acceptance evidence.",
        "reconciliation_note": "Pre-submit answer rereads are separately labelled RECONCILIATION, beyond ordinary browser traffic.",
    }


def run_benchmark(target, credentials, profile, seed=1729, admission_interval=7, timeout=15,
                  confirmed_verify_ip_limit=None, client_factory=Client, confirmed_csrf_hourly_limit=None,
                  authorization_grants=None):
    target = validate_target(target, acknowledge_staging=True)
    if authorization_grants is not None and (
        len(authorization_grants) != len(credentials)
        or confirmed_verify_ip_limit is not None or confirmed_csrf_hourly_limit is not None
    ):
        raise ValueError("Benchmark authorization cannot be combined with shared-IP classification.")
    plan = worker_plan(len(credentials))
    started_at = dt.datetime.now(dt.timezone.utc).isoformat()
    metrics = Metrics()
    states = [Expected() for _ in credentials]
    clients = [client_factory(target, metrics, timeout, confirmed_verify_ip_limit) for _ in credentials]
    for index, client in enumerate(clients):
        client.candidate_index = index
        client.confirmed_csrf_hourly_limit = confirmed_csrf_hourly_limit
        if authorization_grants is not None:
            client.benchmark_grant = authorization_grants[index]
    cancel = threading.Event()
    for client, state in zip(clients, states):
        track_candidate_requests(client, state, cancel)
    admitted, fixture = [], None
    poll_stats = {"poll_tasks_started": 0, "max_task_start_delay_ms": 0.0}
    try:
        for index, (client, credential) in enumerate(zip(clients, credentials)):
            if index:
                wait_until(time.monotonic()+admission_interval, cancel)
            try:
                identity = admit(client, credential, profile)
                if not identity:
                    raise HarnessError("expected_security_stop")
                if fixture is not None and identity != fixture:
                    # Mixed fixture identities invalidate the synchronized workload.
                    stop_candidate(index, client, states[index], HarnessError("fixture_mismatch"), cancel)
                    cancel.set()
                    break
                fixture = identity
                admitted.append(index)
            except Exception as error:
                stop_candidate(index, client, states[index], error, cancel)
                if cancel.is_set():
                    break
        if admitted and not cancel.is_set():
            gates = PhaseGates(len(admitted), max(60, profile.submit_after+600))
            # <=100 journey workers + <=16 finite auxiliary workers + one scheduler.
            with AuxiliaryScheduler(plan["auxiliary"], metrics, cancel) as aux_pool, \
                    concurrent.futures.ThreadPoolExecutor(max_workers=plan["candidate"]) as candidate_pool:
                try:
                    futures = [candidate_pool.submit(candidate_journey, index, clients[index], states[index], profile,
                                                    seed, gates, aux_pool, cancel) for index in admitted]
                    for future in futures:
                        future.result()
                except KeyboardInterrupt:
                    cancel.set()
                    gates.abort()
                    metrics.fail("cancelled")
                poll_stats = aux_pool.snapshot()
    except KeyboardInterrupt:
        cancel.set()
        metrics.fail("cancelled")
    if cancel.is_set():
        for state in states:
            if not state.completed and state.final_state != "FAILED":
                state.final_state = "CANCELLED"
                state.stop.set()
    report = evaluate(metrics, states, profile)
    with metrics.lock:
        phases = {phase: dict(Counter(sample.classification for sample in metrics.samples if sample.phase == phase))
                  for phase in ["VERIFY", "START", "NORMAL TRAFFIC", "RECONCILIATION", "SUBMISSION"]}
    report.update(profile=profile.name.upper()+" PROFILE", target=target, cohort_size=len(credentials),
                  start_time=started_at, end_time=dt.datetime.now(dt.timezone.utc).isoformat(), phases=phases,
                  load_generator_workers=plan, poll_scheduler=poll_stats)
    return report


def format_report(report):
    # Reports are built solely from safe aggregate fields, never state/credentials.
    return json.dumps(report, ensure_ascii=True, indent=2, allow_nan=False)


def bounded_number(raw, lower, upper):
    try:
        value = float(raw)
        if not math.isfinite(value) or not lower <= value <= upper:
            raise ValueError()
        return value
    except ValueError:
        raise argparse.ArgumentTypeError("Numeric option outside the permitted range.") from None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True, help="Explicit origin plus /api/v1; production is always blocked.")
    parser.add_argument("--manifest", required=True, help="Local synthetic JSON manifest; never printed.")
    parser.add_argument("--cohort-size", type=int, choices=sorted(SUPPORTED_COHORT_SIZES),
                        help="Optional explicit cohort size; must match the manifest. Only 10/50/100 are executable.")
    parser.add_argument("--profile", choices=["development", "realistic"], default="development")
    parser.add_argument("--seed", type=int, default=1729)
    parser.add_argument("--development-answer-min", type=lambda raw: bounded_number(raw, 0.01, 10), default=0.05)
    parser.add_argument("--development-answer-max", type=lambda raw: bounded_number(raw, 0.01, 10), default=0.08)
    parser.add_argument("--development-poll-seconds", type=lambda raw: bounded_number(raw, 0.05, 20), default=0.1)
    parser.add_argument("--development-submit-after", type=lambda raw: bounded_number(raw, 0, 600), default=8)
    parser.add_argument("--admission-interval", type=lambda raw: bounded_number(raw, 0, 120), default=7)
    parser.add_argument("--timeout", type=lambda raw: bounded_number(raw, 1, 60), default=15)
    parser.add_argument("--confirmed-shared-ip-verify-limit", type=int,
                        help="Only if effective shared-IP verify limit is verified; permits evidence-based 429 classification.")
    parser.add_argument("--confirmed-shared-ip-csrf-hourly-limit", type=int,
                        help="Only if the anonymous CSRF bootstrap hourly limit/effective shared IP is verified.")
    parser.add_argument("--benchmark-authorization", help="Private expiring grant bundle for isolated staging only.")
    parser.add_argument("--acknowledge-isolated-staging", action="store_true")
    parser.add_argument("--execute-benchmark-with-synthetic-candidates", action="store_true",
                        help="Without this explicit flag, NO HTTP requests are made.")
    args = parser.parse_args(argv)
    try:
        target = validate_target(args.target, args.acknowledge_isolated_staging)
        credentials = load_manifest(args.manifest)
        validate_cli_cohort(credentials, args.cohort_size)
        authorization_grants = None
        if args.benchmark_authorization:
            if (not args.acknowledge_isolated_staging or args.confirmed_shared_ip_verify_limit is not None
                    or args.confirmed_shared_ip_csrf_hourly_limit is not None):
                raise ValueError("Benchmark authorization requires staging acknowledgement and no shared-IP classification.")
            authorization_grants = load_authorization(args.benchmark_authorization, target, credentials)
        if args.confirmed_shared_ip_verify_limit is not None and not 1 <= args.confirmed_shared_ip_verify_limit <= 1000:
            raise ValueError("Confirmed throttle limit must be 1-1000.")
        if args.confirmed_shared_ip_csrf_hourly_limit is not None and not 1 <= args.confirmed_shared_ip_csrf_hourly_limit <= 100000:
            raise ValueError("Confirmed CSRF hourly limit must be 1-100000.")
    except ValueError as error:
        parser.error(str(error))
    profile = Profile.create(args.profile)
    if args.profile == "development":
        if args.development_answer_min > args.development_answer_max:
            parser.error("Development answer minimum must not exceed maximum.")
        profile = Profile("development", args.development_answer_min, args.development_answer_max,
                          args.development_poll_seconds, args.development_submit_after, None, None)
    if not args.execute_benchmark_with_synthetic_candidates:
        print(format_report({"profile": profile.name.upper()+" PROFILE", "target": target,
                             "cohort_size": len(credentials), "result": "NOT RUN",
                             "note": "Inputs validated only. No HTTP requests made."}))
        return 0
    report = run_benchmark(target, credentials, profile, args.seed, args.admission_interval,
                           args.timeout, args.confirmed_shared_ip_verify_limit,
                           confirmed_csrf_hourly_limit=args.confirmed_shared_ip_csrf_hourly_limit,
                           authorization_grants=authorization_grants)
    print(format_report(report))
    return 1 if report["result"] == "FAIL" else 2


if __name__ == "__main__":
    raise SystemExit(main())
