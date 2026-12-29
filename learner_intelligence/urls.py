from django.urls import path
from . import views

urlpatterns = [
    path("staff/learners/", views.StaffLearners.as_view()),
    path("staff/learners/<int:candidate_id>/", views.StaffDetail.as_view()),
    path("staff/learners/<int:candidate_id>/actions/", views.StaffAssign.as_view()),
    path("staff/learners/<int:candidate_id>/actions/<int:action_id>/", views.StaffTransition.as_view()),
    path("access/", views.StudentAccess.as_view()),
    path("my/", views.StudentDetail.as_view()),
    path("my/actions/<int:action_id>/", views.StudentTransition.as_view()),
]
