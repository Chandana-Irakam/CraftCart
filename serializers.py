import re
from rest_framework import serializers
from .models import *

class VariantSerializer(serializers.ModelSerializer):
    available=serializers.SerializerMethodField()
    class Meta: model=ProductVariant; fields=['id','sku','label','price','stock','reserved','available']; read_only_fields=['reserved']
    def get_available(self,obj): return obj.stock-obj.reserved
    def validate_price(self,value):
        if value<100 or value>100000000: raise serializers.ValidationError('Price must be ₹1–₹10,00,000.')
        return value
    def validate_stock(self,value):
        if self.instance and value<self.instance.reserved: raise serializers.ValidationError('Stock cannot be lower than reserved quantity.')
        return value

class ImageSerializer(serializers.ModelSerializer):
    class Meta: model=ProductImage; fields=['id','url','alt','position']

class ProductSerializer(serializers.ModelSerializer):
    variants=VariantSerializer(many=True,read_only=True)
    images=ImageSerializer(many=True,read_only=True)
    category_name=serializers.CharField(source='category.name',read_only=True)
    class Meta: model=Product; fields=['id','name','description','category','category_name','published','featured','variants','images']

class AddressSerializer(serializers.ModelSerializer):
    class Meta: model=Address; exclude=['user']
    def validate_pincode(self,value):
        if not re.fullmatch(r'[1-9][0-9]{5}',value): raise serializers.ValidationError('Enter a valid six-digit Indian PIN code.')
        return value
    def validate_phone(self,value):
        if not re.fullmatch(r'[6-9][0-9]{9}',value): raise serializers.ValidationError('Enter a ten-digit Indian mobile number.')
        return value

class CartSerializer(serializers.ModelSerializer):
    variant=VariantSerializer(read_only=True)
    product=ProductSerializer(source='variant.product',read_only=True)
    class Meta: model=CartItem; fields=['id','variant','product','quantity']

class OrderItemSerializer(serializers.ModelSerializer):
    class Meta: model=OrderItem; fields=['name','label','sku','price','quantity']

class OrderSerializer(serializers.ModelSerializer):
    items=OrderItemSerializer(many=True,read_only=True)
    history=serializers.SerializerMethodField()
    provider_order_id=serializers.CharField(source='payment.provider_order_id',read_only=True)
    provider_state=serializers.CharField(source='payment.state',read_only=True)
    class Meta: model=Order; fields=['id','address','subtotal','shipping','total','payment_state','fulfilment','cancellation_requested','expires_at','created_at','items','history','provider_order_id','provider_state']
    def get_history(self,obj): return list(obj.history.order_by('created_at').values('status','created_at'))
