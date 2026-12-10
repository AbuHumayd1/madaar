from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    AttendanceHistoryView,
    AttendanceOverviewView,
    AttendanceRegisterView,
    OperationsDashboardView,
    OperationsOptionsView,
    TimetableSlotViewSet,
    TimetableViewSet,
)

router = DefaultRouter()
router.register("timetables", TimetableViewSet, basename="academic-timetable")
router.register("slots", TimetableSlotViewSet, basename="academic-timetable-slot")

urlpatterns = [
    path("", include(router.urls)),
    path("options/", OperationsOptionsView.as_view(), name="academic-operations-options"),
    path("attendance/register/", AttendanceRegisterView.as_view(), name="attendance-register"),
    path("attendance/history/", AttendanceHistoryView.as_view(), name="attendance-history"),
    path("attendance/overview/", AttendanceOverviewView.as_view(), name="attendance-overview"),
    path("dashboard/", OperationsDashboardView.as_view(), name="academic-operations-dashboard"),
]
