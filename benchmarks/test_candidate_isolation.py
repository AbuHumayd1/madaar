"""Candidate-isolation tests use fake transports only, never a real benchmark."""
import concurrent.futures
import threading
import time
import unittest
from unittest.mock import patch

from . import quick_exam_capacity as h
from .test_quick_exam_capacity import FakeClient, manifest


class CandidateIsolationTests(unittest.TestCase):
    def run_failure(self, operation, phase, count=3, index=1, status=503, classification="UNEXPECTED_FAILURE"):
        class InjectedClient(FakeClient):
            fail_index = None
            count = 3

            def request(client, name, path, method="GET", body=None, phase="NORMAL TRAFFIC", binary=False, primary=False):
                if client.candidate_index == index and name == operation and phase == failed_phase:
                    error = h.transport_diagnostic(TimeoutError("PRIVATE exception / PIN / grant"), "OPEN_OR_HEADERS") if classification == "TIMEOUT" else None
                    client.metrics.add(h.Sample(name, phase, status, 1, classification, time.monotonic(),
                                               client.candidate_index, primary, error))
                    return h.Reply(status, None, classification, error)
                return super().request(name, path, method, body, phase, binary, primary)

        failed_phase = phase
        report = h.run_benchmark("http://localhost/api/v1", h.parse_manifest(manifest(count)),
            h.Profile("development", 0, 0, 0.001, 0.01, None, None), admission_interval=0,
            client_factory=InjectedClient)
        self.assertEqual(report["result"], "FAIL")
        self.assertEqual(report["correctness"]["client_result"], "FAIL")
        self.assertEqual(report["correctness"]["completed_candidates"], count - 1)
        self.assertEqual(report["correctness"]["failed_candidates"], 1)
        self.assertEqual(report["correctness"]["cancelled_candidates"], 0)
        failed = report["candidate_results"][index]
        self.assertEqual(failed["slot"], index + 1)
        self.assertEqual(failed["final_state"], "FAILED")
        self.assertEqual(failed["failed_phase"], phase)
        self.assertEqual(failed["failed_operation"], operation)
        self.assertEqual(failed["http_status"], status)
        self.assertTrue(all(row["submission_completed"] and row["final_polling_completed"]
                            for row in report["candidate_results"] if row["slot"] != index + 1))
        self.assertEqual(report["correctness"]["failed_candidates_by_phase"], {phase: 1})
        self.assertEqual(report["correctness"]["failed_candidates_by_operation"], {operation: 1})
        return report

    def test_fifty_candidate_verify_timeout_leaves_49_completed(self):
        report = self.run_failure("csrf_bootstrap", "VERIFY", count=50, index=26, status=0, classification="TIMEOUT")
        self.assertEqual(report["correctness"]["completion_rate_percent"], 98.0)
        self.assertEqual(report["correctness"]["candidate_failure_rate_percent"], 2.0)
        self.assertEqual(report["correctness"]["submissions_attempted"], 49)
        self.assertEqual(report["correctness"]["submissions_completed"], 49)
        self.assertEqual(report["timeouts"], 1)
        self.assertEqual(report["transport_diagnostics"]["failure_count"], 1)
        self.assertEqual(report["candidate_results"][26]["error_category"], "TIMEOUT")
        self.assertIsNone(report["candidate_results"][26]["attempt_id"])

    def test_answer_save_failure_does_not_poison_submission_gate(self):
        report = self.run_failure("answer_save", "NORMAL TRAFFIC")
        self.assertIsNotNone(report["candidate_results"][1]["attempt_id"])
        self.assertEqual(report["correctness"]["submissions_completed"], 2)
        self.assertEqual(report["correctness"]["failures"], {"http_failure": 1})

    def test_submission_failure_leaves_other_candidates_completion_checks(self):
        report = self.run_failure("attempt_submit", "SUBMISSION")
        self.assertEqual(report["correctness"]["submissions_attempted"], 3)
        self.assertEqual(report["correctness"]["submissions_completed"], 2)
        self.assertFalse(report["candidate_results"][1]["submission_completed"])
        self.assertFalse(report["candidate_results"][1]["final_polling_completed"])

    def test_start_navigation_reconciliation_and_auth_failures_are_isolated(self):
        for operation, phase, status in (("attempt_start", "START", 503), ("attempt_navigation", "START", 503),
                ("question_retrieve", "RECONCILIATION", 503), ("quick_session", "VERIFY", 401),
                ("integrity_event", "START", 403), ("completion", "SUBMISSION", 503)):
            with self.subTest(operation=operation):
                report = self.run_failure(operation, phase, status=status)
                if operation == "completion":
                    self.assertTrue(report["candidate_results"][1]["submission_completed"])
                    self.assertEqual(report["correctness"]["submissions_completed"], 3)

    def test_candidate_contract_failure_is_attributed_without_exception_text(self):
        class MalformedClient(FakeClient):
            fail_index = None
            count = 3

            def request(client, *args, **kwargs):
                reply = super().request(*args, **kwargs)
                if client.candidate_index == 1 and args[0] == "attempt_navigation":
                    return h.Reply(200, [{"PRIVATE PIN/grant": "cookies"}], "SUCCESS")
                return reply

        report = h.run_benchmark("http://localhost/api/v1", h.parse_manifest(manifest(3)),
            h.Profile("development", 0, 0, 0.01, 0, None, None), admission_interval=0, client_factory=MalformedClient)
        self.assertEqual(report["correctness"]["completed_candidates"], 2)
        row = report["candidate_results"][1]
        self.assertEqual((row["failed_operation"], row["error_category"], row["http_status"]),
                         ("attempt_navigation", "contract_failure", 200))
        output = h.format_report(report)
        for secret in ("PRIVATE", "PIN/grant", "cookies", "FAKE-SECRET-PIN", "FAKE-ID", "selected_options"):
            self.assertNotIn(secret, output)

    def test_poll_failure_withdraws_waiting_candidate_without_global_stop(self):
        class PollFailureClient(FakeClient):
            fail_index = None
            count = 3

            def request(client, name, *args, **kwargs):
                if client.candidate_index == 1 and name == "attempt_summary" and kwargs.get("phase", "NORMAL TRAFFIC") == "NORMAL TRAFFIC":
                    client.metrics.add(h.Sample(name, "NORMAL TRAFFIC", 0, 1, "TIMEOUT", time.monotonic(), 1))
                    return h.Reply(0, None, "TIMEOUT")
                return super().request(name, *args, **kwargs)

        report = h.run_benchmark("http://localhost/api/v1", h.parse_manifest(manifest(3)),
            h.Profile("development", 0, 0, 0.001, 0.05, None, None), admission_interval=0, client_factory=PollFailureClient)
        self.assertEqual(report["correctness"]["completed_candidates"], 2)
        self.assertEqual(report["correctness"]["failed_candidates"], 1)
        self.assertEqual(report["correctness"]["cancelled_candidates"], 0)
        self.assertEqual(report["correctness"]["failures"], {"http_failure": 1})
        self.assertEqual(report["candidate_results"][1]["failed_operation"], "attempt_summary")

    def test_failed_poll_entry_does_not_poison_executor_or_reschedule_itself(self):
        cancel, stop = threading.Event(), threading.Event()
        calls = []
        def fail():
            calls.append(1)
            raise h.HarnessError("http_failure")
        with h.AuxiliaryScheduler(1, h.Metrics(), cancel) as scheduler:
            handle = scheduler.schedule_poll(fail, stop, 0.001, time.monotonic() - 1)
            with self.assertRaises(h.HarnessError):
                handle.result(timeout=2)
            self.assertTrue(stop.is_set())
            self.assertFalse(cancel.is_set())
            self.assertEqual(scheduler.submit(lambda: 42).result(timeout=2), 42)
            scheduler.wake.set()
        self.assertEqual(calls, [1])

    def test_withdrawal_releases_survivors_and_is_idempotent(self):
        gates = h.PhaseGates(3, 1)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            one = executor.submit(gates.wait, "submit", 0)
            two = executor.submit(gates.wait, "submit", 2)
            gates.withdraw(1)
            gates.withdraw(1)
            one.result(timeout=2)
            two.result(timeout=2)

    def test_queued_poll_stops_before_entering_request_after_candidate_failure(self):
        entered, release, stop = threading.Event(), threading.Event(), threading.Event()
        calls = []
        with h.AuxiliaryScheduler(1, h.Metrics(), threading.Event()) as scheduler:
            blocker = scheduler.submit(lambda: (entered.set(), release.wait(timeout=2)))
            try:
                self.assertTrue(entered.wait(timeout=2))
                handle = scheduler.schedule_poll(lambda: calls.append(1), stop, 0.001, time.monotonic() - 1)
                stop.set()
            finally:
                release.set()
            blocker.result(timeout=2)
            handle.result(timeout=2)
        self.assertEqual(calls, [])

    def test_cross_candidate_fixture_mismatch_still_aborts_globally(self):
        class MixedFixtureClient(FakeClient):
            fail_index = None
            def request(client, *args, **kwargs):
                reply = super().request(*args, **kwargs)
                if args[0] == "quick_session" and client.candidate_index == 1:
                    reply.data["assessment"]["id"] = 999
                return reply
        report = h.run_benchmark("http://localhost/api/v1", h.parse_manifest(manifest(3)),
            h.Profile.create("development"), admission_interval=0, client_factory=MixedFixtureClient)
        self.assertEqual(report["result"], "FAIL")
        self.assertEqual(report["correctness"]["failed_candidates"], 1)
        self.assertEqual(report["correctness"]["cancelled_candidates"], 2)
        self.assertNotIn("attempt_start", report["operations"])

    def test_explicit_cancellation_is_global_and_never_reported_as_candidate_failure(self):
        with patch.object(h, "admit", side_effect=KeyboardInterrupt):
            report = h.run_benchmark("http://localhost/api/v1", h.parse_manifest(manifest(3)),
                h.Profile.create("development"), admission_interval=0, client_factory=FakeClient)
        self.assertEqual(report["correctness"]["cancelled_candidates"], 3)
        self.assertEqual(report["correctness"]["failed_candidates"], 0)
        self.assertEqual(report["result"], "FAIL")


if __name__ == "__main__":
    unittest.main()
