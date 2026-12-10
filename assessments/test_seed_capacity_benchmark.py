"""Fixture command tests use Django's isolated test database and private temp files."""
import io
import json
import os
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone

from assessments.models import Assessment, AssessmentCandidate, AssessmentQuestion, QuickExamCredential, QuickExamSession
from assessments.quick_services import configure_quick_access, generate_credential, verify_credential, session_is_current
from assessments.quick_sessions import verify_and_create_session, resolve_session
from assessments.management.commands import seed_capacity_benchmark as seed
from assessments.management.commands.seed_demo_assessment import Command as DomainSeed
from attempts.models import Attempt
from attempts.services import start_access_attempt, finalize_attempt, CompletionReason
from candidates.models import Candidate
from institutions.models import Institution
from questions.models import Question
from questions.serializers import QuestionSerializer
from subjects.models import Subject
from tenants.models import InstitutionMembership

SAFE_ENV = {"MADAAR_CAPACITY_FIXTURES_ALLOWED": "", "RAILWAY_ENVIRONMENT_NAME": "",
            "RAILWAY_PUBLIC_DOMAIN": "", "MADAAR_PRODUCTION_DATABASE_HOST": "", "MADAAR_PRODUCTION_DATABASE_NAME": ""}


@override_settings(DEBUG=True, ALLOWED_HOSTS=["testserver"], CSRF_TRUSTED_ORIGINS=[], CORS_ALLOWED_ORIGINS=[],
                   PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class CapacityFixtureTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        with tempfile.TemporaryDirectory() as directory, override_settings(BASE_DIR=Path(directory)), \
                patch.dict(os.environ, SAFE_ENV):
            cls.protected_institutions = []
            for name, slug in [("ACTIVUS", "activus"), ("MASAR", "masar"),
                               ("Demo Training Institute", "demo-training-institute")]:
                institution = Institution.objects.create(name=name, slug=slug)
                cls.protected_institutions.append(Institution.objects.filter(pk=institution.pk).values().get())
            output = io.StringIO()
            with cls.captureOnCommitCallbacks(execute=True):
                call_command("seed_capacity_benchmark", cohort_size=50, stdout=output)
            cls.original_manifest = json.loads((Path(directory)/"benchmarks/.capacity/quick_exam_50.json").read_text())
            cls.original_output = output.getvalue()
        cls.institution_id = Institution.objects.get(slug=seed.SLUG).pk
        cls.assessment_id = Assessment.objects.get(institution_id=cls.institution_id).pk

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.environment = patch.dict(os.environ, SAFE_ENV)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.base = override_settings(BASE_DIR=Path(self.temp.name))
        self.base.enable()
        self.addCleanup(self.base.disable)

    def prepare(self, cohort=50, reset=False):
        output = io.StringIO()
        with self.captureOnCommitCallbacks(execute=True):
            call_command("seed_capacity_benchmark", cohort_size=cohort, reset=reset, stdout=output)
        return output.getvalue()

    def manifest_file(self, cohort, generation=1):
        suffix = "" if generation == 1 else f"_r{generation:04d}"
        return Path(self.temp.name)/"benchmarks/.capacity"/f"quick_exam_{cohort}{suffix}.json"

    def test_fifty_shape_uses_approved_objective_revisions_without_attempts(self):
        assessment = Assessment.objects.get(pk=self.assessment_id)
        self.assertEqual(assessment.duration_minutes, 60)
        self.assertEqual(assessment.attempt_limit, 1)
        self.assertEqual(assessment.status, Assessment.Status.SCHEDULED)
        self.assertEqual(assessment.assessment_questions.count(), 100)
        self.assertEqual(assessment.candidate_assignments.count(), 50)
        self.assertEqual(assessment.quick_configuration.credentials.count(), 50)
        self.assertEqual(set(Question.objects.values_list("question_type", flat=True)),
                         {"multiple_choice", "multiple_select", "true_false"})
        self.assertEqual(Question.objects.filter(status="approved", content_locked=True).count(), 100)
        self.assertEqual(Attempt.objects.count(), 0)
        self.assertEqual(QuickExamSession.objects.count(), 0)
        for question in Question.objects.all():
            question.validate_objective_options()
            self.assertFalse(question.media.exists())

    def test_r0003_inspection_uses_real_relations_and_only_selects(self):
        from benchmarks.locust.inspect_r0003 import inspect_r0003
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        exam = Assessment.objects.get(pk=self.assessment_id)
        configuration = exam.quick_configuration
        configuration.exam_code = "CAPACITY-V1-050-R0003"
        configuration.save(update_fields=["exam_code"])
        path = Path(self.temp.name) / "benchmarks/.capacity/quick_exam_50_r0003.json"
        path.parent.mkdir(parents=True)
        rows = [{**row, "exam_code": configuration.exam_code} for row in self.original_manifest]
        path.write_text(json.dumps(rows))
        connection.queries_log.clear()
        with CaptureQueriesContext(connection) as queries:
            report, status = inspect_r0003()
        self.assertGreater(len(queries),0)
        self.assertTrue(all(q["sql"].lstrip().upper().startswith("SELECT") for q in queries))
        self.assertEqual(status, "R0003_PRISTINE_RECOVERY_SAFE")
        self.assertEqual(report["assessment_id"], exam.pk)
        self.assertEqual([report[k] for k in ("candidate_count", "question_count", "attempt_count", "result_count")],
                         [50, 100, 0, 0])
        self.assertEqual(report["remote_manifest_row_count"], 50)
        path.write_text("[]")
        self.assertEqual(inspect_r0003()[1], "R0003_NOT_PRISTINE_STOP")

    def test_r0003_inspection_absent_is_not_a_schema_error(self):
        from benchmarks.locust.inspect_r0003 import inspect_r0003
        report, status = inspect_r0003()
        self.assertEqual(status, "R0003_REMOTE_ABSENT")
        self.assertFalse(report["r0003_exists"])

    def test_locust_reconciliation_uses_actual_schema_without_writes(self):
        from benchmarks.locust.run_r0003 import REMOTE_RECONCILE
        from benchmarks.locust.scenario import save_digest
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from contextlib import redirect_stdout
        configuration = Assessment.objects.get(pk=self.assessment_id).quick_configuration
        configuration.exam_code = "CAPACITY-V1-050-R0003"
        configuration.save(update_fields=["exam_code"])
        output = io.StringIO()
        connection.queries_log.clear()
        with patch.dict(os.environ, {"RAILWAY_ENVIRONMENT_NAME":"staging",
                "RAILWAY_SERVICE_NAME":"school-assessment-platform",
                "DJANGO_SETTINGS_MODULE":"config.settings.benchmark_staging"}), \
                CaptureQueriesContext(connection) as queries, redirect_stdout(output):
            exec(REMOTE_RECONCILE,{"EXPECTED_SAVES":{},"save_digest":save_digest})
        report = json.loads(output.getvalue().removeprefix("RECONCILIATION:"))
        self.assertEqual(report["attempt_count"],0)
        self.assertEqual(report["result_count"],0)
        self.assertEqual(report["completed_jobs"],0)
        self.assertEqual(report["acknowledged_save_mismatches"],0)
        self.assertGreater(len(queries),0)
        self.assertTrue(all(q["sql"].lstrip().upper().startswith("SELECT") for q in queries))

    def execute_remote_preparation_locally(self, script=None, preflight_only=False, creation_observer=None):
        """Exercise actual ORM/preflight against the isolated test DB only."""
        import logging
        from contextlib import redirect_stdout, redirect_stderr
        from benchmarks.locust.prepare_r0003 import REMOTE_PREPARE
        from benchmarks.test_railway_runner import materials
        from benchmarks.test_benchmark_grants import KEY
        policy = materials()[0]
        policy["database"] = {field.lower():str(settings.DATABASES["default"][field]) for field in ("HOST","NAME")}
        environment = {"RAILWAY_ENVIRONMENT_NAME":"staging","RAILWAY_SERVICE_NAME":"school-assessment-platform",
            "RAILWAY_PUBLIC_DOMAIN":"madaar-staging.example.invalid",
            "DJANGO_SETTINGS_MODULE":"config.settings.benchmark_staging","MADAAR_BENCHMARK_IDENTITY_ENABLED":"1",
            "MADAAR_CAPACITY_FIXTURES_ALLOWED":"","MADAAR_BENCHMARK_POLICY":json.dumps(policy),
            "MADAAR_BENCHMARK_SIGNING_KEY":KEY}
        environment.update({"RAILWAY_"+k.upper()+"_ID":v for k,v in policy["deployment"].items()})
        output, errors = io.StringIO(), io.StringIO()
        disabled = logging.root.manager.disable
        try:
            with override_settings(DEBUG=False,SECURE_SSL_REDIRECT=True,
                    ALLOWED_HOSTS=["madaar-staging.example.invalid"]), \
                    patch.dict(os.environ,environment), redirect_stdout(output), redirect_stderr(errors), \
                    patch("django.core.management.call_command") as create:
                create.side_effect = creation_observer
                try:
                    exec(script or REMOTE_PREPARE,{"PREFLIGHT_ONLY":preflight_only})
                except SystemExit as error:
                    self.assertEqual(error.code,2)
                self.assertEqual(os.environ.get("MADAAR_CAPACITY_FIXTURES_ALLOWED"), "")
                if creation_observer is None:
                    create.assert_not_called()
                else:
                    create.assert_called_once()
        finally:
            logging.disable(disabled)
        return output.getvalue(),errors.getvalue()

    def test_legacy_generic_preflight_path_identifies_missing_r0002_without_mutation(self):
        import re
        from benchmarks.locust.prepare_r0003 import REMOTE_PREPARE
        before = Assessment.objects.count()
        # Reproduce the old catch-all for the very same history predicate.
        legacy = re.sub(r'"fixture_preflight_[a-z0-9_]+"','"fixture_preflight_failed"',REMOTE_PREPARE)
        _, old_error = self.execute_remote_preparation_locally(legacy)
        self.assertIn("MADAAR_FAILURE:fixture_preflight_failed",old_error)
        output, error = self.execute_remote_preparation_locally()
        self.assertIn("MADAAR_FAILURE:fixture_preflight_r0002_missing",error)
        self.assertIn('"r0003_exists": false',output)
        self.assertEqual(Assessment.objects.count(),before)
        self.assertFalse(self.manifest_file(50,3).exists())

    def test_pristine_existing_r0003_is_reused_without_seed_or_r0004(self):
        self.prepare(reset=True)
        self.prepare(reset=True)
        before = Assessment.objects.count()
        output,error = self.execute_remote_preparation_locally()
        self.assertEqual(error,"")
        self.assertIn("MADAAR_PRIVATE:",output)
        self.assertIn("MADAAR_VERIFIED:",output)
        self.assertEqual(Assessment.objects.count(),before)
        self.assertFalse(Assessment.objects.filter(title__endswith="R0004").exists())

    def test_read_only_preflight_absent_and_existing_does_not_create_private_material(self):
        self.prepare(reset=True)
        before = Assessment.objects.count()
        output,error = self.execute_remote_preparation_locally(preflight_only=True)
        self.assertEqual(error,"")
        self.assertIn("MADAAR_PREFLIGHT_READY",output)
        self.assertFalse(self.manifest_file(50,3).exists())
        self.assertEqual(Assessment.objects.count(),before)
        self.prepare(reset=True)
        private = self.manifest_file(50,3).parent
        files = set(private.iterdir())
        output,error = self.execute_remote_preparation_locally(preflight_only=True)
        self.assertEqual(error,"")
        self.assertIn("MADAAR_PREFLIGHT_READY",output)
        self.assertNotIn("MADAAR_PRIVATE:",output)
        self.assertEqual(set(private.iterdir()),files)

    def test_remote_opt_in_only_at_staging_creation_command_and_restored_on_failure(self):
        self.prepare(reset=True)
        observed = []
        def creation(command, **kwargs):
            observed.append(os.environ.get("MADAAR_CAPACITY_FIXTURES_ALLOWED"))
            self.assertEqual(command,"seed_capacity_benchmark")
            self.assertEqual(kwargs["cohort_size"],50)
            self.assertTrue(kwargs["reset"])
            seed.safety_guard()
            raise RuntimeError("test stops before creation")
        output,error = self.execute_remote_preparation_locally(creation_observer=creation)
        self.assertEqual(observed,["1"])
        self.assertIn('"r0003_exists": false',output)
        self.assertIn("fixture_creation_failed",error)
        self.assertFalse(Assessment.objects.filter(title__endswith="R0003").exists())

    def test_existing_r0003_without_manifest_or_assignments_stops_without_seed(self):
        self.prepare(reset=True)
        self.prepare(reset=True)
        path = self.manifest_file(50,3)
        raw = path.read_bytes()
        path.unlink()
        _,error = self.execute_remote_preparation_locally()
        self.assertIn("fixture_preflight_r0003_manifest_missing_or_invalid",error)
        path.write_bytes(raw)
        exam = Assessment.objects.get(quick_configuration__exam_code="CAPACITY-V1-050-R0003")
        exam.candidate_assignments.first().delete()
        _,error = self.execute_remote_preparation_locally()
        self.assertIn("fixture_preflight_r0003_not_pristine",error)
        self.assertFalse(Assessment.objects.filter(title__endswith="R0004").exists())

    def test_used_r0003_stops_without_creation_or_opt_in(self):
        from datetime import timedelta
        self.prepare(reset=True)
        self.prepare(reset=True)
        exam = Assessment.objects.get(quick_configuration__exam_code="CAPACITY-V1-050-R0003")
        now = timezone.now()
        Attempt.objects.create(assessment=exam,institution=exam.institution,
            candidate=exam.candidate_assignments.first().candidate,attempt_number=1,
            started_at=now,expires_at=now+timedelta(hours=1),last_activity_at=now)
        before = Assessment.objects.count()
        output,error = self.execute_remote_preparation_locally(preflight_only=True)
        self.assertIn('"attempt_count": 1',output)
        self.assertIn("fixture_preflight_r0003_not_pristine",error)
        self.assertEqual(Assessment.objects.count(),before)
        self.assertNotIn("MADAAR_PREFLIGHT_READY",output)

    def test_hundred_read_only_preflight_absent_then_pristine_uses_native_history(self):
        from benchmarks.locust.prepare_r0003 import preparation_source
        script = preparation_source(100,1,read_only=True)
        before = Assessment.objects.count()
        output,error = self.execute_remote_preparation_locally(script=script)
        self.assertEqual(error,"")
        self.assertIn('"fixture_exists": false',output)
        self.assertIn("MADAAR_PREFLIGHT_READY",output)
        self.assertEqual(Assessment.objects.count(),before)
        self.prepare(100)
        original = Assessment.objects.get(pk=self.assessment_id)
        self.assertTrue(original.quick_configuration.enabled)
        output,error = self.execute_remote_preparation_locally(script=script)
        self.assertEqual(error,"")
        self.assertIn('"candidate_count": 100',output)
        self.assertIn('"question_count": 100',output)
        self.assertIn("MADAAR_PREFLIGHT_READY",output)
        self.assertNotIn("MADAAR_PRIVATE:",output)
        self.assertEqual(Assessment.objects.count(),before+1)
        import base64
        output,error = self.execute_remote_preparation_locally(script=preparation_source(100,1))
        self.assertEqual(error,"")
        bundle = json.loads(next(line.removeprefix("MADAAR_PRIVATE:") for line in output.splitlines()
                                 if line.startswith("MADAAR_PRIVATE:")))
        authorization = json.loads(base64.b64decode(bundle["authorization"]))
        self.assertEqual(authorization["policy"]["exam_code"],"CAPACITY-V1-100-R0001")
        self.assertEqual(len(authorization["grants"]),100)
        self.assertEqual(authorization["policy"]["exp"]-authorization["policy"]["iat"],3600)
        self.assertEqual(Assessment.objects.count(),before+1)

    def test_hundred_creation_boundary_never_resets_other_cohorts(self):
        from benchmarks.locust.prepare_r0003 import preparation_source
        def observe(command,**kwargs):
            self.assertEqual(kwargs["cohort_size"],100)
            self.assertFalse(kwargs["reset"])
            self.assertEqual(os.environ["MADAAR_CAPACITY_FIXTURES_ALLOWED"],"1")
            raise RuntimeError("stop before local mutation")
        _,error = self.execute_remote_preparation_locally(
            script=preparation_source(100,1),creation_observer=observe)
        self.assertIn("fixture_creation_failed",error)
        self.assertEqual(Assessment.objects.count(),1)
        self.assertTrue(Assessment.objects.get(pk=self.assessment_id).quick_configuration.enabled)

    def test_hundred_reconciliation_queries_real_schema_and_rejects_fifty(self):
        from benchmarks.locust.run_r0003 import REMOTE_RECONCILE
        from benchmarks.locust.scenario import save_digest
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from contextlib import redirect_stdout
        self.prepare(100)
        output = io.StringIO()
        connection.queries_log.clear()
        with patch.dict(os.environ,{"RAILWAY_ENVIRONMENT_NAME":"staging",
                "RAILWAY_SERVICE_NAME":"school-assessment-platform",
                "DJANGO_SETTINGS_MODULE":"config.settings.benchmark_staging"}), \
                CaptureQueriesContext(connection) as queries,redirect_stdout(output):
            exec(REMOTE_RECONCILE,{"COHORT":100,"EXAM_CODE":"CAPACITY-V1-100-R0001",
                                  "EXPECTED_SAVES":{},"save_digest":save_digest})
        report = json.loads(output.getvalue().removeprefix("RECONCILIATION:"))
        self.assertEqual(report["attempt_count"],0)
        self.assertFalse(report["expected_candidates_match"])
        self.assertGreater(len(queries),0)
        self.assertTrue(all(q["sql"].lstrip().upper().startswith("SELECT") for q in queries))

    def test_bounded_reconciliation_digest_binds_actual_answers_and_attempt_ids(self):
        from datetime import timedelta
        from contextlib import redirect_stdout
        from attempts.models import Answer,AnswerSelection
        from benchmarks.locust.run_r0003 import reconciliation_source
        from benchmarks.locust.scenario import save_digest
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        self.prepare(100)
        exam = Assessment.objects.get(quick_configuration__exam_code="CAPACITY-V1-100-R0001")
        now = timezone.now()
        attempt = Attempt.objects.create(assessment=exam,institution=exam.institution,
            candidate=exam.candidate_assignments.first().candidate,attempt_number=1,
            started_at=now,expires_at=now+timedelta(hours=1),last_activity_at=now)
        question = exam.assessment_questions.first().question
        option = question.options.first()
        answer = Answer.objects.create(attempt=attempt,question=question,answered_at=now)
        AnswerSelection.objects.create(answer=answer,option=option)
        good = {str(attempt.pk):{"count":1,"digest":save_digest({question.pk:[option.pk]})}}
        changed = {str(attempt.pk):{"count":1,"digest":save_digest({question.pk:[option.pk+10000]})}}
        swapped = {str(attempt.pk+10000):good[str(attempt.pk)]}
        for evidence,mismatch,complete in ((good,0,True),(changed,1,True),(swapped,1,True),({},1,False)):
            output = io.StringIO()
            connection.queries_log.clear()
            with patch.dict(os.environ,{"RAILWAY_ENVIRONMENT_NAME":"staging",
                    "RAILWAY_SERVICE_NAME":"school-assessment-platform",
                    "DJANGO_SETTINGS_MODULE":"config.settings.benchmark_staging"}), \
                    CaptureQueriesContext(connection) as queries,redirect_stdout(output):
                exec(reconciliation_source({"save_evidence":evidence},100,"CAPACITY-V1-100-R0001"),{})
            report = json.loads(output.getvalue().removeprefix("RECONCILIATION:"))
            self.assertEqual(report["acknowledged_save_mismatches"],mismatch)
            self.assertEqual(report["save_evidence_complete"],complete)
            self.assertGreater(len(queries),0)
            self.assertTrue(all(q["sql"].lstrip().upper().startswith("SELECT") for q in queries))
        from benchmarks.locust.prepare_r0003 import preparation_source
        output,error = self.execute_remote_preparation_locally(script=preparation_source(100,1,read_only=True))
        self.assertIn('"attempt_count": 1',output)
        self.assertIn("fixture_preflight_target_not_pristine",error)

    def test_manifest_schema_counts_namespace_and_one_time_pins(self):
        rows = self.original_manifest
        self.assertEqual(len(rows), 50)
        self.assertTrue(all(set(row) == {"candidate_label", "exam_code", "candidate_id", "pin"} for row in rows))
        self.assertEqual(len({row["candidate_id"] for row in rows}), 50)
        self.assertEqual(len({row["candidate_label"] for row in rows}), 50)
        self.assertEqual({row["exam_code"] for row in rows}, {"CAPACITY-V1-050-R0001"})
        self.assertEqual(rows[0]["candidate_id"], "CAP0001")
        self.assertFalse(Candidate.objects.exclude(user__isnull=True).exists())
        self.assertFalse(Candidate.objects.filter(candidate_id="TEST001").exists())
        for row in rows:
            credential = QuickExamCredential.objects.get(configuration__exam_code=row["exam_code"],
                                                         candidate__candidate_id=row["candidate_id"])
            self.assertTrue(verify_credential(credential, row["pin"]))
            self.assertNotEqual(credential.pin_hash, row["pin"])
            self.assertNotIn(row["pin"], self.original_output)

    def test_hundred_has_separate_assessment_and_exact_eligibility(self):
        with patch.object(seed, "generate_credential", wraps=generate_credential) as issue:
            output = self.prepare(100)
        self.assertEqual(issue.call_count, 100)
        rows = json.loads(self.manifest_file(100).read_text())
        self.assertEqual(len(rows), 100)
        assessment = Assessment.objects.get(quick_configuration__exam_code=rows[0]["exam_code"])
        self.assertNotEqual(assessment.pk, self.assessment_id)
        self.assertEqual(assessment.candidate_assignments.count(), 100)
        self.assertEqual(assessment.quick_configuration.credentials.count(), 100)
        self.assertEqual(assessment.assessment_questions.count(), 100)
        self.assertEqual(Candidate.objects.filter(institution_id=self.institution_id).count(), 100)
        self.assertEqual(Question.objects.count(), 100)
        old = Assessment.objects.get(pk=self.assessment_id)
        self.assertTrue(old.quick_configuration.enabled)
        self.assertEqual(old.candidate_assignments.count(), 50)
        self.assertFalse(Attempt.objects.exists())
        self.assertTrue(all(row["pin"] not in output for row in rows))

    def test_unsupported_cohort_is_rejected_before_mutation(self):
        count = Assessment.objects.count()
        with self.assertRaises(CommandError):
            call_command("seed_capacity_benchmark", cohort_size=101, stdout=io.StringIO())
        self.assertEqual(Assessment.objects.count(), count)

    def test_normal_rerun_does_not_change_credentials_or_assessment(self):
        hashes = list(QuickExamCredential.objects.order_by("pk").values_list("pk", "pin_hash", "version"))
        with self.assertRaisesMessage(CommandError, "explicit --reset"):
            self.prepare()
        self.assertEqual(list(QuickExamCredential.objects.order_by("pk").values_list("pk", "pin_hash", "version")), hashes)
        self.assertEqual(Assessment.objects.count(), 1)

    def test_reset_creates_new_generation_and_preserves_old_manifest(self):
        old_path = self.manifest_file(50)
        old_path.parent.mkdir(parents=True)
        old_bytes = json.dumps(self.original_manifest).encode()
        old_path.write_bytes(old_bytes)
        hashes = list(QuickExamCredential.objects.order_by("pk").values_list("pk", "pin_hash", "version"))
        self.prepare(50, reset=True)
        self.assertEqual(old_path.read_bytes(), old_bytes)
        rows = json.loads(self.manifest_file(50, 2).read_text())
        self.assertEqual(len(rows), 50)
        self.assertEqual({row["exam_code"] for row in rows}, {"CAPACITY-V1-050-R0002"})
        old = Assessment.objects.get(pk=self.assessment_id)
        self.assertFalse(old.quick_configuration.enabled)
        self.assertEqual(list(QuickExamCredential.objects.filter(pk__in=[row[0] for row in hashes]).order_by("pk")
                              .values_list("pk", "pin_hash", "version")), hashes)
        self.assertFalse(Attempt.objects.exists())

    def test_reset_preserves_prior_attempts_results_and_revokes_only_old_access(self):
        row = self.original_manifest[0]
        session, token = verify_and_create_session(row["exam_code"], row["candidate_id"], row["pin"])
        attempt, _ = start_access_attempt(resolve_session(token=token))
        completed, _ = finalize_attempt(attempt.pk, reason=CompletionReason.MANUAL)
        result_id = completed.result.pk
        self.prepare(50, reset=True)
        self.assertTrue(Attempt.objects.filter(pk=attempt.pk, status="submitted").exists())
        self.assertEqual(Attempt.objects.get(pk=attempt.pk).result.pk, result_id)
        session.refresh_from_db()
        self.assertIsNotNone(session.revoked_at)
        fresh = Assessment.objects.get(quick_configuration__exam_code="CAPACITY-V1-050-R0002")
        self.assertFalse(fresh.attempts.exists())

    def foreign_fixture(self):
        institution = Institution.objects.create(name="Other Test Institution", slug="other-test")
        actor = get_user_model().objects.create_user("other-actor@example.invalid", password=None)
        InstitutionMembership.objects.create(institution=institution, user=actor, role="institution_admin")
        subject = Subject.objects.create(institution=institution, name="Other", code="OTHER")
        candidate = Candidate.objects.create(institution=institution, candidate_id="REAL001",
                                             first_name="Other", last_name="Candidate")
        data = seed.question_data(1)
        data.update(text="Other tenant question", source="other", subject=subject.pk)
        serializer = QuestionSerializer(data=data, context={"institution": institution, "request": SimpleNamespace(user=actor)})
        serializer.is_valid(raise_exception=True)
        question = serializer.save()
        DomainSeed()._approve_question(question, actor)
        from datetime import timedelta
        assessment = Assessment.objects.create(institution=institution, subject=subject, title="Other exam",
            created_by=actor, candidate_access="access_code", duration_minutes=60,
            start_at=timezone.now()-timedelta(minutes=5), end_at=timezone.now()+timedelta(days=1))
        AssessmentQuestion.objects.create(assessment=assessment, question=question, order=1, marks="1.00")
        AssessmentCandidate.objects.create(assessment=assessment, candidate=candidate, assigned_by=actor)
        DomainSeed()._schedule_assessment(assessment, actor)
        configuration, _ = configure_quick_access(assessment, actor, exam_code="OTHER-EXAM", enabled=True)
        credential, pin = generate_credential(configuration, candidate, actor)
        session, token = verify_and_create_session(configuration.exam_code, candidate.candidate_id, pin)
        attempt, _ = start_access_attempt(resolve_session(token=token))
        return institution, actor, subject, question, candidate, assessment, configuration, credential, attempt, session

    def test_reset_cannot_change_foreign_candidate_assessment_credential_or_attempt(self):
        objects = self.foreign_fixture()
        completed, _ = finalize_attempt(objects[-2].pk, reason=CompletionReason.MANUAL)
        result = completed.result
        before = [type(obj).objects.filter(pk=obj.pk).values().get() for obj in objects]
        result_before = type(result).objects.filter(pk=result.pk).values().get()
        for cohort, reset in [(100, False), (50, True)]:
            self.prepare(cohort, reset=reset)
            self.assertEqual([type(obj).objects.filter(pk=obj.pk).values().get() for obj in objects], before)
            self.assertEqual(type(result).objects.filter(pk=result.pk).values().get(), result_before)
            self.assertTrue(session_is_current(objects[-1]))

    def test_reserved_candidate_collision_is_never_adopted_or_changed(self):
        Candidate.objects.create(institution_id=self.institution_id, candidate_id="CAP0051",
                                 first_name="Not", last_name="Synthetic")
        with self.assertRaisesMessage(CommandError, "exclusively synthetic"):
            self.prepare(100)
        self.assertEqual(Candidate.objects.get(candidate_id="CAP0051").first_name, "Not")
        self.assertEqual(Assessment.objects.count(), 1)

    def test_reset_refuses_foreign_assignment_inside_reserved_assessment(self):
        # Corrupted test state is inserted only into the isolated test DB.
        foreign = Institution.objects.create(name="Other", slug="other-corruption")
        candidate = Candidate.objects.create(institution=foreign, candidate_id="OTHER", first_name="Other", last_name="Candidate")
        row = AssessmentCandidate(assessment_id=self.assessment_id, candidate=candidate,
                                  assigned_by=get_user_model().objects.get(email=seed.ACTOR_EMAIL))
        AssessmentCandidate.objects.bulk_create([row])
        with self.assertRaisesMessage(CommandError, "not exclusively synthetic"):
            self.prepare(50, reset=True)
        self.assertTrue(Assessment.objects.get(pk=self.assessment_id).quick_configuration.enabled)

    def test_reset_without_existing_owned_cohort_refused(self):
        with self.assertRaisesMessage(CommandError, "No owned cohort fixture"):
            self.prepare(100, reset=True)

    def test_default_disabled_without_debug_or_opt_in(self):
        with override_settings(DEBUG=False), self.assertRaises(CommandError):
            self.prepare(100)

    def test_explicit_staging_opt_in_without_debug_is_supported(self):
        with override_settings(DEBUG=False), patch.dict(os.environ, {"MADAAR_CAPACITY_FIXTURES_ALLOWED": "true"}):
            self.prepare(100)
        self.assertEqual(Assessment.objects.count(), 2)

    def test_production_hosts_refused_even_with_opt_in(self):
        for host in seed.PRODUCTION_HOSTS:
            with self.subTest(host=host), override_settings(ALLOWED_HOSTS=[host]), \
                    patch.dict(os.environ, {"MADAAR_CAPACITY_FIXTURES_ALLOWED": "true"}), self.assertRaises(CommandError):
                self.prepare(100)
        self.assertEqual(Assessment.objects.count(), 1)

    def test_production_database_identity_refused(self):
        with patch.dict(settings.DATABASES["default"], {"NAME": "madaar_production"}), self.assertRaises(CommandError):
            self.prepare(100)
        self.assertEqual(Assessment.objects.count(), 1)

    def test_production_runtime_refused_even_with_opt_in(self):
        with patch.dict(os.environ, {"RAILWAY_ENVIRONMENT_NAME": "production", "MADAAR_CAPACITY_FIXTURES_ALLOWED": "true"}), \
                self.assertRaises(CommandError):
            self.prepare(100)

    def test_protected_institutions_coexist_unchanged_during_creation_and_reset(self):
        # These records existed before the initial 50-candidate fixture was seeded.
        def assert_unchanged():
            for before in self.protected_institutions:
                self.assertEqual(Institution.objects.filter(pk=before["id"]).values().get(), before)

        assert_unchanged()
        self.assertEqual(Assessment.objects.get(pk=self.assessment_id).candidate_assignments.count(), 50)
        self.prepare(100)
        assert_unchanged()
        self.prepare(50, reset=True)
        assert_unchanged()

    def test_reserved_institution_identity_collision_refuses_without_mutation(self):
        for field, value in [("address", "Unrelated institution"), ("name", "ACTIVUS"),
                             ("slug", "unrelated-institution")]:
            with self.subTest(field=field):
                institution = Institution.objects.get(pk=self.institution_id)
                original = getattr(institution, field)
                Institution.objects.filter(pk=institution.pk).update(**{field: value})
                before = Institution.objects.filter(pk=institution.pk).values().get()
                with self.assertRaisesMessage(CommandError, "not owned by this generator"):
                    self.prepare(100)
                self.assertEqual(Institution.objects.filter(pk=institution.pk).values().get(), before)
                self.assertEqual(Assessment.objects.count(), 1)
                self.assertEqual(QuickExamCredential.objects.count(), 50)
                Institution.objects.filter(pk=institution.pk).update(**{field: original})

    def test_manifest_destination_is_never_overwritten_and_failure_rolls_back(self):
        path = self.manifest_file(100)
        path.parent.mkdir(parents=True)
        path.write_text("unrelated private content")
        with self.assertRaisesMessage(CommandError, "no file will be overwritten"):
            self.prepare(100)
        self.assertEqual(path.read_text(), "unrelated private content")
        self.assertEqual(Assessment.objects.count(), 1)
        self.assertEqual(Candidate.objects.count(), 50)

    def test_staging_write_failure_rolls_back_new_cohort(self):
        with patch.object(seed, "stage_manifest", side_effect=OSError("private failure")), self.assertRaises(CommandError):
            self.prepare(100)
        self.assertEqual(Assessment.objects.count(), 1)
        self.assertEqual(QuickExamCredential.objects.count(), 50)

    def test_private_paths_are_gitignored(self):
        root = Path(__file__).resolve().parents[1]
        try:
            result = subprocess.run(["git", "check-ignore", "--no-index", "-q", "benchmarks/.capacity/quick_exam_50.json"],
                                    cwd=root, capture_output=True, timeout=5)
        except FileNotFoundError:
            self.skipTest("Git unavailable for ignore verification.")
        self.assertEqual(result.returncode, 0)
