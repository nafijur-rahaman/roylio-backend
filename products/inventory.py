"""Stock changes. Every function here requires the variant row to be locked by the caller
(select_for_update inside transaction.atomic) so ledger rows and stock always agree."""
from utils.exceptions import Conflict
from .models import StockMovement, Variant


def lock_variants(ids):
    """Lock variant rows in primary-key order (consistent order prevents deadlocks)."""
    return {v.pk: v for v in Variant.objects.select_for_update(of=('self',)).filter(pk__in=ids).select_related('product__brand').order_by('pk')}


def change_stock(variant, delta, reason, *, actor=None, order_number='', note=''):
    new_stock = variant.stock + delta
    if delta == 0:
        return None
    if new_stock < 0:
        raise Conflict(f'Insufficient stock for {variant.sku}.')
    Variant.objects.filter(pk=variant.pk).update(stock=new_stock)
    variant.stock = new_stock
    return StockMovement.objects.create(variant=variant, change=delta, stock_after=new_stock, reason=reason,
                                        order_number=order_number, note=note[:300], actor=actor)
