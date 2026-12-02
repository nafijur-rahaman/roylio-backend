from rest_framework import serializers

from .models import Category


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = '__all__'
    def validate_parent(self, parent):
        original = parent
        seen = set()
        while parent is not None:
            if parent.pk in seen or (self.instance and parent.pk == self.instance.pk): raise serializers.ValidationError('Category cycle is not allowed.')
            seen.add(parent.pk)
            parent = parent.parent
        return original
