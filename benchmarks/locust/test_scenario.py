"""Offline tests: fake HTTP/time, synthetic credentials, no external requests."""
import contextlib
import io
import json
import random
import tempfile
import unittest
from collections import Counter
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from benchmarks.locust.scenario import Config, Fixture, HOST, Journey, Rejected
from benchmarks.test_railway_runner import materials
from benchmarks import railway_runner as runtime


class Fake:
    def __init__(self, fail=None, complete=True, attempt=7):
        self.now, self.calls, self.saved = 0, [], {}
        self.fail, self.complete = fail, complete
        self.attempt = attempt

    def sleep(self, seconds):
        assert seconds >= 0
        self.now += seconds

    def request(self, label, path, method, body, headers, validate):
        self.calls.append((label, path, method, body, headers))
        if label == self.fail:
            raise RuntimeError("PRIVATE-PIN PRIVATE-GRANT")
        data = {}
        if label == "csrf_bootstrap":
            data = {"csrfToken": "PRIVATE-CSRF"}
        elif label == "quick_verify":
            data = {"verified": True}
        elif label == "quick_session":
            data = {"availability": {"state": "available"}}
        elif label == "exam_start":
            data = {"id": self.attempt, "status": "in_progress", "expires_at": "fixed"}
        elif label == "navigation":
            data = [{"id": i, "order": i} for i in range(1, 11)]
        elif label == "question_retrieve":
            question = int(path.split("/")[-2])
            data = {"id": question, "options": [{"id": 1}, {"id": 2}],
                    "selected_options": self.saved.get(question, [])}
        elif label == "answer_save":
            question = int(path.split("/")[-3])
            self.saved[question] = body["selected_options"]
            data = {"question": question, **body}
        elif label in ("submit", "result_poll"):
            data = {"id": self.attempt, "status": "submitted", "grading_status":
                    "complete" if label == "result_poll" and self.complete else "pending"}
        if not validate(data):
            raise Rejected("request_failed")
        return data


def fixture(config=Config()):
    return SimpleNamespace(config=config, counts=Counter(), attempts=set(),
        allocate=lambda: (SimpleNamespace(exam_code="CAPACITY-V1-050-R0002", candidate_id="CAP0001",
                                          pin="PRIVATE-PIN"), "PRIVATE-GRANT"))


class ScenarioTests(unittest.TestCase):
    def run_journey(self, config=Config(), fake=None, pool=None):
        fake, pool = fake or Fake(), pool or fixture(config)
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            Journey(pool, fake.request, fake.sleep, 0, lambda: fake.now, random.Random(1)).run()
        self.assertNotIn("PRIVATE", output.getvalue())
        return pool, fake

    def test_normal_journey_csrf_grant_scope_names_and_resume(self):
        pool, fake = self.run_journey()
        self.assertEqual(pool.counts["candidates_completed"], 1)
        self.assertEqual(pool.counts["submissions_accepted"], 1)
        self.assertEqual(pool.counts["grading_completed"], 1)
        self.assertEqual(pool.counts["answer_saves_accepted"], 10)
        self.assertGreaterEqual(fake.now, 300)
        names = {call[0] for call in fake.calls}
        self.assertEqual(names, {"csrf_bootstrap", "quick_verify", "quick_session", "exam_start",
            "navigation", "question_retrieve", "answer_save", "mark_review", "status_poll",
            "integrity_event", "submit", "result_poll"})
        self.assertEqual(sum(call[0] == "exam_start" for call in fake.calls), 2)
        for label, path, method, body, headers in fake.calls:
            self.assertTrue(path.startswith("/api/v1/"))
            self.assertEqual("X-Madaar-Benchmark-Token" in headers, label in ("csrf_bootstrap", "quick_verify"))
            self.assertFalse(any(h.lower() in ("x-forwarded-for", "x-real-ip") for h in headers))
            if method != "GET":
                self.assertEqual(headers["X-CSRFToken"], "PRIVATE-CSRF")

    def test_spike_waits_until_release_and_submits_once(self):
        config = replace(Config(), mode="submission-spike")
        pool = fixture(config)
        pool.counts["attempts_started"] = 49
        pool, fake = self.run_journey(config, pool=pool)
        self.assertEqual(pool.counts["submissions_attempted"], 1)
        self.assertGreaterEqual(fake.now, config.spike_at)
        self.assertLessEqual(fake.now, config.spike_at + config.spike_window + config.poll_seconds)

    def test_incomplete_spike_cohort_does_not_submit(self):
        pool, _ = self.run_journey(replace(Config(), mode="submission-spike"))
        self.assertEqual(pool.counts["spike_misses"], 1)
        self.assertEqual(pool.counts["submissions_attempted"], 0)

    def test_candidate_failure_never_cancels_another_candidate(self):
        pool, _ = self.run_journey(fake=Fake(fail="answer_save"))
        self.assertEqual(pool.counts["candidate_failures"], 1)
        other, _ = self.run_journey()
        self.assertEqual(other.counts["candidates_completed"], 1)

    def test_one_timeout_leaves_forty_nine_other_candidates_completed(self):
        policy, rows, tokens, manifest, authorization = materials()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "manifest").write_bytes(manifest)
            (root / "authorization").write_bytes(authorization)
            pool = Fixture(Config(), root / "manifest", root / "authorization", True)
            for slot in range(1, 51):
                fake = Fake(fail="answer_save" if slot == 1 else None, attempt=slot)
                if slot == 1:
                    original = fake.request
                    def timeout(label, *args):
                        if label == "answer_save":
                            raise TimeoutError("PRIVATE-PIN PRIVATE-GRANT")
                        return original(label, *args)
                    fake.request = timeout
                self.run_journey(pool=pool, fake=fake)
        self.assertEqual(pool.counts["candidates_started"], 50)
        self.assertEqual(pool.counts["candidates_completed"], 49)
        self.assertEqual(pool.counts["candidate_failures"], 1)
        self.assertEqual(pool.counts["candidates_interrupted"], 0)
        self.assertEqual(pool.counts["submissions_accepted"], 49)
        self.assertEqual(pool.counts["assigned"], 50)

    def test_polling_is_bounded(self):
        pool, fake = self.run_journey(fake=Fake(complete=False))
        self.assertEqual(sum(c[0] == "result_poll" for c in fake.calls), 24)
        self.assertEqual(pool.counts["grading_timeouts"], 1)
        self.assertEqual(pool.counts["candidates_completed"], 0)

    def test_duplicate_attempt_is_a_candidate_failure(self):
        pool = fixture()
        pool.attempts.add(7)
        pool, _ = self.run_journey(pool=pool)
        self.assertEqual(pool.counts["duplicate_attempts"], 1)

    def test_configuration_rejects_production_redirects_nan_and_short_budgets(self):
        for change in ({"host": "https://madaar.pages.dev"}, {"host": HOST + "/"},
                       {"host": "http://localhost:8000"}, {"users": 10}, {"spawn_rate": float("nan")},
                       {"timeout": 0}, {"duration": 300}, {"poll_limit": 100},
                       {"mode": "other"}, {"mode": "submission-spike", "spike_at": 301}):
            with self.subTest(change=change), self.assertRaises(Rejected):
                replace(Config(), **change).validate()

    def test_all_requested_profile_sizes_share_configuration(self):
        for count in (50, 100, 250, 500, 1000):
            replace(Config(), users=count, spawn_rate=10).validate()

    def test_real_adapter_unique_credentials_expiry_and_no_recycle(self):
        policy, rows, tokens, manifest, authorization = materials()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "manifest").write_bytes(manifest)
            (root / "authorization").write_bytes(authorization)
            pool = Fixture(Config(), root / "manifest", root / "authorization", True)
            assigned = [pool.allocate()[0].candidate_id for _ in range(50)]
            self.assertEqual(len(set(assigned)), 50)
            with self.assertRaises(Rejected):
                pool.allocate()
            with self.assertRaises(Rejected):
                Fixture(Config(), root / "manifest", root / "authorization", False)
            with self.assertRaises(Rejected):
                Fixture(Config(), root / "manifest", root / "authorization", True, now=policy["exp"] - 600)
            with self.assertRaises(Rejected):
                Fixture(replace(Config(), users=250), root / "manifest", root / "authorization", True)

    def test_material_errors_do_not_echo_paths_or_credentials(self):
        with self.assertRaises(Rejected) as error:
            Fixture(Config(), "PRIVATE-PIN", "PRIVATE-GRANT", True)
        self.assertNotIn("PRIVATE", str(error.exception))

    def test_packed_runtime_consumes_material_and_cleans_temporary_files(self):
        policy, rows, tokens, manifest, authorization = materials()
        env = {runtime.MANIFEST_ENV: runtime.encode_material(manifest, runtime.MANIFEST_LIMIT),
               runtime.AUTHORIZATION_ENV: runtime.encode_material(authorization, runtime.AUTHORIZATION_LIMIT)}
        seen = []
        original = runtime.private_write
        def write(path, value):
            seen.append(path)
            original(path, value)
        with patch("benchmarks.locust.scenario.private_write", side_effect=write):
            pool = Fixture.runtime(Config(), True, env)
        self.assertEqual(len(pool.available), 50)
        self.assertEqual(env, {})
        self.assertTrue(seen)
        self.assertTrue(all(not path.exists() and not path.parent.exists() for path in seen))

    def test_railway_wrong_service_and_ambiguous_inputs_fail_closed(self):
        policy, rows, tokens, manifest, authorization = materials()
        packed = {runtime.MANIFEST_ENV: runtime.encode_material(manifest, runtime.MANIFEST_LIMIT),
                  runtime.AUTHORIZATION_ENV: runtime.encode_material(authorization, runtime.AUTHORIZATION_LIMIT)}
        for extra in ({"RAILWAY_SERVICE_NAME": "school-assessment-platform"},
                      {"MADAAR_LOAD_MANIFEST": "PRIVATE-PIN"}):
            with self.assertRaises(Rejected):
                Fixture.runtime(Config(), True, {**packed, **extra})


if __name__ == "__main__":
    unittest.main()
