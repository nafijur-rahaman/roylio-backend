from rest_framework.routers import SimpleRouter

from .views import (BrandViewSet, ProductViewSet, StaffBrandViewSet, StaffProductViewSet,
                    StaffVariantViewSet, StaffImageViewSet, StaffStockMovementViewSet)

router = SimpleRouter()
router.register('brands', BrandViewSet, basename='brand')
router.register('products', ProductViewSet, basename='product')
router.register('staff/brands', StaffBrandViewSet, basename='staff-brand')
router.register('staff/products', StaffProductViewSet, basename='staff-product')
router.register('staff/variants', StaffVariantViewSet, basename='staff-variant')
router.register('staff/images', StaffImageViewSet, basename='staff-image')
router.register('staff/stock-movements', StaffStockMovementViewSet, basename='staff-stock-movement')

urlpatterns = router.urls
