"""Bounded observability contracts; no candidate fixtures or load generation."""
import json
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.conf import settings
from django.db import connection
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings

from config import benchmark_observability as obs


@override_settings(BENCHMARK_OBSERVABILITY_ENABLED=True, BENCHMARK_SQL_SAMPLE_RATE=0)
class BenchmarkObservabilityTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.log = patch.object(obs.logger, "info").start()
        self.addCleanup(patch.stopall)

    def request(self):
        request = self.factory.put(
            "/api/v1/quick-exam/attempt/918273/questions/776655/answer/?pin=SECRET_QUERY",
            data=json.dumps({"selected_options": [987654], "pin": "SECRET_BODY",
                             "question": "PRIVATE_QUESTION", "answer": "PRIVATE_ANSWER"}),
            content_type="application/json", HTTP_COOKIE="SECRET_COOKIE",
            HTTP_AUTHORIZATION="SECRET_AUTH", HTTP_X_CSRFTOKEN="SECRET_CSRF",
        )
        return request

    def record(self):
        self.assertEqual(self.log.call_count, 1)
        return json.loads(self.log.call_args.args[0])

    def test_disabled_does_not_resolve_attach_or_log(self):
        with override_settings(BENCHMARK_OBSERVABILITY_ENABLED=False), \
                patch.object(obs, "resolve") as resolve, patch.object(obs.connections, "all") as all_connections:
            response = HttpResponse(status=200)
            self.assertIs(obs.BenchmarkObservabilityMiddleware(lambda request: response)(self.request()), response)
            resolve.assert_not_called()
            all_connections.assert_not_called()
            self.log.assert_not_called()

    def test_irrelevant_route_does_not_collect_and_exception_is_not_replayed(self):
        application = Mock(side_effect=RuntimeError("genuine"))
        with patch.object(obs, "resolve", return_value=SimpleNamespace(url_name="question-list")):
            with self.assertRaisesRegex(RuntimeError, "genuine"):
                obs.BenchmarkObservabilityMiddleware(application)(self.request())
        application.assert_called_once()
        self.log.assert_not_called()

    def test_success_normalized_route_privacy_and_zero_sampling(self):
        with patch.object(obs.connections, "all") as all_connections:
            obs.BenchmarkObservabilityMiddleware(lambda request: HttpResponse(status=200))(self.request())
            all_connections.assert_not_called()
        record = self.record()
        self.assertEqual(record["route"], "quick-answer")
        self.assertEqual(record["operation"], "answer_save")
        self.assertEqual(record["status"], 200)
        self.assertFalse(record["sql_sampled"])
        self.assertEqual(record["sql_count"], 0)
        self.assertEqual(len(record["request_id"]), 32)
        self.assertGreaterEqual(record["elapsed_ms"], 0)
        for secret in ["918273", "776655", "987654", "SECRET", "PRIVATE", "selected_options"]:
            self.assertNotIn(secret, json.dumps(record))
        self.assertIsNone(obs.active_collector.get())

    def test_429_and_5xx_record_status(self):
        for status in [429, 503]:
            with self.subTest(status=status):
                self.log.reset_mock()
                obs.BenchmarkObservabilityMiddleware(lambda request: HttpResponse(status=status))(self.request())
                self.assertEqual(self.record()["status"], status)

    def test_genuine_application_exception_propagates_and_cleans_up(self):
        error = RuntimeError("PRIVATE_EXCEPTION")
        application = Mock(side_effect=error)
        with self.assertRaises(RuntimeError) as raised:
            obs.BenchmarkObservabilityMiddleware(application)(self.request())
        self.assertIs(raised.exception, error)
        application.assert_called_once()
        self.assertEqual(self.record()["status"], 500)
        self.assertNotIn("PRIVATE_EXCEPTION", self.log.call_args.args[0])
        self.assertIsNone(obs.active_collector.get())

    def test_logging_failure_cannot_change_response_or_application_exception(self):
        self.log.side_effect = RuntimeError("logger broken")
        response = HttpResponse(status=200)
        self.assertIs(obs.BenchmarkObservabilityMiddleware(lambda request: response)(self.request()), response)
        application = Mock(side_effect=ValueError("application"))
        with self.assertRaisesRegex(ValueError, "application"):
            obs.BenchmarkObservabilityMiddleware(application)(self.request())
        self.assertIsNone(obs.active_collector.get())

    def test_setup_failure_continues_once_without_record(self):
        with patch.object(obs, "Collector", side_effect=RuntimeError("instrumentation")):
            application = Mock(return_value=HttpResponse(status=200))
            self.assertEqual(obs.BenchmarkObservabilityMiddleware(application)(self.request()).status_code, 200)
            application.assert_called_once()
        self.log.assert_not_called()
        self.assertIsNone(obs.active_collector.get())

    def test_partial_sql_wrapper_setup_is_cleaned_up(self):
        exits = []
        @contextmanager
        def wrapper(callback):
            try:
                yield
            finally:
                exits.append(True)
        first = SimpleNamespace(execute_wrapper=wrapper)
        second = SimpleNamespace(execute_wrapper=Mock(side_effect=RuntimeError("wrapper")))
        with override_settings(BENCHMARK_SQL_SAMPLE_RATE=1), \
                patch.object(obs.connections, "all", return_value=[first, second]):
            application = Mock(return_value=HttpResponse())
            obs.BenchmarkObservabilityMiddleware(application)(self.request())
        self.assertEqual(exits, [True])
        application.assert_called_once()
        self.log.assert_not_called()
        self.assertIsNone(obs.active_collector.get())

    def test_sampling_decision_and_sql_exception_preserve_execution(self):
        collector = obs.Collector("quick-answer", "PUT", "answer_save", True)
        execute = Mock(side_effect=ValueError("DATABASE_PRIVATE"))
        with self.assertRaisesRegex(ValueError, "DATABASE_PRIVATE"):
            collector.sql(execute, "PRIVATE_SQL", ["PRIVATE_PARAMETER"], False, {})
        execute.assert_called_once()
        self.assertEqual(collector.record["sql_count"], 1)
        self.assertNotIn("PRIVATE", json.dumps(collector.record))
        with patch.object(obs.time, "perf_counter", side_effect=RuntimeError("clock")):
            execute = Mock(return_value="result")
            self.assertEqual(collector.sql(execute, "SQL", [], False, {}), "result")
            execute.assert_called_once()

    def test_unsampled_request_does_not_attach_wrapper(self):
        with override_settings(BENCHMARK_SQL_SAMPLE_RATE=0.25), \
                patch.object(obs.random, "random", return_value=0.9), \
                patch.object(obs.connections, "all") as all_connections:
            obs.BenchmarkObservabilityMiddleware(lambda request: HttpResponse())(self.request())
        all_connections.assert_not_called()
        self.assertFalse(self.record()["sql_sampled"])

    def test_service_timing_preserves_returns_exceptions_and_nested_calls(self):
        result = object()
        @obs.observe_service("attempt_finalization_ms")
        def finalize(fail=False):
            if fail:
                raise ValueError("application")
            return result
        @obs.observe_service("attempt_start_ms")
        def start():
            return finalize()
        self.assertIs(start(), result)
        self.assertIsNone(obs.active_collector.get())
        collector = obs.Collector("quick-start", "POST", "attempt_start", False)
        token = obs.active_collector.set(collector)
        try:
            self.assertIs(start(), result)
            with self.assertRaisesRegex(ValueError, "application"):
                finalize(True)
            self.assertEqual(set(collector.record["service_timings"]),
                             {"attempt_start_ms", "attempt_finalization_ms"})
            self.assertTrue(all(depth == 0 for depth in collector.depths.values()))
        finally:
            obs.active_collector.reset(token)

    def test_same_name_recursive_timing_is_not_double_counted(self):
        @obs.observe_service("attempt_start_ms")
        def recurse(depth):
            return recurse(depth-1) if depth else "done"
        collector = obs.Collector("quick-start", "POST", "attempt_start", False)
        token = obs.active_collector.set(collector)
        try:
            with patch.object(obs.time, "perf_counter", side_effect=[0, 0.1, 0.2, 0.5]):
                self.assertEqual(recurse(2), "done")
            self.assertEqual(collector.record["service_timings"], {"attempt_start_ms": 500.0})
        finally:
            obs.active_collector.reset(token)

    def test_service_instrumentation_failure_does_not_fail_application(self):
        @obs.observe_service("attempt_start_ms")
        def operation():
            return "unchanged"
        token = obs.active_collector.set(object())
        try:
            self.assertEqual(operation(), "unchanged")
        finally:
            obs.active_collector.reset(token)

    def test_environment_controls_are_safe_and_bounded(self):
        for raw, expected in [("", 0), ("bad", 0), ("nan", 0), ("inf", 0),
                              ("-1", 0), ("2", 1), ("0.25", 0.25)]:
            with self.subTest(raw=raw), patch.dict("os.environ", {"BENCHMARK_SQL_SAMPLE_RATE": raw,
                                                                  "BENCHMARK_OBSERVABILITY_ENABLED": "true"}):
                self.assertEqual(obs.environment_controls(), (True, expected))
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(obs.environment_controls(), (False, 0))
        with patch.dict("os.environ", {"BENCHMARK_OBSERVABILITY_ENABLED": "malformed"}, clear=True):
            self.assertEqual(obs.environment_controls(), (False, 0))

    def test_records_and_numeric_fields_are_bounded(self):
        self.assertEqual(obs.milliseconds(1e20), 86400000)
        self.assertEqual(obs.milliseconds(-1), 0)
        obs.BenchmarkObservabilityMiddleware(lambda request: HttpResponse())(self.request())
        record = self.record()
        self.assertEqual(set(record), {"event", "request_id", "route", "method", "operation", "status",
                                      "elapsed_ms", "sql_sampled", "sql_count", "sql_elapsed_ms",
                                      "service_timings"})
        self.assertLess(len(self.log.call_args.args[0]), 1024)

    def test_touched_python_sources_have_zero_literal_nuls(self):
        from pathlib import Path
        for relative in ["config/benchmark_observability.py", "config/test_benchmark_observability.py",
                         "config/settings/base.py", "attempts/services.py"]:
            self.assertNotIn(bytes([0]), (settings.BASE_DIR / relative).read_bytes())


@override_settings(DEBUG=False, BENCHMARK_OBSERVABILITY_ENABLED=True, BENCHMARK_SQL_SAMPLE_RATE=1)
class BenchmarkSQLTests(TestCase):
    def test_real_execute_wrapper_counts_aggregate_only_and_is_removed(self):
        before = list(connection.execute_wrappers)
        def application(request):
            with connection.cursor() as cursor:
                cursor.execute("SELECT %s", ["PRIVATE_SQL_PARAMETER"])
                self.assertEqual(cursor.fetchone()[0], "PRIVATE_SQL_PARAMETER")
            return HttpResponse(status=200)
        with patch.object(obs.logger, "info") as log:
            response = obs.BenchmarkObservabilityMiddleware(application)(
                RequestFactory().get("/api/v1/quick-exam/attempt/123/"))
        self.assertEqual(response.status_code, 200)
        record = json.loads(log.call_args.args[0])
        self.assertTrue(record["sql_sampled"])
        self.assertEqual(record["sql_count"], 1)
        self.assertGreaterEqual(record["sql_elapsed_ms"], 0)
        self.assertNotIn("PRIVATE_SQL_PARAMETER", log.call_args.args[0])
        self.assertNotIn("SELECT", log.call_args.args[0])
        self.assertEqual(connection.execute_wrappers, before)
        self.assertIsNone(obs.active_collector.get())

    def test_real_service_hooks_report_only_with_active_collector(self):
        from attempts.services import start_access_attempt, finalize_attempt
        with self.assertRaises(AttributeError):
            start_access_attempt(None)
        collector = obs.Collector("quick-start", "POST", "attempt_start", False)
        token = obs.active_collector.set(collector)
        try:
            with self.assertRaises(AttributeError):
                start_access_attempt(None)
            # Invalid reason fails before model access; the existing atomic
            # wrapper still runs inside this test's transaction.
            with self.assertRaisesRegex(ValueError, "Unsupported attempt completion"):
                finalize_attempt(None, reason="unsupported")
            self.assertEqual(set(collector.record["service_timings"]),
                             {"attempt_start_ms", "attempt_finalization_ms"})
        finally:
            obs.active_collector.reset(token)

    def test_sampled_application_exception_removes_real_sql_wrapper(self):
        before = list(connection.execute_wrappers)
        def application(request):
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
            raise RuntimeError("PRIVATE_APPLICATION_ERROR")
        with patch.object(obs.logger, "info") as log:
            with self.assertRaisesRegex(RuntimeError, "PRIVATE_APPLICATION_ERROR"):
                obs.BenchmarkObservabilityMiddleware(application)(
                    RequestFactory().get("/api/v1/quick-exam/attempt/123/"))
        record = json.loads(log.call_args.args[0])
        self.assertEqual(record["status"], 500)
        self.assertEqual(record["sql_count"], 1)
        self.assertEqual(connection.execute_wrappers, before)
        self.assertIsNone(obs.active_collector.get())
        self.assertNotIn("PRIVATE_APPLICATION_ERROR", log.call_args.args[0])
