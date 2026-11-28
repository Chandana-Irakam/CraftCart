import hashlib,hmac,json,uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.db import connection,close_old_connections
from django.test import TestCase,TransactionTestCase,override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework.exceptions import ValidationError
from .models import *
from .services import create_checkout,confirm_payment,release_order

class Fixture:
    def seed(self):
        self.user=get_user_model().objects.create_user('alice','alice@example.test','Strongpass!473')
        self.other=get_user_model().objects.create_user('bob','bob@example.test','Strongpass!474')
        self.category=Category.objects.create(name='Rings')
        self.product=Product.objects.create(name='Test ring',description='A sample',category=self.category)
        self.variant=ProductVariant.objects.create(product=self.product,sku='R-1',label='Gold',price=120000,stock=3)
        self.address=Address.objects.create(user=self.user,name='Alice',phone='9876543210',line1='1 Test Road',city='Hyderabad',state='Telangana',pincode='500001')
        self.client=APIClient();self.client.force_authenticate(self.user)
    def make_order(self,key=None,quantity=1):
        CartItem.objects.update_or_create(user=self.user,variant=self.variant,defaults={'quantity':quantity})
        return create_checkout(self.user,self.address,key or uuid.uuid4())

@override_settings(PAYMENT_MODE='simulator',DEBUG=True)
class CommerceTests(Fixture,TestCase):
    def setUp(self):self.seed()
    def test_server_totals_ignore_browser_prices(self):
        CartItem.objects.create(user=self.user,variant=self.variant,quantity=2)
        r=self.client.post('/api/checkout/',{'address_id':self.address.pk,'total':1,'price':1},format='json',HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
        self.assertEqual(r.status_code,201);self.assertEqual(r.data['subtotal'],240000)
    def test_duplicate_checkout_only_reserves_once(self):
        key=uuid.uuid4();first=self.make_order(key);second=create_checkout(self.user,self.address,key)
        self.assertEqual(first.pk,second.pk);self.assertEqual(Order.objects.count(),1)
        self.variant.refresh_from_db();self.assertEqual(self.variant.reserved,1)
    def test_insufficient_stock_rolls_back(self):
        with self.assertRaises(ValidationError):self.make_order(quantity=4)
        self.assertEqual(Order.objects.count(),0);self.variant.refresh_from_db();self.assertEqual(self.variant.reserved,0)
    def test_payment_consumes_stock_exactly_once(self):
        o=self.make_order();confirm_payment(o.pk,'pay_1',o.total);confirm_payment(o.pk,'pay_1',o.total)
        self.variant.refresh_from_db();self.assertEqual((self.variant.stock,self.variant.reserved),(2,0))
    def test_wrong_amount_rejected(self):
        o=self.make_order()
        with self.assertRaises(ValidationError):confirm_payment(o.pk,'pay_1',1)
        o.refresh_from_db();self.assertEqual(o.payment_state,'pending')
    def test_expiry_releases_without_consuming(self):
        o=self.make_order();release_order(o.pk);release_order(o.pk)
        self.variant.refresh_from_db();self.assertEqual((self.variant.stock,self.variant.reserved),(3,0))
    def test_late_payment_reconciles_without_stock_change(self):
        o=self.make_order();o.expires_at=timezone.now()-timedelta(seconds=1);o.save()
        confirm_payment(o.pk,'late_1',o.total);self.variant.refresh_from_db();o.refresh_from_db()
        self.assertEqual(o.payment_state,'reconciliation');self.assertEqual((self.variant.stock,self.variant.reserved),(3,0))
    def test_historical_prices_and_address_are_immutable(self):
        o=self.make_order();self.variant.price=900000;self.variant.save();self.address.city='Mumbai';self.address.save()
        o.refresh_from_db();self.assertEqual(o.items.get().price,120000);self.assertEqual(o.address['city'],'Hyderabad')
    def test_other_customer_cannot_access_order_or_address(self):
        o=self.make_order();self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(f'/api/orders/{o.pk}/').status_code,404)
        self.assertEqual(self.client.patch(f'/api/addresses/{self.address.pk}/',{'city':'Hacked'}).status_code,404)
    def test_non_staff_cannot_change_inventory(self):
        self.assertEqual(self.client.patch(f'/api/admin/variants/{self.variant.pk}/',{'stock':100}).status_code,403)
        self.assertEqual(self.client.get('/api/admin/summary/').status_code,403)
    def test_cart_quantity_limits(self):
        for q in [-1,21,'invalid']:
            self.assertEqual(self.client.post('/api/cart/',{'variant_id':self.variant.pk,'quantity':q}).status_code,400)
    def test_invalid_signature_rejected(self):
        o=self.make_order();self.assertEqual(self.client.post('/api/payments/verify/',{'order_id':o.pk,'razorpay_payment_id':'bad','razorpay_signature':'bad'}).status_code,400)
    @override_settings(RAZORPAY_WEBHOOK_SECRET='test-webhook-secret')
    def test_signed_webhook_deduplicated(self):
        o=self.make_order();o.payment.provider_order_id='order_test';o.payment.save()
        payload=json.dumps({'event':'payment.captured','payload':{'payment':{'entity':{'order_id':'order_test','id':'pay_webhook','amount':o.total,'currency':'INR'}}}})
        signature=hmac.new(b'test-webhook-secret',payload.encode(),hashlib.sha256).hexdigest()
        for _ in range(2):
            r=self.client.post('/api/payments/webhook/',payload,content_type='application/json',HTTP_X_RAZORPAY_SIGNATURE=signature,HTTP_X_RAZORPAY_EVENT_ID='event_1');self.assertEqual(r.status_code,200)
        self.variant.refresh_from_db();self.assertEqual(self.variant.stock,2);self.assertEqual(WebhookEvent.objects.count(),1)
    def test_bad_webhook_rejected(self):
        self.assertEqual(self.client.post('/api/payments/webhook/',{},format='json').status_code,400)
    @override_settings(PAYMENT_MODE='razorpay')
    def test_provider_timeout_preserves_recoverable_order(self):
        import requests
        with patch('shop.services.provider_request',side_effect=requests.Timeout):o=self.make_order()
        self.assertEqual(o.payment.state,'needs_review');self.assertEqual(o.payment_state,'pending')
    def test_anonymous_login_requires_csrf(self):
        c=APIClient(enforce_csrf_checks=True)
        self.assertEqual(c.post('/api/auth/login/',{'username':'alice','password':'Strongpass!473'}).status_code,403)
    def test_session_customer_journey(self):
        c=APIClient(enforce_csrf_checks=True);token=c.get('/api/auth/me/').data['csrfToken']
        r=c.post('/api/auth/register/',{'username':'charlie','email':'charlie@example.test','password':'UnusualPass!839'},HTTP_X_CSRFTOKEN=token);self.assertEqual(r.status_code,200)
        token=r.data['csrfToken'];headers={'HTTP_X_CSRFTOKEN':token}
        self.assertEqual(c.get('/api/products/').status_code,200)
        self.assertEqual(c.post('/api/cart/',{'variant_id':self.variant.pk,'quantity':1},**headers).status_code,200)
        address=c.post('/api/addresses/',{'name':'Charlie','phone':'9876543210','line1':'1 Test Road','city':'Hyderabad','state':'Telangana','pincode':'500001'},**headers)
        self.assertEqual(address.status_code,201)
        o=c.post('/api/checkout/',{'address_id':address.data['id']},HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),**headers)
        self.assertEqual(o.status_code,201)
        paid=c.post('/api/payments/simulate/',{'order_id':o.data['id'],'result':'success'},**headers)
        self.assertEqual(paid.data['payment_state'],'paid');self.assertEqual(len(c.get('/api/orders/').data),1)

@override_settings(PAYMENT_MODE='simulator',DEBUG=True)
class ConcurrencyTests(Fixture,TransactionTestCase):
    def setUp(self):self.seed()
    def test_two_customers_cannot_reserve_final_item(self):
        if connection.vendor!='postgresql': self.skipTest('Requires PostgreSQL row locks; SQLite cannot validate this guarantee.')
        self.variant.stock=1;self.variant.save()
        second_address=Address.objects.create(user=self.other,name='Bob',phone='9876543211',line1='2 Test Road',city='Hyderabad',state='Telangana',pincode='500001')
        for u in [self.user,self.other]: CartItem.objects.create(user=u,variant=self.variant,quantity=1)
        def purchase(pair):
            close_old_connections()
            try:
                create_checkout(pair[0],pair[1],uuid.uuid4());return 'reserved'
            except ValidationError:return 'unavailable'
            finally:close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(purchase,[(self.user,self.address),(self.other,second_address)]))
        self.assertCountEqual(results,['reserved','unavailable']);self.variant.refresh_from_db();self.assertEqual(self.variant.reserved,1)
