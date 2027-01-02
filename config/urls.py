from django.contrib import admin
from django.urls import include, path
from django.http import HttpResponse
from config.render_runtime import readiness
from rest_framework.routers import DefaultRouter
from institutions.views import InstitutionViewSet
from institutions.platform_views import ClientViewSet, PlatformOverviewView, PlatformExamsView
from candidates.views import CandidateViewSet
from groups.views import GroupViewSet
from subjects.views import SubjectViewSet
from questions.views import TopicViewSet, QuestionViewSet
from questions.platform_library import PlatformSubjectViewSet, PlatformTopicViewSet, PlatformQuestionViewSet
from tenants.views import InstitutionMembershipViewSet, InstitutionDashboardView

router = DefaultRouter()
router.register('platform/library/subjects', PlatformSubjectViewSet, basename='platform-library-subject')
router.register('platform/library/topics', PlatformTopicViewSet, basename='platform-library-topic')
router.register('platform/library/questions', PlatformQuestionViewSet, basename='platform-library-question')
router.register("platform/clients", ClientViewSet, basename="platform-client")
router.register("institutions", InstitutionViewSet, basename="institution")
router.register("memberships", InstitutionMembershipViewSet, basename="membership")
router.register("candidates", CandidateViewSet, basename="candidate")
router.register("groups", GroupViewSet, basename="group")
router.register("subjects", SubjectViewSet, basename="subject")
router.register("topics", TopicViewSet, basename="topic")
router.register("questions", QuestionViewSet, basename="question")

urlpatterns = [path("healthz/", lambda request: HttpResponse("ok", content_type="text/plain"), name="healthz"), path("readyz/", readiness, name="readyz"), path("admin/", admin.site.urls), path("api/v1/", include('questions.docx_urls')), path("api/v1/", include(router.urls)),
               path("api/v1/institution/dashboard/", InstitutionDashboardView.as_view(), name="institution-dashboard"),
               path("api/v1/auth/", include("accounts.auth_urls")),
               path("api/v1/candidate/", include("candidates.candidate_urls")),
               path("api/v1/users/", include("accounts.urls")),
               path("api/v1/assessments/", include("assessments.urls")),
               path("api/v1/attempts/", include("attempts.urls"))]
urlpatterns += [path("api/v1/quick-exam/", include("assessments.quick_urls"))]
urlpatterns += [path("api/v1/institution-core/", include("institutions.academic_urls"))]
urlpatterns += [path("api/v1/academic-operations/", include("academic_operations.urls"))]
urlpatterns += [path("api/v1/teaching-learning/", include("teaching_learning.urls"))]
urlpatterns += [path('api/v1/workspace-billing/', include('institutions.subscription_urls'))]
urlpatterns += [path("api/v1/results/", include("results.urls"))]
urlpatterns += [path("api/v1/academic-records/", include("academic_records.urls"))]
urlpatterns += [path("api/v1/assessment-intelligence/", include("assessment_intelligence.urls"))]
urlpatterns += [path("api/v1/exam-readiness/", include("exam_readiness.urls"))]
urlpatterns += [path("api/v1/guardians/", include("guardian_portal.urls"))]
urlpatterns += [path("api/v1/learner-intelligence/", include("learner_intelligence.urls"))]

urlpatterns += [path("api/v1/platform/overview/", PlatformOverviewView.as_view(), name="platform-overview"),
                path("api/v1/platform/exams/", PlatformExamsView.as_view(), name="platform-exams")]
