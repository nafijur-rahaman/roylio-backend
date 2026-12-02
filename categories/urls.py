from rest_framework.routers import SimpleRouter

from .views import CategoryViewSet, StaffCategoryViewSet

router = SimpleRouter()
router.register('categories', CategoryViewSet, basename='category')
router.register('staff/categories', StaffCategoryViewSet, basename='staff-category')

urlpatterns = router.urls
