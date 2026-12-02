"""Remove image files that no longer have a database row, but only after the transaction commits
and only when no other row still references the same file."""
from django.db import transaction
from django.db.models.signals import post_delete, pre_save
from django.dispatch import receiver

from .models import ProductImage


def _delete_if_unused(storage, name):
    if name and not ProductImage.objects.filter(image=name).exists():
        storage.delete(name)


@receiver(post_delete, sender=ProductImage, dispatch_uid='products.image_deleted')
def image_deleted(sender, instance, **kwargs):
    storage, name = instance.image.storage, instance.image.name
    transaction.on_commit(lambda: _delete_if_unused(storage, name))


@receiver(pre_save, sender=ProductImage, dispatch_uid='products.image_replaced')
def image_replaced(sender, instance, **kwargs):
    if not instance.pk:
        return
    old = ProductImage.objects.filter(pk=instance.pk).values_list('image', flat=True).first()
    if old and old != instance.image.name:
        storage = instance.image.storage
        transaction.on_commit(lambda: _delete_if_unused(storage, old))
