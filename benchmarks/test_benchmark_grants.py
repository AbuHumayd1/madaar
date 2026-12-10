"""Offline authorization and fake HTTP transport only; never a live benchmark."""
import contextlib
import io
import json
import os
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import Mock, patch

if __package__:
    from . import benchmark_grants as grants
    from . import quick_exam_capacity as harness
    from .test_quick_exam_capacity import FakeResponse, FakeClient
else:
    import benchmark_grants as grants
    import quick_exam_capacity as harness
    from test_quick_exam_capacity import FakeResponse, FakeClient


KEY = "offline-unit-test-only-key-00000000000000000"


def fixture(count=50):
    now = int(time.time())
    policy = {"run": str(uuid.uuid4()), "audience": "https://capacity-staging.example.test",
              "deployment": {name: str(uuid.uuid4()) for name in ("project", "environment", "service")},
              "database": {"host": "staging-db.internal", "name": "capacity"}, "fixture": grants.FIXTURE,
              "exam_code": f"CAPACITY-V1-{count:03d}-R0001",
              "candidates": [f"CAP{i:04d}" for i in range(1, count + 1)], "iat": now - 1, "exp": now + 1800}
    rows = [{"candidate_label": f"fixture-{index}", "exam_code": policy["exam_code"],
             "candidate_id": candidate, "pin": "PRIVATE-PIN"} for index, candidate in enumerate(policy["candidates"])]
    tokens = [grants.issue_grant(policy, slot, KEY) for slot in range(1, count + 1)]
    return policy, rows, tokens


class BenchmarkGrantHarnessTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.policy, self.rows, self.tokens = fixture()
        self.target = self.policy["audience"] + "/api/v1"
        self.manifest = self.root / "manifest.json"
        self.manifest.write_text(json.dumps(self.rows), encoding="utf-8")
        self.bundle = self.root / "authorization.json"
        self.bundle.write_text(json.dumps({"policy": self.policy, "grants": self.tokens}), encoding="utf-8")

    def test_50_and_100_slots_are_bounded_stable_and_unique(self):
        for count in (50, 100):
            policy, rows, tokens = fixture(count)
            self.assertEqual(len(set(tokens)), count)
            for slot, token in enumerate(tokens, 1):
                self.assertEqual(grants.validate_grant(token, policy, KEY)["slot"], slot)
        for count in (1, 51, 101):
            with self.assertRaises(ValueError):
                fixture(count)

    def test_loader_checks_target_expiry_candidate_order_and_exact_bundle(self):
        credentials = harness.parse_manifest(self.rows)
        self.assertEqual(grants.load_authorization(self.bundle, self.target, credentials), self.tokens)
        for target, rows in (("https://other.example.test/api/v1", credentials),
                             (self.target, credentials[::-1]), (self.target, credentials[:-1])):
            with self.assertRaises(ValueError):
                grants.load_authorization(self.bundle, target, rows)
        with patch.object(grants.time, "time", return_value=self.policy["exp"]):
            with self.assertRaises(ValueError):
                grants.load_authorization(self.bundle, self.target, credentials)

    def test_grants_sent_only_to_required_routes_and_cookies_remain_isolated(self):
        one = harness.Client(self.target, harness.Metrics())
        two = harness.Client(self.target, harness.Metrics())
        one.benchmark_grant, two.benchmark_grant = self.tokens[:2]
        self.assertIsNot(one.cookies, two.cookies)
        one.opener = Mock(open=Mock(side_effect=[FakeResponse({"csrfToken": "PRIVATE-CSRF"}),
            FakeResponse({"verified": True}), FakeResponse({"csrfToken": "PRIVATE-CSRF"}),
            FakeResponse({}), FakeResponse({})]))
        one.bootstrap("VERIFY")
        one.request("quick_verify", "quick-exam/verify/", method="POST", body=self.rows[0])
        one.bootstrap("START")
        one.request("logout", "quick-exam/logout/", method="POST", body={})
        one.request("quick_session", "quick-exam/session/")
        for call in one.opener.open.call_args_list[:4]:
            self.assertEqual(dict((k.lower(), v) for k, v in call.args[0].header_items())[grants.HEADER.lower()], self.tokens[0])
            self.assertFalse(any(k.lower() in {"x-forwarded-for", "x-real-ip", "cf-connecting-ip"}
                                 for k, v in call.args[0].header_items()))
        self.assertNotIn(grants.HEADER.lower(), {k.lower() for k, v in one.opener.open.call_args_list[-1].args[0].header_items()})

    def test_cli_dry_run_no_http_and_no_authorization_disclosure(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr), patch.object(harness.Client, "request") as http:
            self.assertEqual(harness.main(["--target", self.target, "--manifest", str(self.manifest),
                "--cohort-size", "50", "--acknowledge-isolated-staging", "--benchmark-authorization", str(self.bundle)]), 0)
        http.assert_not_called()
        output = stdout.getvalue() + stderr.getvalue()
        for sensitive in [KEY, "PRIVATE-PIN", *self.tokens]:
            self.assertNotIn(sensitive, output)
        self.assertEqual(json.loads(stdout.getvalue())["result"], "NOT RUN")

    def test_cli_authorization_requires_acknowledgement_and_no_shared_ip_flags(self):
        base = ["--target", self.target, "--manifest", str(self.manifest), "--benchmark-authorization", str(self.bundle)]
        for extra in ([], ["--acknowledge-isolated-staging", "--confirmed-shared-ip-verify-limit", "10"],
                      ["--acknowledge-isolated-staging", "--confirmed-shared-ip-csrf-hourly-limit", "120"]):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                harness.main(base + extra)
        for host in harness.PRODUCTION_HOSTS:
            with self.assertRaises(ValueError):
                harness.validate_target(f"https://{host}/api/v1", True)

    def test_fake_run_keeps_slot_assignment_and_reports_no_grants(self):
        class AuthorizedFake(FakeClient):
            def request(inner, *args, **kwargs):
                self.assertEqual(inner.benchmark_grant, self.tokens[inner.candidate_index])
                # Stop safely at verification; no live HTTP or candidate journey.
                inner.metrics.add(harness.Sample("quick_verify", "VERIFY", 403, 1, "UNEXPECTED_FAILURE", 0))
                return harness.Reply(403, None, "UNEXPECTED_FAILURE")
        report = harness.run_benchmark(self.target, harness.parse_manifest(self.rows), harness.Profile.create("development"),
            admission_interval=0, client_factory=AuthorizedFake, authorization_grants=self.tokens)
        output = harness.format_report(report)
        for sensitive in [KEY, *self.tokens]:
            self.assertNotIn(sensitive, output)

    def test_offline_issuer_writes_private_files_without_printing_secrets(self):
        policy_output, authorization_output = self.root / "policy.json", self.root / "issued.json"
        args = ["--manifest", str(self.manifest), "--audience", self.policy["audience"],
                "--database-host", self.policy["database"]["host"], "--database-name", self.policy["database"]["name"],
                "--policy-output", str(policy_output), "--authorization-output", str(authorization_output)]
        for name, value in self.policy["deployment"].items():
            args.extend(["--" + name, value])
        output = io.StringIO()
        with patch.dict(os.environ, {"MADAAR_BENCHMARK_SIGNING_KEY": KEY}), contextlib.redirect_stdout(output):
            self.assertEqual(grants.main(args), 0)
        self.assertEqual(output.getvalue(), "")
        bundle = json.loads(authorization_output.read_text(encoding="utf-8"))
        self.assertEqual(json.loads(policy_output.read_text(encoding="utf-8")), bundle["policy"])
        self.assertNotIn(KEY, authorization_output.read_text(encoding="utf-8"))
        self.assertEqual(grants.validate_grant(bundle["grants"][0], bundle["policy"], KEY)["slot"], 1)
        with patch.dict(os.environ, {"MADAAR_BENCHMARK_SIGNING_KEY": KEY}), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            grants.main(args)  # Never overwrite an existing grant file.


if __name__ == "__main__":
    unittest.main()
