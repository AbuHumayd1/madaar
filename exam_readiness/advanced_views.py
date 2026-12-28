from decimal import Decimal, ROUND_HALF_UP

from django.db.models import Count, F
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.response import Response

from questions.models import Topic
from subjects.models import Subject
from .models import PreparationAssessment, MockPaper
from .services import eligible_profiles, released_results
from .source_directory import SOURCES, resource_directory, nbais_historical_reference, waec_provisional_references
from .reference_templates import study_templates
from .coverage import coverage_entries
from .paper_specifications import specifications, spec_data, create_specification
from .format_reference import format_references, check_format, check_utme_programme, session_references, NECO
from .views import StaffView, StudentView, Activation
from .advanced_services import (syllabuses, visible_syllabuses, create_syllabus, activate_syllabus,
    syllabus_data, evidence_for_entries, programmes, mock_profiles, eligible_programmes, create_programme, activate_programme)


class OutlineEntry(serializers.Serializer):
    code = serializers.CharField(max_length=40)
    label = serializers.CharField(max_length=160)
    local_topic = serializers.IntegerField(min_value=1, required=False, allow_null=True)


class SyllabusInput(serializers.Serializer):
    board = serializers.ChoiceField(choices=PreparationAssessment.Board.choices)
    subject = serializers.IntegerField(min_value=1)
    edition = serializers.CharField(max_length=100)
    source_url = serializers.URLField(max_length=500)
    source_reference = serializers.CharField(max_length=300)
    target_percentage = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=Decimal("0"), max_value=Decimal("100"))
    minimum_questions = serializers.IntegerField(min_value=1, max_value=100, default=5)
    entries = OutlineEntry(many=True, min_length=1, max_length=500)
    outline_scope = serializers.ChoiceField(choices=("local","reviewed_complete"),default="local")
    expected_entries = serializers.IntegerField(min_value=1,max_value=500,required=False,allow_null=True)
    confirmed_source = serializers.BooleanField()

    def validate(self, data):
        if not data.pop("confirmed_source"):
            raise serializers.ValidationError("Confirm the source edition and authorization of the local mapping.")
        expected = data.get("expected_entries")
        if data["outline_scope"] == "reviewed_complete":
            if expected != len(data["entries"]):
                raise serializers.ValidationError({"expected_entries":"Enter the exact outline count independently checked against the authorized edition."})
        elif expected is not None:
            raise serializers.ValidationError({"expected_entries":"Only a staff-reviewed complete outline can declare a verified total."})
        return data


class ProgrammeInput(serializers.Serializer):
    board = serializers.ChoiceField(choices=PreparationAssessment.Board.choices)
    title = serializers.CharField(max_length=150)
    profile_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), min_length=2, max_length=12)


class SyllabusOptions(StaffView):
    def get(self, request):
        institution = self.institution(request)
        data = self.filters(request)
        subjects = Subject.objects.filter(institution=institution).order_by("name","pk")
        response = {"sources": SOURCES, "templates": study_templates(), "waec_provisional": waec_provisional_references(), "nbais_historical": nbais_historical_reference(), "subjects": list(subjects.values("id","name")[:500]), "topics": []}
        if "subject" in data:
            subject = get_object_or_404(subjects, pk=data["subject"])
            topics = Topic.objects.filter(institution=institution, subject=subject, is_active=True).order_by("name","pk")
            response["topics"] = list(topics.values("id","name")[:500])
        return Response(response)


class StaffSyllabuses(StaffView):
    def get(self, request):
        institution = self.institution(request)
        rows = syllabuses(institution).select_related("subject").annotate(entry_count=Count("entries"))
        filters = self.filters(request)
        if "board" in filters:
            rows = rows.filter(board=filters["board"])
        return self.paginate(rows, request, lambda page: [{**syllabus_data(v), "entry_count":v.entry_count} for v in page])

    def post(self, request):
        institution = self.institution(request)
        serializer = SyllabusInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(syllabus_data(create_syllabus(institution, request.user, serializer.validated_data)), status=201)


class StaffSyllabusEntries(StaffView):
    def get(self, request, version_id):
        institution = self.institution(request)
        version = get_object_or_404(syllabuses(institution), pk=version_id)
        return self.paginate(version.entries.select_related("local_topic"), request, lambda page: [
            {"code":e.code, "label":e.label, "local_topic": e.local_topic.name if e.local_topic_id and
             e.local_topic.institution_id==institution.pk and e.local_topic.subject_id==version.subject_id else None}
            for e in page])


class SyllabusActivation(StaffView):
    def post(self, request, version_id):
        institution = self.institution(request)
        serializer = Activation(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(syllabus_data(activate_syllabus(institution, request.user, version_id, serializer.validated_data["active"])))


class MySyllabuses(StudentView):
    def get(self, request):
        candidate = self.candidate(request)
        rows = visible_syllabuses(candidate).select_related("subject").annotate(entry_count=Count("entries"))
        return self.paginate(rows, request, lambda page: [{**syllabus_data(v), "entry_count":v.entry_count} for v in page])


class MySyllabusEvidence(StudentView):
    def get(self, request, version_id):
        candidate = self.candidate(request)
        version = get_object_or_404(visible_syllabuses(candidate).select_related("subject"), pk=version_id)
        response = self.paginate(version.entries.all(), request, lambda page: evidence_for_entries(candidate, version, page))
        response.data["syllabus"] = syllabus_data(version)
        return response


def programme_rows(rows, institution, candidate=None):
    # Scope every paper independently. Do not reveal a foreign/corrupt paper title.
    ids = [row.pk for row in rows]
    valid = mock_profiles(institution) if candidate is None else eligible_profiles(candidate).filter(purpose="mock")
    papers = MockPaper.objects.filter(programme_id__in=ids, profile__in=valid,
        profile__board=F("programme__board")).select_related(
            "profile__assessment__subject").order_by("position","pk")
    grouped = {}
    for p in papers:
        grouped.setdefault(p.programme_id, []).append(p)
    results = {}
    if candidate is not None:
        results = {r.assessment_id:r for r in released_results(institution, valid.filter(
            pk__in=[p.profile_id for items in grouped.values() for p in items]), candidate=candidate)}
    output = []
    for row in rows:
        values = []
        for paper in grouped.get(row.pk, []):
            exam = paper.profile.assessment
            result = results.get(exam.pk)
            values.append({"profile":paper.profile_id, "position":paper.position,"assessment":exam.pk,
                           "title":exam.title,"subject":exam.subject.name,"duration_minutes":exam.duration_minutes,
                           "percentage":result.percentage if result else None})
        # A concurrently revoked paper fails closed; no partial programme exposed to learner.
        if candidate is not None and len(values)!=row.paper_count:
            continue
        released = [v["percentage"] for v in values if v["percentage"] is not None]
        complete = len(values)==row.paper_count and len(released)==row.paper_count
        output.append({"id":row.pk,"board":row.board,"title":row.title,"active":row.is_active,
            "paper_count":row.paper_count,"available_papers":len(values),"papers":values,
            "released_papers":len(released), "complete":complete,
            "mean_complete_percentage":(sum(released,Decimal("0"))/len(released)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if complete and released else None})
    return output


class StaffMockOptions(StaffView):
    def get(self, request):
        institution = self.institution(request)
        filters = self.filters(request)
        rows = mock_profiles(institution)
        if "board" in filters:
            rows = rows.filter(board=filters["board"])
        if filters.get("search"):
            rows = rows.filter(assessment__title__icontains=filters["search"])
        return self.paginate(rows.order_by("-pk").values("id","assessment__title","assessment__subject__name","board"), request)


class StaffProgrammes(StaffView):
    def get(self, request):
        institution = self.institution(request)
        rows = programmes(institution).annotate(paper_count=Count("papers"))
        return self.paginate(rows, request, lambda page: programme_rows(page,institution))

    def post(self, request):
        institution = self.institution(request)
        serializer = ProgrammeInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        programme = create_programme(institution, request.user, serializer.validated_data)
        return Response({"id":programme.pk},status=201)


class ProgrammeActivation(StaffView):
    def post(self, request, programme_id):
        institution = self.institution(request)
        serializer = Activation(data=request.data)
        serializer.is_valid(raise_exception=True)
        programme = activate_programme(institution, request.user, programme_id, serializer.validated_data["active"])
        return Response({"id":programme.pk,"active":programme.is_active})


class MyProgrammes(StudentView):
    def get(self, request):
        candidate = self.candidate(request)
        return self.paginate(eligible_programmes(candidate), request, lambda page: programme_rows(page,candidate.institution,candidate))

class StaffCoverage(StaffView):
    def get(self, request, version_id):
        institution = self.institution(request)
        version = get_object_or_404(syllabuses(institution),pk=version_id)
        # At most 500 entries per edition; aggregate all for the exact denominators.
        rows = coverage_entries(institution,version,list(version.entries.all()))
        summary = {"entries":len(rows),"mapped":sum(r["mapped"] for r in rows),
                   "with_approved_bank":sum(r["approved_questions"]>0 for r in rows),
                   "with_attached_questions":sum(r["attached_questions"]>0 for r in rows),
                   "with_released_evidence":sum(r["observations"]>0 for r in rows)}
        response = self.paginate(rows,request)
        response.data["summary"] = summary
        return response


class StaffFormats(StaffView):
    def get(self, request):
        self.institution(request)
        return Response({"formats":format_references(),"sessions":session_references(NECO),"utme":{"questions":180,"minutes":120,"sections":4,"english_questions":60,"other_questions":40}})


class FormatInput(serializers.Serializer):
    profile = serializers.IntegerField(min_value=1)
    reference = serializers.CharField(max_length=50)


class StaffFormatCheck(StaffView):
    def get(self, request):
        institution = self.institution(request)
        serializer = FormatInput(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        return Response(check_format(institution,serializer.validated_data["profile"],serializer.validated_data["reference"]))


class StaffProgrammeFormat(StaffView):
    def get(self, request, programme_id):
        institution = self.institution(request)
        programme = get_object_or_404(programmes(institution),pk=programme_id,board="jamb")
        return Response(check_utme_programme(institution,programme))


class PaperSpecificationInput(serializers.Serializer):
    board = serializers.ChoiceField(choices=PreparationAssessment.Board.choices)
    subject = serializers.IntegerField(min_value=1)
    edition = serializers.CharField(max_length=100)
    paper_name = serializers.CharField(max_length=100)
    source_url = serializers.URLField(max_length=500)
    source_reference = serializers.CharField(max_length=300)
    questions = serializers.IntegerField(min_value=1,max_value=1000)
    minutes = serializers.IntegerField(min_value=1,max_value=1440)
    options = serializers.IntegerField(min_value=2,max_value=20,required=False,allow_null=True)
    confirmed_source = serializers.BooleanField()

    def validate(self, data):
        if not data.pop("confirmed_source"):
            raise serializers.ValidationError("Confirm the authoritative source and applicable paper edition.")
        return data


class StaffPaperSpecifications(StaffView):
    def get(self, request):
        institution=self.institution(request)
        return self.paginate(specifications(institution),request,lambda page:[spec_data(row) for row in page])

    def post(self, request):
        institution=self.institution(request)
        parser=PaperSpecificationInput(data=request.data)
        parser.is_valid(raise_exception=True)
        row=create_specification(institution,request.user,parser.validated_data)
        return Response(spec_data(row),status=201)


class StaffOfficialSources(StaffView):
    def get(self, request):
        self.institution(request)
        return Response(resource_directory())


class LearnerOfficialSources(StudentView):
    def get(self, request):
        self.candidate(request)
        return Response(resource_directory())
