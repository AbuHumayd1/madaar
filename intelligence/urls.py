from django.urls import path

from . import views

urlpatterns = [
    path("assessments/", views.AssessmentListView.as_view()),
    path("assessments/<int:assessment_pk>/", views.AssessmentInsightView.as_view()),
    path("assessments/<int:assessment_pk>/grading/", views.GradingOverviewView.as_view()),
    path("assessments/<int:assessment_pk>/grading/mark-missing/", views.MarkMissingView.as_view()),
    path("assessments/<int:assessment_pk>/adjustments/", views.ProposalView.as_view()),
    path("assessments/<int:assessment_pk>/adjustments/<int:pk>/<str:action>/", views.DecisionView.as_view()),
    path("assessments/<int:assessment_pk>/integrity/", views.IntegrityView.as_view()),
    path("assessments/<int:assessment_pk>/integrity/incidents/<int:pk>/", views.IncidentView.as_view()),
    path("cohorts/", views.CohortView.as_view()),
    path("learners/", views.LearnerListView.as_view()),
    path("learners/<int:candidate_pk>/", views.LearnerInsightView.as_view()),
]
