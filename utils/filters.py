from rest_framework.filters import OrderingFilter


class StableOrderingFilter(OrderingFilter):
    """Always append a unique tiebreaker so pagination never repeats or skips rows."""
    def get_ordering(self, request, queryset, view):
        ordering = list(super().get_ordering(request, queryset, view) or [])
        if not any(o.lstrip('-') in ('id', 'pk') for o in ordering):
            ordering.append('-id')
        return ordering
