"""Bounded asynchronous HTTP scale runner for disposable GitHub Actions only.

No configurable target, grants, external network, or production settings.
All users have separate real cookie jars and PIN credentials. The stages
stop at the first unsuccessful cohort and never claim hosted capacity.
"""
import asyncio
import json
import math
import os
import random
import time
from array import array
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import aiohttp

from benchmarks.quick_exam_capacity import Credential, choose_options, terminal_signature

ORIGIN = "http://127.0.0.1:8765"
API = ORIGIN + "/api/v1/"
COHORTS = (500, 1000, 2500, 5000)
QUESTIONS = 100
SEED = 1729
MAX_BODY = 2 * 1024 * 1024
MAX_SAMPLES = 2_000_000
GATES = {"quick_verify": 3000, "attempt_start": 3000, "answer_save": 500,
         "question_retrieve": 1000, "attempt_submit": 2000,
         "attempt_navigation": 1000, "attempt_summary": 1000, "answer_recovery": 1000}


class GateError(RuntimeError):
    pass


def require(condition, code):
    if not condition:
        raise GateError(code)


def read_manifest(path, count):
    require(count in COHORTS, "unsupported_cohort")
    with path.open("rb") as stream:
        data = stream.read(2_000_001)
    require(len(data) <= 2_000_000, "manifest_limit")
    rows = json.loads(data)
    require(isinstance(rows, list) and len(rows) == count, "manifest_size")
    credentials = []
    for index, row in enumerate(rows, 1):
        require(isinstance(row, dict) and set(row) == {"candidate_label", "exam_code", "candidate_id", "pin"}, "manifest_fields")
        require(row["candidate_id"] == f"CAP{index:04d}" and row["exam_code"] == f"CAPACITY-V1-{count:03d}-R0001"
                and isinstance(row["pin"], str) and 1 <= len(row["pin"]) <= 128
                and isinstance(row["candidate_label"], str), "manifest_identity")
        credentials.append(Credential(**row))
    return credentials


class Metrics:
    def __init__(self):
        self.samples = defaultdict(lambda: array("d"))
        self.stages = defaultdict(lambda: defaultdict(lambda: array("d")))
        self.statuses = defaultdict(Counter)
        self.failures = Counter()
        self.issued = defaultdict(lambda: array("d"))
        self.total = 0
        self.max_loop_lag_ms = 0.0

    def record(self, op, start, status, ok, stages=None):
        self.total += 1
        require(self.total <= MAX_SAMPLES, "metric_limit")
        self.samples[op].append((time.monotonic() - start) * 1000)
        for stage, value in (stages or {}).items():
            if math.isfinite(value) and value >= 0:
                self.stages[op][stage].append(value)
        self.statuses[op][str(status)] += 1
        if not ok:
            self.failures[op] += 1
        if op in {"quick_verify", "attempt_start", "attempt_submit"}:
            self.issued[op].append(start)

    def report(self):
        operations = {}
        for op, samples in self.samples.items():
            values = sorted(samples)
            def pct(rank):
                return round(values[math.ceil(len(values)*rank)-1], 3)
            operations[op] = {"requests": len(values), "p50_ms": pct(.5), "p95_ms": pct(.95),
                              "p99_ms": pct(.99), "max_ms": round(values[-1], 3),
                              "statuses": dict(self.statuses[op]), "failures": self.failures[op]}
            operations[op]["stage_timings_ms"] = {}
            for stage, samples in self.stages[op].items():
                ordered = sorted(samples)
                operations[op]["stage_timings_ms"][stage] = {
                    "samples": len(ordered), "p95_ms": round(ordered[math.ceil(len(ordered)*.95)-1], 3)}
                if stage == "ci_thread_cpu_ms":
                    total = math.fsum(ordered)
                    operations[op]["stage_timings_ms"][stage].update(
                        min_ms=round(ordered[0], 3), total_ms=round(total, 3),
                        mean_ms=round(total / len(ordered), 3),
                    )
        return {"requests": self.total, "operations": operations,
                "launch_window_seconds": {op: round(max(values)-min(values), 3) for op, values in self.issued.items()},
                "max_generator_event_loop_lag_ms": round(self.max_loop_lag_ms, 3)}


@dataclass
class VirtualCandidate:
    credential: Credential = field(repr=False)
    index: int
    session: aiohttp.ClientSession = field(repr=False)
    metrics: Metrics = field(repr=False)
    csrf: str = field(default="", repr=False)
    assessment: int = 0
    attempt: int = 0
    deadline: str = ""
    ordered: list = field(default_factory=list)
    answers: dict = field(default_factory=dict, repr=False)

    async def request(self, op, path, method="GET", body=None, expected=(200,)):
        require(not path.startswith("/") and ".." not in path and not any(c in path for c in "?#:"), "invalid_path")
        headers = {"Accept": "application/json", "Origin": ORIGIN, "Referer": ORIGIN + "/take-exam"}
        if method != "GET":
            require(bool(self.csrf), "missing_csrf")
            headers["X-CSRFToken"] = self.csrf
        headers["X-Madaar-CI-Sent-Ns"] = str(time.perf_counter_ns())
        start, status, ok = time.monotonic(), 0, False
        stages = {}
        try:
            async with self.session.request(method, API + path, json=body, headers=headers, allow_redirects=False) as response:
                status = response.status
                stages["open_or_headers_ms"] = (time.monotonic() - start) * 1000
                for stage, header in (("ci_entry_ms", "X-Madaar-CI-Entry-Ms"),
                                      ("ci_thread_cpu_ms", "X-Madaar-CI-Thread-CPU-Ms"),
                                      ("ci_app_ms", "X-Madaar-CI-App-Ms")):
                    try:
                        value = float(response.headers.get(header, ""))
                        if math.isfinite(value) and 0 <= value <= 45_000:
                            stages[stage] = value
                    except (ValueError, TypeError):
                        pass
                if "ci_app_ms" in stages:
                    stages["ci_outside_app_ms"] = max(0, stages["open_or_headers_ms"] - stages["ci_app_ms"])
                require(status in expected, "unexpected_http_status")
                if status == 204 or status in (403, 404):
                    ok = True
                    return None
                raw = bytearray()
                async for chunk in response.content.iter_chunked(65536):
                    raw.extend(chunk)
                    require(len(raw) <= MAX_BODY, "response_size")
                data = json.loads(raw)
                ok = True
                return data
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
            raise GateError("transport_or_decode") from None
        finally:
            self.metrics.record(op, start, status, ok, stages)

    async def bootstrap(self):
        result = await self.request("csrf_bootstrap", "auth/csrf/")
        self.csrf = result.get("csrfToken", "")
        require(isinstance(self.csrf, str) and bool(self.csrf), "csrf_contract")

    async def admit(self):
        verified = await self.request("quick_verify", "quick-exam/verify/", "POST", {
            "exam_code": self.credential.exam_code, "candidate_id": self.credential.candidate_id, "pin": self.credential.pin})
        require(verified.get("verified") is True, "verify_contract")
        context = await self.request("quick_session", "quick-exam/session/")
        require(context["candidate"]["candidate_id"] == self.credential.candidate_id, "candidate_identity")
        assessment, availability = context["assessment"], context["availability"]
        require(assessment["question_count"] == QUESTIONS and assessment["duration_minutes"] == 60
                and availability["can_start"] is True and availability["attempts_remaining"] == 1, "fixture_contract")
        self.assessment = assessment["id"]

    async def start(self):
        data = await self.request("attempt_start", "quick-exam/start/", "POST", {}, (200, 201))
        require(data["status"] == "in_progress" and data["total_questions"] == QUESTIONS, "start_contract")
        self.attempt, self.deadline = data["id"], data["expires_at"]

    @property
    def base(self):
        return f"quick-exam/attempt/{self.attempt}/"

    async def setup(self):
        rows = await self.request("attempt_navigation", self.base + "questions/")
        self.ordered = [row["id"] for row in sorted(rows, key=lambda row: row["order"])]
        require(len(self.ordered) == QUESTIONS and len(set(self.ordered)) == QUESTIONS, "question_count")

    async def deny_neighbor(self, other):
        await self.request("neighbor_denied", f"quick-exam/attempt/{other.attempt}/questions/", expected=(403, 404))

    async def read_question(self, qid, recover=False):
        data = await self.request("answer_recovery" if recover else "question_retrieve", self.base + f"questions/{qid}/")
        require(data["id"] == qid, "question_identity")
        if recover:
            require(set(data["selected_options"]) == set(self.answers[qid]), "answer_recovery")
        return data

    async def save(self, qid, selected):
        data = await self.request("answer_save", self.base + f"questions/{qid}/answer/", "PUT", {"selected_options": selected})
        require(data["question"] == qid and data["selected_options"] == selected and data["answered"] is True, "answer_ack")
        self.answers[qid] = tuple(selected)

    async def answer_all(self):
        rng = random.Random(SEED + self.index * 1009)
        next_poll = time.monotonic() + 20
        for ordinal, qid in enumerate(self.ordered):
            question = await self.read_question(qid)
            # Independent realistic-ish pacing, accelerated relative to 60 minutes.
            await asyncio.sleep(rng.uniform(4, 8))
            ids, selected = choose_options(question, SEED+self.index, ordinal)
            await self.save(qid, selected)
            if ordinal % 23 == 11:
                changed = selected[:1] if len(selected) > 1 else [ids[(ids.index(selected[0])+1) % len(ids)]]
                await self.save(qid, changed)
            if time.monotonic() >= next_poll:
                summary = await self.request("attempt_summary", self.base)
                require(summary["id"] == self.attempt and summary["status"] == "in_progress", "summary_contract")
                next_poll = time.monotonic() + 20
        require(len(self.answers) == QUESTIONS, "answer_count")

    async def recover_all(self):
        for qid in self.ordered:
            await self.read_question(qid, recover=True)

    async def submit(self):
        result = await self.request("attempt_submit", self.base + "submit/", "POST", {})
        signature = terminal_signature(result)
        require(signature["id"] == self.attempt and signature["status"] == "submitted", "submission_contract")
        return signature

    async def complete(self, signature):
        if self.index % 20 == 0:
            repeat = await self.request("repeat_submit", self.base + "submit/", "POST", {})
            require(terminal_signature(repeat) == signature, "duplicate_submission")
        data = await self.request("completion", "quick-exam/attempt/")
        require(terminal_signature(data) == signature and data["answered_count"] == QUESTIONS, "completion_contract")
        await self.bootstrap()
        await self.request("logout", "quick-exam/logout/", "POST", {}, (204,))


async def phase(name, awaitables, metrics):
    results = await asyncio.gather(*awaitables, return_exceptions=True)
    errors = Counter(type(x).__name__ for x in results if isinstance(x, BaseException))
    summary = metrics.report()
    print(json.dumps({"phase": name, "candidates": len(results), "errors": dict(errors),
                      "metrics": summary}, sort_keys=True), flush=True)
    require(not errors, f"{name}_failed")
    gated = {"verify": "quick_verify", "start": "attempt_start", "answer": "answer_save", "submit": "attempt_submit"}
    # Submit latency is evaluated after completion and exact database
    # reconciliation, so slow but successful writes are not lost as evidence.
    if name in gated and name != "submit":
        operation = gated[name]
        row = summary["operations"][operation]
        require(row["p95_ms"] <= GATES[operation], f"{operation}_p95_gate")
    if name in {"verify", "start"}:
        require(summary["launch_window_seconds"][gated[name]] <= 5, "launch_window_gate")
    return results


async def exercise(credentials):
    count = len(credentials)
    require(count in COHORTS, "cohort_limit")
    metrics = Metrics()
    connector = aiohttp.TCPConnector(limit=count, limit_per_host=count)
    clients = [VirtualCandidate(c, i, aiohttp.ClientSession(
        connector=connector, connector_owner=False, cookie_jar=aiohttp.CookieJar(unsafe=True),
        trust_env=False, timeout=aiohttp.ClientTimeout(total=45)), metrics) for i, c in enumerate(credentials)]
    async def monitor():
        while True:
            expected = time.monotonic() + 1
            await asyncio.sleep(1)
            metrics.max_loop_lag_ms = max(metrics.max_loop_lag_ms, (time.monotonic()-expected)*1000)
    observer = asyncio.create_task(monitor())
    try:
        await phase("bootstrap", [c.bootstrap() for c in clients], metrics)
        await phase("verify", [c.admit() for c in clients], metrics)
        require(len({c.assessment for c in clients}) == 1, "mixed_assessment")
        await phase("start", [c.start() for c in clients], metrics)
        require(len({c.attempt for c in clients}) == count, "duplicate_attempt")
        await phase("isolation", [c.deny_neighbor(clients[(i+1) % count]) for i, c in enumerate(clients)], metrics)
        await phase("navigation", [c.setup() for c in clients], metrics)
        await phase("answer", [c.answer_all() for c in clients], metrics)
        require(metrics.report()["operations"]["question_retrieve"]["p95_ms"] <= GATES["question_retrieve"], "retrieve_p95_gate")
        await phase("recovery", [c.recover_all() for c in clients], metrics)
        signatures = await phase("submit", [c.submit() for c in clients], metrics)
        await phase("completion", [c.complete(sig) for c, sig in zip(clients, signatures)], metrics)
        return {"candidate_results": [{"attempt_id": c.attempt} for c in clients], "metrics": metrics.report()}
    finally:
        observer.cancel()
        await asyncio.gather(observer, return_exceptions=True)
        await asyncio.gather(*(c.session.close() for c in clients))
        await connector.close()


def main():
    # Import the guarded, disposable settings only when actually running.
    if os.environ.get("MADAAR_CI_SCALED_CAPACITY") != "1":
        raise SystemExit("Scaled capacity CI opt-in required.")
    from benchmarks.ci_capacity import reconcile, check, settings, connection, Assessment, call_command
    check(settings.SETTINGS_MODULE == "benchmarks.ci_capacity_settings", "invalid settings")
    check(connection.settings_dict["HOST"] == "127.0.0.1" and connection.settings_dict["NAME"] == "madaar_capacity_ci", "invalid database")
    check(not Assessment.objects.exists(), "database is not empty")
    for count in COHORTS:
        print(f"BEGIN scaled cohort={count} questions={QUESTIONS}", flush=True)
        call_command("seed_capacity_benchmark", cohort_size=count, verbosity=0)
        manifest = Path(settings.BASE_DIR) / "benchmarks" / ".capacity" / f"quick_exam_{count}.json"
        try:
            credentials = read_manifest(manifest, count)
            from benchmarks.ci_capacity import workload_window
            with workload_window(count):
                report = asyncio.run(exercise(credentials))
            assessment = Assessment.objects.get(quick_configuration__exam_code=credentials[0].exam_code)
            reconciliation = reconcile(assessment, credentials, report)
            print(json.dumps({"cohort": count, "db_reconciliation": reconciliation, "metrics": report["metrics"],
                              "scope": "disposable CI only"}, sort_keys=True), flush=True)
            for operation, threshold in GATES.items():
                row = report["metrics"]["operations"].get(operation)
                check(row is not None and row["p95_ms"] <= threshold, f"{operation} p95 gate")
            check(report["metrics"]["launch_window_seconds"]["attempt_submit"] <= 5, "submit launch window gate")
            check(report["metrics"]["max_generator_event_loop_lag_ms"] <= 1000, "load generator saturated")
            print(f"PASS scaled cohort={count}", flush=True)
        finally:
            manifest.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
