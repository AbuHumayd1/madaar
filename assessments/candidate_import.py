"""Atomic candidate-list upload and assignment for a single draft exam."""
import uuid

from django.core import signing
from django.core.exceptions import ValidationError as ModelValidationError
from django.db import IntegrityError, transaction
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from audit.models import AuditEvent
from audit.services import record_event
from candidates.bulk_import import parse_file
from candidates.models import Candidate
from candidates.serializers import CandidateSerializer
from institutions.models import Institution
from institutions.teaching_access import is_institution_teacher

from .assessment_events import audit_assessment
from .models import Assessment, AssessmentCandidate
from .permissions import CanManageAssessment
from .setup_views import SetupView

SALT = "exam-candidate-import-v1"


def identity(value):
    return " ".join(value.split()).casefold()


def validate_roster(rows, exam, request, *, generate_ids=False, lock=False):
    """Existing records are matched by explicit tenant-scoped IDs, never by name."""
    ids = {row["candidate_id"] for row in rows if row["candidate_id"]}
    lookup = Candidate.objects.filter(institution=exam.institution, candidate_id__in=ids).order_by("pk")
    if lock:
        lookup = lookup.select_for_update()
    existing = {candidate.candidate_id: candidate for candidate in lookup}
    assigned = set(exam.candidate_assignments.values_list("candidate_id", flat=True))
    seen_ids, seen_rows, result, errors = set(), set(), [], []
    for row in rows:
        fields = {key: row[key] for key in ("first_name", "last_name", "candidate_id", "email")}
        issues = {}
        signature = tuple(identity(value) for value in fields.values())
        if signature in seen_rows:
            issues["row"] = ["Duplicate candidate row."]
        seen_rows.add(signature)
        candidate_id = fields["candidate_id"]
        generated_id = row.get("generated_id", False) or (generate_ids and not candidate_id)
        if candidate_id in seen_ids:
            issues["candidate_id"] = ["Duplicate candidate ID in this file."]
        if candidate_id:
            seen_ids.add(candidate_id)
        elif generate_ids:
            fields["candidate_id"] = "C-" + uuid.uuid4().hex.upper()
        candidate = existing.get(candidate_id)
        action = "create"
        if candidate:
            if candidate.status != Candidate.Status.ACTIVE:
                issues["candidate_id"] = ["This candidate is not active."]
            if identity(fields["first_name"] + " " + fields["last_name"]) != identity(candidate.first_name + " " + candidate.last_name):
                issues["candidate_id"] = ["Candidate ID belongs to a different name. Verify the roster."]
            if fields["email"] and identity(fields["email"]) != identity(candidate.email):
                issues["email"] = ["Email does not match the existing candidate. Verify the roster."]
            action = "already_assigned" if candidate.pk in assigned else "assign"
        else:
            if generated_id and Candidate.objects.filter(
                institution=exam.institution, first_name__iexact=fields["first_name"],
                last_name__iexact=fields["last_name"],
            ).exists():
                issues["candidate_id"] = ["A candidate with this name exists. Supply their ID, or a new explicit ID for a different person."]
            serializer = CandidateSerializer(data=fields, context={"institution": exam.institution, "request": request})
            if not serializer.is_valid():
                issues.update(serializer.errors)
        candidate_pk = candidate.pk if candidate else None
        if not generate_ids and row.get("candidate_pk") != candidate_pk:
            issues["candidate_id"] = ["Candidate records changed after preview. Upload again."]
        if issues:
            errors.append({"row": row["row"], "errors": issues})
        result.append({"row": row["row"], **fields, "candidate_pk": candidate_pk, "generated_id": generated_id, "action": action})
    return result, errors


class ExamCandidateRosterView(SetupView):
    def writable_exam(self, request, pk, lock=False):
        exam = self.assessment(request, pk, write=lock)
        if (not CanManageAssessment().has_object_permission(request, self, exam)
                or is_institution_teacher(request.user, exam.institution)):
            raise PermissionDenied()
        if exam.attempts.exists():
            raise ValidationError({"detail": "Exam setup is frozen after participation starts."})
        if exam.candidate_access not in {Assessment.CandidateAccess.SPECIFIC_CANDIDATES, Assessment.CandidateAccess.ACCESS_CODE}:
            raise ValidationError({"detail": "Choose Specific Candidates before adding candidates."})
        return exam


class ExamCandidateImportPreviewView(ExamCandidateRosterView):
    def post(self, request, assessment_pk):
        exam = self.writable_exam(request, assessment_pk)
        rows, errors = validate_roster(parse_file(request.FILES.get("file")), exam, request, generate_ids=True)
        token = None if errors else signing.dumps({
            "rows": rows, "assessment": exam.pk, "institution": exam.institution_id, "actor": request.user.pk,
        }, salt=SALT, compress=True)
        return Response({"rows": rows, "errors": errors, "count": len(rows), "token": token},
                        headers={"Cache-Control": "no-store, private"})


class ExamCandidateImportConfirmView(ExamCandidateRosterView):
    @transaction.atomic
    def post(self, request, assessment_pk):
        exam = self.writable_exam(request, assessment_pk)
        try:
            data = signing.loads(request.data.get("token"), salt=SALT, max_age=1800)
            if (data["assessment"], data["institution"], data["actor"]) != (exam.pk, exam.institution_id, request.user.pk):
                raise signing.BadSignature()
            rows = data["rows"]
        except (signing.BadSignature, TypeError, KeyError):
            raise ValidationError({"token": "Preview expired or invalid for this exam/workspace/account. Upload again."})
        # Serialize with roster creation; lock candidates before the assessment,
        # consistent with candidate assignments and Quick access.
        Institution.objects.select_for_update().get(pk=exam.institution_id)
        try:
            checked, errors = validate_roster(rows, exam, request, lock=True)
            exam = self.writable_exam(request, assessment_pk, lock=True)
            if errors:
                raise ValidationError({"detail": "Import failed validation. No candidates created or assigned.", "errors": errors})
            created_count = added_count = 0
            for row in checked:
                if row["candidate_pk"] is None:
                    serializer = CandidateSerializer(
                        data={key: row[key] for key in ("first_name", "last_name", "candidate_id", "email")},
                        context={"institution": exam.institution, "request": request},
                    )
                    serializer.is_valid(raise_exception=True)
                    candidate = serializer.save(institution=exam.institution)
                    created_count += 1
                else:
                    candidate = Candidate.objects.get(pk=row["candidate_pk"], institution=exam.institution)
                assignment, created = AssessmentCandidate.objects.get_or_create(
                    assessment=exam, candidate=candidate, defaults={"assigned_by": request.user})
                if created:
                    added_count += 1
                    audit_assessment(assignment, request.user, "assessment_candidate_assigned", candidate_id=candidate.pk)
            if created_count:
                record_event(institution=exam.institution, actor=request.user, event_type=AuditEvent.Type.MEMBERSHIP_CHANGED,
                             resource=exam.institution, metadata={"action": "candidates_imported", "count": created_count})
        except (IntegrityError, ModelValidationError):
            raise ValidationError({"detail": "Candidate records changed. No candidates created or assigned. Upload again."})
        return Response({"created_count": created_count, "added_count": added_count,
                         "assigned_count": exam.candidate_assignments.count()}, status=201,
                        headers={"Cache-Control": "no-store, private"})
