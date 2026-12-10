"""Locust integration glue tested with event/client doubles; no load engine runs."""
import contextlib
import importlib.util
import io
import json
import sys
import subprocess
import unittest
import tomllib
from collections import Counter
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

from benchmarks.locust.scenario import Config, Rejected


class Hook:
    def add_listener(self, listener):
        return listener


class Local:
    def quit(self):
        self.quit_called = True


def module():
    locust, runners, gevent = ModuleType("locust"), ModuleType("locust.runners"), ModuleType("gevent")
    locust.HttpUser, locust.task = object, lambda f: f
    locust.events = SimpleNamespace(init_command_line_parser=Hook(), test_start=Hook(), quitting=Hook())
    runners.LocalRunner = Local
    with patch.dict(sys.modules, {"locust": locust, "locust.runners": runners, "gevent": gevent}):
        spec = importlib.util.spec_from_file_location("madaar_locust_glue_test", Path(__file__).with_name("locustfile.py"))
        result = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(result)
    return result


def entry(name="status_poll", p95=100, p99=200, requests=10, failures=0):
    return SimpleNamespace(name=name, num_requests=requests, num_failures=failures,
        total_rps=1.5, max_response_time=250, get_response_time_percentile=lambda p:
        p95 if p == 0.95 else p99 if p == 0.99 else 50)


class GlueTests(unittest.TestCase):
    def setUp(self):
        self.glue = module()

    def test_transport_labels_csrf_timeout_no_redirect_and_fixed_errors(self):
        user = self.glue.Candidate()
        user.environment = SimpleNamespace(madaar_fixture=SimpleNamespace(config=Config(), counts=Counter()))
        for status, data in ((200, {"okay": True}), (500, {"PRIVATE-PIN": "PRIVATE-GRANT"}), (0, {}), (302, {})):
            response = Mock(status_code=status)
            response.json.return_value = data
            manager = Mock()
            manager.__enter__ = Mock(return_value=response)
            manager.__exit__ = Mock(return_value=False)
            user.client = Mock()
            user.client.request.return_value = manager
            if status == 200:
                self.assertEqual(user.safe_request("answer_save", "/path/", "PUT", {}, {}, lambda d: True), data)
            else:
                with self.assertRaises(Rejected) as error:
                    user.safe_request("answer_save", "/path/", "PUT", {}, {}, lambda d: True)
                self.assertNotIn("PRIVATE", str(error.exception))
                self.assertNotIn("PRIVATE", str(response.failure.call_args))
            kwargs = user.client.request.call_args.kwargs
            self.assertEqual(kwargs["name"], "answer_save")
            self.assertEqual(kwargs["timeout"], 15)
            self.assertFalse(kwargs["allow_redirects"])
            self.assertTrue(kwargs["catch_response"])

    def test_summary_uses_tail_latency_and_requires_all_candidates(self):
        for completed, p95, expected in ((50, 100, "PERFORMANCE_MET"), (49, 100, "PERFORMANCE_NOT_MET"),
                                         (50, 1001, "PERFORMANCE_NOT_MET")):
            env = SimpleNamespace(madaar_fixture=SimpleNamespace(config=Config(), counts=Counter(
                candidates_completed=completed, grading_completed=completed)), stats=SimpleNamespace(
                total=entry(), entries={1: entry(p95=p95)}), process_exit_code=0)
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.glue.summarize(env)
            report = json.loads(output.getvalue())
            self.assertEqual(report["result"], expected)
            self.assertEqual(report["correctness"], "SERVER_RECONCILIATION_REQUIRED")
            self.assertEqual(env.process_exit_code, int(expected == "PERFORMANCE_NOT_MET"))
            self.assertIn("p99_ms", report["total"])

    def test_cold_bootstrap_budget_and_interactive_budgets_are_independent(self):
        for name,p95,p99,failed in (("csrf_bootstrap",2500,3500,False),
                ("csrf_bootstrap",2501,3500,True),("csrf_bootstrap",2500,3501,True),
                ("csrf_bootstrap",2000,2100,False),
                ("answer_save",1000,2000,False),("answer_save",1001,2000,True),
                ("navigation",1000,2001,True),("submit",2000,9000,False),("submit",2001,1000,True)):
            with self.subTest(name=name,p95=p95,p99=p99):
                stats = entry(name=name,p95=p95,p99=p99)
                env = SimpleNamespace(madaar_fixture=SimpleNamespace(config=Config(users=100),
                    counts=Counter(candidates_completed=100,grading_completed=100)),
                    stats=SimpleNamespace(total=entry(),entries={1:stats}),process_exit_code=0)
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    self.glue.summarize(env)
                report = json.loads(output.getvalue())
                self.assertEqual(env.process_exit_code,int(failed))
                self.assertEqual(bool(report["latency_violations"]),failed)
                self.assertEqual(report["slo_policy"],"cold-bootstrap-v1")
        for name in ("quick_verify","quick_session","exam_start","question_retrieve","answer_save",
                     "navigation","mark_review","status_poll","integrity_event","result_poll"):
            self.assertEqual(self.glue.latency_limits(name),(1000,2000))

    def test_initializer_rejects_distributed_and_invalid_material_without_values(self):
        for runner in (SimpleNamespace(quit=Mock()), Local()):
            env = SimpleNamespace(runner=runner, parsed_options=SimpleNamespace(headless=True,
                num_users=50, spawn_rate=5, run_time="10m", exam_mode="normal", exam_seconds=300,
                request_timeout=15, spike_at=360, spike_window=5, acknowledge_isolated_staging=True),
                host="PRIVATE-PIN")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.glue.initialize(env)
            self.assertEqual(env.process_exit_code, 2)
            self.assertNotIn("PRIVATE", output.getvalue())

    def test_initializer_parses_locust_duration_and_constructs_one_pool(self):
        env = SimpleNamespace(runner=Local(), parsed_options=SimpleNamespace(headless=True,
            num_users=50, spawn_rate=5, run_time="10m", exam_mode="normal", exam_seconds=300,
            request_timeout=15, spike_at=360, spike_window=5, acknowledge_isolated_staging=True),
            host=Config().host)
        with patch.object(self.glue, "Fixture") as factory:
            self.glue.initialize(env)
        factory.runtime.assert_called_once()
        self.assertEqual(factory.runtime.call_args.args[0].duration, 600)
        self.assertIs(env.madaar_fixture, factory.runtime.return_value)

    def test_image_and_config_are_standby_only_and_never_restart(self):
        root = Path(__file__).parent
        config = tomllib.loads((root / "railway.toml").read_text())
        self.assertEqual(config["deploy"]["restartPolicyType"], "NEVER")
        self.assertEqual(config["deploy"]["numReplicas"], 1)
        self.assertEqual(config["deploy"]["startCommand"], "python -m locust --help")
        dockerfile = (root / "Dockerfile").read_text()
        self.assertNotIn("COPY .", dockerfile)
        self.assertIn("USER 10001", dockerfile)

    def test_real_locust_import_and_user_listing_without_http_when_installed(self):
        if importlib.util.find_spec("locust") is None:
            self.skipTest("Optional load-tool dependency is not installed.")
        version = subprocess.run([sys.executable, "-m", "locust", "--version"],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(version.returncode, 0, "Locust version check failed.")
        from importlib.metadata import version as installed_version
        print("Native Locust version: " + installed_version("locust"))
        result = subprocess.run([sys.executable, "-m", "locust", "-f",
            str(Path(__file__).with_name("locustfile.py")), "--list"],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, "Locust offline import/list check failed.")
        self.assertIn("Candidate", result.stdout)
        print("Native Locust listing: Candidate; no users started.")


if __name__ == "__main__":
    unittest.main()
