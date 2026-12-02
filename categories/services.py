from .models import Category


def active_category_ids():
    """IDs of active categories whose whole ancestor chain is active."""
    rows = list(Category.objects.values_list('id', 'parent_id', 'is_active'))
    ids = {i for i, p, a in rows if a and p is None}
    while True:
        more = ids | {i for i, p, a in rows if a and p in ids}
        if more == ids: return ids
        ids = more


def category_tree_ids(slug):
    """IDs of the active category with this slug plus its active descendants."""
    rows = list(Category.objects.values_list('id', 'parent_id', 'slug', 'is_active'))
    ids = {i for i, p, s, a in rows if s == slug and a}
    while True:
        next_ids = ids | {i for i, p, s, a in rows if a and p in ids}
        if next_ids == ids: return ids
        ids = next_ids
