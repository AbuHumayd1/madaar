"""Offline checks for the single approved 50-user orchestration."""
import ast
import contextlib
import io
import json
import unittest
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from . import run_r0003 as run
from .scenario import save_digest


class RunTests(unittest.TestCase):
    def good(self):
        counts = {k:50 for k in ("attempt_count","submitted_count","result_count","completed_jobs",
                                 "attempts_with_100_answers","attempts_with_100_snapshots","results_with_100_questions")}
        counts.update({k:5000 for k in ("answer_count","selection_count","answers_with_one_selection",
                                       "result_question_count")})
        counts.update({k:0 for k in ("duplicate_candidates","unfinished_jobs","invalid_result_ownership",
            "interruption_events","invalid_option_questions","unexpected_attempt_tenants",
            "answers_outside_snapshots","acknowledged_save_mismatches","invalid_result_snapshots",
            "unexpected_integrity_events","selections_outside_snapshots")})
        counts.update(expected_candidates_match=True,save_evidence_complete=True)
        return {"result":"PERFORMANCE_MET","candidates":{"answer_saves_accepted":5000}},counts

    def test_all_four_verdicts_and_no_false_pass(self):
        summary,server = self.good()
        self.assertEqual(run.classify(summary,server),"CAPACITY_50_PASS")
        for key,value in (("duplicate_candidates",1),("acknowledged_save_mismatches",1),
                          ("completed_jobs",49),("save_evidence_complete",False),("answer_count",4999)):
            self.assertEqual(run.classify(summary,{**server,key:value}),"CAPACITY_50_CORRECTNESS_FAIL")
        self.assertEqual(run.classify({**summary,"result":"PERFORMANCE_NOT_MET"},server),
                         "CAPACITY_50_PERFORMANCE_FAIL")
        self.assertEqual(run.classify(None,server),"CAPACITY_50_ENVIRONMENT_FAIL")

    def test_save_digest_order_independent_and_detects_changed_selection(self):
        self.assertEqual(save_digest({2:[4,3],1:[2]}),save_digest({1:[2],2:[3,4]}))
        self.assertNotEqual(save_digest({1:[2]}),save_digest({1:[3]}))

    def test_reconciliation_is_read_only_and_denies_production(self):
        tree = ast.parse(run.REMOTE_RECONCILE)
        calls = {n.func.attr for n in ast.walk(tree) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute)}
        self.assertFalse(calls & {"create","save","update","delete","get_or_create","call_command"})
        with patch.dict(run.os.environ,{"RAILWAY_ENVIRONMENT_NAME":"production"},clear=True):
            with self.assertRaises(RuntimeError):
                exec(run.REMOTE_RECONCILE,{})

    def test_private_or_failed_markers_do_not_pass(self):
        with self.assertRaises(ValueError):
            run.marker("PRIVATE-PIN","RECONCILIATION:")
        with self.assertRaises(ValueError):
            run.marker("RECONCILIATION:{}\nRECONCILIATION:{}","RECONCILIATION:")

    def test_boot_refresh_only_expired_policy_and_one_variable(self):
        commands = []
        with patch.object(run.prep,"ssh",return_value='BOOT:{"policy":null}'), \
                patch.object(run.prep,"checked",side_effect=lambda c,**kw: commands.append(c)):
            run.ensure_boot("railway.cmd")
        self.assertEqual(commands,[["railway.cmd","ssh","python","manage.py","check"]])

    def test_actual_boot_probe_refreshes_only_proven_expiry(self):
        from .test_prepare_r0003 import PreparationTests
        from config.benchmark_identity import activation_configuration
        for mismatch in (False,True):
            values,env = PreparationTests().initialization_context(expired=True)
            if mismatch:
                env["RAILWAY_SERVICE_ID"] = "wrong-binding"
            def module(name):
                activation_configuration(values,run.os.environ)
                return values
            def ssh(cli,source):
                out,err = io.StringIO(),io.StringIO()
                with patch.dict(run.os.environ,env,clear=True),patch("runpy.run_module",side_effect=module), \
                        contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):
                    try:
                        exec(source,{})
                    except SystemExit:
                        raise run.prep.PreparationError(err.getvalue().strip().removeprefix("MADAAR_FAILURE:"))
                return out.getvalue()
            with patch.object(run.prep,"ssh",side_effect=ssh),patch.object(run,"deploy_policy") as deploy, \
                    patch.object(run.prep,"checked"):
                if mismatch:
                    with self.assertRaises(run.prep.PreparationError) as error:
                        run.ensure_boot("railway.cmd")
                    self.assertEqual(str(error.exception),"fixture_preflight_benchmark_activation_mismatch")
                    deploy.assert_not_called()
                else:
                    run.ensure_boot("railway.cmd")
                    fresh = json.loads(deploy.call_args.args[1])
                    previous = json.loads(env["MADAAR_BENCHMARK_POLICY"])
                    self.assertEqual(fresh["exp"]-fresh["iat"],3600)
                    self.assertNotEqual(fresh["run"],previous["run"])
                    for key in set(fresh)-{"run","iat","exp"}:
                        self.assertEqual(fresh[key],previous[key])

    def test_one_run_replaces_stale_local_material_and_reconciles_after_failed_exit(self):
        summary,server = self.good()
        summary["correctness"] = "SERVER_RECONCILIATION_REQUIRED"
        for exit_code,verdict in ((0,"CAPACITY_50_PASS"),(124,"CAPACITY_50_ENVIRONMENT_FAIL")):
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                private = root / "benchmarks/.capacity/private"
                private.mkdir(parents=True)
                manifest = private / "manifest.json"
                manifest.write_text("fresh-private")
                canonical = private.parent / "quick_exam_50_r0003.json"
                canonical.write_text("stale-private")
                prepared = {"manifest_path":str(manifest),"authorization_path":str(private/"authorization.json")}
                output = io.StringIO()
                with patch.object(run,"__file__",str(root/"benchmarks/locust/run_r0003.py")), \
                        patch.object(run.shutil,"which",return_value="railway.cmd"), \
                        patch.object(run,"ensure_boot"), patch.object(run,"Fixture"), \
                        patch.object(run.prep,"prepare",return_value=prepared) as prepare, \
                        patch.object(run.prep,"checked",return_value='"operator","S-1-5-21-1"'), \
                        patch.object(run.subprocess,"run",return_value=SimpleNamespace(
                            stdout=json.dumps(summary),returncode=exit_code)) as engine, \
                        patch.object(run.prep,"ssh",return_value="RECONCILIATION:"+json.dumps(server)) as reconcile, \
                        contextlib.redirect_stdout(output):
                    run.run()
                prepare.assert_called_once()
                engine.assert_called_once()
                reconcile.assert_called_once()
                command = engine.call_args.args[0]
                self.assertEqual(command[command.index("--users")+1],"50")
                self.assertEqual(command[command.index("--spawn-rate")+1],"5")
                self.assertEqual(command[command.index("--run-time")+1],"10m")
                self.assertEqual(canonical.read_text(),"fresh-private")
                self.assertEqual((private/"stale-local-r0003.json").read_text(),"stale-private")
                self.assertEqual(json.loads((private/"report.json").read_text())["classification"],verdict)
                self.assertNotIn("private",output.getvalue())
