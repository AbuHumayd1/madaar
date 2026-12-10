"""Runner tests use temporary synthetic inputs and mocked execution, never Railway/HTTP."""
import base64
import contextlib
import gzip
import io
import json
import os
import stat
import tempfile
import tomllib
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from . import benchmark_grants as grants
from . import railway_runner as runner
from .test_benchmark_grants import KEY, fixture


def materials(count=50):
    policy, rows, _ = fixture(count)
    policy["audience"] = runner.TARGET.removesuffix("/api/v1")
    tokens = [grants.issue_grant(policy, slot, KEY) for slot in range(1, count + 1)]
    manifest = json.dumps(rows, separators=(",", ":")).encode()
    authorization = json.dumps({"policy": policy, "grants": tokens}, separators=(",", ":")).encode()
    return policy, rows, tokens, manifest, authorization


class RailwayRunnerTests(unittest.TestCase):
    def setUp(self):
        self.policy, self.rows, self.tokens, self.manifest, self.authorization = materials()
        service = str(uuid.uuid4())
        self.env = {"RAILWAY_ENVIRONMENT_NAME": "staging", "RAILWAY_SERVICE_NAME": "capacity-runner",
            "RAILWAY_PROJECT_ID": self.policy["deployment"]["project"],
            "RAILWAY_ENVIRONMENT_ID": self.policy["deployment"]["environment"],
            "RAILWAY_SERVICE_ID": service, "CAPACITY_RUNNER_EXPECTED_SERVICE_ID": service,
            "CAPACITY_RUNNER_ACKNOWLEDGE_STAGING": "1",
            runner.MANIFEST_ENV: runner.encode_material(self.manifest, runner.MANIFEST_LIMIT),
            runner.AUTHORIZATION_ENV: runner.encode_material(self.authorization, runner.AUTHORIZATION_LIMIT)}

    def invoke(self, env=None):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = runner.run(dict(self.env if env is None else env))
        output = stdout.getvalue() + stderr.getvalue()
        for secret in [KEY, "PRIVATE-PIN", self.env[runner.MANIFEST_ENV], self.env[runner.AUTHORIZATION_ENV], *self.tokens]:
            self.assertNotIn(secret, output)
        return code, output

    def test_defaults_validate_only_without_http_or_execution(self):
        with patch.object(runner.harness, "run_benchmark") as run, patch.object(runner.harness.Client, "request") as http:
            code, output = self.invoke()
        run.assert_not_called()
        http.assert_not_called()
        self.assertEqual(code, 0)
        report = json.loads(output)
        self.assertEqual((report["result"], report["cohort_size"], report["profile"]), ("NOT RUN", 50, "DEVELOPMENT PROFILE"))

    def test_explicit_execution_delegates_to_original_harness_with_02_admission(self):
        report = {"result": "FAIL", "candidate_results": [{"slot": 27, "final_state": "FAILED"}], "timeouts": 1}
        with patch.object(runner.harness, "run_benchmark", return_value=report) as run:
            code, output = self.invoke({**self.env, "CAPACITY_RUNNER_EXECUTE": "1"})
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(output), report)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.args[0], runner.TARGET)
        self.assertEqual(len(run.call_args.args[1]), 50)
        self.assertEqual(run.call_args.args[2].name, "development")
        self.assertEqual(run.call_args.args[4], 0.2)
        self.assertEqual(run.call_args.kwargs["authorization_grants"], self.tokens)

    def test_temp_files_owner_only_and_removed_and_secret_environment_consumed(self):
        observed = []
        def inspect(arguments):
            for option, content in (("--manifest", self.manifest), ("--benchmark-authorization", self.authorization)):
                path = Path(arguments[arguments.index(option) + 1])
                self.assertEqual(path.read_bytes(), content)
                if os.name == "posix":
                    self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                    self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
                    self.assertEqual(path.parent.parent, Path("/tmp"))
                observed.append(path)
            self.assertNotIn("--execute-benchmark-with-synthetic-candidates", arguments)
            self.assertNotIn("--confirmed-shared-ip-verify-limit", arguments)
            return 0
        env = dict(self.env)
        with patch.object(runner.harness, "main", side_effect=inspect):
            self.assertEqual(runner.run(env), 0)
        self.assertNotIn(runner.MANIFEST_ENV, env)
        self.assertNotIn(runner.AUTHORIZATION_ENV, env)
        self.assertTrue(observed)
        self.assertTrue(all(not path.exists() and not path.parent.exists() for path in observed))

    def test_temp_files_cleaned_and_failure_redacted_on_harness_exception(self):
        paths = []
        def fail(arguments):
            paths.append(Path(arguments[arguments.index("--manifest") + 1]))
            raise RuntimeError("PRIVATE-PIN " + self.tokens[0])
        with patch.object(runner.harness, "main", side_effect=fail):
            code, output = self.invoke()
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(output)["runner_error"], "harness_rejected")
        self.assertFalse(paths[0].exists())

    def test_harness_exit_codes_are_preserved_without_retries(self):
        for result in (0, 1, 2):
            with self.subTest(result=result), patch.object(runner.harness, "main", return_value=result) as main:
                self.assertEqual(self.invoke()[0], result)
                main.assert_called_once()

    def test_production_private_and_alternate_targets_rejected_before_harness(self):
        for target in ("http://school-assessment-platform.railway.internal:8000/api/v1",
                       runner.TARGET.replace("https:", "http:"), "https://madaar.pages.dev/api/v1",
                       "https://madaar-production.example.invalid/api/v1", "PRIVATE-PIN"):
            with self.subTest(target=target), patch.object(runner.harness, "main") as main:
                code, output = self.invoke({**self.env, "CAPACITY_TARGET": target, "CAPACITY_RUNNER_EXECUTE": "1"})
                self.assertEqual(code, 2)
                main.assert_not_called()

    def test_deployment_requires_positive_sibling_service_and_staging_binding(self):
        changes = [{field: ""} for field in ("RAILWAY_PROJECT_ID", "RAILWAY_ENVIRONMENT_ID",
            "RAILWAY_SERVICE_ID", "CAPACITY_RUNNER_EXPECTED_SERVICE_ID", "CAPACITY_RUNNER_ACKNOWLEDGE_STAGING")]
        changes += [{"RAILWAY_ENVIRONMENT_NAME": "production"}, {"RAILWAY_SERVICE_NAME": "school-assessment-platform"},
                    {"RAILWAY_SERVICE_NAME": "celery"}, {"RAILWAY_ENVIRONMENT_ID": str(uuid.uuid4())},
                    {"RAILWAY_PROJECT_ID": str(uuid.uuid4())},
                    {"RAILWAY_SERVICE_ID": self.policy["deployment"]["service"],
                     "CAPACITY_RUNNER_EXPECTED_SERVICE_ID": self.policy["deployment"]["service"]}]
        for change in changes:
            with self.subTest(fields=list(change)), patch.object(runner.harness, "main") as main:
                self.assertEqual(self.invoke({**self.env, **change})[0], 2)
                main.assert_not_called()

    def test_invalid_knobs_cannot_reach_argparse_or_echo_values(self):
        for name, value in (("CAPACITY_PROFILE", "PRIVATE-PIN"), ("CAPACITY_COHORT_SIZE", "10"),
                            ("CAPACITY_RUNNER_EXECUTE", "yes"), ("CAPACITY_ADMISSION_INTERVAL", "nan"),
                            ("CAPACITY_ADMISSION_INTERVAL", "121"), ("CAPACITY_TIMEOUT", "0")):
            with self.subTest(name=name), patch.object(runner.harness, "main") as main:
                self.assertEqual(self.invoke({**self.env, name: value})[0], 2)
                main.assert_not_called()

    def test_missing_malformed_oversized_and_decompression_bomb_material_rejected(self):
        bomb = base64.b64encode(gzip.compress(b"x" * (runner.MANIFEST_LIMIT + 1))).decode()
        values = (None, "", "PRIVATE-PIN", "x" * (runner.MAX_ENCODED_BYTES + 1), bomb)
        for value in values:
            with self.subTest(length=len(value) if value else 0), patch.object(runner.harness, "main") as main:
                self.assertEqual(self.invoke({**self.env, runner.MANIFEST_ENV: value})[0], 2)
                main.assert_not_called()

    def test_cli_stdin_trailing_newlines_do_not_change_material(self):
        for name in (runner.MANIFEST_ENV, runner.AUTHORIZATION_ENV):
            self.assertEqual(self.invoke({**self.env, name: self.env[name] + "\r\n"})[0], 0)

    def test_time_boundary_diagnostics_match_in_both_modes_without_http(self):
        for execute in ("0", "1"):
            for now, reason in ((self.policy["exp"], "authorization_expired"),
                                (self.policy["iat"] - 1, "authorization_not_yet_valid")):
                with self.subTest(execute=execute, reason=reason), patch(
                        "benchmarks.benchmark_grants.time.time", return_value=now), patch.object(
                        runner.harness, "main") as main:
                    code, output = self.invoke({**self.env, "CAPACITY_RUNNER_EXECUTE": execute})
                self.assertEqual(code, 2)
                self.assertEqual(json.loads(output), {"result": "NOT RUN",
                    "runner_error": "runtime_material_rejected", "reason": reason})
                main.assert_not_called()

    def test_fixed_material_reasons_never_echo_invalid_input(self):
        cases = [(None, "material_missing"), ("PRIVATE-PIN", "material_invalid_base64"),
                 (base64.b64encode(b"PRIVATE-PIN").decode(), "material_invalid_gzip"),
                 ("x" * (runner.MAX_ENCODED_BYTES + 1), "material_encoded_oversized")]
        for value, reason in cases:
            with self.subTest(reason=reason):
                code, output = self.invoke({**self.env, runner.MANIFEST_ENV: value})
                self.assertEqual(code, 2)
                self.assertEqual(json.loads(output)["reason"], reason)

    def test_policy_shape_and_lifetime_are_not_misreported_as_expiry(self):
        invalid_lifetime = {**self.policy, "exp": self.policy["iat"] + grants.MAX_LIFETIME + 1}
        for raw, reason in ((b"PRIVATE-PIN", "authorization_invalid_json"),
                            (b"[]", "authorization_missing_policy"),
                            (b'{"policy":null}', "authorization_invalid_policy"),
                            (json.dumps({"policy": invalid_lifetime}).encode(), "authorization_invalid_policy")):
            with self.subTest(reason=reason):
                code, output = self.invoke({**self.env, runner.AUTHORIZATION_ENV:
                    runner.encode_material(raw, runner.AUTHORIZATION_LIMIT)})
                self.assertEqual(code, 2)
                self.assertEqual(json.loads(output)["reason"], reason)

    def test_valid_boundary_still_delegates_and_server_key_is_not_runner_input(self):
        with patch("benchmarks.benchmark_grants.time.time", return_value=self.policy["exp"] - 1), patch.object(
                runner.harness, "main", return_value=0) as main:
            self.assertEqual(self.invoke()[0], 0)
            main.assert_called_once()
        bundle = json.loads(self.authorization)
        bundle["grants"][0] = bundle["grants"][0].rsplit(".", 1)[0] + "." + "0" * 64
        # Offline preflight validates payload binding, not HMAC authenticity.
        # Django remains responsible for verifying the dedicated signing key.
        altered = runner.encode_material(json.dumps(bundle).encode(), runner.AUTHORIZATION_LIMIT)
        self.assertEqual(self.invoke({**self.env, runner.AUTHORIZATION_ENV: altered})[0], 0)

    def test_mismatched_cohort_invalid_bundle_and_expired_grants_never_execute(self):
        with patch.object(runner.harness, "main") as main:
            self.assertEqual(self.invoke({**self.env, "CAPACITY_COHORT_SIZE": "100"})[0], 2)
            invalid = runner.encode_material(b'{"policy":{}}', runner.AUTHORIZATION_LIMIT)
            self.assertEqual(self.invoke({**self.env, runner.AUTHORIZATION_ENV: invalid})[0], 2)
            with patch("benchmarks.benchmark_grants.time.time", return_value=self.policy["exp"]):
                self.assertEqual(self.invoke()[0], 2)
            main.assert_not_called()

    def test_pack_fifty_and_hundred_bounds_roundtrip_and_no_secret_stdout(self):
        for count in (50, 100):
            policy, rows, tokens, manifest, authorization = materials(count)
            with tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                (root / "manifest.json").write_bytes(manifest)
                (root / "grants.json").write_bytes(authorization)
                output = io.StringIO()
                with contextlib.redirect_stdout(output), patch.object(runner.harness, "run_benchmark") as run:
                    result = runner.main(["pack", "--manifest", str(root / "manifest.json"),
                        "--authorization", str(root / "grants.json"), "--output-directory", str(root / "packed")])
                run.assert_not_called()
                self.assertEqual(result, 0)
                sizes = json.loads(output.getvalue())
                self.assertTrue(all(0 < size <= runner.MAX_ENCODED_BYTES for size in sizes.values()))
                for filename, raw, limit in (("manifest.env-value", manifest, runner.MANIFEST_LIMIT),
                                           ("authorization.env-value", authorization, runner.AUTHORIZATION_LIMIT)):
                    path = root / "packed" / filename
                    self.assertEqual(runner.decode_material(path.read_text(), limit), raw)
                    if os.name == "posix":
                        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                for secret in [KEY, "PRIVATE-PIN", *tokens]:
                    self.assertNotIn(secret, output.getvalue())
                # Existing files are never overwritten.
                with self.assertRaises(FileExistsError):
                    runner.pack(root / "manifest.json", root / "grants.json", root / "packed")

    def test_deployment_recipe_copies_only_code_and_never_restarts(self):
        root = Path(__file__).parent / "capacity_runner"
        dockerfile = (root / "Dockerfile").read_text()
        config = tomllib.loads((root / "railway.toml").read_text())
        self.assertIn("USER 10001", dockerfile)
        self.assertIn("COPY quick_exam_capacity.py benchmark_grants.py railway_runner.py", dockerfile)
        self.assertNotIn("COPY .", dockerfile)
        self.assertNotIn("MADAAR_BENCHMARK_SIGNING_KEY", dockerfile)
        self.assertEqual(config["deploy"]["restartPolicyType"], "NEVER")
        self.assertEqual(config["deploy"]["numReplicas"], 1)
        self.assertEqual(config["deploy"]["overlapSeconds"], 0)


if __name__ == "__main__":
    unittest.main()
