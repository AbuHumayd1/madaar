from rest_framework.routers import DefaultRouter
from .views import CurriculumViewSet, AllocationViewSet
from .lesson_api import SchemeViewSet, PlanViewSet, DeliveryViewSet, LearningContextViewSet, CoverageViewSet

router = DefaultRouter()
router.register('curriculum', CurriculumViewSet, basename='learning-curriculum')
router.register('class-curriculum', AllocationViewSet, basename='learning-class-curriculum')
router.register('schemes', SchemeViewSet, basename='learning-scheme')
router.register('plans', PlanViewSet, basename='learning-plan')
router.register('deliveries', DeliveryViewSet, basename='learning-delivery')
router.register('contexts', LearningContextViewSet, basename='learning-context')
router.register('coverage', CoverageViewSet, basename='learning-coverage')
urlpatterns = router.urls
