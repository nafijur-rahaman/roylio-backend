from drf_spectacular.utils import extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from orders.serializers import StaffOrderSerializer
from orders.services import order_queryset
from utils.permissions import IsStoreStaff, has_perm
from .services import mark_cod_collected


class CollectCODView(APIView):
    """Staff records cash collection for a delivered COD order (idempotent)."""
    permission_classes = [IsStoreStaff, has_perm('payments.collect_cod')]

    @extend_schema(request=None, responses=StaffOrderSerializer)
    def post(self, request, pk):
        order = mark_cod_collected(pk, request.user, request)
        return Response(StaffOrderSerializer(order_queryset().get(pk=order.pk)).data)
