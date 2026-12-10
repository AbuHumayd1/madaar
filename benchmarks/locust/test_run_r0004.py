"""Offline 100-user orchestration; no Railway or real HTTP."""
import base64
import contextlib
import io
import inspect
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zlib

from . import run_r0004 as run
from . import test_run_r0003 as fifty_tests
from .scenario import Config,Fixture
from .scenario import save_digest
from benchmarks.test_railway_runner import materials


class HundredTests(unittest.TestCase):
    def good(self):
        summary,server = fifty_tests.RunTests().good()
        server = {k:100 if type(v) is int and v==50 else 10000 if type(v) is int and v==5000 else v
                  for k,v in server.items()}
        summary["candidates"]["answer_saves_accepted"] = 10000
        summary["correctness"] = "SERVER_RECONCILIATION_REQUIRED"
        return summary,server

    def test_hundred_reconciliation_requires_all_ten_thousand_saves(self):
        summary,server = self.good()
        self.assertEqual(run.workflow.classify(summary,server,100),"CAPACITY_100_PASS")
        for key,value in (("answer_count",9999),("completed_jobs",99),("attempt_count",101),
                          ("duplicate_candidates",1),("acknowledged_save_mismatches",1)):
            self.assertEqual(run.workflow.classify(summary,{**server,key:value},100),"CAPACITY_100_CORRECTNESS_FAIL")

    def test_native_hundred_fixture_and_authorization_need_no_limit_increase(self):
        _,_,_,manifest,authorization = materials(100)
        with tempfile.TemporaryDirectory() as folder:
            m,a = Path(folder)/"manifest",Path(folder)/"authorization"
            m.write_bytes(manifest)
            a.write_bytes(authorization)
            self.assertEqual(len(Fixture(Config(users=100),m,a,True).available),100)
            with self.assertRaises(ValueError):
                Fixture(Config(users=50),m,a,True)

    def test_exact_compressed_hundred_payload_is_self_contained_and_bounded(self):
        source = run.prep.preparation_source(100,1,read_only=True)
        command = run.prep.ssh_command("railway.cmd",source)
        self.assertEqual(zlib.decompress(base64.b64decode(command[-1])).decode(),source)
        self.assertTrue(source.startswith("COHORT=100\nGENERATION=1\nPREFLIGHT_ONLY=True\n"))
        self.assertIn("def django_initialization_failure",source)
        self.assertIn('os.environ["MADAAR_CAPACITY_FIXTURES_ALLOWED"] = "1"',source)
        self.assertNotIn("--project",command)
        self.assertNotIn("--environment",command)
        self.assertNotIn("--service",command)
        self.assertLess(len(run.prep.subprocess.list2cmdline(command))+512,8191)
        with self.assertRaises(ValueError):
            run.prep.preparation_source(100,4)

    def test_hundred_save_fingerprints_fit_windows_reconciliation_payload(self):
        import hashlib
        evidence = {str(1000+i):{"count":100,"digest":hashlib.sha256(str(i).encode()).hexdigest()}
                    for i in range(100)}
        source = run.workflow.reconciliation_source({"save_evidence":evidence},100,"CAPACITY-V1-100-R0001")
        self.assertNotIn(next(iter(evidence.values()))["digest"],source)
        self.assertIn("EXPECTED_SAVE_COUNT=100",source)
        run.prep.ssh_command("railway.cmd",source)

    def test_read_only_gate_precedes_workflow_and_only_expiry_refreshes(self):
        for reason,ready in ((None,True),("fixture_preflight_benchmark_policy_expired",True),
                             ("fixture_preflight_target_not_pristine",False),
                             ("fixture_preflight_benchmark_activation_mismatch",False)):
            responses = ['MADAAR_PREFLIGHT:{"fixture_exists":false}\nMADAAR_PREFLIGHT_READY']
            if reason:
                responses.insert(0,run.prep.PreparationError(reason))
            with patch.object(run.shutil,"which",return_value="railway.cmd"), \
                    patch.object(run.prep,"ssh",side_effect=responses), \
                    patch.object(run.workflow,"ensure_boot") as boot, \
                    patch.object(run.workflow,"run",return_value=0) as workflow,contextlib.redirect_stdout(io.StringIO()):
                result = run.main(["--acknowledge-create-and-run-staging-100"])
            self.assertEqual(result,0 if ready else 2)
            self.assertEqual(workflow.call_count,int(ready))
            if ready:
                workflow.assert_called_once_with(100,1,"r0004")
            self.assertEqual(boot.call_count,int(reason=="fixture_preflight_benchmark_policy_expired"))

    def test_hundred_full_local_wrapper_invokes_one_engine_and_reconciles(self):
        summary,server = self.good()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            private = root/"benchmarks/.capacity/private"
            private.mkdir(parents=True)
            manifest = private/"manifest.json"
            manifest.write_text("private-test-material")
            prepared = {"manifest_path":str(manifest),"authorization_path":str(private/"authorization.json"),
                        "exam_code":"CAPACITY-V1-100-R0001"}
            with patch.object(run.workflow,"__file__",str(root/"benchmarks/locust/run_r0003.py")), \
                    patch.object(run.workflow.shutil,"which",return_value="railway.cmd"), \
                    patch.object(run.workflow,"ensure_boot"),patch.object(run.workflow,"Fixture"), \
                    patch.object(run.prep,"prepare",return_value=prepared) as prepare, \
                    patch.object(run.prep,"checked",return_value='"operator","S-1-5-21-1"'), \
                    patch.object(run.workflow.subprocess,"run",return_value=SimpleNamespace(
                        stdout=json.dumps(summary),returncode=0)) as engine, \
                    patch.object(run.prep,"ssh",return_value="RECONCILIATION:"+json.dumps(server)) as reconcile, \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(run.workflow.run(100,1,"r0004"),0)
            prepare.assert_called_once_with(100,1)
            engine.assert_called_once()
            command = engine.call_args.args[0]
            for flag,value in (("--users","100"),("--spawn-rate","5"),("--run-time","10m"),
                               ("--exam-seconds","300"),("--request-timeout","15"),("--exam-mode","normal")):
                self.assertEqual(command[command.index(flag)+1],value)
            self.assertIn("COHORT=100",reconcile.call_args.args[1])
            self.assertIn("CAPACITY-V1-100-R0001",reconcile.call_args.args[1])
            self.assertFalse((root/"benchmarks/.capacity/quick_exam_50_r0003.json").exists())
            report = json.loads((private/"report.json").read_text())
            self.assertEqual((report["run_label"],report["exam_code"],report["cohort"],report["question_count"]),
                             ("R0004","CAPACITY-V1-100-R0001",100,100))
