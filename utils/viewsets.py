from django.db.models.deletion import ProtectedError
from rest_framework import serializers, viewsets

from audit.services import record
from .permissions import IsStoreStaff, StaffModelPermissions


class StaffViewSet(viewsets.ModelViewSet):
    """Staff-only CRUD guarded by Django model permissions; every write is audit-logged.
    Delete is a soft deactivation when the model has is_active."""
    permission_classes = [IsStoreStaff, StaffModelPermissions]

    def perform_create(self, serializer):
        obj = serializer.save()
        record(self.request, f'{obj._meta.label_lower}.create', obj)

    def perform_update(self, serializer):
        obj = serializer.save()
        record(self.request, f'{obj._meta.label_lower}.update', obj, fields=sorted(serializer.validated_data))

    def perform_destroy(self, instance):
        label = instance._meta.label_lower
        if hasattr(instance, 'is_active'):
            instance.is_active = False
            instance.save(update_fields=['is_active'])
            record(self.request, f'{label}.deactivate', instance)
        else:
            pk = instance.pk
            try:
                instance.delete()
            except ProtectedError:
                raise serializers.ValidationError('Object is in use.')
            record(self.request, f'{label}.delete', instance, target_id=pk)
