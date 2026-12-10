from collections.abc import Mapping
from rest_framework import serializers
from institutions.academic_models import AcademicSession, AcademicPeriod
from groups.models import Group
from questions.models import Topic
from subjects.models import Subject
from .models import CurriculumVersion, CurriculumAllocation


class StrictInput(serializers.Serializer):
    def to_internal_value(self, data):
        if not isinstance(data, Mapping):
            raise serializers.ValidationError('Provide an object.')
        unknown = set(data) - {name for name, field in self.fields.items() if not field.read_only}
        if unknown:
            raise serializers.ValidationError({name: 'This field is not accepted.' for name in sorted(unknown)})
        return super().to_internal_value(data)


class ObjectiveInput(StrictInput):
    code = serializers.CharField(max_length=64)
    title = serializers.CharField(max_length=200)
    description = serializers.CharField(required=False, allow_blank=True, default='')
    topic = serializers.PrimaryKeyRelatedField(queryset=Topic.objects.none(), required=False, allow_null=True)
    position = serializers.IntegerField(min_value=1)


class CurriculumInput(StrictInput):
    title = serializers.CharField(max_length=200)
    subject = serializers.PrimaryKeyRelatedField(queryset=Subject.objects.none())
    objectives = ObjectiveInput(many=True, allow_empty=False, max_length=500)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        institution = self.context['institution']
        self.fields['subject'].queryset = Subject.objects.filter(institution=institution, is_active=True)
        self.fields['objectives'].child.fields['topic'].queryset = Topic.objects.filter(institution=institution, is_active=True)


class AllocationInput(StrictInput):
    curriculum = serializers.PrimaryKeyRelatedField(queryset=CurriculumVersion.objects.none())
    session = serializers.PrimaryKeyRelatedField(queryset=AcademicSession.objects.none())
    group = serializers.PrimaryKeyRelatedField(queryset=Group.objects.none())
    period = serializers.PrimaryKeyRelatedField(queryset=AcademicPeriod.objects.none(), required=False, allow_null=True)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        institution = self.context['institution']
        for field in self.fields.values():
            field.queryset = field.queryset.model.objects.filter(institution=institution)


class CurriculumOutput(serializers.ModelSerializer):
    objectives = serializers.SerializerMethodField()

    def get_objectives(self, obj):
        return [{'id': item.pk, 'code': item.code, 'title': item.title, 'description': item.description,
                 'topic': item.topic_id, 'topic_name': item.topic_name, 'position': item.position}
                for item in obj.objectives.all()]

    class Meta:
        model = CurriculumVersion
        fields = ('id', 'institution', 'family', 'revision', 'subject', 'title', 'status', 'published_at', 'objectives')
        read_only_fields = fields


class AllocationOutput(serializers.ModelSerializer):
    class Meta:
        model = CurriculumAllocation
        fields = ('id', 'institution', 'curriculum', 'session', 'period', 'group')
        read_only_fields = fields
