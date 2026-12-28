"""Separate, supervised local papers. Never create objective attempts or board grades."""
from decimal import Decimal

from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from candidates.models import Candidate
from groups.models import Group
from subjects.models import Subject
from institutions.workspace_access import can_release_results, require_result_release
from .advanced_services import lock_institution, audit
from .models import PreparationAssessment, SupervisedPaper, SupervisedMark
from .views import StaffView, StudentView


class PaperInput(serializers.Serializer):
    board = serializers.ChoiceField(choices=PreparationAssessment.Board.choices)
    kind = serializers.ChoiceField(choices=SupervisedPaper.Kind.choices)
    name = serializers.CharField(max_length=150)
    subject = serializers.IntegerField(min_value=1)
    group = serializers.IntegerField(min_value=1)
    duration_minutes = serializers.IntegerField(min_value=1,max_value=1440)
    max_marks = serializers.DecimalField(max_digits=7,decimal_places=2,min_value=Decimal("0.01"))
    rubric = serializers.CharField(max_length=6000)
    remote = serializers.BooleanField(default=False)
    prompt = serializers.CharField(max_length=6000,allow_blank=True,required=False,default="")

    def validate(self,data):
        if data["remote"] and not data["prompt"].strip():
            raise serializers.ValidationError("Enter the candidate prompt for a remote paper.")
        return data


class MarkInput(serializers.Serializer):
    score = serializers.DecimalField(max_digits=7,decimal_places=2,min_value=Decimal("0"))
    feedback = serializers.CharField(max_length=2000,allow_blank=True,required=False,default="")


class PublicationInput(serializers.Serializer):
    release = serializers.BooleanField()


def papers(institution):
    return SupervisedPaper.objects.filter(institution=institution,subject__institution=institution,group__institution=institution)


def marks(institution):
    return SupervisedMark.objects.filter(paper__in=papers(institution),candidate__institution=institution)


def paper_data(row):
    return {"id":row.pk,"name":row.name,"subject":row.subject.name,"group":row.group.name,"board":row.board,
            "kind":row.kind,"duration_minutes":row.duration_minutes,"max_marks":str(row.max_marks),
            "rubric":row.rubric,"remote":row.remote,"prompt":row.prompt,"candidate_count":row.candidate_count}


def mark_data(row, actor, releaser):
    return {"id":row.pk,"candidate_code":row.candidate.candidate_id,
            "candidate_name":f"{row.candidate.first_name} {row.candidate.last_name}",
            "score":None if row.score is None else str(row.score),"feedback":row.feedback,
            "released":row.released_at is not None,
            "can_release":releaser and row.score is not None and row.marked_by_id!=actor.pk,
            "can_withhold":releaser and row.released_at is not None}


class StaffOptions(StaffView):
    def get(self, request):
        institution=self.institution(request)
        return Response({"subjects":list(Subject.objects.filter(institution=institution).order_by("name","pk").values("id","name")[:500]),
                         "groups":list(Group.objects.filter(institution=institution,is_active=True).order_by("name","pk").values("id","name")[:500])})


class StaffPapers(StaffView):
    def get(self, request):
        institution=self.institution(request)
        rows=papers(institution).select_related("subject","group").annotate(candidate_count=Count("marks",filter=Q(marks__candidate__institution=institution)))
        filters=self.filters(request)
        if "board" in filters:
            rows=rows.filter(board=filters["board"])
        return self.paginate(rows,request,lambda page:[paper_data(row) for row in page])

    @transaction.atomic
    def post(self, request):
        institution=lock_institution(self.institution(request),request.user)
        serializer=PaperInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data=dict(serializer.validated_data)
        subject=get_object_or_404(Subject,pk=data.pop("subject"),institution=institution)
        group=get_object_or_404(Group,pk=data.pop("group"),institution=institution,is_active=True)
        today=timezone.localdate()
        roster=list(Candidate.objects.filter(
                Q(group_memberships__start_date__isnull=True)|Q(group_memberships__start_date__lte=today),
                Q(group_memberships__end_date__isnull=True)|Q(group_memberships__end_date__gte=today),
                institution=institution,status=Candidate.Status.ACTIVE,
                group_memberships__group=group,group_memberships__is_active=True)
                .order_by("pk").values_list("pk","user_id")[:5001])
        if not roster or len(roster)>5000:
            raise ValidationError("Select a group with between 1 and 5,000 active candidates.")
        paper=SupervisedPaper.objects.create(institution=institution,subject=subject,group=group,created_by=request.user,**data)
        SupervisedMark.objects.bulk_create([SupervisedMark(paper=paper,candidate_id=pk,candidate_user_id=user_id,max_marks=paper.max_marks)
                                            for pk,user_id in roster],batch_size=500)
        audit(institution,request.user,paper,"supervised_paper_created")
        paper.candidate_count=len(roster)
        return Response(paper_data(paper),status=201)


class StaffMarks(StaffView):
    def get(self, request, paper_id):
        institution=self.institution(request)
        paper=get_object_or_404(papers(institution),pk=paper_id)
        rows=marks(institution).filter(paper=paper).select_related("candidate")
        releaser=can_release_results(request.user,institution.pk)
        return self.paginate(rows,request,lambda page:[mark_data(row,request.user,releaser) for row in page])


class StaffMark(StaffView):
    @transaction.atomic
    def post(self, request, mark_id):
        institution=lock_institution(self.institution(request),request.user)
        row=get_object_or_404(marks(institution).select_for_update(of=("self",)),pk=mark_id)
        if row.released_at is not None:
            raise ValidationError("Withhold the published mark before changing it.")
        from .remote import require_completed_evidence
        require_completed_evidence(row)
        serializer=MarkInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data=serializer.validated_data
        if data["score"]>row.max_marks:
            raise ValidationError({"score":"The mark exceeds the paper maximum."})
        row.score=data["score"]
        row.feedback=data["feedback"]
        row.marked_by=request.user
        row.save(update_fields=("score","feedback","marked_by","updated_at"))
        audit(institution,request.user,row,"supervised_mark_recorded")
        return Response(mark_data(row,request.user,can_release_results(request.user,institution.pk)))


class StaffPublication(StaffView):
    @transaction.atomic
    def post(self, request, mark_id):
        institution=lock_institution(self.institution(request),request.user)
        require_result_release(request.user,institution.pk)
        row=get_object_or_404(marks(institution).select_for_update(of=("self",)),pk=mark_id)
        serializer=PublicationInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        release=serializer.validated_data["release"]
        if release == (row.released_at is not None):
            return Response(mark_data(row,request.user,True))
        if release:
            if row.score is None or row.marked_by_id==request.user.pk:
                raise ValidationError("A marked paper requires release by a different authorized staff member.")
            row.released_by=request.user
            row.released_at=timezone.now()
        else:
            row.released_by=None
            row.released_at=None
        row.save(update_fields=("released_by","released_at","updated_at"))
        audit(institution,request.user,row,"supervised_mark_released" if release else "supervised_mark_withheld")
        return Response(mark_data(row,request.user,True))


class MyMarks(StudentView):
    def get(self, request):
        candidate=self.candidate(request)
        rows=marks(candidate.institution).filter(candidate=candidate,candidate_user=request.user,
                  candidate__user=request.user,released_at__isnull=False).select_related("paper","paper__subject").order_by("-released_at","-pk")
        return self.paginate(rows,request,lambda page:[{"id":row.pk,"name":row.paper.name,
            "subject":row.paper.subject.name,"board":row.paper.board,"kind":row.paper.kind,
            "score":str(row.score),"max_marks":str(row.max_marks),"feedback":row.feedback} for row in page])
