from rest_framework.routers import DefaultRouter
from django.urls import path
from .academic_api import SessionViewSet, PeriodViewSet, ClassViewSet, EnrolmentViewSet, AssignmentViewSet, StaffViewSet, SetupViewSet
from .staff_provisioning import TeacherCreateView, TeacherPasswordResetView

router = DefaultRouter()
for prefix, view in [('sessions', SessionViewSet), ('periods', PeriodViewSet), ('classes', ClassViewSet),
                     ('enrolments', EnrolmentViewSet), ('assignments', AssignmentViewSet), ('staff', StaffViewSet), ('setup', SetupViewSet)]:
    router.register(prefix, view, basename=f'institution-core-{prefix}')
urlpatterns = [
    path('staff/teachers/', TeacherCreateView.as_view(), name='teacher-create'),
    path('staff/<int:membership_id>/reset-password/', TeacherPasswordResetView.as_view(), name='teacher-password-reset'),
] + router.urls
