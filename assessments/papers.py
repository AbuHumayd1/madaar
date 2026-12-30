"""Shared, bounded teacher-paper preview and atomic Quick Exam publication."""
import base64
import hashlib
import io
import json
import secrets
from types import SimpleNamespace

from django.core.exceptions import ValidationError as ModelError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from candidates.models import Candidate
from institutions.models import Institution
from institutions.workspace_access import require_result_release
from questions.answer_keys import valid_labels
from questions.docx_parser import parse_docx
from questions.pdf_extraction import extract_pdf, PdfExtractionError
from questions.serializers import QuestionSerializer
from questions.workflow import bulk_approve_questions
from subjects.models import Subject
from .assessment_events import audit_assessment
from .models import Assessment, AssessmentQuestion, AssessmentCandidate, QuickPublication
from .quick_services import _authorize, configure_quick_access, generate_credential


def preview(data):
    ext = data.get("format")
    body = data.get("content")
    if ext not in ("docx", "pdf") or not isinstance(body, str) or len(body) > 2097152:
        raise ValidationError("Use a DOCX or text PDF up to 1.5 MB.")
    try:
        upload = SimpleUploadedFile("paper." + ext, base64.b64decode(body, validate=True))
    except ValueError:
        raise ValidationError("Invalid upload.")
    warnings = []
    if ext == "pdf":
        from docx import Document
        try:
            pages = extract_pdf(upload)["pages"]
        except PdfExtractionError:
            raise ValidationError("Use a readable text PDF or export the paper to Word.")
        document = Document()
        for page in pages:
            for line in page["text"].splitlines():
                if line.strip():
                    document.add_paragraph(line)
        buffer = io.BytesIO()
        document.save(buffer)
        upload = SimpleUploadedFile("paper.docx", buffer.getvalue())
        warnings.append("PDF text only. Check line breaks, symbols and diagrams against the original.")
    doc, assets = parse_docx(upload, inline_keys=True)
    if assets or doc["summary"]["unsupported_objects_detected"] or doc["summary"]["media_detected"]:
        raise ValidationError("This paper includes media. Use the advanced Word importer to preserve diagrams.")
    if doc["key_errors"] or any(b.get("needs_classification") for b in doc.get("blocks", [])):
        warnings.append("Some content needs review. Compare question numbers and answers with the original.")
    rows = []
    for section in doc["sections"]:
        for q in section["questions"]:
            answers = valid_labels(q) if not q.get("key_issue") else ()
            rows.append({"text": q["text"], "number": q["source_number"],
                         "options": [o["text"] for o in q["options"]],
                         "answers": [i for i, o in enumerate(q["options"]) if o["label"] in answers],
                         "notes": q["warnings"] + q["errors"]})
    return {"questions": rows, "warnings": warnings}


class Item(serializers.Serializer):
    text = serializers.CharField(max_length=5000)
    options = serializers.ListField(child=serializers.CharField(max_length=3000), min_length=2, max_length=5)
    answers = serializers.ListField(child=serializers.IntegerField(min_value=0, max_value=4), min_length=1, max_length=5)

    def validate(self, values):
        options, answers = values["options"], values["answers"]
        if (len(set(answers)) != len(answers) or max(answers) >= len(options)
                or len({o.casefold() for o in options}) != len(options)
                or any("[Equation content requires manual review.]" in v for v in [values["text"], *options])):
            raise ValidationError("Correct the options and answer key.")
        return values


class Publication(serializers.Serializer):
    request_id = serializers.UUIDField()
    title = serializers.CharField(max_length=190)
    minutes = serializers.IntegerField(min_value=1, max_value=1440)
    starts = serializers.DateTimeField()
    ends = serializers.DateTimeField()
    release = serializers.ChoiceField(choices=("manual", "immediate"))
    questions = Item(many=True, min_length=1, max_length=200)
    candidates = serializers.ListField(child=serializers.CharField(max_length=150), max_length=100, default=list)
    reviewed = serializers.BooleanField()

    def validate(self, values):
        if not values["reviewed"] or values["ends"] <= max(values["starts"], timezone.now()):
            raise ValidationError("Confirm your review and choose a valid exam window.")
        if len(set(values["candidates"])) != len(values["candidates"]):
            raise ValidationError("Use distinct candidate names or existing IDs.")
        return values


def advance(exam, actor, target, event):
    previous = exam.status
    exam.validate_configuration(require_questions=True, require_schedule=target == "scheduled")
    if target == "approved":
        exam.reviewed_by = exam.approved_by = actor
    exam.status = target
    exam.save()
    audit_assessment(exam, actor, event, previous_status=previous, status=target)


def schedule_registration(exam, actor, partner):
    receipt = QuickPublication.objects.select_for_update().filter(
        assessment=exam, portal=partner, waiting_for_registration=True).first()
    if receipt and exam.status == "approved" and exam.approved_by_id == actor.pk:
        advance(exam, actor, "scheduled", "assessment_scheduled")
        receipt.waiting_for_registration = False
        receipt.save(update_fields=["waiting_for_registration"])


def assign(exam, config, actor, names):
    tickets = []
    for name in names:
        if name.startswith("@"):
            candidate = Candidate.objects.filter(institution=exam.institution, candidate_id=name[1:],
                                                  status="active").first()
            if not candidate:
                raise ValidationError("Check the existing candidate IDs in this workspace.")
        else:
            first, _, last = name.partition(" ")
            candidate = Candidate.objects.create(institution=exam.institution, first_name=first,
                last_name=last, candidate_id="Q-" + secrets.token_hex(6).upper())
        assignment = AssessmentCandidate.objects.create(assessment=exam, candidate=candidate, assigned_by=actor)
        audit_assessment(assignment, actor, "assessment_candidate_assigned", candidate_id=candidate.pk)
        _, pin = generate_credential(config, candidate, actor)
        tickets.append({"name": f"{candidate.first_name} {candidate.last_name}".strip(),
                        "id": candidate.candidate_id, "pin": pin})
    return tickets


@transaction.atomic
def publish(institution, actor, data, portal):
    institution = Institution.objects.select_for_update().get(pk=institution.pk, is_active=True)
    form = Publication(data=data)
    form.is_valid(raise_exception=True)
    v = form.validated_data
    immediate = v["release"] == "immediate"
    if immediate:
        require_result_release(actor, institution.pk)
    if bool(v["candidates"]) == bool(portal):
        raise ValidationError("Check the candidate list.")
    digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    receipt = QuickPublication.objects.filter(request_id=v["request_id"]).select_related("assessment").first()
    if receipt:
        exam = receipt.assessment
        if (receipt.portal != portal or receipt.fingerprint != digest or exam.institution_id != institution.pk
                or exam.created_by_id != actor.pk or exam.status not in ("scheduled", "approved")):
            raise ValidationError("This upload has already been processed. Check your exam list.")
        tickets = []
    else:
        token = v["request_id"].hex
        subject = Subject.objects.create(institution=institution, code="EXAM-" + token,
                                        name=v["title"][:130] + " · uploads · " + token[:8])
        exam = Assessment.objects.create(institution=institution, created_by=actor, subject=subject,
            title=v["title"], is_combined=True, assessment_type="test", duration_minutes=v["minutes"],
            start_at=v["starts"], end_at=v["ends"], candidate_access="access_code",
            result_visibility="after_submission", show_score_immediately=immediate,
            result_release_mode="immediate" if immediate else "manual_release")
        audit_assessment(exam, actor, "assessment_created")
        questions = []
        for item in v["questions"]:
            payload = dict(text=item["text"], subject=subject.pk, difficulty="medium", marks="1.00",
                question_type="multiple_select" if len(item["answers"]) > 1 else "multiple_choice",
                source="Quick Exam", options=[dict(order=i+1, text=o, is_correct=i in item["answers"])
                                             for i, o in enumerate(item["options"])])
            serializer = QuestionSerializer(data=payload, context={
                "institution": institution, "request": SimpleNamespace(user=actor)})
            serializer.is_valid(raise_exception=True)
            questions.append(serializer.save())
        bulk_approve_questions(question_ids=[q.pk for q in questions], institution=institution, actor=actor)
        for i, q in enumerate(questions, 1):
            q.refresh_from_db()
            link = AssessmentQuestion.objects.create(assessment=exam, question=q, order=i, marks=q.marks)
            audit_assessment(link, actor, "assessment_question_attached", question_id=q.pk)
        config, _ = configure_quick_access(exam, actor, exam_code=secrets.token_hex(6).upper(), enabled=True)
        tickets = assign(exam, config, actor, v["candidates"])
        advance(exam, actor, "review", "assessment_review_submitted")
        advance(exam, actor, "approved", "assessment_approved")
        if not portal:
            advance(exam, actor, "scheduled", "assessment_scheduled")
        QuickPublication.objects.create(assessment=exam, portal=portal, request_id=v["request_id"],
                                       fingerprint=digest, waiting_for_registration=bool(portal))
    result = {"exam": exam.pk, "title": exam.title, "count": len(v["questions"])}
    if not portal:
        result.update(code=exam.quick_configuration.exam_code, tickets=tickets)
    return result


def paper_response(institution, actor, data, portal=""):
    _authorize(actor, Assessment(institution=institution, candidate_access="access_code"))
    if not isinstance(data, dict):
        raise ValidationError("Invalid paper.")
    try:
        if data.get("action") == "preview":
            result = preview(data)
        elif data.get("action") == "publish":
            result = publish(institution, actor, data, portal)
        else:
            raise ValidationError("Choose preview or publish.")
    except ValidationError as error:
        detail = error.detail
        while isinstance(detail, (list, dict)):
            detail = next(iter(detail.values() if isinstance(detail, dict) else detail), "Review your exam.")
        raise ValidationError({"detail": str(detail)}) from None
    except ModelError:
        raise ValidationError("Check your questions, candidate list and settings.")
    return Response(result, headers={"Cache-Control": "private, no-store"})
