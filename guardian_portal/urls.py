from django.urls import path
from .views import Claim, LearnerOptions, LearnerOverview, Messages, MyLearners, Revoke, StaffLinks, StaffMessages

urlpatterns = [
    path("invite/accept/", Claim.as_view()),
    path("staff/learners/", LearnerOptions.as_view()),
    path("staff/links/", StaffLinks.as_view()),
    path("staff/links/<int:pk>/revoke/", Revoke.as_view()),
    path("staff/links/<int:pk>/messages/", StaffMessages.as_view()),
    path("my/", MyLearners.as_view()),
    path("my/<int:pk>/", LearnerOverview.as_view()),
    path("my/<int:pk>/messages/", Messages.as_view()),
]
