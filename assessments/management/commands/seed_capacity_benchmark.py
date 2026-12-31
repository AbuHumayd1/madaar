"""Isolated capacity fixtures; never run as part of the HTTP harness."""
import json
import os
import re
import tempfile
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import APIException

from assessments.models import Assessment, AssessmentCandidate, AssessmentQuestion, QuickExamCredential
from assessments.quick_services import configure_quick_access, generate_credential
from attempts.services import _validate_assessment_for_candidate
from audit.models import AuditEvent
from audit.services import record_event
from candidates.models import Candidate
from institutions.models import Institution
from questions.models import Question, Topic
from questions.serializers import QuestionSerializer
from subjects.models import Subject
from tenants.models import InstitutionMembership
from .seed_demo_assessment import Command as DomainSeed

SLUG = "madaar-capacity-benchmark-v1"
NAME = "Madaar Capacity Benchmark"
MARKER = "Synthetic capacity fixture owned by seed_capacity_benchmark v1."
EMAIL = "capacity-fixture@example.invalid"
ACTOR_EMAIL = "capacity-actor@example.invalid"
SOURCE = "Synthetic capacity fixture: seed_capacity_benchmark/v1"
SUBJECT_CODE = "MADAAR-CAPACITY-V1"
SUBJECT_NAME = "Synthetic Capacity Workload"
TOPIC_NAME = "Synthetic Objective Questions"
PREFIX = "Madaar Capacity V1"
PRODUCTION_HOSTS = {"madaar.pages.dev", "madaar-api.onrender.com", "madaar-production.example.invalid"}
COHORTS = (10, 50, 100)
CI_SCALED_COHORTS = (500, 1000, 2500, 5000)


def allowed_cohorts():
    # The existing hosted/staging and development ceilings remain unchanged.
    # Larger fixtures are permitted only by the dedicated disposable CI module.
    db = settings.DATABASES["default"]
    if (getattr(settings, "SETTINGS_MODULE", "") == "benchmarks.ci_capacity_settings"
            and os.getenv("GITHUB_ACTIONS") == "true"
            and os.getenv("GITHUB_REPOSITORY", "").casefold() == "abuhumayd1/madaar"
            and os.getenv("MADAAR_CI_SCALED_CAPACITY") == "1"
            and str(db.get("HOST")) == "127.0.0.1"
            and str(db.get("NAME")) == "madaar_capacity_ci"):
        return COHORTS + CI_SCALED_COHORTS
    return COHORTS



def safety_guard():
    opt_in = os.getenv("MADAAR_CAPACITY_FIXTURES_ALLOWED", "").strip().lower() in {"1", "true", "yes"}
    if not settings.DEBUG and not opt_in:
        raise CommandError("Capacity fixtures require DEBUG=True or explicit isolated-staging opt-in.")
    if str(getattr(settings, "SETTINGS_MODULE", "")).endswith(".production") and not opt_in:
        raise CommandError("Production settings require isolated-staging opt-in; known production remains forbidden.")
    if os.getenv("RAILWAY_ENVIRONMENT_NAME", "").strip().casefold() == "production":
        raise CommandError("Capacity fixtures are forbidden in a production environment.")
    values = list(settings.ALLOWED_HOSTS)
    for setting in ("CSRF_TRUSTED_ORIGINS", "CORS_ALLOWED_ORIGINS"):
        values.extend(getattr(settings, setting, ()))
    values.append(os.getenv("RAILWAY_PUBLIC_DOMAIN", ""))
    for value in values:
        host = urlsplit(value if "://" in value else "//" + value).hostname or ""
        if host.lower().rstrip(".") in PRODUCTION_HOSTS or host.lower().rstrip(".").endswith(".madaar.pages.dev"):
            raise CommandError("Known production hosts are forbidden, including with opt-in.")
    database = settings.DATABASES["default"]
    for field in ("HOST", "NAME"):
        identity = str(database.get(field, "")).lower()
        known = os.getenv("MADAAR_PRODUCTION_DATABASE_" + field, "").strip().lower()
        if (known and identity == known) or re.search(r"(^|[._-])(prod|production|activus|masar)([._-]|$)", identity):
            raise CommandError("Known production database identity is forbidden.")
    # Institution coexistence is safe; ownership is checked at each mutation boundary.


def question_data(number):
    kind = (Question.Type.MULTIPLE_CHOICE, Question.Type.MULTIPLE_SELECT, Question.Type.TRUE_FALSE)[(number-1) % 3]
    if kind == Question.Type.MULTIPLE_CHOICE:
        prompt = f"What is {number} + 1?"
        options = [(str(number+1), True), (str(number+2), False), (str(number+3), False), (str(number+4), False)]
    elif kind == Question.Type.MULTIPLE_SELECT:
        prompt = "Select the even numbers."
        options = [("2", True), ("3", False), ("4", True), ("5", False)]
    else:
        prompt = f"{number} + {number} equals {number*2}."
        options = [("True", True), ("False", False)]
    return {
        "text": f"MADAAR CAPACITY V1 Q{number:04d}: {prompt}",
        "question_type": kind, "difficulty": Question.Difficulty.EASY, "marks": "1.00",
        "source": SOURCE, "explanation": "Synthetic benchmark content, not educational assessment material.",
        "learning_objective": "Exercise the objective examination engine.",
        "options": [{"text": text, "is_correct": correct, "order": order}
                    for order, (text, correct) in enumerate(options, 1)],
    }


def private_directory():
    base = Path(settings.BASE_DIR).resolve()
    parent = base / "benchmarks"
    directory = parent / ".capacity"
    if parent.is_symlink() or directory.is_symlink():
        raise CommandError("Private manifest directories must not be symlinks.")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    if directory.resolve() != directory:
        raise CommandError("Private manifest directory escaped its reserved location.")
    return directory


def stage_manifest(directory, rows):
    descriptor, name = tempfile.mkstemp(prefix=".capacity-", suffix=".json.tmp", dir=directory)
    path = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(rows, stream, ensure_ascii=True, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path


def publish_manifest(staged, destination):
    try:
        # Same-directory hard link atomically publishes without overwriting.
        # An unsupported filesystem fails safely rather than replacing a file.
        os.link(staged, destination)
    except OSError:
        raise CommandError("Fixture committed but manifest publication failed; use explicit --reset for a new generation.") from None
    finally:
        staged.unlink(missing_ok=True)


class Command(BaseCommand):
    help = "Create isolated synthetic Quick Exam capacity data and a private PIN manifest. Never starts attempts."

    def add_arguments(self, parser):
        parser.add_argument("--cohort-size", required=True, type=int, choices=allowed_cohorts())
        parser.add_argument("--reset", action="store_true",
                            help="Explicitly retire this cohort's previous Quick access and create a fresh generation; history is retained.")

    def handle(self, *args, **options):
        cohort = options["cohort_size"]
        if type(cohort) is not int or cohort not in allowed_cohorts():
            raise CommandError("Cohort is outside the permitted environment-specific limits.")
        safety_guard()
        staged, registered = None, False
        try:
            with transaction.atomic():
                institution = self._institution()
                actor = self._actor(institution)
                subject, topic = self._content(institution)
                previous = self._history(institution, subject, actor, cohort)
                if previous and not options["reset"]:
                    raise CommandError("Fixture already exists. One-time PINs are not recoverable; use explicit --reset for a fresh generation.")
                if options["reset"] and not previous:
                    raise CommandError("No owned cohort fixture exists to reset.")
                generation = len(previous) + 1
                if generation > 9999:
                    raise CommandError("Fixture generation limit reached.")
                candidates = self._candidates(institution, cohort)
                questions = self._questions(institution, subject, topic, actor)
                if previous:
                    # Validate every old generation before disabling only the latest.
                    self._assert_history(previous, candidates, questions, actor, cohort)
                    configure_quick_access(previous[-1], actor, enabled=False)
                assessment = self._assessment(institution, subject, actor, candidates, questions, cohort, generation)
                code = f"CAPACITY-V1-{cohort:03d}-R{generation:04d}"
                configuration, _ = configure_quick_access(assessment, actor, exam_code=code, enabled=True)
                rows = []
                for number, candidate in enumerate(candidates, 1):
                    _, pin = generate_credential(configuration, candidate, actor)
                    rows.append({"candidate_label": f"capacity-{cohort:03d}-{number:04d}",
                                 "exam_code": configuration.exam_code, "candidate_id": candidate.candidate_id, "pin": pin})
                    _validate_assessment_for_candidate(assessment, candidate, timezone.now(), access_mode="quick")
                directory = private_directory()
                filename = f"quick_exam_{cohort}.json" if generation == 1 else f"quick_exam_{cohort}_r{generation:04d}.json"
                destination = directory / filename
                if destination.exists() or destination.is_symlink():
                    raise CommandError("Manifest destination already exists; no file will be overwritten.")
                staged = stage_manifest(directory, rows)
                transaction.on_commit(lambda: publish_manifest(staged, destination))
                registered = True
        except CommandError:
            registered = False
            raise
        except (DjangoValidationError, APIException, IntegrityError):
            registered = False
            raise CommandError("Capacity fixture failed domain validation; database changes were rolled back.") from None
        except OSError:
            registered = False
            raise CommandError("Private manifest staging failed; database changes were rolled back.") from None
        except Exception:
            registered = False
            raise CommandError("Fixture preparation failed; no manifest published. Inspect fixture state before an explicit reset.") from None
        finally:
            if staged is not None and not registered:
                staged.unlink(missing_ok=True)
        self.stdout.write(f"Institution: {institution.name}")
        self.stdout.write(f"Assessment: {assessment.pk} — {assessment.title}")
        self.stdout.write(f"Exam code: {configuration.exam_code}")
        self.stdout.write(f"Candidates: {cohort}")
        self.stdout.write("Questions: 100")
        self.stdout.write(f"Manifest: {destination}")
        self.stdout.write("Fixture ready: YES")

    def _institution(self):
        matches = list(Institution.objects.select_for_update().filter(Q(slug=SLUG) | Q(name=NAME) | Q(email=EMAIL))[:2])
        if matches:
            if len(matches) != 1:
                raise CommandError("Synthetic institution identity is ambiguous.")
            institution = matches[0]
            if (institution.slug != SLUG or institution.name != NAME or institution.address != MARKER or
                    institution.email != EMAIL or not institution.is_active or institution.workspace_mode != "full_workspace"):
                raise CommandError("Reserved institution identity is not owned by this generator.")
            return institution
        institution = Institution(name=NAME, slug=SLUG, address=MARKER, email=EMAIL, institution_type="other")
        institution.full_clean()
        institution.save()
        return institution

    def _actor(self, institution):
        User = get_user_model()
        actor = User.objects.select_for_update().filter(email__iexact=ACTOR_EMAIL).first()
        if actor:
            if (actor.first_name != "Capacity" or actor.last_name != "Fixture Actor" or actor.has_usable_password()
                    or actor.is_staff or actor.is_superuser or not actor.is_active):
                raise CommandError("Reserved actor identity is not a safe synthetic actor.")
            memberships = list(InstitutionMembership.objects.filter(user=actor))
            if (len(memberships) != 1 or memberships[0].institution_id != institution.pk or
                    memberships[0].role != "institution_admin" or not memberships[0].is_active):
                raise CommandError("Synthetic actor membership is not exclusively owned by this fixture.")
            return actor
        actor = User.objects.create_user(ACTOR_EMAIL, password=None, first_name="Capacity", last_name="Fixture Actor")
        membership = InstitutionMembership(user=actor, institution=institution, role="institution_admin")
        membership.full_clean()
        membership.save()
        record_event(institution=institution, actor=actor, event_type=AuditEvent.Type.MEMBERSHIP_CHANGED,
                     resource=membership, metadata={"action": "capacity_fixture_actor_created", "role": "institution_admin"})
        return actor

    def _content(self, institution):
        subject = Subject.objects.filter(institution=institution, code=SUBJECT_CODE).first()
        if subject is None:
            subject = Subject(institution=institution, name=SUBJECT_NAME, code=SUBJECT_CODE, description=MARKER)
            subject.full_clean()
            subject.save()
        if subject.name != SUBJECT_NAME or subject.description != MARKER or subject.owner_scope != "institution" or not subject.is_active:
            raise CommandError("Reserved subject is not owned by this fixture.")
        topic = Topic.objects.filter(institution=institution, subject=subject, name=TOPIC_NAME).first()
        if topic is None:
            topic = Topic(institution=institution, subject=subject, name=TOPIC_NAME, description=MARKER)
            topic.full_clean()
            topic.save()
        if topic.description != MARKER or topic.parent_id or not topic.is_active or topic.owner_scope != "institution":
            raise CommandError("Reserved topic is not owned by this fixture.")
        return subject, topic

    def _history(self, institution, subject, actor, cohort):
        prefix = f"{PREFIX} / {cohort:03d} / "
        assessments = list(Assessment.objects.filter(institution=institution, title__startswith=prefix).order_by("pk"))
        for generation, assessment in enumerate(assessments, 1):
            if (assessment.title != prefix + f"R{generation:04d}" or
                    assessment.description != MARKER or assessment.subject_id != subject.pk or
                    assessment.created_by_id != actor.pk or assessment.duration_minutes != 60 or
                    assessment.attempt_limit != 1 or assessment.candidate_access != "access_code" or assessment.group_id or
                    assessment.status != "scheduled" or assessment.pass_mark != Decimal("50.00") or
                    assessment.reviewed_by_id != actor.pk or assessment.approved_by_id != actor.pk):
                raise CommandError("Reserved assessment history contains foreign or unexpected data.")
        return assessments

    def _candidates(self, institution, cohort):
        candidates = []
        for number in range(1, cohort+1):
            code, last = f"CAP{number:04d}", f"Benchmark {number:04d}"
            candidate = Candidate.objects.filter(institution=institution, candidate_id=code).first()
            if candidate is None:
                candidate = Candidate(institution=institution, candidate_id=code, first_name="Capacity", last_name=last)
                candidate.full_clean()
                candidate.save()
            if (candidate.first_name != "Capacity" or candidate.last_name != last or candidate.user_id or
                    candidate.status != "active" or candidate.email or candidate.phone or candidate.date_of_birth):
                raise CommandError("Reserved candidate identity is not exclusively synthetic; no candidate was changed.")
            candidates.append(candidate)
        return candidates

    def _questions(self, institution, subject, topic, actor):
        questions = []
        workflow = DomainSeed()
        for number in range(1, 101):
            data = question_data(number)
            matches = Question.objects.filter(institution=institution, text=data["text"])
            if matches.count() > 1:
                raise CommandError("Reserved question identity is ambiguous.")
            question = matches.first()
            if question is None:
                serializer = QuestionSerializer(data={**data, "subject": subject.pk, "topic": topic.pk},
                    context={"institution": institution, "request": SimpleNamespace(user=actor)})
                serializer.is_valid(raise_exception=True)
                question = serializer.save()
                workflow._approve_question(question, actor)
            expected = [(option["text"], option["is_correct"], option["order"]) for option in data["options"]]
            if (question.source != SOURCE or question.subject_id != subject.pk or question.topic_id != topic.pk or
                    question.created_by_id != actor.pk or question.reviewed_by_id != actor.pk or
                    question.status != "approved" or not question.content_locked or not question.available_for_new_assessments or
                    question.question_type != data["question_type"] or question.marks != Decimal("1.00") or question.media.exists() or
                    list(question.options.order_by("order").values_list("text", "is_correct", "order")) != expected):
                raise CommandError("Reserved question is not a matching approved synthetic revision.")
            question.full_clean()
            question.validate_objective_options()
            questions.append(question)
        return questions

    def _assert_history(self, assessments, candidates, questions, actor, cohort):
        ids = {candidate.pk for candidate in candidates}
        pins = [(question.pk, order, Decimal("1.00")) for order, question in enumerate(questions, 1)]
        for generation, assessment in enumerate(assessments, 1):
            assignments = assessment.candidate_assignments.all()
            if (set(assignments.values_list("candidate_id", flat=True)) != ids or
                    assignments.exclude(assigned_by=actor).exists() or
                    list(assessment.assessment_questions.order_by("order").values_list("question_id", "order", "marks")) != pins or
                    assessment.attempts.exclude(candidate_id__in=ids).exists()):
                raise CommandError("Reset refused: assessment participation/configuration is not exclusively synthetic.")
            configuration = getattr(assessment, "quick_configuration", None)
            if (configuration is None or configuration.exam_code != f"CAPACITY-V1-{cohort:03d}-R{generation:04d}" or
                    set(configuration.credentials.values_list("candidate_id", flat=True)) != ids or
                    configuration.credentials.exclude(issued_by=actor).exists()):
                raise CommandError("Reset refused: credentials are not exclusively owned by this cohort.")

    def _assessment(self, institution, subject, actor, candidates, questions, cohort, generation):
        now = timezone.now()
        assessment = Assessment(institution=institution, subject=subject, created_by=actor,
            title=f"{PREFIX} / {cohort:03d} / R{generation:04d}", description=MARKER,
            assessment_type=Assessment.Type.TRAINING_ASSESSMENT, candidate_access=Assessment.CandidateAccess.ACCESS_CODE,
            duration_minutes=60, attempt_limit=1, resume_allowed=True, pass_mark=Decimal("50.00"),
            start_at=now-timedelta(minutes=5), end_at=now+timedelta(days=7),
            randomize_questions=True, randomize_options=True)
        assessment.full_clean()
        assessment.save()
        for order, question in enumerate(questions, 1):
            row = AssessmentQuestion(assessment=assessment, question=question, order=order, marks=Decimal("1.00"))
            row.full_clean()
            row.save()
        for candidate in candidates:
            row = AssessmentCandidate(assessment=assessment, candidate=candidate, assigned_by=actor)
            row.full_clean()
            row.save()
        DomainSeed()._schedule_assessment(assessment, actor)
        assessment.full_clean()
        assessment.validate_configuration(require_questions=True, require_schedule=True)
        return assessment
