import uuid
from django.conf import settings
from django.db import models
from django.db.models import Q, F

class Address(models.Model):
    user=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.CASCADE)
    name=models.CharField(max_length=100)
    phone=models.CharField(max_length=15)
    line1=models.CharField(max_length=200)
    city=models.CharField(max_length=80)
    state=models.CharField(max_length=80)
    pincode=models.CharField(max_length=6)

class Category(models.Model):
    name=models.CharField(max_length=60,unique=True)
    def __str__(self): return self.name

class Product(models.Model):
    name=models.CharField(max_length=120)
    description=models.TextField()
    category=models.ForeignKey(Category,on_delete=models.PROTECT)
    published=models.BooleanField(default=True)
    featured=models.BooleanField(default=False)
    created_at=models.DateTimeField(auto_now_add=True)
    def __str__(self): return self.name

class ProductImage(models.Model):
    product=models.ForeignKey(Product,on_delete=models.CASCADE,related_name='images')
    url=models.URLField(max_length=600)
    alt=models.CharField(max_length=160)
    position=models.PositiveIntegerField(default=0)
    class Meta: ordering=['position','id']

class ProductVariant(models.Model):
    product=models.ForeignKey(Product,on_delete=models.PROTECT,related_name='variants')
    sku=models.CharField(max_length=60,unique=True)
    label=models.CharField(max_length=100)
    price=models.PositiveIntegerField(help_text='INR paise')
    stock=models.PositiveIntegerField(default=0)
    reserved=models.PositiveIntegerField(default=0)
    class Meta:
        constraints=[models.CheckConstraint(condition=Q(reserved__lte=F('stock')),name='reserved_within_stock'),models.CheckConstraint(condition=Q(price__gt=0),name='positive_price')]

class CartItem(models.Model):
    user=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.CASCADE)
    variant=models.ForeignKey(ProductVariant,on_delete=models.CASCADE)
    quantity=models.PositiveSmallIntegerField(default=1)
    class Meta: constraints=[models.UniqueConstraint(fields=['user','variant'],name='unique_cart_variant'),models.CheckConstraint(condition=Q(quantity__gte=1)&Q(quantity__lte=20),name='cart_quantity_range')]

class Order(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    user=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    checkout_key=models.UUIDField()
    fingerprint=models.CharField(max_length=64)
    address=models.JSONField()
    subtotal=models.PositiveIntegerField()
    shipping=models.PositiveIntegerField()
    total=models.PositiveIntegerField()
    payment_state=models.CharField(max_length=24,default='pending')
    fulfilment=models.CharField(max_length=24,default='unfulfilled')
    cancellation_requested=models.BooleanField(default=False)
    expires_at=models.DateTimeField()
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering=['-created_at']
        constraints=[models.UniqueConstraint(fields=['user','checkout_key'],name='checkout_idempotency')]

class OrderItem(models.Model):
    order=models.ForeignKey(Order,on_delete=models.CASCADE,related_name='items')
    variant=models.ForeignKey(ProductVariant,on_delete=models.PROTECT)
    name=models.CharField(max_length=120)
    label=models.CharField(max_length=100)
    sku=models.CharField(max_length=60)
    price=models.PositiveIntegerField()
    quantity=models.PositiveSmallIntegerField()

class StockReservation(models.Model):
    order=models.ForeignKey(Order,on_delete=models.CASCADE,related_name='reservations')
    variant=models.ForeignKey(ProductVariant,on_delete=models.PROTECT)
    quantity=models.PositiveSmallIntegerField()
    active=models.BooleanField(default=True)

class Payment(models.Model):
    order=models.OneToOneField(Order,on_delete=models.CASCADE,related_name='payment')
    provider_order_id=models.CharField(max_length=100,unique=True,null=True,blank=True)
    provider_payment_id=models.CharField(max_length=100,unique=True,null=True,blank=True)
    state=models.CharField(max_length=24,default='creating')
    amount=models.PositiveIntegerField()

class WebhookEvent(models.Model):
    event_id=models.CharField(max_length=128,unique=True)
    created_at=models.DateTimeField(auto_now_add=True)

class OrderStatusHistory(models.Model):
    order=models.ForeignKey(Order,on_delete=models.CASCADE,related_name='history')
    status=models.CharField(max_length=60)
    created_at=models.DateTimeField(auto_now_add=True)
