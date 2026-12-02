"""Granular staff groups. Staff accounts need is_staff=True plus membership in one or more groups."""
from django.apps import apps
from django.contrib.auth.management import create_permissions
from django.contrib.auth.models import Group, Permission

CRUD = ('add', 'change', 'delete', 'view')

# group name -> list of (app_label, model, [actions]) or (app_label, None, [custom codenames])
STAFF_GROUPS = {
    'Catalog Manager': [
        ('categories', 'category', CRUD), ('products', 'brand', CRUD), ('products', 'product', CRUD),
        ('products', 'variant', ('add', 'change', 'delete', 'view')), ('products', 'productimage', CRUD),
    ],
    'Inventory Manager': [
        ('products', 'variant', ('view',)), ('products', 'variant', ('adjust_stock',)),
        ('products', 'stockmovement', ('view',)),
    ],
    'Order Manager': [
        ('orders', 'order', ('view', 'change', 'receive_return')), ('orders', 'orderitem', ('view',)),
        ('orders', 'orderevent', ('view',)),
    ],
    'Payment Manager': [
        ('payments', 'payment', ('view', 'collect_cod')), ('payments', 'paymenttransaction', ('view',)),
        ('orders', 'order', ('view',)),
    ],
}


def sync_staff_groups():
    for app_label in ('categories', 'products', 'orders', 'payments'):
        create_permissions(apps.get_app_config(app_label), verbosity=0)
    for name, rules in STAFF_GROUPS.items():
        group, _ = Group.objects.get_or_create(name=name)
        perms = []
        for app_label, model, actions in rules:
            for action in actions:
                codename = action if action in ('adjust_stock', 'receive_return', 'collect_cod') else f'{action}_{model}'
                perms.append(Permission.objects.get(content_type__app_label=app_label, codename=codename))
        group.permissions.set(perms)
