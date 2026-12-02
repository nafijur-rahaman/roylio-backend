from django.conf import settings
from django.db import transaction
from django.db.models import Q, Min, Prefetch
from django.db.models.functions import Coalesce
from django_filters import rest_framework as filters
from drf_spectacular.utils import extend_schema
from rest_framework import viewsets, permissions, serializers
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.filters import SearchFilter
from rest_framework.response import Response

from audit.services import record
from categories.services import active_category_ids, category_tree_ids
from utils.filters import StableOrderingFilter
from utils.permissions import has_perm, IsStoreStaff, StaffModelPermissions
from utils.viewsets import StaffViewSet
from .inventory import change_stock
from .models import Brand, Product, Variant, ProductImage, StockMovement
from .serializers import (BrandSerializer, ProductWriteSerializer, ProductReadSerializer, VariantSerializer, ImageSerializer,
                          StockMovementSerializer, StockAdjustmentSerializer, LowStockSerializer)


class ProductFilter(filters.FilterSet):
    category = filters.CharFilter(method='filter_category')
    brand = filters.CharFilter(field_name='brand__slug')
    min_price = filters.NumberFilter(field_name='min_price', lookup_expr='gte')
    max_price = filters.NumberFilter(field_name='min_price', lookup_expr='lte')
    featured = filters.BooleanFilter(field_name='is_featured')
    def filter_category(self, qs, name, value):
        return qs.filter(category_id__in=category_tree_ids(value))

    class Meta:
        model = Product
        fields = []

class BrandViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [permissions.AllowAny]
    serializer_class = BrandSerializer
    lookup_field = 'slug'
    queryset = Brand.objects.filter(is_active=True).order_by('name')
class ProductViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [permissions.AllowAny]
    serializer_class = ProductReadSerializer
    lookup_field = 'slug'
    filter_backends = [filters.DjangoFilterBackend, SearchFilter, StableOrderingFilter]
    filterset_class = ProductFilter
    search_fields = ['name','short_description','description','brand__name']
    ordering_fields = ['min_price','created_at','name']
    ordering = ['-created_at','-id']
    def get_queryset(self):
        return Product.objects.filter(is_active=True,category_id__in=active_category_ids()).filter(Q(brand__isnull=True)|Q(brand__is_active=True)).annotate(min_price=Min(Coalesce('variants__sale_price','variants__price'),filter=Q(variants__is_active=True))).filter(min_price__isnull=False).select_related('category','brand').prefetch_related(Prefetch('variants',queryset=Variant.objects.filter(is_active=True).order_by('id'),to_attr='public_variants'),'images')


class StaffBrandViewSet(StaffViewSet):
    queryset = Brand.objects.all().order_by('id')
    serializer_class = BrandSerializer
class StaffProductViewSet(StaffViewSet):
    queryset = Product.objects.all().order_by('-id')
    serializer_class = ProductWriteSerializer


class VariantFilter(filters.FilterSet):
    low_stock = filters.BooleanFilter(method='filter_low_stock', help_text='Active variants at or below LOW_STOCK_THRESHOLD')
    out_of_stock = filters.BooleanFilter(method='filter_out_of_stock')
    class Meta:
        model = Variant
        fields = ['product', 'is_active']
    def filter_low_stock(self, qs, name, value):
        low = Q(is_active=True, stock__lte=settings.LOW_STOCK_THRESHOLD)
        return qs.filter(low) if value else qs.exclude(low)
    def filter_out_of_stock(self, qs, name, value):
        return qs.filter(stock=0) if value else qs.filter(stock__gt=0)


class StaffVariantViewSet(StaffViewSet):
    queryset = Variant.objects.select_related('product').order_by('-id')
    serializer_class = VariantSerializer
    filter_backends = [filters.DjangoFilterBackend, SearchFilter, StableOrderingFilter]
    filterset_class = VariantFilter
    search_fields = ['sku', 'product__name']
    ordering_fields = ['stock', 'price', 'id']

    def get_permissions(self):
        if self.action == 'adjust_stock':
            return [IsStoreStaff(), has_perm('products.adjust_stock')()]
        return super().get_permissions()

    def _require_stock_right(self):
        if not self.request.user.has_perm('products.adjust_stock'):
            raise PermissionDenied('Changing stock requires the adjust_stock permission.')

    def perform_create(self, serializer):
        stock = serializer.validated_data.get('stock', 0)
        if stock: self._require_stock_right()
        with transaction.atomic():
            obj = serializer.save()
            if stock:
                StockMovement.objects.create(variant=obj, change=stock, stock_after=stock, reason=StockMovement.Reason.ADJUSTMENT,
                                             note='Initial stock', actor=self.request.user)
            record(self.request, 'products.variant.create', obj, stock=stock)

    def perform_update(self, serializer):
        # Lock the inventory row and write only submitted fields so a concurrent checkout is never clobbered.
        if 'stock' in serializer.validated_data: self._require_stock_right()
        with transaction.atomic():
            obj = Variant.objects.select_for_update().get(pk=serializer.instance.pk)
            serializer.instance = obj
            serializer.validate(serializer.validated_data)
            data = dict(serializer.validated_data)
            old_stock = obj.stock
            for key, val in data.items(): setattr(obj, key, val)
            if data: obj.save(update_fields=list(data))
            if 'stock' in data and data['stock'] != old_stock:
                StockMovement.objects.create(variant=obj, change=data['stock'] - old_stock, stock_after=data['stock'],
                                             reason=StockMovement.Reason.ADJUSTMENT, note='Staff edit', actor=self.request.user)
            record(self.request, 'products.variant.update', obj, fields=sorted(data))

    @extend_schema(request=StockAdjustmentSerializer, responses=VariantSerializer)
    @action(detail=True, methods=['post'], url_path='adjust-stock')
    def adjust_stock(self, request, pk=None):
        """Add or remove stock by a signed delta; recorded in the inventory ledger."""
        serializer = StockAdjustmentSerializer(data=request.data); serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            variant = Variant.objects.select_for_update().get(pk=self.get_object().pk)
            change_stock(variant, serializer.validated_data['delta'], StockMovement.Reason.ADJUSTMENT,
                         actor=request.user, note=serializer.validated_data['note'])
            record(request, 'products.variant.adjust_stock', variant, delta=serializer.validated_data['delta'],
                   note=serializer.validated_data['note'], stock_after=variant.stock)
        return Response(VariantSerializer(variant).data)

    @extend_schema(responses=LowStockSerializer(many=True))
    @action(detail=False, methods=['get'], url_path='low-stock')
    def low_stock(self, request):
        """Active variants at or below LOW_STOCK_THRESHOLD, lowest first."""
        qs = self.filter_queryset(self.get_queryset()).filter(is_active=True, stock__lte=settings.LOW_STOCK_THRESHOLD).order_by('stock', 'id')
        page = self.paginate_queryset(qs)
        return self.get_paginated_response(LowStockSerializer(page, many=True).data)


class StaffImageViewSet(StaffViewSet):
    queryset = ProductImage.objects.all().order_by('id')
    serializer_class = ImageSerializer
    filter_backends = [filters.DjangoFilterBackend]
    filterset_fields = ['product']
    def perform_create(self, serializer):
        with transaction.atomic():
            product = Product.objects.select_for_update().get(pk=serializer.validated_data['product'].pk)
            if product.images.count() >= settings.MAX_IMAGES_PER_PRODUCT:
                raise serializers.ValidationError({'product': f'A product can have at most {settings.MAX_IMAGES_PER_PRODUCT} images.'})
            super().perform_create(serializer)


class StaffStockMovementViewSet(viewsets.ReadOnlyModelViewSet):
    """Read-only inventory ledger."""
    permission_classes = [IsStoreStaff, StaffModelPermissions]
    queryset = StockMovement.objects.select_related('variant').order_by('-id')
    serializer_class = StockMovementSerializer
    filter_backends = [filters.DjangoFilterBackend]
    filterset_fields = ['variant', 'reason', 'order_number']
