from django.urls import path
from .views import MyReportCards, ReportCardAction, ReportCards, ReportOptions

urlpatterns = [
    path("options/", ReportOptions.as_view(), name="report-card-options"),
    path("cards/", ReportCards.as_view(), name="report-cards"),
    path("cards/<int:card_id>/<str:action>/", ReportCardAction.as_view(), name="report-card-action"),
    path("my/", MyReportCards.as_view(), name="my-report-cards"),
]
