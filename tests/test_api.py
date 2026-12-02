from decimal import Decimal
from django.contrib.auth.models import Group
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient
from users.models import User,Address
from categories.models import Category
from products.models import Product,Variant
from orders.models import Order
from payments.models import Payment

@override_settings(STORE_SHIPPING_FEE=Decimal('80.00'))
class StoreTests(TestCase):
    def setUp(self):
        self.client=APIClient()
        self.user=User.objects.create_user('customer@example.com','Strong-Password-789!',email_verified=True)
        self.other=User.objects.create_user('other@example.com','Strong-Password-789!',email_verified=True)
        self.staff=User.objects.create_user('staff@example.com','Strong-Password-789!',is_staff=True,email_verified=True)
        self.staff.groups.set(Group.objects.all())
        self.address=Address.objects.create(user=self.user,recipient='Customer',phone='01700000000',line1='Example street',city='Dhaka')
        self.category=Category.objects.create(name='Clothing',slug='clothing')
        self.product=Product.objects.create(name='T-Shirt',slug='t-shirt',category=self.category,is_active=True)
        self.variant=Variant.objects.create(product=self.product,sku='TEE-M',price=Decimal('1000.00'),sale_price=Decimal('900.00'),stock=5)
    def login(self,user=None): self.client.force_authenticate(user or self.user)
    def add(self,qty=2): return self.client.post('/api/v1/cart/items/',{'variant_id':self.variant.pk,'quantity':qty},format='json')
    def checkout(self,key='key-1',address=None): return self.client.post('/api/v1/checkout/',{'address_id':address or self.address.pk},format='json',HTTP_IDEMPOTENCY_KEY=key)
    def test_public_catalog(self):
        response=self.client.get('/api/v1/products/?category=clothing')
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.data['results'][0]['min_price'],'900.00')
        self.product.is_active=False; self.product.save()
        self.assertEqual(self.client.get('/api/v1/products/t-shirt/').status_code,404)
    def test_jwt_auth(self):
        response=self.client.post('/api/v1/auth/login/',{'email':'CUSTOMER@example.com','password':'Strong-Password-789!'},format='json')
        self.assertEqual(response.status_code,200)
        self.client.credentials(HTTP_AUTHORIZATION='Bearer '+response.data['access'])
        self.assertEqual(self.client.get('/api/v1/auth/me/').data['email'],self.user.email)
        self.assertEqual(self.client.post('/api/v1/auth/logout/',{'refresh':response.data['refresh']},format='json').status_code,204)
        self.assertEqual(self.client.post('/api/v1/auth/token/refresh/',{'refresh':response.data['refresh']},format='json').status_code,401)
    def test_registration_cannot_escalate(self):
        response=self.client.post('/api/v1/auth/register/',{'email':'new@example.com','password':'Completely-New-987!','is_staff':True},format='json')
        self.assertEqual(response.status_code,201)
        self.assertFalse(User.objects.get(email='new@example.com').is_staff)
    def test_checkout_idempotency_and_snapshot(self):
        self.login(); self.assertEqual(self.add().status_code,201)
        response=self.checkout(); self.assertEqual(response.status_code,201,response.data)
        self.assertEqual(response.data['total'],'1880.00'); self.assertEqual(response.data['payment']['status'],'unpaid')
        self.variant.refresh_from_db(); self.assertEqual(self.variant.stock,3)
        self.assertEqual(self.checkout().status_code,200); self.assertEqual(Order.objects.count(),1)
        self.assertEqual(self.client.get('/api/v1/cart/').data['items'],[])
        self.variant.sale_price=Decimal('800.00'); self.variant.save()
        order=Order.objects.get(); self.assertEqual(order.items.get().unit_price,Decimal('900.00'))
        self.address.line1='New street'; self.address.save(); self.assertEqual(order.address['line1'],'Example street')
    def test_stock_failure_preserves_cart(self):
        self.login(); self.assertEqual(self.add(6).status_code,400); self.add(5)
        Variant.objects.filter(pk=self.variant.pk).update(stock=2)
        self.assertEqual(self.checkout().status_code,400); self.assertEqual(Order.objects.count(),0)
        self.assertEqual(len(self.client.get('/api/v1/cart/').data['items']),1)
    def test_cancel_restores_once(self):
        self.login(); self.add(); order=self.checkout().data['id']
        url=f'/api/v1/orders/{order}/cancel/'
        self.assertEqual(self.client.post(url).status_code,200); self.assertEqual(self.client.post(url).status_code,200)
        self.variant.refresh_from_db(); self.assertEqual(self.variant.stock,5)
        self.assertEqual(Payment.objects.get().status,'cancelled')
    def test_access_control(self):
        self.login(); self.add(); order=self.checkout().data['id']; self.login(self.other)
        self.assertEqual(self.client.get(f'/api/v1/orders/{order}/').status_code,404)
        self.assertEqual(self.client.get(f'/api/v1/addresses/{self.address.pk}/').status_code,404)
        self.assertEqual(self.client.get('/api/v1/staff/orders/').status_code,403)
    def test_order_lifecycle(self):
        self.login(); self.add(); order=self.checkout().data['id']; self.login(self.staff)
        url=f'/api/v1/staff/orders/{order}/status/'
        self.assertEqual(self.client.post(url,{'status':'delivered'},format='json').status_code,409)
        for state in ('confirmed','processing','shipped','delivered'):
            self.assertEqual(self.client.post(url,{'status':state},format='json').status_code,200)
        self.assertEqual(Payment.objects.get().status,'unpaid')
        self.assertEqual(self.client.post(f'/api/v1/staff/orders/{order}/collect-cod/').status_code,200)
        self.assertEqual(Payment.objects.get().status,'paid')
