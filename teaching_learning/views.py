from django.core.exceptions import ValidationError as ModelValidationError
from django.db import IntegrityError
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError, NotFound
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from tenants.querysets import resolve_institution_context
from . import services
from .models import CurriculumVersion
from .serializers import CurriculumInput, CurriculumOutput, AllocationInput, AllocationOutput, StrictInput


class CurriculumPagination(PageNumberPagination):
    page_size = 25


class LearningAccessMixin:
    permission_classes = (IsAuthenticated,)
    pagination_class = CurriculumPagination

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        manage = request.method not in ('GET', 'HEAD', 'OPTIONS')
        self.institution = resolve_institution_context(request, {'institution_admin'} if manage else {'institution_admin', 'teacher'})
        services.require_curriculum_access(request.user, self.institution, manage=manage)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response['Cache-Control'] = 'no-store, private'
        return response

    def invoke(self, service, **values):
        try:
            return service(self.request.user, self.institution, **values)
        except ModelValidationError as error:
            raise ValidationError(getattr(error, 'message_dict', None) or error.messages)
        except IntegrityError:
            raise ValidationError('A matching curriculum record already exists.')
        except CurriculumVersion.DoesNotExist:
            raise NotFound()


class CurriculumViewSet(LearningAccessMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = CurriculumOutput
    http_method_names = ('get', 'post', 'put', 'head', 'options')

    def get_queryset(self):
        return services.visible_curricula(self.request.user, self.institution).prefetch_related('objectives')

    def create(self, request):
        serializer = CurriculumInput(data=request.data, context={'institution': self.institution})
        serializer.is_valid(raise_exception=True)
        row = self.invoke(services.create_curriculum, **serializer.validated_data)
        return Response(CurriculumOutput(row).data, status=status.HTTP_201_CREATED)

    def update(self, request, pk=None):
        row = self.get_object()
        serializer = CurriculumInput(data=request.data, context={'institution': self.institution})
        serializer.is_valid(raise_exception=True)
        row = self.invoke(services.edit_curriculum, pk=row.pk, **serializer.validated_data)
        return Response(CurriculumOutput(row).data)

    @action(detail=True, methods=['post'])
    def publish(self, request, pk=None):
        row = self.get_object()
        serializer = StrictInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(CurriculumOutput(self.invoke(services.publish_curriculum, pk=row.pk)).data)

    @action(detail=True, methods=['post'])
    def revise(self, request, pk=None):
        row = self.get_object()
        serializer = StrictInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(CurriculumOutput(self.invoke(services.revise_curriculum, pk=row.pk)).data, status=201)


class AllocationViewSet(LearningAccessMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = AllocationOutput
    http_method_names = ('get', 'post', 'head', 'options')

    def get_queryset(self):
        return services.visible_allocations(self.request.user, self.institution).order_by('pk')

    def create(self, request):
        serializer = AllocationInput(data=request.data, context={'institution': self.institution})
        serializer.is_valid(raise_exception=True)
        row = self.invoke(services.link_curriculum, **serializer.validated_data)
        return Response(AllocationOutput(row).data, status=201)
