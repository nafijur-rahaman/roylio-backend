from django.conf import settings
from rest_framework import serializers
from categories.serializers import CategorySerializer
from .models import Brand, Product, Variant, ProductImage, StockMovement

class BrandSerializer(serializers.ModelSerializer):
    class Meta:
        model = Brand
        fields = '__all__'

class VariantSerializer(serializers.ModelSerializer):
    effective_price = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    class Meta:
        model = Variant
        fields = '__all__'
    def validate(self, attrs):
        price = attrs.get('price', getattr(self.instance,'price',None))
        sale = attrs.get('sale_price', getattr(self.instance,'sale_price',None))
        if sale is not None and price is not None and sale > price: raise serializers.ValidationError({'sale_price':'Cannot exceed regular price.'})
        return attrs
    def validate_attributes(self, value):
        if not isinstance(value, dict): raise serializers.ValidationError('Expected an object.')
        return value
    def validate_product(self, value):
        if self.instance and value.pk != self.instance.product_id: raise serializers.ValidationError('Variant cannot be moved to another product.')
        return value

class PublicVariantSerializer(serializers.ModelSerializer):
    effective_price = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    in_stock = serializers.SerializerMethodField()
    def get_in_stock(self, obj) -> bool: return obj.stock > 0
    class Meta:
        model = Variant
        fields = ('id','sku','attributes','price','sale_price','effective_price','in_stock')

class ImageSerializer(serializers.ModelSerializer):
    ALLOWED_FORMATS = {'JPEG': ('.jpg', '.jpeg'), 'PNG': ('.png',), 'WEBP': ('.webp',)}
    class Meta:
        model = ProductImage
        fields = '__all__'
    def validate_image(self, image):
        if image.size > settings.MAX_IMAGE_BYTES: raise serializers.ValidationError(f'Image must be {settings.MAX_IMAGE_BYTES // (1024*1024)} MB or smaller.')
        fmt = getattr(getattr(image, 'image', None), 'format', None)
        if fmt not in self.ALLOWED_FORMATS: raise serializers.ValidationError('Use JPEG, PNG or WebP.')
        if not image.name.lower().endswith(self.ALLOWED_FORMATS[fmt]): raise serializers.ValidationError('File extension does not match the image content.')
        w, h = image.image.width, image.image.height
        if min(w, h) < 100 or max(w, h) > settings.MAX_IMAGE_DIMENSION: raise serializers.ValidationError(f'Image must be between 100 and {settings.MAX_IMAGE_DIMENSION} pixels on each side.')
        return image
    def validate_product(self, product):
        if self.instance and product.pk != self.instance.product_id: raise serializers.ValidationError('Image cannot be moved to another product.')
        if not self.instance and product.images.count() >= settings.MAX_IMAGES_PER_PRODUCT:
            raise serializers.ValidationError(f'A product can have at most {settings.MAX_IMAGES_PER_PRODUCT} images.')
        return product

class ProductWriteSerializer(serializers.ModelSerializer):
    class Meta:
        model = Product
        fields = '__all__'
    # specifications size/shape is bounded by the model validator (utils.validators).

class ProductReadSerializer(serializers.ModelSerializer):
    category = CategorySerializer(read_only=True)
    brand = BrandSerializer(read_only=True)
    variants = PublicVariantSerializer(many=True, read_only=True, source='public_variants')
    images = ImageSerializer(many=True, read_only=True)
    min_price = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    class Meta:
        model = Product
        fields = ('id','name','slug','category','brand','short_description','description','specifications','is_featured','variants','images','min_price','created_at')


class StockMovementSerializer(serializers.ModelSerializer):
    sku = serializers.CharField(source='variant.sku', read_only=True)
    class Meta:
        model = StockMovement
        fields = ('id','variant','sku','change','stock_after','reason','order_number','note','actor','created_at')
        read_only_fields = fields

class StockAdjustmentSerializer(serializers.Serializer):
    delta = serializers.IntegerField(min_value=-1000000, max_value=1000000)
    note = serializers.CharField(max_length=300)
    def validate_delta(self, value):
        if value == 0: raise serializers.ValidationError('Delta must not be zero.')
        return value

class LowStockSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source='product.name', read_only=True)
    class Meta:
        model = Variant
        fields = ('id','sku','product','product_name','stock','is_active')
        read_only_fields = fields
