from django.core.exceptions import ValidationError as ModelValidationError
from rest_framework import serializers

from institutions.academic_models import AcademicPeriod, AcademicSession
from groups.models import Group
from subjects.models import Subject
from tenants.models import InstitutionMembership

from .models import AttendanceRecord, Timetable, TimetableSlot


class InstitutionScopedSerializer(serializers.ModelSerializer):
    def reject_client_ownership(self, attrs):
        if "institution" in self.initial_data:
            raise serializers.ValidationError({"institution": "Institution context is selected by the server."})
        return attrs


class TimetableSerializer(InstitutionScopedSerializer):
    session = serializers.PrimaryKeyRelatedField(queryset=AcademicSession.objects.none())
    period = serializers.PrimaryKeyRelatedField(queryset=AcademicPeriod.objects.none(), allow_null=True, required=False)
    group = serializers.PrimaryKeyRelatedField(queryset=Group.objects.none())
    institution = serializers.IntegerField(source="institution_id", read_only=True)
    session_name = serializers.CharField(source="session.name", read_only=True)
    period_name = serializers.CharField(source="period.name", read_only=True, allow_null=True)
    group_name = serializers.CharField(source="group.name", read_only=True)

    class Meta:
        model = Timetable
        fields = (
            "id", "institution", "name", "session", "session_name", "period", "period_name",
            "group", "group_name", "is_active", "created_at", "updated_at",
        )
        read_only_fields = ("institution", "created_at", "updated_at")

    def get_fields(self):
        fields = super().get_fields()
        institution = self.context["institution"]
        fields["session"].queryset = AcademicSession.objects.filter(institution=institution)
        fields["period"].queryset = AcademicPeriod.objects.filter(institution=institution)
        fields["group"].queryset = Group.objects.filter(institution=institution, is_active=True)
        return fields

    def validate(self, attrs):
        attrs = self.reject_client_ownership(attrs)
        instance = self.instance or Timetable(institution=self.context["institution"])
        for field, value in attrs.items():
            setattr(instance, field, value)
        instance.institution = self.context["institution"]
        try:
            instance.full_clean(exclude=("period_key",))
        except ModelValidationError as error:
            raise serializers.ValidationError(getattr(error, "message_dict", None) or error.messages)
        return attrs


class TimetableSlotSerializer(InstitutionScopedSerializer):
    timetable = serializers.PrimaryKeyRelatedField(queryset=Timetable.objects.none())
    subject = serializers.PrimaryKeyRelatedField(queryset=Subject.objects.none())
    teacher = serializers.PrimaryKeyRelatedField(queryset=InstitutionMembership.objects.none())
    day_label = serializers.CharField(source="get_day_of_week_display", read_only=True)
    subject_name = serializers.CharField(source="subject.name", read_only=True)
    teacher_name = serializers.SerializerMethodField()
    group = serializers.IntegerField(source="timetable.group_id", read_only=True)
    group_name = serializers.CharField(source="timetable.group.name", read_only=True)
    session = serializers.IntegerField(source="timetable.session_id", read_only=True)
    session_name = serializers.CharField(source="timetable.session.name", read_only=True)
    period_name = serializers.CharField(source="timetable.period.name", read_only=True, allow_null=True)
    institution = serializers.IntegerField(source="timetable.institution_id", read_only=True)

    class Meta:
        model = TimetableSlot
        fields = (
            "id", "timetable", "institution", "group", "group_name", "session", "session_name",
            "period_name", "day_of_week", "day_label", "subject", "subject_name", "teacher",
            "teacher_name", "start_time", "end_time", "room", "status", "created_at", "updated_at",
        )
        read_only_fields = (
            "institution", "group", "group_name", "session", "session_name", "period_name",
            "day_label", "subject_name", "teacher_name", "created_at", "updated_at",
        )

    def get_fields(self):
        fields = super().get_fields()
        institution = self.context["institution"]
        fields["timetable"].queryset = Timetable.objects.filter(institution=institution, is_active=True)
        fields["subject"].queryset = Subject.objects.filter(institution=institution, is_active=True)
        fields["teacher"].queryset = InstitutionMembership.objects.filter(
            institution=institution, role="teacher", is_active=True, user__is_active=True,
        )
        return fields

    def get_teacher_name(self, obj):
        return obj.teacher.user.get_full_name() or obj.teacher.user.email

    def validate(self, attrs):
        attrs = self.reject_client_ownership(attrs)
        instance = self.instance or TimetableSlot()
        for field, value in attrs.items():
            setattr(instance, field, value)
        if instance.timetable_id is None and self.context.get("timetable") is not None:
            instance.timetable = self.context["timetable"]
        try:
            instance.full_clean()
        except ModelValidationError as error:
            raise serializers.ValidationError(getattr(error, "message_dict", None) or error.messages)
        return attrs


class AttendanceRecordInputSerializer(serializers.Serializer):
    candidate = serializers.IntegerField(min_value=1)
    status = serializers.ChoiceField(choices=AttendanceRecord.Status.choices)
    note = serializers.CharField(max_length=500, allow_blank=True, required=False)


class AttendanceRegisterInputSerializer(serializers.Serializer):
    group = serializers.IntegerField(min_value=1)
    session = serializers.IntegerField(min_value=1)
    period = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    attendance_date = serializers.DateField()
    records = AttendanceRecordInputSerializer(many=True, allow_empty=False)

    def validate_records(self, records):
        candidate_ids = [record["candidate"] for record in records]
        if len(candidate_ids) != len(set(candidate_ids)):
            raise serializers.ValidationError("A learner may appear only once in a register.")
        return records
