"""Candidate-owned timed submissions and protected reviewer evidence.

Recordings are short, capped binary records in the existing database. No public
media links, third-party recording service, continuous surveillance or automatic grading.
"""
from datetime import timedelta
from io import BytesIO

from django.db import transaction
from django.db.models import Sum
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from .models import SupervisedSubmission, RemoteRecordingBudget
from .supervised import marks
from .views import StaffView, StudentView

MAX_RECORDING=5*1024*1024
TENANT_BUDGET=24*1024*1024
TOTAL_BUDGET=64*1024*1024


def submissions():
    return SupervisedSubmission.objects.defer("recording")


def candidate_marks(candidate, actor):
    return marks(candidate.institution).filter(candidate=candidate,candidate_user=actor,
        candidate__user=actor,paper__remote=True)


def state(row, submission=None, detail=False):
    now=timezone.now()
    output={"id":row.pk,"name":row.paper.name,"kind":row.paper.kind,"board":row.paper.board,
        "subject":row.paper.subject.name,"duration_minutes":row.paper.duration_minutes,
        "max_marks":str(row.max_marks),"started_at":None,"expires_at":None,"submitted_at":None,
        "status":"available","server_now":now}
    if submission:
        expired=now>=submission.expires_at
        status="submitted" if submission.submitted_at else "expired" if expired else "in_progress"
        output.update(started_at=submission.started_at,expires_at=submission.expires_at,
                      submitted_at=submission.submitted_at,status=status)
        if detail:
            output.update(essay=submission.essay,recording_size=submission.recording_size)
            if status=="in_progress":
                output["prompt"]=row.paper.prompt
    return output


def freeze_expired_essay(submission, now):
    """A saved draft at the server deadline is immutable and may be marked."""
    if submission and not submission.submitted_at and now>=submission.expires_at and submission.essay.strip():
        submission.submitted_at=submission.expires_at
        submission.save(update_fields=("submitted_at",))


def require_completed_evidence(row):
    if not row.paper.remote:
        return
    submission=submissions().filter(mark=row).first()
    freeze_expired_essay(submission,timezone.now())
    if not submission or not submission.submitted_at:
        raise ValidationError("The candidate has not submitted remote evidence.")


class SubmissionInput(serializers.Serializer):
    essay=serializers.CharField(max_length=30000,allow_blank=True,required=False)
    finalize=serializers.BooleanField(default=False)
    recording=serializers.FileField(required=False,allow_empty_file=False)


def validated_media(upload, kind):
    if upload.size>MAX_RECORDING:
        raise ValidationError("Recordings must not exceed 5 MiB.")
    declared=(upload.content_type or "").split(";")[0].lower()
    payload=upload.read(MAX_RECORDING+1)
    if len(payload)!=upload.size or len(payload)>MAX_RECORDING:
        raise ValidationError("Invalid recording size.")
    webm=payload.startswith(b"\x1a\x45\xdf\xa3")
    mp4=len(payload)>=12 and payload[4:8]==b"ftyp"
    ogg=payload.startswith(b"OggS")
    wav=payload[:4]==b"RIFF" and payload[8:12]==b"WAVE"
    valid={
        "audio/webm":webm,"video/webm":webm,"audio/mp4":mp4,"video/mp4":mp4,
        "audio/ogg":ogg,"audio/wav":wav,"audio/x-wav":wav,
    }
    if not valid.get(declared) or (kind=="oral" and not declared.startswith("audio/")) or (
        kind=="practical" and not declared.startswith("video/")):
        raise ValidationError("Use a supported audio recording for oral papers or video recording for practical papers.")
    return payload,declared


def reserve_budget(institution_id,size):
    RemoteRecordingBudget.objects.get_or_create(pk=1)
    RemoteRecordingBudget.objects.select_for_update().get(pk=1)
    used=SupervisedSubmission.objects.aggregate(value=Sum("recording_size"))["value"] or 0
    tenant_used=SupervisedSubmission.objects.filter(mark__paper__institution_id=institution_id).aggregate(
        value=Sum("recording_size"))["value"] or 0
    if used+size>TOTAL_BUDGET or tenant_used+size>TENANT_BUDGET:
        raise ValidationError("The recording storage allowance is full. Ask your institution to arrange a supervised alternative.")


class MyRemotePapers(StudentView):
    def get(self, request):
        candidate=self.candidate(request)
        rows=candidate_marks(candidate,request.user).select_related("paper","paper__subject","submission").defer("submission__recording","submission__essay").order_by("-pk")
        return self.paginate(rows,request,lambda page:[state(row,getattr(row,"submission",None)) for row in page])


class MyRemotePaper(StudentView):
    def get(self, request, mark_id):
        candidate=self.candidate(request)
        row=get_object_or_404(candidate_marks(candidate,request.user).select_related("paper","paper__subject"),pk=mark_id)
        return Response(state(row,submissions().filter(mark=row).first(),detail=True))


class StartRemotePaper(StudentView):
    @transaction.atomic
    def post(self, request, mark_id):
        candidate=self.candidate(request)
        row=get_object_or_404(candidate_marks(candidate,request.user).select_for_update(of=("self",)).select_related("paper","paper__subject"),pk=mark_id)
        now=timezone.now()
        submission=submissions().filter(mark=row).first()
        if submission is None:
            if row.marked_by_id is not None:
                raise ValidationError("This paper has already been marked.")
            submission=SupervisedSubmission.objects.create(mark=row,started_at=now,expires_at=now+timedelta(minutes=row.paper.duration_minutes))
        freeze_expired_essay(submission,now)
        return Response(state(row,submission,detail=True))


class SaveRemotePaper(StudentView):
    @transaction.atomic
    def post(self, request, mark_id):
        candidate=self.candidate(request)
        row=get_object_or_404(candidate_marks(candidate,request.user).select_for_update(of=("self",)).select_related("paper","paper__subject"),pk=mark_id)
        submission=get_object_or_404(submissions(),mark=row)
        now=timezone.now()
        freeze_expired_essay(submission,now)
        if submission.submitted_at:
            return Response(state(row,submission,detail=True))
        if now>=submission.expires_at:
            raise ValidationError("The paper time has ended.")
        serializer=SubmissionInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data=serializer.validated_data
        if row.paper.kind=="written":
            if "recording" in data or "essay" not in data:
                raise ValidationError("Enter your written answer.")
            if data["finalize"] and not data["essay"].strip():
                raise ValidationError("Enter an answer before submitting.")
            now=timezone.now()
            if now>=submission.expires_at:
                raise ValidationError("The paper time has ended.")
            submission.essay=data["essay"]
            if data["finalize"]:
                submission.submitted_at=now
            submission.save(update_fields=("essay","submitted_at"))
        else:
            if not data["finalize"] or "recording" not in data or "essay" in data:
                raise ValidationError("Submit a recording when ready.")
            payload,mime=validated_media(data["recording"],row.paper.kind)
            reserve_budget(candidate.institution_id,len(payload))
            # Check the deadline again after the bounded upload/lock wait.
            now=timezone.now()
            if now>=submission.expires_at:
                raise ValidationError("The paper time has ended.")
            submission.recording=payload
            submission.recording_size=len(payload)
            submission.recording_type=mime
            submission.submitted_at=now
            submission.save(update_fields=("recording","recording_size","recording_type","submitted_at"))
        return Response(state(row,submission,detail=True))


class StaffEvidence(StaffView):
    def get(self, request, mark_id):
        institution=self.institution(request)
        row=get_object_or_404(marks(institution).filter(paper__remote=True),pk=mark_id)
        submission=submissions().filter(mark=row).first()
        # Do not reveal drafts while the candidate is working.
        if not submission or not submission.submitted_at and not (submission.essay.strip() and timezone.now()>=submission.expires_at):
            return Response({"pending":True})
        return Response({"essay":submission.essay,"recording_size":submission.recording_size,
            "recording_type":submission.recording_type})


class StaffRecording(StaffView):
    def get(self, request, mark_id):
        institution=self.institution(request)
        row=get_object_or_404(marks(institution).filter(paper__remote=True),pk=mark_id)
        submission=get_object_or_404(SupervisedSubmission.objects.filter(mark=row,submitted_at__isnull=False,recording_size__gt=0))
        extension={"audio/webm":"webm","video/webm":"webm","audio/mp4":"m4a","video/mp4":"mp4",
                   "audio/ogg":"ogg","audio/wav":"wav","audio/x-wav":"wav"}.get(submission.recording_type)
        if not extension or len(submission.recording or b"")!=submission.recording_size:
            raise ValidationError("The recording is unavailable.")
        response=FileResponse(BytesIO(bytes(submission.recording)),content_type=submission.recording_type,
                             as_attachment=True,filename="assessment-recording."+extension)
        response["X-Content-Type-Options"]="nosniff"
        response["Cache-Control"]="private, no-store"
        return response
