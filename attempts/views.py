from django.db import connection, transaction
from django.db.models import Prefetch, Exists, OuterRef, Q, Subquery
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from assessments.models import Assessment
from institutions.models import Institution
from questions.models import Question, QuestionMedia
from tenants.models import InstitutionMembership
from .models import Answer, AnswerSelection, Attempt, AttemptQuestion, AttemptQuestionOption
from .permissions import IsCandidateUser
from .serializers import (
    AnswerWriteSerializer, CandidateAttemptSerializer, CandidateExamQuestionSerializer,
    ReviewFlagSerializer, StaffAttemptSerializer,
    IntegrityEventSerializer, StartAttemptResponseSerializer, StartAttemptSerializer,
)
from .integrity import ClosedAttemptIntegrityEvent, integrity_state, record_integrity_signal
from .services import (
    AttemptConflict, CompletionReason, defer_attempt, expire_attempt, finalize_attempt,
    lock_candidate_attempt, lock_access_attempt, read_access_attempt, recheck_access_attempt, start_attempt,
)
from .tenancy import candidates_for_user, is_attempt_staff
from .access import ExamAccessContext
from results.immediate_score import grading_status, immediate_score


def _linked_assessment_institutions(user):
    if user.is_superuser or user.institution_memberships.filter(is_active=True, role="platform_admin").exists():
        return Institution.objects.filter(is_active=True).values_list("id", flat=True)
    return InstitutionMembership.objects.filter(
        user=user, is_active=True, institution__is_active=True,
        role__in={"institution_admin", "examiner"},
    ).values_list("institution_id", flat=True)


class AttemptStartView(APIView):
    permission_classes = (IsCandidateUser,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "attempt_start"

    def post(self, request):
        serializer = StartAttemptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        institution_header = request.headers.get("X-Institution-ID")
        if institution_header:
            try:
                institution_header = int(institution_header)
            except (TypeError, ValueError):
                raise ValidationError({"institution": "Select a valid institution."})
        attempt, created = start_attempt(
            request.user, serializer.validated_data["assessment"], institution_id=institution_header,
        )
        if attempt is None:
            return Response({"detail": "The assessment attempt limit has been reached."}, status=status.HTTP_403_FORBIDDEN)
        return Response(
            StartAttemptResponseSerializer(attempt).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class AttemptListView(APIView):
    permission_classes = (IsCandidateUser,)

    def get(self, request):
        owned = Q(candidate__user=request.user, assessment__candidate_access__in=(Assessment.CandidateAccess.ASSIGNED_GROUP, Assessment.CandidateAccess.SPECIFIC_CANDIDATES), assessment__quick_configuration__isnull=True)
        staff_ids = _linked_assessment_institutions(request.user)
        queryset = Attempt.objects.filter(
            owned | Q(institution_id__in=staff_ids), institution__is_active=True,
        ).select_related("assessment", "candidate", "institution").distinct()
        attempt_status = request.query_params.get("status")
        if attempt_status:
            queryset = queryset.filter(status=attempt_status)
        data = []
        now = timezone.now()
        for attempt in queryset:
            if expire_attempt(attempt, now, actor=request.user):
                attempt.refresh_from_db()
            serializer_class = CandidateAttemptSerializer if attempt.candidate.user_id == request.user.pk and not attempt.assessment.uses_quick_delivery else StaffAttemptSerializer
            data.append(serializer_class(attempt, context={"request": request}).data)
        return Response(data)


class AttemptDetailView(APIView):
    permission_classes = (IsCandidateUser,)

    @transaction.atomic
    def get(self, request, attempt_id):
        try:
            attempt = Attempt.objects.select_for_update(of=("self",)).select_related("assessment", "candidate", "institution").get(
                Q(candidate__user=request.user, assessment__candidate_access__in=(Assessment.CandidateAccess.ASSIGNED_GROUP, Assessment.CandidateAccess.SPECIFIC_CANDIDATES), assessment__quick_configuration__isnull=True) | Q(institution_id__in=_linked_assessment_institutions(request.user)),
                pk=attempt_id, institution__is_active=True,
            )
        except Attempt.DoesNotExist:
            raise NotFound()
        expire_attempt(attempt, actor=request.user)
        if attempt.candidate.user_id == request.user.pk and not attempt.assessment.uses_quick_delivery:
            return Response(CandidateAttemptSerializer(attempt, context={"request": request}).data)
        return Response(StaffAttemptSerializer(attempt).data)


class CandidateAttemptAccessMixin:
    def access_context(self, request):
        return request.auth if isinstance(request.auth, ExamAccessContext) else None

    def actor(self, request):
        context = self.access_context(request)
        return context.user if context else request.user

    def lock_attempt(self, request, attempt_id):
        context = self.access_context(request)
        return lock_access_attempt(context, attempt_id) if context else lock_candidate_attempt(request.user, attempt_id)

    def read_response(self, request, attempt_id, prepare, *, question_id=None):
        context = self.access_context(request)
        if context and context.access_mode == "quick":
            attempt = read_access_attempt(context, attempt_id)
            data = prepare(attempt)
            fresh = recheck_access_attempt(context, attempt_id, question_id=question_id)
            # Recheck live score visibility as well as session authorization.
            if isinstance(data, dict) and "immediate_score" in data and not fresh.assessment.show_score_immediately:
                data["immediate_score"] = None
            return Response(data)
        # Keep the portal runner's existing atomic locking/expiry behavior.
        with transaction.atomic():
            attempt = self.lock_attempt(request, attempt_id)
            expire_attempt(attempt, actor=self.actor(request))
            return Response(prepare(attempt))


class AttemptSubmitView(CandidateAttemptAccessMixin, APIView):
    permission_classes = (IsCandidateUser,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "attempt_submit"

    @transaction.atomic
    def post(self, request, attempt_id):
        attempt = self.lock_attempt(request, attempt_id)
        attempt, newly_finalized = defer_attempt(
            attempt, reason=CompletionReason.MANUAL, actor=self.actor(request),
        )
        if attempt.status == Attempt.Status.EXPIRED:
            return Response({"detail": "Attempt has expired."}, status=status.HTTP_409_CONFLICT)
        return Response({
            "id": attempt.pk, "status": attempt.status, "submitted_at": attempt.submitted_at,
            "immediate_score": immediate_score(attempt, request),
            "grading_status": grading_status(attempt),
            "detail": "Attempt submitted." if newly_finalized else "Attempt was already submitted.",
        })


class AttemptIntegrityView(CandidateAttemptAccessMixin, APIView):
    permission_classes = (IsCandidateUser,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "attempt_integrity"

    def get(self, request, attempt_id):
        return self.read_response(request, attempt_id, integrity_state)

    @transaction.atomic
    def post(self, request, attempt_id):
        serializer = IntegrityEventSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            result = record_integrity_signal(self.access_context(request) or request.user, attempt_id, serializer.validated_data["signal"])
        except ClosedAttemptIntegrityEvent as error:
            return Response({"detail": error.detail}, status=status.HTTP_409_CONFLICT)
        if result.get("event_rejected"):
            return Response({"detail": "The attempt has expired."}, status=status.HTTP_409_CONFLICT)
        return Response(result)


class AttemptQuestionListView(CandidateAttemptAccessMixin, APIView):
    permission_classes = (IsCandidateUser,)

    def get(self, request, attempt_id):
        def prepare(attempt):
            # One narrow, statement-consistent read; no per-row model/DRF
            # construction. Keep the same explicit candidate-safe field allowlist.
            selections = AnswerSelection.objects.filter(
                answer__attempt_id=attempt.pk, answer__question_id=OuterRef("question_id"),
            )
            rows = attempt.attempt_questions.annotate(
                answered=Exists(selections),
            ).order_by("order").values_list("question_id", "order", "answered", "marked_for_review")
            return [
                {"id": question_id, "order": order, "answered": answered, "marked_for_review": review}
                for question_id, order, answered, review in rows
            ]
        return self.read_response(request, attempt_id, prepare)


def _candidate_question_projection(attempt, question_id):
    """One PostgreSQL snapshot, containing only candidate-visible question data."""
    from django.contrib.postgres.expressions import ArraySubquery
    from django.db.models.functions import JSONObject
    options = AttemptQuestionOption.objects.filter(attempt_question_id=OuterRef("pk")).order_by("order", "id").values(
        payload=JSONObject(id="option_id", text="option__text"),
    )
    media = QuestionMedia.objects.filter(question_id=OuterRef("question_id")).order_by("order", "id").values(
        payload=JSONObject(id="pk", alt_text="alt_text", caption="caption", order="order"),
    )
    selected = AnswerSelection.objects.filter(
        answer__attempt_id=OuterRef("attempt_id"), answer__question_id=OuterRef("question_id"),
    ).order_by("option_id").values("option_id")
    row = AttemptQuestion.objects.filter(attempt_id=attempt.pk, question_id=question_id).annotate(
        candidate_options=ArraySubquery(options),
        candidate_media=ArraySubquery(media),
        candidate_selections=ArraySubquery(selected),
    ).values("pk", "question_id", "order", "marked_for_review", "question__text",
             "question__question_type", "question__institution_id", "candidate_options",
             "candidate_media", "candidate_selections").first()
    if row is None:
        raise NotFound()
    selector = f'?institution={row["question__institution_id"]}' if row["question__institution_id"] else ""
    return {
        "id": row["question_id"], "attempt_question_id": row["pk"], "order": row["order"],
        "question": {
            "id": row["question_id"], "text": row["question__text"],
            "question_type": row["question__question_type"],
            "media": [{"id": str(m["id"]), "url": f'/api/v1/questions/media/{m["id"]}/{selector}',
                       "alt_text": m["alt_text"] or "Question illustration",
                       "caption": m["caption"], "order": m["order"]} for m in row["candidate_media"]],
        },
        "options": row["candidate_options"], "marked_for_review": row["marked_for_review"],
        "selected_options": row["candidate_selections"],
    }


class AttemptQuestionDetailView(CandidateAttemptAccessMixin, APIView):
    permission_classes = (IsCandidateUser,)

    def get(self, request, attempt_id, question_id):
        def prepare(attempt):
            if connection.vendor == "postgresql":
                return _candidate_question_projection(attempt, question_id)
            row = get_object_or_404(
                AttemptQuestion.objects.select_related("question").only(
                    "id", "attempt_id", "question_id", "order", "marked_for_review",
                    "question__text", "question__question_type", "question__institution_id",
                ).prefetch_related(
                    Prefetch("ordered_options", queryset=AttemptQuestionOption.objects.select_related("option").only(
                        "attempt_question_id", "option_id", "order", "option__text",
                    )),
                ),
                attempt=attempt, question_id=question_id,
            )
            return CandidateExamQuestionSerializer(row).data
        return self.read_response(request, attempt_id, prepare, question_id=question_id)


def _insert_first_answer(attempt, question_id, option_ids, now):
    """Persist first answer, choices and activity under the existing attempt lock.

    PostgreSQL executes the dependent writes atomically in one statement. No
    conflict is ignored; a duplicate or any insert/update error rolls the
    entire surrounding request back. Updates/clears keep the existing ORM path.
    """
    if not connection.in_atomic_block or not option_ids:
        raise transaction.TransactionManagementError("A locked first-answer transaction is required.")
    quote = connection.ops.quote_name
    answer_table = quote(Answer._meta.db_table)
    selection_table = quote(AnswerSelection._meta.db_table)
    attempt_table = quote(Attempt._meta.db_table)
    with connection.cursor() as cursor:
        cursor.execute(f"""
            WITH saved_answer AS (
                INSERT INTO {answer_table}
                    (attempt_id, question_id, answered_at, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id
            ), saved_choices AS (
                INSERT INTO {selection_table} (answer_id, option_id, created_at)
                SELECT saved_answer.id, choices.option_id, %s
                FROM saved_answer CROSS JOIN unnest(%s::bigint[]) AS choices(option_id)
                RETURNING answer_id
            )
            UPDATE {attempt_table}
            SET last_activity_at = %s, updated_at = %s
            WHERE id = %s AND EXISTS (SELECT 1 FROM saved_choices)
        """, [attempt.pk, question_id, now, now, now, now, option_ids, now, now, attempt.pk])
        if cursor.rowcount != 1:
            raise RuntimeError("First-answer activity update did not affect one attempt.")
    attempt.last_activity_at = attempt.updated_at = now


class AttemptAnswerView(CandidateAttemptAccessMixin, APIView):
    permission_classes = (IsCandidateUser,)

    @transaction.atomic
    def put(self, request, attempt_id, question_id):
        return self._save(request, attempt_id, question_id)

    @transaction.atomic
    def patch(self, request, attempt_id, question_id):
        return self._save(request, attempt_id, question_id)

    def _save(self, request, attempt_id, question_id):
        attempt = self.lock_attempt(request, attempt_id)
        if expire_attempt(attempt, actor=self.actor(request)):
            return Response({"detail": "Attempt has expired; answers are locked."}, status=status.HTTP_409_CONFLICT)
        if attempt.status != Attempt.Status.IN_PROGRESS:
            raise AttemptConflict("Answers can only be changed during an in-progress attempt.")
        # The attempt mutex serializes answer mutations. Fetch only the
        # offered option IDs, question type and existing answer identity
        # in one query, retaining the original question ownership check.
        existing_answer = Answer.objects.filter(
            attempt_id=attempt.pk, question_id=OuterRef("question_id"),
        ).values("pk")
        offered = list(AttemptQuestion.objects.filter(
            attempt_id=attempt.pk, question_id=question_id,
        ).order_by().annotate(existing_answer_id=Subquery(existing_answer[:1])).values_list(
            "question__question_type", "ordered_options__option_id",
            "ordered_options__option__question_id", "existing_answer_id",
        ))
        if not offered:
            raise NotFound()
        question_type, _, _, answer_id = offered[0]
        serializer = AnswerWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        option_ids = serializer.validated_data["selected_options"]
        if question_type in {Question.Type.MULTIPLE_CHOICE, Question.Type.TRUE_FALSE} and len(option_ids) > 1:
            raise ValidationError({"selected_options": "This question accepts only one selected option."})
        available = {option_id for _, option_id, owner_id, _ in offered if owner_id == question_id}
        if not set(option_ids).issubset(available):
            raise ValidationError({"selected_options": "Every selected option must belong to this question and attempt."})
        now = timezone.now()
        if connection.vendor == "postgresql" and option_ids and answer_id is None:
            _insert_first_answer(attempt, question_id, option_ids, now)
            return Response({"question": question_id, "selected_options": option_ids, "answered": True})
        # Existing edits/clears still load the persisted row and use the
        # same model save/delete paths; first answers need no extra lookup.
        answer = Answer.objects.get(pk=answer_id, attempt=attempt, question_id=question_id) if answer_id else None
        if not option_ids:
            if answer:
                answer.delete()
        else:
            if answer is None:
                answer = Answer.objects.create(attempt=attempt, question_id=question_id, answered_at=now)
            else:
                answer.answered_at = now
                answer.save(update_fields=("answered_at", "updated_at"))
                answer.selections.all().delete()
            AnswerSelection.objects.bulk_create([
                AnswerSelection(answer=answer, option_id=option_id) for option_id in option_ids
            ])
        attempt.last_activity_at = now
        attempt.save(update_fields=("last_activity_at", "updated_at"))
        return Response({"question": question_id, "selected_options": option_ids, "answered": bool(option_ids)})


class AttemptReviewFlagView(CandidateAttemptAccessMixin, APIView):
    permission_classes = (IsCandidateUser,)

    @transaction.atomic
    def patch(self, request, attempt_id, question_id):
        attempt = self.lock_attempt(request, attempt_id)
        if expire_attempt(attempt, actor=self.actor(request)):
            return Response({"detail": "Attempt has expired; review state is locked."}, status=status.HTTP_409_CONFLICT)
        if attempt.status != Attempt.Status.IN_PROGRESS:
            raise AttemptConflict("Review state can only change during an in-progress attempt.")
        serializer = ReviewFlagSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        attempt_question = get_object_or_404(AttemptQuestion, attempt=attempt, question_id=question_id)
        attempt_question.marked_for_review = serializer.validated_data["marked_for_review"]
        attempt_question.save(update_fields=("marked_for_review", "updated_at"))
        now = timezone.now()
        attempt.last_activity_at = now
        attempt.save(update_fields=("last_activity_at", "updated_at"))
        return Response({"question": question_id, "marked_for_review": attempt_question.marked_for_review})
