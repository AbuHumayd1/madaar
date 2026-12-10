"""Metadata-only diagnostics and bounded SSH construction; no Railway/DB writes."""
import ast
import contextlib
import io
import json
import logging
import os
import random
import shlex
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from benchmarks.locust import diagnose_r0003 as diagnostic
from benchmarks.locust import prepare_r0003 as prep
from benchmarks.test_railway_runner import materials


class DiagnosticTests(unittest.TestCase):
    def test_compressed_ssh_commands_fit_windows_batch_limit(self):
        for script in (prep.REMOTE_PREPARE, prep.REMOTE_CHECK, diagnostic.REMOTE_DIAGNOSTIC):
            command = prep.ssh_command("railway.cmd", script)
            self.assertLess(len(prep.subprocess.list2cmdline(command)) + 512, 8191)
            self.assertEqual(command[1:2], ["ssh"])
            self.assertTrue(all(selector in command for selector in prep.SCOPE))
            remote = command[2:]
            self.assertEqual(remote[:3], ["python", "-B", "-c"])
        output = io.StringIO()
        remote = prep.ssh_command("railway.cmd", 'print("roundtrip")')[2:]
        with contextlib.redirect_stdout(output), patch.object(sys, "argv", ["python", remote[4]]):
            exec(remote[3], {})
        self.assertEqual(output.getvalue(), "roundtrip\n")

    @unittest.skipUnless(os.name == "nt", "Windows batch shim roundtrip")
    def test_native_windows_batch_preserves_remote_command(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            echo = path / "argv_echo.py"
            echo.write_text("import sys,json; print(json.dumps(sys.argv[1:]))")
            shim = path / "cli.cmd"
            shim.write_text('@echo off\n@"' + sys.executable + '" "' + str(echo) + '" %*\n')
            command = prep.ssh_command(str(shim), diagnostic.REMOTE_DIAGNOSTIC)
            result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, "Offline Windows CLI argument roundtrip failed.")
        self.assertEqual(json.loads(result.stdout), command[1:])

    def test_oversized_batch_command_is_rejected_before_execution(self):
        script = 'print("' + random.Random(1).randbytes(12000).hex() + '")'
        with self.assertRaises(prep.PreparationError) as error:
            prep.ssh_command("railway.cmd", script)
        self.assertEqual(str(error.exception), "ssh_command_too_long_not_executed")

    def test_only_allowlisted_remote_failure_categories_survive(self):
        for stderr, expected in (("MADAAR_FAILURE:fixture_creation_failed\n", "fixture_creation_failed"),
                                 ("MADAAR_FAILURE:PRIVATE-PIN\n", "railway_command_failed_state_unknown")):
            with patch.object(prep.subprocess, "run", return_value=SimpleNamespace(returncode=2,
                    stdout="PRIVATE-GRANT", stderr=stderr)), self.assertRaises(prep.PreparationError) as error:
                prep.checked(["railway.cmd"])
            self.assertEqual(str(error.exception), expected)

    def test_local_inspection_outputs_metadata_not_manifest_contents(self):
        policy, rows, tokens, manifest, authorization = materials()
        for row in rows:
            row["exam_code"] = prep.CODE
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            private = root / "benchmarks/.capacity/locust50-r0003-offline"
            private.mkdir(parents=True)
            (private / "manifest.json").write_text(json.dumps(rows))
            report = diagnostic.local_metadata(root)
        self.assertEqual(report["preparation_directories"], 1)
        self.assertTrue(report["r0003_manifests"][0]["matches_r0003"])
        self.assertEqual(report["r0003_manifests"][0]["row_count"], 50)
        self.assertNotIn("PRIVATE-PIN", json.dumps(report))

    def test_access_denied_is_unknown_not_absence(self):
        with patch.object(diagnostic.os, "scandir", side_effect=PermissionError):
            report = diagnostic.local_metadata(Path("."))
        self.assertEqual(report["inspection"], "access_denied_or_unavailable")

    def test_read_only_script_has_no_mutating_calls_and_denies_production(self):
        tree = ast.parse(diagnostic.REMOTE_DIAGNOSTIC)
        banned = {"call_command", "save", "create", "update", "delete", "mkdir", "unlink", "issue", "prepare"}
        calls = {n.func.attr if isinstance(n.func, ast.Attribute) else n.func.id
                 for n in ast.walk(tree) if isinstance(n, ast.Call)
                 and isinstance(n.func, (ast.Attribute, ast.Name))}
        self.assertFalse(calls & banned)
        self.assertIn("SET TRANSACTION READ ONLY", diagnostic.REMOTE_DIAGNOSTIC)
        output = io.StringIO()
        disabled = logging.root.manager.disable
        try:
            with patch.dict(os.environ, {"RAILWAY_ENVIRONMENT_NAME": "production"}, clear=True), \
                    contextlib.redirect_stdout(output):
                exec(compile(tree, "diagnostic", "exec"), {})
        finally:
            logging.disable(disabled)
        self.assertIn('"inspection_failed": "deployment_guard"', output.getvalue())
        self.assertNotIn("MADAAR_PRIVATE:", output.getvalue())

    def test_inference_stops_for_used_fixture_and_never_recommends_reset(self):
        local = {"r0003_manifests": []}
        self.assertEqual(diagnostic.infer({"r0003_exists": True, "pristine": False}, local),
                         "existing_r0003_not_pristine_stop")
        self.assertEqual(diagnostic.infer({"r0003_exists": None}, local),
                         "remote_state_unknown_no_recovery_authorized")
        remote = {"r0003_exists": True, "pristine": True, "remote_manifest_exists": True,
                  "remote_manifest_matches_credentials": True}
        self.assertEqual(diagnostic.infer(remote, local),
                         "existing_r0003_recoverable_by_existing_manifest_transfer_only")

    def test_direct_payload_contains_only_source_and_nonsecret_fingerprints(self):
        import base64
        import zlib
        policy, rows, tokens, manifest, authorization = materials()
        for row in rows:
            row["exam_code"] = prep.CODE
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            private = root / "benchmarks/.capacity"
            private.mkdir(parents=True)
            (private / "quick_exam_50_r0003.json").write_text(json.dumps(rows))
            encoded = diagnostic.direct_payload(root)
        source = zlib.decompress(base64.b64decode(encoded)).decode()
        self.assertNotIn("PRIVATE-PIN", source)
        self.assertIn("LOCAL_PUBLIC_DIGEST", source)
        self.assertIn('os.environ.get("RAILWAY_SERVICE_NAME") == "school-assessment-platform"', source)
        compile(source, "read_only_diagnostic", "exec")

    def test_cli_failures_preserve_safe_distinctions_not_raw_output(self):
        cases = (("No registered SSH keys found PRIVATE-PIN", 1, "ssh_key_not_registered"),
                 ("Host key verification failed PRIVATE-GRANT", 255, "ssh_host_key_verification_failed"),
                 ("Unable to get home directory", 1, "railway_home_directory_unavailable"),
                 ("", 0, "ssh_returned_no_diagnostic_marker"))
        for text, code, reason in cases:
            report = diagnostic.parse_direct_output(text, code)
            self.assertEqual(report["reason"], reason)
            self.assertIsNone(report["r0003_exists"])
            self.assertNotIn("PRIVATE", json.dumps(report))

    def test_remote_error_phase_is_preserved_instead_of_generic_unavailable(self):
        text = 'MADAAR_DIAGNOSTIC:{"r0003_exists":null,"inspection_failed":"django_startup","error_category":"ModuleNotFoundError"}'
        report = diagnostic.parse_direct_output(text, 0)
        self.assertEqual(report["reason"], "django_startup:ModuleNotFoundError")

    def test_common_captured_cli_errors_are_sanitized_without_new_commands(self):
        cases = (
            ("Authentication failed", "railway_api_authentication_required"),
            ("Invalid API token", "railway_api_authentication_required"),
            ("Please log in first", "railway_api_authentication_required"),
            ("Project not found", "railway_target_resolution_failed"),
            ("Environment staging does not exist", "railway_target_resolution_failed"),
            ("Could not find service", "railway_target_resolution_failed"),
            ("No linked project found", "railway_target_resolution_failed"),
            ("No running deployment instance", "staging_active_instance_unavailable"),
            ("Service is not running", "staging_active_instance_unavailable"),
            ("Deployment not found", "staging_active_instance_unavailable"),
            ("SSH is not available for this deployment", "staging_ssh_unavailable"),
            ("This deployment doesn't support SSH", "staging_ssh_unavailable"),
            ("sh: Syntax error: Unterminated quoted string", "remote_command_or_python_syntax_error"),
            ("SyntaxError: invalid syntax", "remote_command_or_python_syntax_error"),
            ("/bin/sh: python: not found", "remote_python_unavailable"),
            ("Traceback (most recent call last): ModuleNotFoundError", "remote_python_command_failed"),
            ("NameError: name is not defined", "remote_python_command_failed"),
            ("The syntax of the command is incorrect.", "windows_invocation_or_argument_failure"),
            ("'python' is not recognized as an internal or external command", "windows_invocation_or_argument_failure"),
            ("The command line is too long.", "windows_command_length_failure"),
            ("Could not resolve hostname", "network_dns_failure"),
            ("failed to lookup address information", "network_dns_failure"),
            ("No such host is known", "network_dns_failure"),
            ("error sending request for url", "network_connection_failure"),
            ("Connection reset by peer", "network_connection_failure"),
            ("certificate verify failed", "network_tls_failure"),
            ("error: unexpected argument '--example' found", "railway_cli_invocation_or_flag_error"),
            ("unrecognized subcommand", "railway_cli_invocation_or_flag_error"),
            ("a value is required for --service", "railway_cli_invocation_or_flag_error"),
            ("Permission denied", "access_denied_unspecified"),
        )
        with patch.object(diagnostic.subprocess, "run") as run:
            for text, category in cases:
                with self.subTest(category=category, text=text):
                    report = diagnostic.sanitized_failure(
                        "\x1b[31m" + text + "\x1b[0m\nPRIVATE-PIN PRIVATE-GRANT password=PRIVATE-DB", 1)
                    self.assertEqual(report["category"], category)
                    self.assertNotIn("PRIVATE", json.dumps(report))
                    self.assertNotIn("password=", json.dumps(report))
                    self.assertIsNone(report["r0003_exists"])
            run.assert_not_called()

    def test_unrecognized_captured_output_does_not_guess_or_echo(self):
        report = diagnostic.sanitized_failure("PRIVATE-PIN entirely unfamiliar failure", 1)
        self.assertEqual(report["category"], "railway_or_ssh_failed_unclassified")
        self.assertNotIn("PRIVATE-PIN", json.dumps(report))

    def test_direct_main_uses_linked_service_and_closes_stdin(self):
        response = 'MADAAR_DIAGNOSTIC:{"r0003_exists":false,"status":"R0003_REMOTE_ABSENT"}'
        with patch.object(diagnostic, "direct_payload", return_value="eA=="), \
                patch.object(diagnostic.shutil, "which", return_value="railway.cmd"), \
                patch.object(diagnostic.subprocess, "run", return_value=SimpleNamespace(
                    returncode=0, stdout=response, stderr="")) as run, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(diagnostic.main(), 0)
        command = run.call_args.args[0]
        self.assertNotIn("--service", command)
        self.assertEqual(command[command.index("--project") + 1], "considerate-alignment")
        self.assertEqual(command[command.index("--environment") + 1], "staging")
        self.assertEqual(run.call_args.kwargs["input"], "")

    def test_wrong_linked_service_is_rejected_before_django_or_db_access(self):
        disabled = logging.root.manager.disable
        output = io.StringIO()
        try:
            with patch.dict(os.environ, {"RAILWAY_ENVIRONMENT_NAME": "staging",
                    "RAILWAY_SERVICE_NAME": "capacity-runner"}, clear=True), contextlib.redirect_stdout(output):
                exec(diagnostic.REMOTE_DIAGNOSTIC, {})
        finally:
            logging.disable(disabled)
        report = json.loads(output.getvalue().removeprefix("MADAAR_DIAGNOSTIC:"))
        self.assertEqual(report["inspection_failed"], "deployment_guard")
        self.assertIsNone(report["r0003_exists"])
