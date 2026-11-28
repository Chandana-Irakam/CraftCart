import hashlib, hmac, json, uuid
from datetime import timedelta
import requests
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from .models import Order, OrderItem, ProductVariant, StockReservation, Payment, CartItem, OrderStatusHistory


def provider_request(method, path, **kwargs):
    if not settings.RAZORPAY_KEY_ID.startswith('rzp_test_') or not settings.RAZORPAY_KEY_SECRET:
        raise ValidationError('Configure Razorpay test keys before checkout.')
    response=requests.request(method,'https://api.razorpay.com/v1/'+path,auth=(settings.RAZORPAY_KEY_ID,settings.RAZORPAY_KEY_SECRET),timeout=15,**kwargs)
    response.raise_for_status()
    return response.json()


def create_checkout(user, address, key):
    try: key=uuid.UUID(str(key))
    except (ValueError,TypeError): raise ValidationError('A valid Idempotency-Key UUID is required.')
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=user.pk)
        prior=Order.objects.filter(user=user,checkout_key=key).first()
        if prior: return prior
        items=list(CartItem.objects.filter(user=user).order_by('variant_id'))
        if not items: raise ValidationError('Your bag is empty.')
        variants={v.pk:v for v in ProductVariant.objects.select_for_update().filter(pk__in=[i.variant_id for i in items]).order_by('pk')}
        subtotal=0
        for item in items:
            v=variants[item.variant_id]
            if not v.product.published or v.stock-v.reserved < item.quantity:
                raise ValidationError(f'{v.product.name}: insufficient available stock.')
            subtotal+=v.price*item.quantity
        snapshot={field:getattr(address,field) for field in ['name','phone','line1','city','state','pincode']}
        fingerprint=hashlib.sha256(json.dumps([(i.variant_id,i.quantity) for i in items]).encode()).hexdigest()
        order=Order.objects.create(user=user,checkout_key=key,fingerprint=fingerprint,address=snapshot,subtotal=subtotal,shipping=settings.SHIPPING_PAISE,total=subtotal+settings.SHIPPING_PAISE,expires_at=timezone.now()+timedelta(minutes=15))
        for item in items:
            v=variants[item.variant_id]
            v.reserved+=item.quantity
            v.save(update_fields=['reserved'])
            OrderItem.objects.create(order=order,variant=v,name=v.product.name,label=v.label,sku=v.sku,price=v.price,quantity=item.quantity)
            StockReservation.objects.create(order=order,variant=v,quantity=item.quantity)
        Payment.objects.create(order=order,amount=order.total)
        OrderStatusHistory.objects.create(order=order,status='Awaiting payment')
        # Remove only the items captured in this snapshot; new additions remain separate.
        CartItem.objects.filter(pk__in=[i.pk for i in items]).delete()
    if settings.PAYMENT_MODE=='simulator':
        Payment.objects.filter(order=order).update(provider_order_id='sim_'+order.id.hex,state='ready')
    else:
        try:
            result=provider_request('POST','orders',json={'amount':order.total,'currency':'INR','receipt':order.id.hex})
            Payment.objects.filter(order=order).update(provider_order_id=result['id'],state='ready')
        except (requests.RequestException,KeyError,ValidationError):
            # A timed-out provider call may have succeeded. Never blindly repeat it.
            Payment.objects.filter(order=order).update(state='needs_review')
            OrderStatusHistory.objects.create(order=order,status='Provider creation needs review')
    order.refresh_from_db()
    return order


@transaction.atomic
def release_order(order_id):
    order=Order.objects.select_for_update().get(pk=order_id)
    if order.payment_state!='pending': return False
    reservations=list(order.reservations.filter(active=True).order_by('variant_id'))
    variants={v.pk:v for v in ProductVariant.objects.select_for_update().filter(pk__in=[r.variant_id for r in reservations]).order_by('pk')}
    for r in reservations:
        v=variants[r.variant_id]; v.reserved-=r.quantity; v.save(update_fields=['reserved'])
        r.active=False; r.save(update_fields=['active'])
    order.payment_state='expired'; order.save(update_fields=['payment_state'])
    OrderStatusHistory.objects.create(order=order,status='Reservation expired')
    return True


@transaction.atomic
def confirm_payment(order_id,payment_id,amount,currency='INR'):
    order=Order.objects.select_for_update().get(pk=order_id)
    payment=Payment.objects.select_for_update().get(order=order)
    if amount!=order.total or currency!='INR': raise ValidationError('Payment amount or currency mismatch.')
    if payment.state in ('captured','reconciliation'):
        if payment.provider_payment_id!=payment_id: raise ValidationError('Different payment already recorded.')
        return order
    if order.payment_state!='pending' or order.expires_at<=timezone.now():
        if order.payment_state=='pending': release_order(order.id)
        order.payment_state='reconciliation'
        payment.state='reconciliation'
        message='Late payment: seller reconciliation required'
    else:
        reservations=list(order.reservations.filter(active=True).order_by('variant_id'))
        variants={v.pk:v for v in ProductVariant.objects.select_for_update().filter(pk__in=[r.variant_id for r in reservations]).order_by('pk')}
        for r in reservations:
            v=variants[r.variant_id]; v.stock-=r.quantity; v.reserved-=r.quantity
            v.save(update_fields=['stock','reserved'])
            r.active=False; r.save(update_fields=['active'])
        order.payment_state='paid'; payment.state='captured'; message='Payment confirmed'
    payment.provider_payment_id=payment_id; payment.save()
    order.save(update_fields=['payment_state'])
    OrderStatusHistory.objects.create(order=order,status=message)
    return order


def check_signature(body,signature,secret):
    return bool(secret and signature) and hmac.compare_digest(hmac.new(secret.encode(),body,hashlib.sha256).hexdigest(),signature)
