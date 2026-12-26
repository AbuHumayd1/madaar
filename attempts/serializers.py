from functools import lru_cache
from django.db import connection
from django.db.models import Count, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce
from rest_framework import serializers

from .models import Answer, AnswerSelection, Attempt, AttemptQuestion


class StartAttemptSerializer(serializers.Serializer):
    assessment = serializers.IntegerField(min_value=1)

    def validate(self, attrs):
        unknown = set(self.initial_data) - {"assessment"}
        if unknown:
            raise serializers.ValidationError({key: "This field is not accepted." for key in unknown})
        return attrs


class AnswerWriteSerializer(serializers.Serializer):
    selected_options = serializers.ListField(child=serializers.IntegerField(min_value=1), allow_empty=True)

    def validate(self, attrs):
        unknown = set(self.initial_data) - {"selected_options"}
        if unknown:
            raise serializers.ValidationError({key: "This field is server-controlled or unsupported." for key in unknown})
        ids = attrs["selected_options"]
        if len(ids) != len(set(ids)):
            raise serializers.ValidationError({"selected_options": "An option cannot be selected more than once."})
        return attrs


class ReviewFlagSerializer(serializers.Serializer):
    marked_for_review = serializers.BooleanField()

    def validate(self, attrs):
        unknown = set(self.initial_data) - {"marked_for_review"}
        if unknown:
            raise serializers.ValidationError({key: "This field is not accepted." for key in unknown})
        return attrs


class IntegrityEventSerializer(serializers.Serializer):
    signal = serializers.ChoiceField(choices=(
        "page_hidden", "page_visible", "page_hide", "window_blur", "window_focus",
        "navigation_attempt", "copy_attempt", "cut_attempt", "select_all_attempt",
        "context_menu_attempt", "screenshot_key_attempt",
    ))

    def validate(self, attrs):
        unknown = set(self.initial_data) - {"signal"}
        if unknown:
            raise serializers.ValidationError({key: "This field is not accepted." for key in unknown})
        return attrs


class CandidateOptionSerializer(serializers.Serializer):
    id = serializers.IntegerField(source="option_id", read_only=True)
    text = serializers.CharField(source="option.text", read_only=True)


class CandidateExamQuestionSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(source="question_id", read_only=True)
    attempt_question_id = serializers.IntegerField(source="pk", read_only=True)
    question = serializers.SerializerMethodField()
    options = CandidateOptionSerializer(source="ordered_options", many=True, read_only=True)
    selected_options = serializers.SerializerMethodField()

    class Meta:
        model = AttemptQuestion
        fields = ("id", "attempt_question_id", "order", "question", "options", "marked_for_review", "selected_options")

    def to_representation(self, obj):
        # The hot Quick/portal runner path has an explicit public allowlist.
        # Avoid building/binding a nested DRF field graph for every retrieved
        # question, while retaining identical field names, option order, media,
        # saved selections and no correctness/marking fields.
        return {
            "id": obj.question_id,
            "attempt_question_id": obj.pk,
            "order": obj.order,
            "question": self.get_question(obj),
            "options": [{"id": row.option_id, "text": row.option.text} for row in obj.ordered_options.all()],
            "marked_for_review": obj.marked_for_review,
            "selected_options": self.get_selected_options(obj),
        }

    def get_question(self, obj):
        # Explicit candidate allowlist: no answer key, explanation, marks, or authoring metadata.
        from questions.docx_views import media_representation
        return {
            "id": obj.question_id,
            "text": obj.question.text,
            "question_type": obj.question.question_type,
            "media": media_representation(obj.question),
        }

    def get_selected_options(self, obj):
        return list(AnswerSelection.objects.filter(
            answer__attempt_id=obj.attempt_id, answer__question_id=obj.question_id,
        ).order_by("option_id").values_list("option_id", flat=True))


class CandidateNavigationSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(source="question_id", read_only=True)
    answered = serializers.SerializerMethodField()

    class Meta:
        model = AttemptQuestion
        fields = ("id", "order", "answered", "marked_for_review")

    def get_answered(self, obj):
        answered = self.context.get("answered_question_ids")
        if answered is not None:
            return obj.question_id in answered
        return AnswerSelection.objects.filter(answer__attempt=obj.attempt, answer__question_id=obj.question_id).exists()


@lru_cache(maxsize=1)
def _candidate_counts_sql():
    quote = connection.ops.quote_name
    question_table = quote(AttemptQuestion._meta.db_table)
    answer_table = quote(Answer._meta.db_table)
    selection_table = quote(AnswerSelection._meta.db_table)
    return f"""
        SELECT questions.total, answers.answered, questions.review
        FROM (SELECT COUNT(*) AS total,
                     COUNT(*) FILTER (WHERE marked_for_review) AS review
              FROM {question_table} WHERE attempt_id = %s) questions
        CROSS JOIN (SELECT COUNT(DISTINCT selection.answer_id) AS answered
                    FROM {selection_table} selection
                    JOIN {answer_table} answer ON answer.id = selection.answer_id
                    WHERE answer.attempt_id = %s) answers
    """


class CandidateAttemptSerializer(serializers.ModelSerializer):
    grading_status = serializers.SerializerMethodField()
    immediate_score = serializers.SerializerMethodField()
    assessment_title = serializers.CharField(source="assessment.title", read_only=True)
    assessment_type = serializers.CharField(source="assessment.assessment_type", read_only=True)
    duration_minutes = serializers.IntegerField(source="assessment.duration_minutes", read_only=True)
    total_questions = serializers.SerializerMethodField()
    answered_count = serializers.SerializerMethodField()
    unanswered_count = serializers.SerializerMethodField()
    marked_for_review_count = serializers.SerializerMethodField()
    remaining_seconds = serializers.SerializerMethodField()
    server_time = serializers.SerializerMethodField()

    class Meta:
        model = Attempt
        fields = (
            "id", "assessment_title", "assessment_type", "duration_minutes", "attempt_number", "status",
            "started_at", "expires_at", "submitted_at", "total_questions", "answered_count",
            "unanswered_count", "marked_for_review_count", "remaining_seconds", "server_time", "immediate_score", "grading_status",
        )

    def to_representation(self, obj):
        # Avoid binding an entire generic ModelSerializer for every summary
        # heartbeat. DateTimeField retains DRF/local timezone wire formatting;
        # all score visibility and counts still use the existing helpers.
        timestamp = serializers.DateTimeField()
        total, answered, review = self._counts(obj)
        return {
            "id": obj.pk, "assessment_title": obj.assessment.title,
            "assessment_type": obj.assessment.assessment_type,
            "duration_minutes": obj.assessment.duration_minutes, "attempt_number": obj.attempt_number,
            "status": obj.status, "started_at": timestamp.to_representation(obj.started_at),
            "expires_at": timestamp.to_representation(obj.expires_at),
            "submitted_at": timestamp.to_representation(obj.submitted_at) if obj.submitted_at else None,
            "total_questions": total, "answered_count": answered, "unanswered_count": total - answered,
            "marked_for_review_count": review, "remaining_seconds": self.get_remaining_seconds(obj),
            "server_time": self.get_server_time(obj), "immediate_score": self.get_immediate_score(obj),
            "grading_status": self.get_grading_status(obj),
        }

    def _counts(self, obj):
        cache = getattr(self, "_count_cache", None)
        if cache is None:
            cache = self._count_cache = {}
        if obj.pk not in cache and connection.vendor == "postgresql":
            # Same independent counts, one statement, no per-heartbeat ORM
            # compiler work or cross-request cache.
            with connection.cursor() as cursor:
                cursor.execute(_candidate_counts_sql(), [obj.pk, obj.pk])
                cache[obj.pk] = cursor.fetchone()
        if obj.pk not in cache:
            # Independent correlated aggregates preserve the precise prior
            # counts (including distinct answered IDs), without joining the
            # multi-valued rows or requiring two SQL round trips.
            questions = AttemptQuestion.objects.filter(attempt_id=OuterRef("pk")).order_by().values("attempt_id").annotate(
                total=Count("pk"), review=Count("pk", filter=Q(marked_for_review=True)),
            )
            selections = AnswerSelection.objects.filter(answer__attempt_id=OuterRef("pk")).order_by().values("answer__attempt_id").annotate(
                answered=Count("answer_id", distinct=True),
            )
            cache[obj.pk] = Attempt.objects.filter(pk=obj.pk).annotate(
                q_total=Coalesce(Subquery(questions.values("total")), 0),
                q_answered=Coalesce(Subquery(selections.values("answered")), 0),
                q_review=Coalesce(Subquery(questions.values("review")), 0),
            ).values_list("q_total", "q_answered", "q_review").get()
        return cache[obj.pk]

    def get_total_questions(self, obj):
        return self._counts(obj)[0]

    def get_immediate_score(self, obj):
        from results.immediate_score import immediate_score
        return immediate_score(obj, self.context.get("request"))

    def get_grading_status(self, obj):
        from results.immediate_score import grading_status
        return grading_status(obj)

    def get_answered_count(self, obj):
        return self._counts(obj)[1]

    def get_unanswered_count(self, obj):
        total, answered, _ = self._counts(obj)
        return total - answered

    def get_marked_for_review_count(self, obj):
        return self._counts(obj)[2]

    def get_server_time(self, obj):
        from django.utils import timezone
        return timezone.now()

    def get_remaining_seconds(self, obj):
        from django.utils import timezone
        if obj.status != Attempt.Status.IN_PROGRESS:
            return 0
        return max(int((obj.expires_at - timezone.now()).total_seconds()), 0)


class StartAttemptResponseSerializer(serializers.ModelSerializer):
    assessment_title = serializers.CharField(source="assessment.title", read_only=True)
    assessment_type = serializers.CharField(source="assessment.assessment_type", read_only=True)
    duration_minutes = serializers.IntegerField(source="assessment.duration_minutes", read_only=True)
    total_questions = serializers.SerializerMethodField()

    class Meta:
        model = Attempt
        fields = ("id", "assessment_title", "assessment_type", "duration_minutes", "started_at", "expires_at", "status", "total_questions")

    def get_total_questions(self, obj):
        # Just-created attempts already know the exact committed snapshot
        # count; resumed attempts still count their persisted questions.
        count = getattr(obj, "_created_question_count", None)
        return count if count is not None else obj.attempt_questions.count()


class StaffAttemptSerializer(serializers.ModelSerializer):
    candidate_name = serializers.SerializerMethodField()
    assessment_title = serializers.CharField(source="assessment.title", read_only=True)

    class Meta:
        model = Attempt
        fields = ("id", "candidate_id", "candidate_name", "assessment_id", "assessment_title", "attempt_number", "status", "started_at", "expires_at", "submitted_at", "last_activity_at")

    def get_candidate_name(self, obj):
        return f"{obj.candidate.first_name} {obj.candidate.last_name}".strip()
