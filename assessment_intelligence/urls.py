from django.urls import path
from . import views

urlpatterns = [
    path("exams/", views.Exams.as_view()),
    path("exams/<int:exam_id>/analytics/", views.Analytics.as_view()),
    path("exams/<int:exam_id>/regrades/", views.Regrades.as_view()),
    path("results/<int:result_id>/regrade/", views.RequestRegrade.as_view()),
    path("regrades/<int:case_id>/decide/", views.DecideRegrade.as_view()),
    path("incidents/", views.Incidents.as_view()),
    path("incidents/<int:attempt_id>/review/", views.ReviewIncident.as_view()),
]
