"""CAP-1 unit tests: fake transports only; no Madaar/network requests."""
import concurrent.futures
import contextlib
import io
import json
import socket
import threading
import time
import unittest
import urllib.error
from unittest.mock import Mock, patch

if __package__:
    from . import quick_exam_capacity as h
else:
    import quick_exam_capacity as h


def manifest(count=1):
    return [{"candidate_label": f"fake-{index}", "exam_code": "FAKE-EXAM",
             "candidate_id": f"FAKE-ID-{index}", "pin": "FAKE-SECRET-PIN"} for index in range(count)]


def question(kind="multiple_choice"):
    ids = [21, 22] if kind == "true_false" else [21, 22, 23]
    return {"id": 7, "question": {"question_type": kind, "text": "PRIVATE QUESTION", "media": []},
            "options": [{"id": value, "text": "PRIVATE OPTION"} for value in ids],
            "selected_options": [], "marked_for_review": False}


class FakeResponse(io.BytesIO):
    def __init__(self, data=None, status=200, headers=None):
        super().__init__(json.dumps(data).encode() if data is not None else b"")
        self.code = status
        self.headers = headers or {}


class FakeClient:
    """Each candidate has independent fake HTTP state and no live transport."""
    instances = []
    count = 15
    fail_index = None

    def __init__(self, target, metrics, timeout, confirmed_limit):
        self.metrics, self.candidate_index = metrics, -1
        self.answers, self.reviews, self.calls = {}, {}, []
        self.terminal = None
        self.candidate_id = None
        self.started = False
        self.instances.append(self)

    def bootstrap(self, phase):
        return self.call("csrf_bootstrap", "auth/csrf/", phase=phase)

    def request(self, operation, path, method="GET", body=None, phase="NORMAL TRAFFIC", binary=False, primary=False):
        issued = time.monotonic()
        self.calls.append((operation, path, method, body, primary))
        self.metrics.add(h.Sample(operation, phase, 200, 1, "SUCCESS", issued, self.candidate_index, primary))
        if operation == "csrf_bootstrap":
            data = {"csrfToken": "FAKE-CSRF"}
        elif operation == "quick_verify":
            self.candidate_id = body["candidate_id"]
            data = {"verified": True}
        elif operation == "quick_session":
            data = {"candidate": {"candidate_id": self.candidate_id},
                    "assessment": {"id": 99, "question_count": self.count, "duration_minutes": 60, "attempt_limit": 1},
                    "availability": {"can_start": True, "active_attempt_id": None, "attempts_remaining": 1}}
        elif operation == "attempt_start":
            self.started = True
            data = {"id": self.candidate_index+100, "status": "in_progress", "total_questions": self.count,
                    "expires_at": "2030-01-01T12:00:00Z"}
        elif operation == "attempt_summary":
            data = {"id": self.candidate_index+100, "status": "in_progress",
                    "expires_at": "2030-01-01T12:00:00Z", "remaining_seconds": 3500}
        elif operation == "attempt_navigation":
            data = [{"id": q, "order": q} for q in range(1, self.count+1)]
        elif operation == "question_retrieve":
            q = int(path.split("/")[-2])
            data = question(["multiple_choice", "multiple_select", "true_false"][q % 3])
            data.update(id=q, selected_options=list(self.answers.get(q, ())), marked_for_review=self.reviews.get(q, False))
        elif operation == "answer_save":
            q = int(path.split("/")[-3])
            if self.candidate_index == self.fail_index:
                raise h.HarnessError("save_failed")
            self.answers[q] = tuple(body["selected_options"])
            data = {"question": q, "selected_options": body["selected_options"], "answered": bool(body["selected_options"])}
        elif operation == "review_toggle":
            q = int(path.split("/")[-3])
            self.reviews[q] = body["marked_for_review"]
            data = {"question": q, "marked_for_review": body["marked_for_review"]}
        elif operation == "integrity_event":
            data = {"attempt_status": "in_progress", "interruption_count": 0}
        elif operation == "attempt_submit":
            if self.terminal is None:
                self.terminal = {"id": self.candidate_index+100, "status": "submitted",
                                 "submitted_at": "2030-01-01T11:58:00Z", "immediate_score": None}
            data = dict(self.terminal)
        elif operation == "completion":
            data = dict(self.terminal)
        elif operation in {"logout", "question_media"}:
            data = None
        else:
            raise AssertionError("Unexpected fake operation")
        return h.Reply(200, data, "SUCCESS")

    def call(self, *args, **kwargs):
        return self.request(*args, **kwargs).data


class ManifestTests(unittest.TestCase):
    def test_valid_manifest_trim_preserve_pin(self):
        row = manifest()[0]
        row.update(exam_code=" FAKE-EXAM ", candidate_id=" FAKE-ID ", pin=" spaced pin ")
        credential = h.parse_manifest([row])[0]
        self.assertEqual(credential.exam_code, "FAKE-EXAM")
        self.assertEqual(credential.candidate_id, "FAKE-ID")
        self.assertEqual(credential.pin, " spaced pin ")
        self.assertNotIn("pin", repr(credential))

    def test_malformed_manifest(self):
        values = [None, {}, [], ["row"], [dict(manifest()[0], extra=1)],
                  [{k: v for k, v in manifest()[0].items() if k != "pin"}],
                  [dict(manifest()[0], pin=123)], [dict(manifest()[0], pin="")],
                  [dict(manifest()[0], candidate_id="x"*65)]]
        for value in values:
            with self.subTest(value=type(value)), self.assertRaises(ValueError):
                h.parse_manifest(value)

    def test_maximum_hundred(self):
        self.assertEqual(len(h.parse_manifest(manifest(10))), 10)
        self.assertEqual(len(h.parse_manifest(manifest(100))), 100)
        with self.assertRaises(ValueError):
            h.parse_manifest(manifest(101))

    def test_duplicate_identity_and_label(self):
        rows = manifest(2)
        for replacement in [dict(rows[1], candidate_id=rows[0]["candidate_id"]),
                            dict(rows[1], candidate_label=rows[0]["candidate_label"])]:
            with self.assertRaises(ValueError):
                h.parse_manifest([rows[0], replacement])

    def test_same_exam_required(self):
        with self.assertRaises(ValueError):
            h.parse_manifest([manifest()[0], dict(manifest(2)[1], exam_code="OTHER")])

    def test_bounded_json_loading_without_disk_writes(self):
        with patch.object(h.Path, "open", return_value=io.BytesIO(json.dumps(manifest()).encode())) as opened:
            self.assertEqual(len(h.load_manifest("fake.json")), 1)
        opened.assert_called_once_with("rb")
        for raw in [b"{broken", b"x"*65537, b"\xff"]:
            with patch.object(h.Path, "open", return_value=io.BytesIO(raw)), self.assertRaises(ValueError):
                h.load_manifest("fake.json")


class SafetyTests(unittest.TestCase):
    def test_production_frontend_and_backend_always_blocked(self):
        for host in h.PRODUCTION_HOSTS:
            for suffix in ["", ".", ":443"]:
                with self.subTest(host=host, suffix=suffix), self.assertRaises(ValueError):
                    h.validate_target("https://"+host+suffix+"/api/v1", True)

    def test_remote_staging_requires_https_and_acknowledgement(self):
        with self.assertRaises(ValueError):
            h.validate_target("https://staging.example.test/api/v1")
        with self.assertRaises(ValueError):
            h.validate_target("http://staging.example.test/api/v1", True)
        self.assertEqual(h.validate_target("https://staging.example.test/api/v1/", True),
                         "https://staging.example.test/api/v1")

    def test_loopback_allowed(self):
        for url in ["http://localhost:8000/api/v1", "http://127.0.0.1:8000/api/v1", "http://[::1]:8000/api/v1"]:
            self.assertEqual(h.validate_target(url), url)

    def test_credentials_queries_and_fragments_rejected(self):
        for url in ["https://user:pin@staging.test/api/v1", "http://localhost/api/v1?pin=x",
                    "http://localhost/api/v1#x", "http://localhost/other", "file:///api/v1"]:
            with self.assertRaises(ValueError):
                h.validate_target(url, True)

    def test_cli_dry_run_never_constructs_client_or_opens_network(self):
        with patch.object(h, "load_manifest", return_value=h.parse_manifest(manifest(10))), \
                patch.object(h, "run_benchmark") as run, \
                patch.object(h.urllib.request, "build_opener") as opener, \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(h.main(["--target", "http://localhost:8000/api/v1", "--manifest", "fake.json"]), 0)
        run.assert_not_called()
        opener.assert_not_called()
        report = json.loads(output.getvalue())
        self.assertEqual(report["result"], "NOT RUN")
        self.assertNotIn("FAKE-SECRET-PIN", output.getvalue())
        self.assertNotIn("FAKE-ID", output.getvalue())

    def test_cli_execution_flag_cannot_override_production(self):
        for host in h.PRODUCTION_HOSTS:
            with patch.object(h, "run_benchmark") as run, contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as exit:
                    h.main(["--target", "https://"+host+"/api/v1", "--manifest", "fake.json",
                            "--acknowledge-isolated-staging", "--execute-benchmark-with-synthetic-candidates"])
                self.assertEqual(exit.exception.code, 2)
                run.assert_not_called()

    def test_programmatic_entry_points_block_production_before_network(self):
        for host in h.PRODUCTION_HOSTS:
            target = "https://"+host+"/api/v1"
            with self.assertRaises(ValueError):
                h.Client(target, h.Metrics())
            with self.assertRaises(ValueError):
                h.run_benchmark(target, h.parse_manifest(manifest()), h.Profile.create("development"))

    def test_redirects_are_never_followed(self):
        self.assertIsNone(h.NoRedirect().redirect_request(None, None, 302, "", {}, "https://madaar.pages.dev/api/v1"))

    def test_no_camera_microphone_operations(self):
        self.assertTrue(all(not any(term in operation for term in ["camera", "microphone", "audio", "video"])
                            for operation in h.OPERATIONS))


class TransportTests(unittest.TestCase):
    def client(self):
        return h.Client("http://localhost:8000/api/v1", h.Metrics())

    def test_cookie_jars_and_csrf_are_isolated(self):
        one, two = self.client(), self.client()
        self.assertIsNot(one.cookies, two.cookies)
        cookie = h.http.cookiejar.Cookie(0, "csrftoken", "PRIVATE_COOKIE", None, False, "localhost.local",
                                        False, False, "/", True, False, None, True, None, None, {})
        one.cookies.set_cookie(cookie)
        one.csrf = "PRIVATE_TOKEN"
        self.assertEqual(len(list(one.cookies)), 1)
        self.assertEqual(len(list(two.cookies)), 0)
        self.assertIsNone(two.csrf)

    def test_bootstrap_token_then_matching_header(self):
        client = self.client()
        client.opener = Mock()
        client.opener.open.side_effect = [FakeResponse({"csrfToken": "SECRET_TOKEN"}),
                                         FakeResponse({"verified": True})]
        client.bootstrap("VERIFY")
        client.call("quick_verify", "quick-exam/verify/", method="POST",
                    body={"exam_code": "FAKE", "candidate_id": "FAKE-ID", "pin": "SECRET_PIN"}, phase="VERIFY")
        request = client.opener.open.call_args.args[0]
        self.assertEqual(request.get_header("X-csrftoken"), "SECRET_TOKEN")
        self.assertEqual(request.get_header("Origin"), "http://localhost:8000")
        self.assertIsNone(request.get_header("X-forwarded-for"))
        output = h.format_report({"operations": client.metrics.aggregate()})
        for secret in ["SECRET_TOKEN", "SECRET_PIN", "FAKE-ID"]:
            self.assertNotIn(secret, output)

    def test_missing_csrf_prevents_mutation(self):
        client = self.client()
        client.opener = Mock()
        with self.assertRaises(h.HarnessError):
            client.call("attempt_start", "quick-exam/start/", method="POST", body={})
        client.opener.open.assert_not_called()

    def test_timeout_recorded_without_secret_error(self):
        client = self.client()
        client.opener = Mock()
        client.opener.open.side_effect = socket.timeout("SECRET_ERROR")
        reply = client.request("attempt_summary", "quick-exam/attempt/1/")
        self.assertEqual(reply.classification, "TIMEOUT")
        self.assertEqual(client.metrics.aggregate()["attempt_summary"]["timeouts"], 1)
        self.assertNotIn("SECRET_ERROR", h.format_report({"metrics": client.metrics.aggregate()}))

    def test_url_error_and_5xx_are_recorded(self):
        for error in [urllib.error.URLError("SECRET_ERROR"), urllib.error.URLError(socket.timeout())]:
            client = self.client()
            client.opener = Mock(open=Mock(side_effect=error))
            reply = client.request("attempt_summary", "quick-exam/attempt/1/")
            self.assertNotEqual(reply.classification, "SUCCESS")
        client.opener = Mock(open=Mock(return_value=FakeResponse(status=500)))
        self.assertEqual(client.request("attempt_summary", "quick-exam/attempt/1/").status, 500)

    def test_redirect_bad_json_and_oversized_response_fail(self):
        for response in [FakeResponse(status=302), FakeResponse(status=200)]:
            client = self.client()
            client.opener = Mock(open=Mock(return_value=response))
            self.assertEqual(client.request("quick_session", "quick-exam/session/").classification, "UNEXPECTED_FAILURE")
        response = FakeResponse({})
        response.seek(0)
        response.write(b"x"*(h.MAX_RESPONSE_BYTES+1))
        response.seek(0)
        client.opener = Mock(open=Mock(return_value=response))
        self.assertEqual(client.request("quick_session", "quick-exam/session/").classification, "UNEXPECTED_FAILURE")

    def test_unsafe_internal_path_rejected(self):
        client = self.client()
        client.opener = Mock()
        for path in ["https://madaar.pages.dev/api/v1/", "../start/", "quick-exam/start/?pin=x"]:
            with self.assertRaises(h.HarnessError):
                client.request("attempt_start", path)
        client.opener.open.assert_not_called()

    def test_primary_metadata_does_not_change_api_payload(self):
        client = self.client()
        client.candidate_index = 3
        client.csrf = "token"
        client.opener = Mock(open=Mock(return_value=FakeResponse({"id": 1})))
        client.call("attempt_start", "quick-exam/start/", method="POST", body={}, primary=True)
        self.assertEqual(client.opener.open.call_args.args[0].data, b"{}")
        self.assertTrue(client.metrics.samples[0].primary)
        self.assertEqual(client.metrics.samples[0].candidate_index, 3)



    def test_raw_http_error_security_429_is_recorded_with_evidence(self):
        client = self.client()
        client.csrf = "token"
        client.confirmed_verify_ip_limit = 1
        client.metrics.verify_over_limit(1)
        error = urllib.error.HTTPError("http://localhost/api/v1/quick-exam/verify/", 429,
                                      "SECRET_BODY", {"Retry-After": "60"}, io.BytesIO(b"SECRET_BODY"))
        client.opener = Mock(open=Mock(side_effect=error))
        reply = client.request("quick_verify", "quick-exam/verify/", method="POST",
                               body={"exam_code": "FAKE", "candidate_id": "FAKE", "pin": "SECRET_PIN"})
        self.assertEqual(reply.classification, "EXPECTED_SECURITY_429")
        self.assertNotIn("SECRET", h.format_report({"metrics": client.metrics.aggregate()}))

    def test_invalid_bootstrap_does_not_set_token(self):
        client = self.client()
        client.opener = Mock(open=Mock(return_value=FakeResponse({"csrfToken": ""})))
        with self.assertRaises(h.HarnessError):
            client.bootstrap("VERIFY")
        self.assertIsNone(client.csrf)


class ClassificationMetricTests(unittest.TestCase):
    def test_status_classification(self):
        self.assertEqual(h.classify(200, "quick_verify"), "SUCCESS")
        self.assertEqual(h.classify(401, "quick_verify"), "UNEXPECTED_FAILURE")
        self.assertEqual(h.classify(500, "attempt_summary"), "UNEXPECTED_FAILURE")
        self.assertEqual(h.classify(0, "attempt_summary", timeout=True), "TIMEOUT")
        self.assertEqual(h.classify(429, "quick_verify"), "UNEXPECTED_SECURITY_429")

    def test_expected_429_requires_operation_evidence_and_valid_retry_after(self):
        self.assertEqual(h.classify(429, "quick_verify", known_verify_over_limit=True, retry_after="12"),
                         "EXPECTED_SECURITY_429")
        for retry in [None, "", "bad", "nan", "inf", "-1", "0", "3601"]:
            with self.subTest(retry=retry):
                self.assertEqual(h.classify(429, "quick_verify", known_verify_over_limit=True, retry_after=retry),
                                 "UNEXPECTED_SECURITY_429")
        self.assertEqual(h.classify(429, "answer_save", known_verify_over_limit=True, retry_after="12"),
                         "UNEXPECTED_SECURITY_429")

    def test_rolling_verify_evidence(self):
        metrics = h.Metrics()
        with patch.object(h.time, "monotonic", side_effect=[0, 1, 2, 63]):
            self.assertFalse(metrics.verify_over_limit(2))
            self.assertFalse(metrics.verify_over_limit(2))
            self.assertTrue(metrics.verify_over_limit(2))
            self.assertFalse(metrics.verify_over_limit(2))

    def test_percentiles_small_and_sufficient_samples(self):
        self.assertEqual(h.percentile([1, 2, 3, 4, 5], 0.95), 5)
        self.assertIsNone(h.percentile([1]*99, 0.99))
        self.assertEqual(h.percentile(list(range(1, 101)), 0.99), 99)
        self.assertIsNone(h.percentile([], 0.95))

    def test_aggregation_p50_statuses_errors_and_timeouts(self):
        metrics = h.Metrics()
        for value, status, classification in [(1, 200, "SUCCESS"), (2, 200, "SUCCESS"),
                                               (3, 429, "EXPECTED_SECURITY_429"), (4, 0, "TIMEOUT")]:
            metrics.add(h.Sample("quick_verify", "VERIFY", status, value, classification, 0))
        row = metrics.aggregate()["quick_verify"]
        self.assertEqual(row["requests"], 4)
        self.assertEqual(row["success"], 2)
        self.assertEqual(row["p50_ms"], 2.5)
        self.assertEqual(row["p95_ms"], 4)
        self.assertIsNone(row["p99_ms"])
        self.assertEqual(row["expected_security_429"], 1)
        self.assertEqual(row["unexpected_failures"], 1)
        self.assertEqual(row["timeouts"], 1)

    def test_metric_bound_and_safe_failure_codes(self):
        metrics = h.Metrics()
        with patch.object(h, "MAX_SAMPLES", 0), self.assertRaises(h.HarnessError):
            metrics.add(h.Sample("answer_save", "NORMAL TRAFFIC", 200, 1, "SUCCESS", 0))
        metrics.fail("SECRET_PIN")
        self.assertNotIn("SECRET_PIN", str(metrics.failures))


class StateContractTests(unittest.TestCase):
    def test_deterministic_single_choice_and_true_false(self):
        for kind in ["multiple_choice", "true_false"]:
            first = h.choose_options(question(kind), 1729, 7)
            self.assertEqual(first, h.choose_options(question(kind), 1729, 7))
            self.assertEqual(len(first[1]), 1)
            self.assertTrue(set(first[1]).issubset(first[0]))

    def test_multiple_select_uses_offered_subset(self):
        offered, chosen = h.choose_options(question("multiple_select"), 2, 0)
        self.assertEqual(len(chosen), 2)
        self.assertEqual(len(set(chosen)), 2)
        self.assertTrue(set(chosen).issubset(offered))

    def test_invalid_candidate_safe_payload_rejected(self):
        bad = [None, {}, {"question": "bad", "options": []}, question("essay"),
               dict(question(), options=[{"id": 1}, {"id": 1}]),
               dict(question(), options=[{"id": True}, {"id": 2}]),
               dict(question("true_false"), options=[{"id": 1}, {"id": 2}, {"id": 3}])]
        for value in bad:
            with self.subTest(value=type(value)), self.assertRaises(h.HarnessError):
                h.choose_options(value, 1, 0)

    def test_acknowledged_save_updates_only_after_valid_success(self):
        state = h.Expected(attempt=1, answers={7: (21,)})
        client = Mock()
        client.call.return_value = {"question": 7, "selected_options": [22], "answered": True}
        h.save_answer(client, state, 7, [22])
        self.assertEqual(state.answers[7], (22,))
        client.call.side_effect = h.HarnessError("http_failure")
        with self.assertRaises(h.HarnessError):
            h.save_answer(client, state, 7, [23])
        self.assertEqual(state.answers[7], (22,))

    def test_invalid_save_ack_does_not_mutate_expected(self):
        state = h.Expected(attempt=1, answers={7: (21,)})
        for data in [{"question": 8, "selected_options": [22], "answered": True},
                     {"question": 7, "selected_options": [21], "answered": True},
                     {"question": 7, "selected_options": [22], "answered": False}]:
            with self.assertRaises(h.HarnessError):
                h.save_answer(Mock(call=Mock(return_value=data)), state, 7, [22])
            self.assertEqual(state.answers[7], (21,))

    def test_review_acknowledgement_and_failure(self):
        state = h.Expected(attempt=1, reviews={7: False})
        client = Mock(call=Mock(return_value={"question": 7, "marked_for_review": True}))
        h.review(client, state, 7, True)
        self.assertTrue(state.reviews[7])
        client.call.return_value = {"question": 8, "marked_for_review": False}
        with self.assertRaises(h.HarnessError):
            h.review(client, state, 7, False)
        self.assertTrue(state.reviews[7])

    def test_answer_and_review_recovery(self):
        state = h.Expected(attempt=1, answers={7: (21, 22)}, reviews={7: True})
        data = dict(question("multiple_select"), selected_options=[22, 21], marked_for_review=True)
        client = Mock(call=Mock(return_value=data))
        h.retrieve(client, state, 7, recover=True)
        self.assertEqual(state.recovered, 1)
        data["selected_options"] = [21]
        with self.assertRaises(h.HarnessError):
            h.retrieve(client, state, 7, recover=True)
        self.assertEqual(state.recovered, 1)

    def test_repeated_start_identity_and_deadline(self):
        state = h.Expected(attempt=10, deadline="fixed")
        client = Mock(call=Mock(return_value={"id": 10, "expires_at": "fixed", "status": "in_progress"}))
        h.repeated_start(client, state)
        for data in [{"id": 11, "expires_at": "fixed"}, {"id": 10, "expires_at": "changed", "status": "in_progress"}]:
            client.call.return_value = data
            with self.assertRaises(h.HarnessError):
                h.repeated_start(client, state)

    def test_submit_signature_ignores_only_response_message(self):
        data = {"id": 1, "status": "submitted", "submitted_at": "2030-01-01T11:58:00Z", "immediate_score": None, "detail": "first"}
        self.assertEqual(h.terminal_signature(data), h.terminal_signature(dict(data, detail="repeated")))
        self.assertEqual(h.terminal_signature(data),
                         h.terminal_signature(dict(data, submitted_at="2030-01-01T12:58:00+01:00")))
        for key, value in [("id", 2), ("submitted_at", "2030-01-01T11:58:01Z"), ("status", "expired"),
                           ("immediate_score", {"marks_obtained": "1"})]:
            self.assertNotEqual(h.terminal_signature(data), h.terminal_signature(dict(data, **{key: value})))
        for invalid in ("not-a-timestamp", "2030-01-01T11:58:00"):
            with self.assertRaises(h.HarnessError):
                h.terminal_signature(dict(data, submitted_at=invalid))

    def test_navigation_order_and_summary_deadline_recovery(self):
        state = h.Expected(attempt=1, deadline="fixed")
        client = Mock(call=Mock(return_value=[{"id": 2, "order": 2}, {"id": 1, "order": 1}]))
        h.navigation(client, state)
        self.assertEqual(state.order, (1, 2))
        client.call.return_value = [{"id": 2, "order": 1}, {"id": 1, "order": 2}]
        with self.assertRaises(h.HarnessError):
            h.navigation(client, state)
        client.call.return_value = {"id": 1, "expires_at": "changed", "status": "in_progress", "remaining_seconds": 1}
        with self.assertRaises(h.HarnessError):
            h.summary(client, state)

    def test_existing_integrity_signals_only_and_no_interruption_count(self):
        state = h.Expected(attempt=1)
        client = Mock(call=Mock(return_value={"attempt_status": "in_progress", "interruption_count": 0}))
        h.integrity(client, state, "copy_attempt")
        self.assertEqual(client.call.call_args.kwargs["body"], {"signal": "copy_attempt"})
        client.call.return_value["interruption_count"] = 3
        with self.assertRaises(h.HarnessError):
            h.integrity(client, state)

    def test_schedule_deterministic_and_realistic_polling(self):
        profile = h.Profile.create("realistic")
        self.assertEqual(profile.poll_seconds, 20)
        intervals = profile.schedule(1729, 0, 100)
        self.assertEqual(intervals, profile.schedule(1729, 0, 100))
        self.assertNotEqual(intervals, profile.schedule(1729, 1, 100))
        self.assertTrue(all(25 <= interval <= 40 for interval in intervals))



    def test_inflight_poll_may_observe_submission_only_after_submission_started(self):
        state = h.Expected(attempt=1, deadline="fixed")
        client = Mock(call=Mock(return_value={"id": 1, "expires_at": "fixed", "status": "submitted"}))
        self.assertFalse(h.poll_status(client, state, True))
        with self.assertRaises(h.HarnessError):
            h.poll_status(client, state, False)
        client.call.return_value["status"] = "expired"
        with self.assertRaises(h.HarnessError):
            h.poll_status(client, state, True)



    def test_review_recovery_failure_does_not_increment_success_count(self):
        state = h.Expected(attempt=1, answers={7: (21,)}, reviews={7: True})
        data = dict(question(), selected_options=[21], marked_for_review=False)
        with self.assertRaises(h.HarnessError) as raised:
            h.retrieve(Mock(call=Mock(return_value=data)), state, 7, recover=True)
        self.assertEqual(raised.exception.code, "review_recovery")
        self.assertEqual(state.recovered, 0)


class PhaseAndEvaluationTests(unittest.TestCase):
    def good_run(self, window=5):
        metrics = h.Metrics()
        states = [h.Expected(attempt=index+1, completed=True) for index in range(2)]
        for operation in h.PERFORMANCE_GATES:
            for index in range(2):
                metrics.add(h.Sample(operation, "START" if operation == "attempt_start" else "SUBMISSION",
                                     200, 1, "SUCCESS", index*window, index,
                                     operation in {"attempt_start", "attempt_submit"}))
        return metrics, states

    def test_barrier_releases_after_both_arrive(self):
        gates = h.PhaseGates(2, 1)
        entered, lock = [], threading.Lock()
        def worker(index):
            with lock:
                entered.append(index)
            gates.wait("start")
            return len(entered)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(worker, [0, 1]))
        self.assertEqual(results, [2, 2])

    def test_aborted_barrier_does_not_hang(self):
        gates = h.PhaseGates(2, 0.01)
        gates.abort()
        with self.assertRaises(h.HarnessError):
            gates.wait("submit")

    def test_spike_boundary_accepted_and_client_pass_server_incomplete(self):
        metrics, states = self.good_run(5)
        report = h.evaluate(metrics, states, h.Profile.create("realistic"))
        self.assertEqual(report["spike_windows_seconds"]["attempt_start"], 5)
        self.assertEqual(report["correctness"]["client_result"], "PASS")
        self.assertEqual(report["result"], "INCOMPLETE")
        self.assertTrue(all(value == "SERVER VERIFICATION REQUIRED"
                            for value in report["correctness"]["server_db_checks"].values()))

    def test_spike_over_five_seconds_fails(self):
        metrics, states = self.good_run(5.001)
        report = h.evaluate(metrics, states, h.Profile.create("development"))
        self.assertEqual(report["result"], "FAIL")
        self.assertIn("spike_window", report["correctness"]["failures"])

    def test_early_retry_cannot_replace_late_primary(self):
        metrics, states = self.good_run(6)
        metrics.samples.insert(1, h.Sample("attempt_start", "START", 200, 1, "SUCCESS", 0.1, 0, False))
        report = h.evaluate(metrics, states, h.Profile.create("realistic"))
        self.assertEqual(report["spike_windows_seconds"]["attempt_start"], 6)
        self.assertEqual(report["result"], "FAIL")

    def test_duplicate_primary_candidate_does_not_masquerade_as_cohort(self):
        metrics, states = self.good_run(1)
        metrics.samples = [sample for sample in metrics.samples if not
                           (sample.operation == "attempt_start" and sample.candidate_index == 1)]
        metrics.add(h.Sample("attempt_start", "START", 200, 1, "SUCCESS", 1, 0, True))
        self.assertIsNone(h.evaluate(metrics, states, h.Profile.create("realistic"))["spike_windows_seconds"]["attempt_start"])

    def test_incomplete_admission_is_incomplete_not_capacity_failure(self):
        metrics = h.Metrics()
        metrics.add(h.Sample("quick_verify", "VERIFY", 429, 1, "EXPECTED_SECURITY_429", 0))
        report = h.evaluate(metrics, [h.Expected(), h.Expected()], h.Profile.create("realistic"))
        self.assertEqual(report["result"], "INCOMPLETE")
        self.assertEqual(report["expected_security_429s"], 1)
        self.assertEqual(report["unexpected_failures"], 0)
        self.assertIsNone(report["spike_windows_seconds"]["attempt_start"])

    def test_evaluation_does_not_mutate_failures(self):
        metrics, states = self.good_run(6)
        one = h.evaluate(metrics, states, h.Profile.create("realistic"))
        two = h.evaluate(metrics, states, h.Profile.create("realistic"))
        self.assertEqual(one, two)
        self.assertFalse(metrics.failures)

    def test_performance_gate_and_unexpected_5xx_fail(self):
        metrics, states = self.good_run()
        metrics.add(h.Sample("answer_save", "NORMAL TRAFFIC", 200, 2000, "SUCCESS", 0))
        report = h.evaluate(metrics, states, h.Profile.create("realistic"))
        self.assertFalse(report["initial_performance_gates"]["answer_save"])
        self.assertEqual(report["result"], "FAIL")
        metrics.add(h.Sample("quick_session", "VERIFY", 500, 1, "UNEXPECTED_FAILURE", 0))
        self.assertEqual(h.evaluate(metrics, states, h.Profile.create("realistic"))["unexpected_5xx"], 1)

    def test_duplicate_attempt_ids_fail(self):
        metrics, states = self.good_run(1)
        states[1].attempt = states[0].attempt
        self.assertEqual(h.evaluate(metrics, states, h.Profile.create("realistic"))["result"], "FAIL")

    def test_fake_full_candidate_journey_and_session_isolation(self):
        FakeClient.instances, FakeClient.fail_index = [], None
        profile = h.Profile("development", 0, 0, 0.001, 0.01, None, None)
        report = h.run_benchmark("http://localhost/api/v1", h.parse_manifest(manifest(2)), profile,
                                 admission_interval=0, client_factory=FakeClient)
        self.assertEqual(report["correctness"]["completed_candidates"], 2)
        self.assertEqual(report["correctness"]["client_result"], "PASS")
        self.assertEqual(report["result"], "INCOMPLETE")
        first, second = FakeClient.instances
        self.assertIsNot(first.answers, second.answers)
        self.assertNotEqual(first.candidate_id, second.candidate_id)
        self.assertEqual(len(first.answers), FakeClient.count)
        self.assertTrue(any(call[0] == "review_toggle" for call in first.calls))
        self.assertTrue(any(call[0] == "integrity_event" and call[3] == {"signal": "copy_attempt"} for call in first.calls))
        self.assertEqual(sum(call[0] == "attempt_submit" for call in first.calls), 2)
        self.assertEqual(sum(call[4] for call in first.calls), 2)
        output = h.format_report(report)
        for secret in ["FAKE-SECRET-PIN", "FAKE-ID", "PRIVATE QUESTION", "selected_options", "SECRET"]:
            self.assertNotIn(secret, output)
        self.assertTrue(all(not any(term in call[1] for term in ["camera", "microphone"]) for call in first.calls))

    def test_candidate_failure_is_isolated_without_cross_session_mutation(self):
        FakeClient.instances, FakeClient.fail_index = [], 0
        try:
            report = h.run_benchmark("http://localhost/api/v1", h.parse_manifest(manifest(2)),
                                     h.Profile("development", 0, 0, 0.001, 0.01, None, None),
                                     admission_interval=0, client_factory=FakeClient)
        finally:
            FakeClient.fail_index = None
        self.assertEqual(report["result"], "FAIL")
        first, second = FakeClient.instances
        self.assertEqual(first.answers, {})
        self.assertIsNot(first.answers, second.answers)
        self.assertEqual(report["correctness"]["completed_candidates"], 1)
        self.assertEqual(report["correctness"]["failed_candidates"], 1)
        self.assertEqual(report["correctness"]["cancelled_candidates"], 0)

    def test_reporting_does_not_write_any_files(self):
        metrics, states = self.good_run(1)
        with patch("builtins.open", side_effect=AssertionError("No report writes")), \
                patch.object(h.Path, "open", side_effect=AssertionError("No report writes")):
            report = h.evaluate(metrics, states, h.Profile.create("development"))
            self.assertIsInstance(h.format_report(report), str)



    def test_slow_retry_does_not_replace_primary_performance_sample(self):
        metrics, states = self.good_run(1)
        metrics.add(h.Sample("attempt_submit", "SUBMISSION", 200, 9000, "SUCCESS", 2, 0, False))
        report = h.evaluate(metrics, states, h.Profile.create("realistic"))
        self.assertTrue(report["initial_performance_gates"]["attempt_submit"])
        self.assertEqual(report["primary_cohort_latency_ms"]["attempt_submit"], [1, 1])

    def test_primary_submission_is_issued_before_poll_cleanup(self):
        events = []
        class ObservedClient(FakeClient):
            def request(self, *args, **kwargs):
                if args[0] == "attempt_submit" and kwargs.get("primary"):
                    events.append("primary_submit")
                return super().request(*args, **kwargs)
        class PollFuture:
            def done(self):
                return False
            def result(self):
                events.append("poll_cleanup")
        class Aux:
            def schedule_poll(self, function, stop, interval, first_due):
                return PollFuture()
            def submit(self, function, *args):
                if function is h.summary:
                    future = concurrent.futures.Future()
                    future.set_result(function(*args))
                    return future
                return PollFuture()
        client = ObservedClient("http://localhost/api/v1", h.Metrics(), 1, None)
        client.candidate_index = 0
        state = h.Expected()
        gates = Mock()
        with patch.object(FakeClient, "fail_index", None):
            h.candidate_journey(0, client, state, h.Profile("development", 0, 0, 20, 0, None, None),
                                1729, gates, Aux(), threading.Event())
        self.assertTrue(state.completed)
        self.assertLess(events.index("primary_submit"), events.index("poll_cleanup"))
        gates.abort.assert_not_called()




class CAP2CohortTests(unittest.TestCase):
    def cohort_metrics(self, count, window=5):
        metrics = h.Metrics()
        states = [h.Expected(attempt=index+1, completed=True) for index in range(count)]
        for operation in h.PERFORMANCE_GATES:
            for index in range(count):
                metrics.add(h.Sample(operation, "START" if operation == "attempt_start" else "SUBMISSION",
                                     200, index+1, "SUCCESS", index/(count-1)*window, index,
                                     operation in {"attempt_start", "attempt_submit"}))
        return metrics, states

    def test_manifest_accepts_fifty(self):
        self.assertEqual(len(h.parse_manifest(manifest(50))), 50)

    def test_manifest_accepts_hundred_and_rejects_above_maximum(self):
        self.assertEqual(len(h.parse_manifest(manifest(100))), 100)
        with self.assertRaises(ValueError):
            h.parse_manifest(manifest(101))

    def test_cli_accepts_supported_cohorts_with_no_network_dry_run(self):
        for count in [10, 50, 100]:
            with self.subTest(count=count), patch.object(h, "load_manifest", return_value=h.parse_manifest(manifest(count))), \
                    patch.object(h, "run_benchmark") as run, \
                    patch.object(h.urllib.request, "build_opener") as opener, \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(h.main(["--target", "http://localhost/api/v1", "--manifest", "fake.json",
                                         "--cohort-size", str(count)]), 0)
                self.assertEqual(json.loads(output.getvalue())["cohort_size"], count)
                run.assert_not_called()
                opener.assert_not_called()

    def test_cli_supported_execution_calls_only_mocked_runner(self):
        for count in [10, 50, 100]:
            with self.subTest(count=count), patch.object(h, "load_manifest", return_value=h.parse_manifest(manifest(count))), \
                    patch.object(h, "run_benchmark", return_value={"result": "INCOMPLETE"}) as run, \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(h.main(["--target", "http://localhost/api/v1", "--manifest", "fake.json",
                                         "--cohort-size", str(count),
                                         "--execute-benchmark-with-synthetic-candidates"]), 2)
                self.assertEqual(len(run.call_args.args[1]), count)

    def test_cli_rejects_unsupported_manifest_sizes(self):
        for count in [1, 2, 11, 25, 49, 51, 99]:
            with self.subTest(count=count), patch.object(h, "load_manifest", return_value=h.parse_manifest(manifest(count))), \
                    patch.object(h, "run_benchmark") as run, contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    h.main(["--target", "http://localhost/api/v1", "--manifest", "fake.json"])
                run.assert_not_called()

    def test_cli_rejects_unsupported_explicit_size_and_manifest_mismatch(self):
        for count in ["25", "101"]:
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                h.main(["--target", "http://localhost/api/v1", "--manifest", "fake.json", "--cohort-size", count])
        with self.assertRaises(ValueError):
            h.validate_cli_cohort(h.parse_manifest(manifest(50)), 100)

    def test_lightweight_internal_cohorts_still_work_but_not_cli(self):
        self.assertEqual(len(h.parse_manifest(manifest(2))), 2)
        self.assertEqual(h.worker_plan(2)["candidate"], 2)
        with self.assertRaises(ValueError):
            h.validate_cli_cohort(h.parse_manifest(manifest(2)))

    def test_hundred_candidate_cookie_and_csrf_states_are_isolated_without_requests(self):
        with patch.object(h.urllib.request, "build_opener", side_effect=lambda *args: Mock()) as opener:
            clients = [h.Client("http://localhost/api/v1", h.Metrics()) for _ in range(100)]
        self.assertEqual(opener.call_count, 100)
        self.assertEqual(len({id(client.opener) for client in clients}), 100)
        self.assertEqual(len({id(client.cookies) for client in clients}), 100)
        self.assertEqual(len({id(client.token_lock) for client in clients}), 100)
        clients[0].csrf = "FAKE-PRIVATE"
        self.assertTrue(all(client.csrf is None for client in clients[1:]))

    def test_worker_strategy_is_hard_bounded(self):
        self.assertEqual(h.worker_plan(50), {"candidate": 50, "auxiliary": 16, "poll_scheduler": 1})
        self.assertEqual(h.worker_plan(100), {"candidate": 100, "auxiliary": 16, "poll_scheduler": 1})
        self.assertEqual(sum(h.worker_plan(100).values()), 117)
        for value in [0, 101, True, 1.5]:
            with self.assertRaises(h.HarnessError):
                h.worker_plan(value)

    def test_fifty_primary_spikes_and_no_p99_below_hundred(self):
        metrics, states = self.cohort_metrics(50)
        report = h.evaluate(metrics, states, h.Profile.create("realistic"))
        self.assertEqual(report["correctness"]["client_result"], "PASS")
        for operation in ["attempt_start", "attempt_submit"]:
            self.assertEqual(report["spike_windows_seconds"][operation], 5)
            self.assertEqual(report["primary_cohort_metrics"][operation]["requests"], 50)
            self.assertIsNone(report["primary_cohort_metrics"][operation]["p99_ms"])

    def test_hundred_primary_percentiles_and_spikes(self):
        metrics, states = self.cohort_metrics(100)
        report = h.evaluate(metrics, states, h.Profile.create("realistic"))
        for operation in ["attempt_start", "attempt_submit"]:
            primary = report["primary_cohort_metrics"][operation]
            self.assertEqual(primary["requests"], 100)
            self.assertEqual(primary["p50_ms"], 50.5)
            self.assertEqual(primary["p95_ms"], 95)
            self.assertEqual(primary["p99_ms"], 99)
            self.assertEqual(primary["max_ms"], 100)
            self.assertEqual(report["spike_windows_seconds"][operation], 5)

    def test_large_cohort_retries_do_not_contaminate_primary_gates(self):
        metrics, states = self.cohort_metrics(100)
        for operation in ["attempt_start", "attempt_submit"]:
            metrics.samples.insert(1, h.Sample(operation, "START", 200, 90000, "SUCCESS", 0.001, 0, False))
        report = h.evaluate(metrics, states, h.Profile.create("realistic"))
        self.assertEqual(report["correctness"]["client_result"], "PASS")
        for operation in ["attempt_start", "attempt_submit"]:
            self.assertEqual(report["spike_windows_seconds"][operation], 5)
            self.assertEqual(report["primary_cohort_metrics"][operation]["p99_ms"], 99)
            self.assertTrue(report["initial_performance_gates"][operation])
            self.assertEqual(report["operations"][operation]["requests"], 101)

    def test_large_spike_over_five_seconds_still_fails(self):
        for count in [50, 100]:
            metrics, states = self.cohort_metrics(count, 5.01)
            self.assertEqual(h.evaluate(metrics, states, h.Profile.create("realistic"))["result"], "FAIL")

    def test_incomplete_primary_cohort_is_incomplete_or_failure_as_appropriate(self):
        metrics, states = self.cohort_metrics(50)
        metrics.samples = [sample for sample in metrics.samples
                           if not (sample.primary and sample.candidate_index == 49)]
        states[49].completed = False
        self.assertEqual(h.evaluate(metrics, states, h.Profile.create("realistic"))["result"], "INCOMPLETE")
        states[49].completed = True
        self.assertEqual(h.evaluate(metrics, states, h.Profile.create("realistic"))["result"], "FAIL")

    def test_duplicate_primary_for_large_cohort_cannot_replace_missing_candidate(self):
        metrics, states = self.cohort_metrics(100)
        metrics.samples = [sample for sample in metrics.samples if not
                           (sample.operation == "attempt_submit" and sample.candidate_index == 99)]
        metrics.add(h.Sample("attempt_submit", "SUBMISSION", 200, 1, "SUCCESS", 1, 0, True))
        report = h.evaluate(metrics, states, h.Profile.create("realistic"))
        self.assertIsNone(report["spike_windows_seconds"]["attempt_submit"])
        self.assertEqual(report["result"], "FAIL")


class SharedPollingTests(unittest.TestCase):
    def test_one_scheduler_uses_finite_auxiliary_workers_without_overlapping_poll(self):
        entered, release, stop = threading.Event(), threading.Event(), threading.Event()
        count = []
        def poll():
            count.append(1)
            entered.set()
            release.wait(timeout=2)
            return True
        with h.AuxiliaryScheduler(2, h.Metrics(), threading.Event()) as aux:
            try:
                handle = aux.schedule_poll(poll, stop, 0.001, time.monotonic()-1)
                self.assertTrue(entered.wait(timeout=2))
                self.assertEqual(aux.executor._max_workers, 2)
                self.assertEqual(aux.submit(lambda: 42).result(timeout=2), 42)
                # Force scheduler wakeups while the first call remains in flight.
                aux.wake.set()
                time.sleep(0.03)
                self.assertEqual(count, [1])
                self.assertFalse(handle.done())
            finally:
                stop.set()
                release.set()
            handle.result(timeout=2)
            self.assertEqual(aux.snapshot()["poll_tasks_started"], 1)
            self.assertGreaterEqual(aux.snapshot()["max_task_start_delay_ms"], 0)

    def test_pending_poll_is_cleaned_up_on_shutdown(self):
        with h.AuxiliaryScheduler(1, h.Metrics(), threading.Event()) as aux:
            handle = aux.schedule_poll(lambda: True, threading.Event(), 20, time.monotonic()+100)
        self.assertIsNone(handle.result(timeout=1))

    def test_poll_failure_is_returned_to_owner_without_global_cancellation(self):
        cancel, metrics = threading.Event(), h.Metrics()
        stop = threading.Event()
        def poll():
            raise h.HarnessError("early_terminal")
        with h.AuxiliaryScheduler(1, metrics, cancel) as aux:
            handle = aux.schedule_poll(poll, stop, 20, time.monotonic()-1)
            with self.assertRaises(h.HarnessError):
                handle.result(timeout=2)
            self.assertTrue(stop.is_set())
            self.assertFalse(cancel.is_set())
        self.assertFalse(metrics.failures)  # Candidate owner records attribution once.

    def test_pending_poll_can_stop_without_making_a_request(self):
        operation, stop = Mock(), threading.Event()
        with h.AuxiliaryScheduler(1, h.Metrics(), threading.Event()) as aux:
            handle = aux.schedule_poll(operation, stop, 20, time.monotonic()+100)
            stop.set()
            aux.wake.set()
            handle.result(timeout=2)
        operation.assert_not_called()

    def test_poll_registration_and_worker_count_remain_bounded(self):
        for count in [0, 17, 100]:
            with self.assertRaises(h.HarnessError):
                h.AuxiliaryScheduler(count, h.Metrics(), threading.Event())
        with h.AuxiliaryScheduler(1, h.Metrics(), threading.Event()) as aux, patch.object(h, "MAX_CANDIDATES", 1):
            aux.schedule_poll(lambda: True, threading.Event(), 20, time.monotonic()+100)
            with self.assertRaises(h.HarnessError):
                aux.schedule_poll(lambda: True, threading.Event(), 20, time.monotonic()+100)




class CAP2SecurityAdmissionTests(unittest.TestCase):
    def test_csrf_429_requires_confirmed_hourly_evidence_and_retry_after(self):
        self.assertEqual(h.classify(429, "csrf_bootstrap", known_csrf_over_limit=True, retry_after="60"),
                         "EXPECTED_SECURITY_429")
        self.assertEqual(h.classify(429, "csrf_bootstrap", retry_after="60"), "UNEXPECTED_SECURITY_429")
        self.assertEqual(h.classify(429, "csrf_bootstrap", known_csrf_over_limit=True),
                         "UNEXPECTED_SECURITY_429")

    def test_csrf_evidence_uses_hourly_not_minute_window(self):
        metrics = h.Metrics()
        with patch.object(h.time, "monotonic", side_effect=[0, 61, 62, 3663]):
            self.assertFalse(metrics.csrf_over_limit(2))
            self.assertFalse(metrics.csrf_over_limit(2))
            self.assertTrue(metrics.csrf_over_limit(2))
            self.assertFalse(metrics.csrf_over_limit(2))

    def test_confirmed_bootstrap_rejection_is_incomplete_without_continuing(self):
        class RefusedClient(h.Client):
            def __init__(self, *args):
                super().__init__(*args)
                self.metrics.csrf_over_limit(1)
                self.opener = Mock(open=Mock(return_value=FakeResponse(status=429, headers={"Retry-After": "60"})))
        report = h.run_benchmark("http://localhost/api/v1", h.parse_manifest(manifest(2)),
                                 h.Profile.create("development"), admission_interval=0,
                                 client_factory=RefusedClient, confirmed_csrf_hourly_limit=1)
        self.assertEqual(report["result"], "INCOMPLETE")
        self.assertEqual(report["expected_security_429s"], 1)
        self.assertFalse(report["correctness"]["failures"])
        self.assertNotIn("attempt_start", report["operations"])

    def test_verified_security_stop_after_start_does_not_invent_capacity_failure(self):
        class StoppedClient(FakeClient):
            def bootstrap(self, phase):
                if phase == "START":
                    self.metrics.add(h.Sample("csrf_bootstrap", phase, 429, 1,
                                              "EXPECTED_SECURITY_429", time.monotonic()))
                    raise h.HarnessError("expected_security_stop")
                return super().bootstrap(phase)
        with patch.object(FakeClient, "fail_index", None):
            report = h.run_benchmark("http://localhost/api/v1", h.parse_manifest(manifest(2)),
                                     h.Profile("development", 0, 0, 20, 0, None, None),
                                     admission_interval=0, client_factory=StoppedClient)
        self.assertEqual(report["result"], "INCOMPLETE")
        self.assertEqual(report["unexpected_failures"], 0)
        self.assertFalse(report["correctness"]["failures"])



class TransportDiagnosticTests(unittest.TestCase):
    def client(self, response=None, error=None):
        client = h.Client("http://localhost/api/v1", h.Metrics())
        client.opener = Mock()
        if error is not None:
            client.opener.open.side_effect = error
        else:
            client.opener.open.return_value = response or FakeResponse({"id": 1})
        return client

    def request(self, client):
        return client.request("attempt_summary", "quick-exam/attempt/1/")

    def test_direct_timeout_types_preserve_classification(self):
        for kind in (TimeoutError, socket.timeout):
            with self.subTest(kind=kind):
                client = self.client(error=kind("SECRET_TIMEOUT"))
                reply = self.request(client)
                self.assertEqual((reply.status, reply.classification), (0, "TIMEOUT"))
                self.assertEqual(reply.transport_error.exception_class, "TimeoutError")
                self.assertEqual(reply.transport_error.failure_stage, "OPEN_OR_HEADERS")
                row = client.metrics.aggregate()["attempt_summary"]
                self.assertEqual((row["timeouts"], row["unexpected_failures"]), (1, 1))

    def test_url_wrapped_timeout_preserves_classification_and_reason_type(self):
        client = self.client(error=urllib.error.URLError(socket.timeout("SECRET_REASON")))
        reply = self.request(client)
        self.assertEqual((reply.status, reply.classification), (0, "TIMEOUT"))
        self.assertEqual(reply.transport_error.error_category, "URL_TIMEOUT")
        self.assertEqual(reply.transport_error.exception_class, "URLError")
        self.assertEqual(reply.transport_error.reason_class, "TimeoutError")

    def test_url_non_timeout_reason_preserves_os_codes(self):
        reason = ConnectionRefusedError(111, "SECRET_REASON")
        reason.errno, reason.winerror = 111, 10061
        reply = self.request(self.client(error=urllib.error.URLError(reason)))
        self.assertEqual((reply.status, reply.classification), (0, "UNEXPECTED_FAILURE"))
        self.assertEqual(reply.transport_error.reason_class, "ConnectionRefusedError")
        self.assertEqual((reply.transport_error.errno, reply.transport_error.winerror), (111, 10061))

    def test_string_url_reason_is_not_reclassified_from_message(self):
        client = self.client(error=urllib.error.URLError("timed out SECRET_PIN"))
        reply = self.request(client)
        self.assertEqual(reply.classification, "UNEXPECTED_FAILURE")
        self.assertEqual(reply.transport_error.reason_class, "str")
        self.assertIsNone(reply.transport_error.errno)
        self.assertEqual(client.metrics.aggregate()["attempt_summary"]["timeouts"], 0)

    def test_connection_reset_refused_and_aborted_have_fixed_categories(self):
        cases = [(ConnectionResetError, "CONNECTION_RESET"),
                 (ConnectionRefusedError, "CONNECTION_REFUSED"),
                 (ConnectionAbortedError, "CONNECTION_ABORTED")]
        for kind, category in cases:
            with self.subTest(kind=kind):
                reply = self.request(self.client(error=kind("SECRET_OS_MESSAGE")))
                self.assertEqual((reply.status, reply.classification), (0, "UNEXPECTED_FAILURE"))
                self.assertEqual(reply.transport_error.exception_class, kind.__name__)
                self.assertEqual(reply.transport_error.error_category, category)

    def test_remote_disconnect_and_protocol_errors_remain_non_timeout(self):
        cases = [(h.http.client.RemoteDisconnected, "REMOTE_DISCONNECTED"),
                 (h.http.client.BadStatusLine, "HTTP_PROTOCOL_ERROR"),
                 (h.http.client.LineTooLong, "HTTP_PROTOCOL_ERROR")]
        for kind, category in cases:
            with self.subTest(kind=kind):
                client = self.client(error=kind("SECRET_RESPONSE_OR_STATUS_LINE"))
                reply = self.request(client)
                self.assertEqual((reply.status, reply.classification), (0, "UNEXPECTED_FAILURE"))
                self.assertEqual(reply.transport_error.exception_class, kind.__name__)
                self.assertEqual(reply.transport_error.error_category, category)
                self.assertEqual(client.metrics.aggregate()["attempt_summary"]["timeouts"], 0)

    def test_pre_header_failure_keeps_zero_status_and_has_no_body_time(self):
        client = self.client(error=ConnectionResetError("SECRET"))
        with patch.object(h.time, "perf_counter", side_effect=[10, 13]):
            reply = self.request(client)
        self.assertEqual(reply.status, 0)
        self.assertEqual(reply.open_or_headers_ms, 3000)
        self.assertIsNone(reply.body_read_decode_ms)
        self.assertEqual(reply.elapsed_ms, 3000)

    def test_body_read_error_preserves_received_status(self):
        response = FakeResponse(status=201)
        response.read = Mock(side_effect=ConnectionResetError("SECRET_BODY"))
        client = self.client(response=response)
        with patch.object(h.time, "perf_counter", side_effect=[10, 12, 16]):
            reply = self.request(client)
        self.assertEqual((reply.status, reply.classification), (201, "UNEXPECTED_FAILURE"))
        self.assertEqual(reply.transport_error.failure_stage, "BODY_READ")
        self.assertEqual((reply.open_or_headers_ms, reply.body_read_decode_ms, reply.elapsed_ms),
                         (2000, 4000, 6000))

    def test_body_timeout_preserves_status_and_timeout_counter(self):
        response = FakeResponse(status=200)
        response.read = Mock(side_effect=socket.timeout("SECRET_BODY"))
        client = self.client(response=response)
        reply = self.request(client)
        self.assertEqual((reply.status, reply.classification), (200, "TIMEOUT"))
        self.assertEqual(reply.transport_error.failure_stage, "BODY_READ")
        self.assertEqual(client.metrics.aggregate()["attempt_summary"]["timeouts"], 1)

    def test_json_and_unicode_decode_failures_are_distinguished(self):
        for content, expected in [(b"SECRET_INVALID_JSON", "JSONDecodeError"),
                                  (b"\xffSECRET", "UnicodeDecodeError")]:
            with self.subTest(expected=expected):
                response = FakeResponse(status=200)
                response.seek(0)
                response.write(content)
                response.seek(0)
                reply = self.request(self.client(response=response))
                self.assertEqual((reply.status, reply.classification), (200, "UNEXPECTED_FAILURE"))
                self.assertEqual(reply.transport_error.failure_stage, "BODY_DECODE")
                self.assertEqual(reply.transport_error.error_category, "BODY_DECODE_ERROR")
                self.assertEqual(reply.transport_error.exception_class, expected)

    def test_oversized_body_has_fixed_reason_without_body_content(self):
        response = FakeResponse(status=200)
        response.seek(0)
        response.write(b"x" * (h.MAX_RESPONSE_BYTES + 1))
        response.seek(0)
        reply = self.request(self.client(response=response))
        self.assertEqual(reply.status, 200)
        self.assertEqual(reply.transport_error.error_category, "RESPONSE_TOO_LARGE")
        self.assertEqual(reply.transport_error.failure_stage, "BODY_READ")
        self.assertIsNone(reply.transport_error.exception_class)

    def test_errno_winerror_accept_only_bounded_exact_integers(self):
        for value in ("SECRET_CODE", True, 2**63, -(2**63), None):
            with self.subTest(value=value):
                error = OSError("SECRET_ERROR")
                error.errno = error.winerror = value
                diagnostic = h.transport_diagnostic(error, "OPEN_OR_HEADERS")
                self.assertIsNone(diagnostic.errno)
                self.assertIsNone(diagnostic.winerror)
        error = OSError("SECRET_ERROR")
        error.errno, error.winerror = 104, 10054
        diagnostic = h.transport_diagnostic(error, "OPEN_OR_HEADERS")
        self.assertEqual((diagnostic.errno, diagnostic.winerror), (104, 10054))

    def test_unknown_exception_and_reason_class_names_are_not_exposed(self):
        secret_type = type("SECRET_CLASS_NAME", (OSError,), {})
        for error in (secret_type("SECRET_MESSAGE"),
                      urllib.error.URLError(secret_type("SECRET_REASON"))):
            client = self.client(error=error)
            self.request(client)
            output = h.format_report({"diagnostics": client.metrics.transport_diagnostics()})
            self.assertNotIn("SECRET", output)
        self.assertEqual(h.transport_diagnostic(secret_type(), "OPEN_OR_HEADERS").exception_class,
                         "OTHER_EXCEPTION")

    def test_error_metadata_getter_cannot_mask_original_transport_failure(self):
        class BrokenCode(OSError):
            @property
            def winerror(self):
                raise RuntimeError("SECRET_GETTER")
        reply = self.request(self.client(error=BrokenCode("SECRET_MESSAGE")))
        self.assertEqual(reply.classification, "UNEXPECTED_FAILURE")
        self.assertIsNone(reply.transport_error.winerror)

    def test_matched_ci_timings_are_numeric_and_loopback_only(self):
        for target, value, expected in (
            ("http://127.0.0.1:8765/api/v1", "120", 120.0),
            ("http://localhost/api/v1", "120", None),
            ("http://127.0.0.1:8765/api/v1", "nan", None),
        ):
            with self.subTest(target=target, value=value):
                client = h.Client(target, h.Metrics())
                client.opener = Mock()
                client.opener.open.return_value = FakeResponse(
                    {"id": 1}, headers={"X-Madaar-CI-App-Ms": value,
                        "X-Madaar-CI-Entry-Ms": "350", "X-Madaar-CI-Thread-CPU-Ms": "20"})
                with patch.object(h.time, "perf_counter", side_effect=[10, 10.5, 10.6, 10.7]):
                    self.request(client)
                sample = client.metrics.samples[0]
                self.assertEqual(sample.ci_app_ms, expected)
                self.assertEqual(sample.ci_outside_app_ms, 380.0 if expected is not None else None)
                self.assertEqual(sample.ci_entry_ms, 350.0 if target.startswith("http://127.0.0.1:8765") else None)
                self.assertEqual(sample.ci_thread_cpu_ms, 20.0 if target.startswith("http://127.0.0.1:8765") else None)

    def test_timing_stages_and_primary_duration_exclude_external_waits(self):
        client = self.client()
        client.csrf, client.candidate_index = "SECRET_CSRF", 0
        with patch.object(h.time, "monotonic", return_value=1000000), \
                patch.object(h.time, "perf_counter", side_effect=[10, 12, 15, 16]):
            reply = client.request("attempt_start", "quick-exam/start/", method="POST",
                                   body={}, phase="START", primary=True)
        self.assertEqual((reply.open_or_headers_ms, reply.body_read_decode_ms, reply.elapsed_ms),
                         (2000, 3000, 6000))
        sample = client.metrics.samples[0]
        self.assertEqual(sample.issued_at, 1000000)
        self.assertEqual(sample.elapsed_ms, 6000)
        self.assertIsNone(sample.transport_error)
        row = client.metrics.aggregate()["attempt_start"]
        self.assertEqual(row["raw_ms"], [6000])
        self.assertEqual(row["stage_timings_ms"]["open_or_headers_ms"]["p50_ms"], 2000)
        report = h.evaluate(client.metrics, [h.Expected()], h.Profile.create("development"))
        self.assertEqual(report["primary_cohort_latency_ms"]["attempt_start"], [6000])

    def test_cpu_stage_summary_records_measured_min_mean_and_total(self):
        metrics = h.Metrics()
        for cpu in (110.0, 150.0):
            metrics.add(h.Sample("quick_verify", "VERIFY", 200, 180, "SUCCESS", 0, ci_thread_cpu_ms=cpu))
        summary = metrics.aggregate()["quick_verify"]["stage_timings_ms"]["ci_thread_cpu_ms"]
        self.assertEqual(summary, {"samples": 2, "p50_ms": 130.0, "p95_ms": 150.0, "max_ms": 150.0,
                                   "min_ms": 110.0, "total_ms": 260.0, "mean_ms": 130.0})

    def test_http_error_is_not_reported_as_transport_failure(self):
        error = urllib.error.HTTPError("http://localhost/SECRET_URL", 500, "SECRET_REASON",
                                       {"SECRET_HEADER": "SECRET_COOKIE"}, io.BytesIO(b"SECRET_BODY"))
        client = self.client(error=error)
        reply = self.request(client)
        self.assertEqual((reply.status, reply.classification), (500, "UNEXPECTED_FAILURE"))
        self.assertIsNone(reply.transport_error)
        self.assertEqual(client.metrics.transport_diagnostics()["failure_count"], 0)


    def test_header_processing_error_is_not_mislabeled_as_body_failure(self):
        class BadHeaders(dict):
            def get(self, *args):
                raise ValueError("SECRET_HEADER")
        response = FakeResponse({"id": 1}, headers=BadHeaders({"Retry-After": "SECRET"}))
        reply = self.request(self.client(response=response))
        self.assertEqual((reply.status, reply.classification), (200, "UNEXPECTED_FAILURE"))
        self.assertEqual(reply.transport_error.failure_stage, "HEADERS_PROCESSING")
        self.assertIsNone(reply.body_read_decode_ms)

    def test_close_error_has_its_own_stage_and_preserves_status(self):
        class ClosingResponse(FakeResponse):
            def __exit__(self, *args):
                super().__exit__(*args)
                raise ConnectionResetError("SECRET_CLOSE")
        reply = self.request(self.client(response=ClosingResponse({"id": 1})))
        self.assertEqual(reply.status, 200)
        self.assertEqual(reply.transport_error.failure_stage, "RESPONSE_CLOSE")
        self.assertEqual(reply.classification, "UNEXPECTED_FAILURE")

    def test_report_contains_no_messages_headers_urls_or_credentials(self):
        secrets = ["SECRET_PIN", "SECRET_COOKIE", "SECRET_CSRF", "SECRET_BODY", "SECRET_URL"]
        client = self.client(error=h.http.client.BadStatusLine(" ".join(secrets)))
        self.request(client)
        report = h.evaluate(client.metrics, [], h.Profile.create("development"))
        output = h.format_report(report)
        for secret in secrets:
            self.assertNotIn(secret, output)
        self.assertEqual(report["transport_diagnostics"]["groups"][0]["exception_class"], "BadStatusLine")

    def test_diagnostics_are_globally_bounded_and_account_for_overflow(self):
        metrics = h.Metrics()
        operations = sorted(h.OPERATIONS)
        for index in range(5000):
            error = OSError("SECRET_MESSAGE")
            error.errno = index
            diagnostic = h.transport_diagnostic(error, "OPEN_OR_HEADERS")
            metrics.add(h.Sample(operations[index % len(operations)], "START", 0, 1,
                                 "UNEXPECTED_FAILURE", 0, transport_error=diagnostic))
        first = metrics.samples[0]
        metrics.add(first)
        summary = metrics.transport_diagnostics()
        self.assertEqual(summary["failure_count"], 5001)
        self.assertEqual(len(summary["groups"]), h.MAX_DIAGNOSTIC_GROUPS)
        self.assertEqual(summary["overflow_failure_count"], 5000 - h.MAX_DIAGNOSTIC_GROUPS)
        self.assertEqual(sum(group["count"] for group in summary["groups"]) +
                         summary["overflow_failure_count"], 5001)
        self.assertLess(len(h.format_report(summary)), 20000)
        self.assertEqual(metrics.transport_diagnostics(), summary)

if __name__ == "__main__":
    unittest.main()
