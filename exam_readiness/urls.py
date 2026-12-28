from django.urls import path
from . import views, advanced_views as advanced

urlpatterns = [
    path("sources/", advanced.StaffOfficialSources.as_view()),
    path("my/sources/", advanced.LearnerOfficialSources.as_view()),
    path("syllabus/<int:version_id>/coverage/", advanced.StaffCoverage.as_view()),
    path("formats/", advanced.StaffFormats.as_view()),
    path("formats/local/", advanced.StaffPaperSpecifications.as_view()),
    path("formats/check/", advanced.StaffFormatCheck.as_view()),
    path("programmes/<int:programme_id>/format/", advanced.StaffProgrammeFormat.as_view()),
    path("syllabus/options/", advanced.SyllabusOptions.as_view()),
    path("syllabus/", advanced.StaffSyllabuses.as_view()),
    path("syllabus/<int:version_id>/entries/", advanced.StaffSyllabusEntries.as_view()),
    path("syllabus/<int:version_id>/activation/", advanced.SyllabusActivation.as_view()),
    path("mock-options/", advanced.StaffMockOptions.as_view()),
    path("programmes/", advanced.StaffProgrammes.as_view()),
    path("programmes/<int:programme_id>/activation/", advanced.ProgrammeActivation.as_view()),
    path("my/syllabuses/", advanced.MySyllabuses.as_view()),
    path("my/syllabuses/<int:version_id>/evidence/", advanced.MySyllabusEvidence.as_view()),
    path("my/programmes/", advanced.MyProgrammes.as_view()),
    path("catalogue/", views.Catalogue.as_view()),
    path("profiles/", views.Profiles.as_view()),
    path("profiles/<int:profile_id>/activation/", views.ProfileActivation.as_view()),
    path("profiles/<int:profile_id>/learners/", views.StaffLearners.as_view()),
    path("access/", views.StudentAccess.as_view()),
    path("my/", views.StudentReadiness.as_view()),
    path("my/<int:profile_id>/topics/", views.StudentTopics.as_view()),
]
