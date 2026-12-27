from django.urls import path
from . import views

urlpatterns = [
    path("catalogue/", views.Catalogue.as_view()),
    path("profiles/", views.Profiles.as_view()),
    path("profiles/<int:profile_id>/activation/", views.ProfileActivation.as_view()),
    path("profiles/<int:profile_id>/learners/", views.StaffLearners.as_view()),
    path("access/", views.StudentAccess.as_view()),
    path("my/", views.StudentReadiness.as_view()),
    path("my/<int:profile_id>/topics/", views.StudentTopics.as_view()),
]
