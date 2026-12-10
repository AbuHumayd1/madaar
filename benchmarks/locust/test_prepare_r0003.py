"""Preparation automation tests are offline: no Railway command or DB mutation."""
import base64
import ast
import contextlib
import io
import json
import logging
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from benchmarks import benchmark_grants as grants
from benchmarks.locust import prepare_r0003 as prep
from benchmarks.test_railway_runner import materials
from benchmarks.test_benchmark_grants import KEY


class PreparationTests(unittest.TestCase):
    def initialization_context(self, expired=False):
        policy = materials()[0]
        if expired:
            policy.update(iat=int(time.time())-3601,exp=int(time.time())-1)
        host = policy["audience"].removeprefix("https://")
        values = dict(DEBUG=False,SECRET_KEY="separate-django-key",ALLOWED_HOSTS=[host],
            SECURE_SSL_REDIRECT=True,CORS_ALLOWED_ORIGINS=[],CSRF_TRUSTED_ORIGINS=[],
            DATABASES={"default":{k.upper():v for k,v in policy["database"].items()}})
        env = dict(RAILWAY_ENVIRONMENT_NAME="staging",RAILWAY_SERVICE_NAME="school-assessment-platform",
            RAILWAY_PUBLIC_DOMAIN=host,DJANGO_SETTINGS_MODULE="config.settings.benchmark_staging",
            MADAAR_BENCHMARK_IDENTITY_ENABLED="1",MADAAR_BENCHMARK_SIGNING_KEY=KEY,
            MADAAR_BENCHMARK_POLICY=json.dumps(policy))
        env.update({"RAILWAY_"+k.upper()+"_ID":v for k,v in policy["deployment"].items()})
        return values,env

    def test_exact_django_setup_failure_classifies_expiry_and_combined_binding_failure(self):
        from config.benchmark_identity import activation_configuration
        for binding,expected in ((False,"fixture_preflight_benchmark_policy_expired"),
                (True,"fixture_preflight_benchmark_activation_mismatch")):
            values,env = self.initialization_context(expired=True)
            if binding:
                values["DATABASES"]["default"]["HOST"] = "different-staging-db"
            def setup():
                activation_configuration(values,os.environ)
            try:
                activation_configuration(values,env)
            except Exception as caught:
                self.assertEqual(prep.django_initialization_failure(caught,env),expected)
            output,errors = io.StringIO(),io.StringIO()
            disabled = logging.root.manager.disable
            try:
                with patch.dict(os.environ,env,clear=True), patch("django.setup",side_effect=setup), \
                        contextlib.redirect_stdout(output),contextlib.redirect_stderr(errors),self.assertRaises(SystemExit):
                    exec("PREFLIGHT_ONLY=True\n"+prep.REMOTE_PREPARE,{})
            finally:
                logging.disable(disabled)
            self.assertEqual(errors.getvalue().strip(),"MADAAR_FAILURE:"+expected)
            self.assertNotIn(KEY,output.getvalue()+errors.getvalue())
            self.assertNotIn("MADAAR_PRIVATE:",output.getvalue())

    def test_initialization_exception_types_are_sanitized(self):
        from django.core.exceptions import ImproperlyConfigured
        from django.db import OperationalError,ProgrammingError
        for error,code in ((ImproperlyConfigured("PRIVATE"),"settings_configuration_failed"),
                (ImportError("PRIVATE"),"settings_configuration_failed"),
                (OperationalError(2002,"PRIVATE"),"database_connection_failed"),
                (ProgrammingError(1146,"PRIVATE"),"schema_mismatch"),
                (RuntimeError("PRIVATE"),"django_initialization_unexpected")):
            self.assertEqual(prep.django_initialization_failure(error,{}),"fixture_preflight_"+code)

    def payload_failure(self, kind, *, missing_forbidden=False, legacy_handler=False):
        """Execute ssh -> checked -> actual compressed bootstrap -> clean namespace."""
        from config.benchmark_identity import activation_configuration
        from django.core.exceptions import ImproperlyConfigured
        values,env = self.initialization_context(expired=kind in ("expired","binding"))
        # Real staging origins are nonempty: this triggered the missing global.
        values["CORS_ALLOWED_ORIGINS"] = ["https://staging.example.test"]
        values["CSRF_TRUSTED_ORIGINS"] = ["https://staging.example.test"]
        if kind == "binding":
            values["DATABASES"]["default"]["HOST"] = "different-staging-db"
        if kind == "invalid":
            values["on_setup_invalid_policy"] = True
        def setup():
            if kind == "generic":
                raise ImproperlyConfigured("PRIVATE-SECRET-MESSAGE")
            if kind == "invalid":
                os.environ["MADAAR_BENCHMARK_POLICY"] = "PRIVATE-INVALID-POLICY"
            activation_configuration(values,os.environ)
        source = "PREFLIGHT_ONLY = True\n"+prep.REMOTE_PREPARE
        if missing_forbidden:
            source = source.replace("from benchmarks.benchmark_grants import forbidden, validate_policy\n","")
        retired = "fixture_preflight_"+"django_initialization_failed"
        if legacy_handler:
            start = source.index("    except Exception as error:\n",source.index("    try:\n        import django"))
            end = source.index('    failure_category = "fixture_preflight_model_import_failed"',start)
            source = (source[:start] + '    except Exception as error:\n'
                + '        failure_category = django_initialization_failure(error, os.environ)\n        raise\n'
                + source[end:])
            source = source.replace('    failure_category = "fixture_preflight_django_initialization_unexpected"',
                                    '    failure_category = '+repr(retired))
        def transport(command, **kwargs):
            self.assertEqual(command[1:5],["ssh","python","-B","-c"])
            out,err = io.StringIO(),io.StringIO()
            namespace = {"__name__":"__main__"}
            code = 0
            disabled = logging.root.manager.disable
            try:
                with patch.dict(os.environ,env,clear=True),patch("django.setup",side_effect=setup), \
                        patch("config.benchmark_identity.activation_configuration_failures",None), \
                        patch.object(prep.sys,"argv",["python",command[-1]]), \
                        contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):
                    try:
                        exec(command[-2],namespace)
                    except SystemExit as error:
                        code = error.code
            finally:
                logging.disable(disabled)
            return SimpleNamespace(returncode=code,stdout=out.getvalue(),stderr=err.getvalue())
        failures = prep.SAFE_FAILURES | {retired} if legacy_handler else prep.SAFE_FAILURES
        with patch.object(prep.subprocess,"run",side_effect=transport),patch.object(prep,"SAFE_FAILURES",failures), \
                self.assertRaises(prep.PreparationError) as caught:
            prep.ssh("railway.cmd",source)
        return str(caught.exception)

    def test_missing_forbidden_in_transferred_payload_breaks_classifier(self):
        self.assertEqual(self.payload_failure("expired",missing_forbidden=True,legacy_handler=True),
                         "fixture_preflight_"+"django_initialization_failed")
        self.assertEqual(self.payload_failure("expired",missing_forbidden=True),
                         "fixture_preflight_django_classifier_failed")

    def test_full_ssh_payload_classifies_all_initialization_failures_with_real_origins(self):
        for kind,reason in (("expired","benchmark_policy_expired"),("invalid","benchmark_policy_invalid"),
                            ("binding","benchmark_activation_mismatch"),("generic","settings_configuration_failed")):
            with self.subTest(kind=kind):
                self.assertEqual(self.payload_failure(kind),"fixture_preflight_"+reason)

    def test_retired_generic_initialization_emitter_is_absent(self):
        retired = "fixture_preflight_"+"django_initialization_failed"
        self.assertNotIn(retired,prep.REMOTE_PREPARE)
        self.assertNotIn(retired,prep.SAFE_FAILURES)

    def test_remote_scripts_compile_and_deny_production_before_django(self):
        disabled = logging.root.manager.disable
        try:
            for script in (prep.REMOTE_PREPARE, prep.REMOTE_CHECK):
                compile(script, "remote-preparation", "exec")
                output = io.StringIO()
                with patch.dict(os.environ, {"RAILWAY_ENVIRONMENT_NAME": "production"}, clear=True), \
                        contextlib.redirect_stdout(output), contextlib.redirect_stderr(output), \
                        self.assertRaises(SystemExit) as error:
                    exec(script, {})
                self.assertEqual(error.exception.code, 2)
                self.assertNotIn("MADAAR_PRIVATE:", output.getvalue())
        finally:
            logging.disable(disabled)

    def test_failed_commands_never_echo_private_stdout_or_stderr(self):
        with patch.object(prep.subprocess, "run", return_value=SimpleNamespace(returncode=1,
                stdout="PRIVATE-PIN", stderr="PRIVATE-GRANT")), self.assertRaises(ValueError) as error:
            prep.checked(["railway", "ssh"])
        self.assertNotIn("PRIVATE", str(error.exception))

    def test_cli_requires_explicit_preparation_acknowledgement(self):
        with patch.object(prep, "prepare") as prepare, contextlib.redirect_stderr(io.StringIO()), \
                self.assertRaises(SystemExit):
            prep.main([])
        prepare.assert_not_called()

    def test_full_workflow_with_mocked_railway_never_runs_locust_users(self):
        policy, rows, _, _, _ = materials()
        policy["exam_code"] = prep.CODE
        for row in rows:
            row["exam_code"] = prep.CODE
        tokens = [grants.issue_grant(policy, slot, KEY) for slot in range(1, 51)]
        raw = {"manifest": json.dumps(rows).encode(), "policy": json.dumps(policy).encode(),
               "authorization": json.dumps({"policy": policy, "grants": tokens}).encode()}
        payload = "MADAAR_PRIVATE:" + json.dumps({k: base64.b64encode(v).decode() for k, v in raw.items()})
        payload += '\nMADAAR_VERIFIED:' + json.dumps({"candidate_count":50,"question_count":100})
        commands = []
        def checked(command, **kwargs):
            commands.append(command)
            return "Candidate" if "--list" in command else ""
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as temporary, \
                patch.object(prep.shutil, "which", return_value="railway.cmd"), \
                patch.object(prep, "private_directory", return_value=Path(temporary)), \
                patch.object(prep, "checked", side_effect=checked), \
                patch.object(prep, "ssh", side_effect=[payload, "MADAAR_READY\n"]) as ssh, \
                patch.object(prep, "latest", side_effect=[{"id": "old"}, {"id": "new", "status": "SUCCESS"}]), \
                contextlib.redirect_stdout(output):
            prep.prepare()
        report = json.loads(output.getvalue())
        self.assertEqual(report["result"], "READY_WITHOUT_LOAD")
        self.assertEqual(report["exam_code"], prep.CODE)
        self.assertEqual(ssh.call_count, 2)
        for command in commands:
            if command[0] == "railway.cmd":
                self.assertFalse(any(x in command for x in ("--project","--environment","--service")))
            self.assertNotIn("--headless", command)
            self.assertNotIn("--from-source", command)
        for secret in (KEY, "PRIVATE-PIN", *tokens):
            self.assertNotIn(secret, output.getvalue())

    def test_current_linked_context_and_dedicated_settings_are_preserved(self):
        command = prep.ssh_command("railway.cmd", "print('safe')")
        self.assertEqual(command[1:4], ["ssh", "python", "-B"])
        self.assertEqual(prep.SCOPE, ())
        self.assertNotIn("config.settings.production", prep.REMOTE_PREPARE)
        self.assertNotIn('os.environ.pop("MADAAR_BENCHMARK_IDENTITY_ENABLED"', prep.REMOTE_PREPARE)
        self.assertIn('assert titles in (expected, expected + [prefix + target])', prep.REMOTE_PREPARE)

    def test_compressed_payload_contains_scoped_opt_in_after_read_only_exit(self):
        command = prep.ssh_command("railway.cmd",prep.REMOTE_PREPARE)
        import zlib
        source = zlib.decompress(base64.b64decode(command[-1])).decode()
        opt_in = 'os.environ["MADAAR_CAPACITY_FIXTURES_ALLOWED"] = "1"'
        self.assertEqual(source,prep.REMOTE_PREPARE)
        self.assertEqual(source.count(opt_in),1)
        self.assertLess(source.index('if globals().get("PREFLIGHT_ONLY", False)'),source.index(opt_in))
        self.assertLess(source.index(opt_in),source.index('call_command("seed_capacity_benchmark"'))
        self.assertIn('os.environ.pop("MADAAR_CAPACITY_FIXTURES_ALLOWED", None)',source)
        self.assertIn('os.environ["MADAAR_CAPACITY_FIXTURES_ALLOWED"] = prior_opt_in',source)

    def test_preflight_codes_survive_without_echoing_raw_private_output(self):
        state = dict(r0003_exists=False,assessment_id=None,history_count=1,candidate_count=None,
                     question_count=None,attempt_count=None,result_count=None,
                     remote_manifest_exists=False,remote_manifest_bytes=None)
        output = "PRIVATE-PIN\nMADAAR_PREFLIGHT:"+json.dumps(state)
        with patch.object(prep.subprocess,"run",return_value=SimpleNamespace(returncode=2,
                stdout=output,stderr="PRIVATE-KEY\nMADAAR_FAILURE:fixture_preflight_r0002_missing")):
            with self.assertRaises(prep.PreparationError) as error:
                prep.checked(["railway.cmd"])
        self.assertEqual(str(error.exception),"fixture_preflight_r0002_missing")
        self.assertEqual(error.exception.metadata,state)
        self.assertNotIn("PRIVATE",str(error.exception))

    def test_untrusted_metadata_is_not_returned(self):
        with patch.object(prep.subprocess,"run",return_value=SimpleNamespace(returncode=2,
                stdout='MADAAR_PREFLIGHT:{"signing_key":"PRIVATE"}',
                stderr="MADAAR_FAILURE:fixture_preflight_policy_invalid")):
            with self.assertRaises(prep.PreparationError) as error:
                prep.checked(["railway.cmd"])
        self.assertFalse(hasattr(error.exception,"metadata"))

    def test_seed_is_called_only_after_creation_failure_category_is_set(self):
        tree = ast.parse(prep.REMOTE_PREPARE)
        calls = [n for n in ast.walk(tree) if isinstance(n,ast.Call)
                 and isinstance(n.func,ast.Name) and n.func.id=="call_command"]
        self.assertEqual(len(calls),1)
        assignments = sorted((n.lineno,n.value.value) for n in ast.walk(tree)
            if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="failure_category" for t in n.targets)
            and isinstance(n.value,ast.Constant) and isinstance(n.value.value,str))
        category = [value for line,value in assignments if line<calls[0].lineno][-1]
        self.assertEqual(category,"fixture_creation_failed")

    def test_preparation_failure_is_fixed_and_does_not_claim_readiness(self):
        output = io.StringIO()
        with patch.object(prep, "prepare", side_effect=RuntimeError("PRIVATE-PIN")), \
                contextlib.redirect_stderr(output):
            self.assertEqual(prep.main(["--acknowledge-staging-preparation"]), 2)
        self.assertNotIn("PRIVATE-PIN", output.getvalue())
        self.assertNotIn("READY_WITHOUT_LOAD", output.getvalue())
