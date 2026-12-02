from django.http import HttpResponse
from django.template.loader import render_to_string
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import extend_schema,OpenApiParameter,OpenApiTypes
from rest_framework import viewsets,status
from rest_framework.decorators import action
from rest_framework.filters import SearchFilter
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from utils.filters import StableOrderingFilter
from utils.permissions import StaffActionPermission
from .filters import OrderFilter,StaffOrderFilter
from .models import Order
from .serializers import (CheckoutSerializer,OrderSerializer,StaffOrderSerializer,StatusSerializer,CancelSerializer,
                          ShippingSerializer,ReceiveReturnSerializer)
from .services import checkout,order_queryset,transition_order,receive_return,update_shipping

INVOICE_DOC={200:OpenApiTypes.STR}

def render_invoice(order):
    html=render_to_string('orders/invoice.html',{'order':order,'items':order.items.all(),'payment':getattr(order,'payment',None)})
    response=HttpResponse(html,content_type='text/html; charset=utf-8')
    response['Content-Security-Policy']="default-src 'none'; style-src 'unsafe-inline'"
    response['Cache-Control']='private, no-store'
    return response

class CheckoutView(APIView):
    throttle_classes=[ScopedRateThrottle]
    throttle_scope='checkout'
    @extend_schema(request=CheckoutSerializer,responses={201:OrderSerializer,200:OrderSerializer},parameters=[OpenApiParameter('Idempotency-Key',str,OpenApiParameter.HEADER,required=True)])
    def post(self,request):
        serializer=CheckoutSerializer(data=request.data); serializer.is_valid(raise_exception=True)
        order,created=checkout(request.user,serializer.validated_data,request.headers.get('Idempotency-Key','').strip())
        return Response(OrderSerializer(order_queryset().get(pk=order.pk)).data,status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)
class OrderViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class=OrderSerializer
    filter_backends=[DjangoFilterBackend,StableOrderingFilter]
    filterset_class=OrderFilter
    ordering_fields=['created_at','total']
    ordering=['-created_at','-id']
    def get_queryset(self): return order_queryset().filter(user=self.request.user) if self.request.user.is_authenticated else Order.objects.none()
    @extend_schema(request=CancelSerializer,responses=OrderSerializer)
    @action(detail=True,methods=['post'])
    def cancel(self,request,pk=None):
        serializer=CancelSerializer(data=request.data); serializer.is_valid(raise_exception=True)
        order=transition_order(self.get_object().pk,request.user,'cancelled',reason=serializer.validated_data['reason'])
        return Response(self.get_serializer(order_queryset().get(pk=order.pk)).data)
    @extend_schema(responses=INVOICE_DOC)
    @action(detail=True,methods=['get'])
    def invoice(self,request,pk=None):
        """Printable HTML invoice for your own order (use the browser's Print / Save as PDF)."""
        return render_invoice(self.get_object())
class StaffOrderViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes=[StaffActionPermission]
    staff_perms={'list':'orders.view_order','retrieve':'orders.view_order','invoice':'orders.view_order',
                 'change_status':'orders.change_order','update_shipping':'orders.change_order','receive_return':'orders.receive_return'}
    serializer_class=StaffOrderSerializer
    queryset=order_queryset()
    filter_backends=[DjangoFilterBackend,SearchFilter,StableOrderingFilter]
    filterset_class=StaffOrderFilter
    search_fields=['number','user__email']
    ordering_fields=['created_at','total']
    ordering=['-created_at','-id']
    @extend_schema(request=StatusSerializer,responses=StaffOrderSerializer)
    @action(detail=True,methods=['post'],url_path='status')
    def change_status(self,request,pk=None):
        serializer=StatusSerializer(data=request.data); serializer.is_valid(raise_exception=True)
        d=serializer.validated_data
        order=transition_order(self.get_object().pk,request.user,d['status'],staff=True,reason=d['reason'],courier_name=d['courier_name'],tracking_number=d['tracking_number'],request=request)
        return Response(self.get_serializer(order_queryset().get(pk=order.pk)).data)
    @extend_schema(request=ShippingSerializer,responses=StaffOrderSerializer)
    @action(detail=True,methods=['post'],url_path='shipping')
    def update_shipping(self,request,pk=None):
        """Set or correct courier name and tracking number."""
        serializer=ShippingSerializer(data=request.data); serializer.is_valid(raise_exception=True)
        order=update_shipping(self.get_object().pk,request.user,serializer.validated_data['courier_name'],serializer.validated_data['tracking_number'],request=request)
        return Response(self.get_serializer(order_queryset().get(pk=order.pk)).data)
    @extend_schema(request=ReceiveReturnSerializer,responses=StaffOrderSerializer)
    @action(detail=True,methods=['post'],url_path='receive-return')
    def receive_return(self,request,pk=None):
        """Confirm the goods physically came back (failed delivery or customer return); restocks once."""
        serializer=ReceiveReturnSerializer(data=request.data); serializer.is_valid(raise_exception=True)
        order=receive_return(self.get_object().pk,request.user,restock=serializer.validated_data['restock'],note=serializer.validated_data['note'],request=request)
        return Response(self.get_serializer(order_queryset().get(pk=order.pk)).data)
    @extend_schema(responses=INVOICE_DOC)
    @action(detail=True,methods=['get'])
    def invoice(self,request,pk=None):
        return render_invoice(self.get_object())
