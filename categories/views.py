from rest_framework import viewsets, permissions

from utils.viewsets import StaffViewSet
from .models import Category
from .serializers import CategorySerializer
from .services import active_category_ids


class CategoryViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [permissions.AllowAny]
    serializer_class = CategorySerializer
    lookup_field = 'slug'
    def get_queryset(self): return Category.objects.filter(pk__in=active_category_ids()).order_by('name')


class StaffCategoryViewSet(StaffViewSet):
    queryset = Category.objects.all().order_by('id')
    serializer_class = CategorySerializer
