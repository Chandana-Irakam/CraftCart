import json, os, hashlib
import requests
from django.conf import settings
from django.contrib.auth import authenticate, login, logout, get_user_model
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.db import transaction, connection
from django.db.models import Sum, Q, F
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_encode, urlsafe_base64_decode
from django.views.decorators.csrf import csrf_protect, csrf_exempt
from rest_framework import viewsets, permissions, serializers
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.response import Response
from rest_framework.authentication import SessionAuthentication
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import exception_handler as drf_exception_handler
from rest_framework.exceptions import ValidationError
from .models import *
from .serializers import *
from .services import *


def exception_handler(exc,context):
    if isinstance(exc,DjangoValidationError): exc=ValidationError(exc.messages)
    response=drf_exception_handler(exc,context)
    if response is not None: response.data={'error':response.data}
    return response

class AuthThrottle(AnonRateThrottle): rate='10/min'

def user_data(user): return {'id':user.pk,'username':user.username,'email':user.email,'is_staff':user.is_staff} if user.is_authenticated else None

@api_view(['GET'])
@permission_classes([permissions.AllowAny])
def me(request):
    return Response({'user':user_data(request.user),'csrfToken':get_token(request),'payment_mode':settings.PAYMENT_MODE,'razorpay_key':settings.RAZORPAY_KEY_ID,'shipping':settings.SHIPPING_PAISE})

@csrf_protect
@api_view(['POST'])
@permission_classes([permissions.AllowAny])
@throttle_classes([AuthThrottle])
def auth(request,action):
    SessionAuthentication().enforce_csrf(request)
    data=request.data
    if action=='logout':
        logout(request); return Response({'ok':True})
    if action=='register':
        class Registration(serializers.Serializer):
            username=serializers.RegexField(r'^[a-zA-Z0-9_]{3,30}$')
            email=serializers.EmailField()
            password=serializers.CharField(max_length=128)
        s=Registration(data=data); s.is_valid(raise_exception=True); d=s.validated_data
        candidate=get_user_model()(username=d['username'],email=d['email'])
        validate_password(d['password'],candidate)
        with transaction.atomic():
            if get_user_model().objects.filter(Q(username__iexact=d['username'])|Q(email__iexact=d['email'])).exists(): raise ValidationError('Username or email is already registered.')
            user=get_user_model().objects.create_user(**d)
        login(request,user)
    elif action=='login':
        user=authenticate(request,username=str(data.get('username','')),password=str(data.get('password','')))
        if not user: raise ValidationError('Incorrect username or password.')
        login(request,user)
    elif action=='reset':
        for user in get_user_model().objects.filter(email__iexact=str(data.get('email','')),is_active=True):
            uid=urlsafe_base64_encode(force_bytes(user.pk)); token=default_token_generator.make_token(user)
            send_mail('Reset your CraftCart password',f'{settings.FRONTEND_URL}/?reset={uid}&token={token}',settings.DEFAULT_FROM_EMAIL,[user.email])
        return Response({'message':'If the account exists, a reset link has been sent.'})
    elif action=='reset-confirm':
        try: user=get_user_model().objects.get(pk=force_str(urlsafe_base64_decode(str(data.get('uid','')))))
        except (ValueError,TypeError,OverflowError,get_user_model().DoesNotExist): raise ValidationError('Invalid reset link.')
        if not default_token_generator.check_token(user,str(data.get('token',''))): raise ValidationError('Invalid or expired reset link.')
        password=str(data.get('password','')); validate_password(password,user)
        user.set_password(password); user.save(); return Response({'ok':True})
    else: raise ValidationError('Unknown authentication action.')
    return Response({'user':user_data(user),'csrfToken':get_token(request)})

class ProductViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes=[permissions.AllowAny]
    serializer_class=ProductSerializer
    def get_queryset(self):
        qs=Product.objects.filter(published=True).select_related('category').prefetch_related('images','variants').order_by('id')
        if self.request.query_params.get('q'): qs=qs.filter(Q(name__icontains=self.request.query_params['q'])|Q(description__icontains=self.request.query_params['q']))
        if self.request.query_params.get('category','').isdigit(): qs=qs.filter(category_id=self.request.query_params['category'])
        return qs

@api_view(['GET'])
@permission_classes([permissions.AllowAny])
def categories(request): return Response(list(Category.objects.order_by('name').values('id','name')))

class AddressViewSet(viewsets.ModelViewSet):
    serializer_class=AddressSerializer
    def get_queryset(self): return Address.objects.filter(user=self.request.user).order_by('-id')
    def perform_create(self,serializer): serializer.save(user=self.request.user)

@api_view(['GET','POST','DELETE'])
def cart(request):
    if request.method=='DELETE': CartItem.objects.filter(user=request.user).delete()
    elif request.method=='POST':
        class ItemInput(serializers.Serializer):
            variant_id=serializers.IntegerField(min_value=1)
            quantity=serializers.IntegerField(min_value=0,max_value=20)
        s=ItemInput(data=request.data); s.is_valid(raise_exception=True); d=s.validated_data
        with transaction.atomic():
            get_user_model().objects.select_for_update().get(pk=request.user.pk)
            v=get_object_or_404(ProductVariant,pk=d['variant_id'],product__published=True)
            if d['quantity']>v.stock-v.reserved: raise ValidationError('Not enough stock available.')
            if d['quantity']==0: CartItem.objects.filter(user=request.user,variant=v).delete()
            else: CartItem.objects.update_or_create(user=request.user,variant=v,defaults={'quantity':d['quantity']})
    return Response(CartSerializer(CartItem.objects.filter(user=request.user).select_related('variant__product'),many=True).data)

@api_view(['POST'])
def checkout(request):
    class Input(serializers.Serializer): address_id=serializers.IntegerField(min_value=1)
    s=Input(data=request.data);s.is_valid(raise_exception=True)
    address=get_object_or_404(Address,user=request.user,pk=s.validated_data['address_id'])
    order=create_checkout(request.user,address,request.headers.get('Idempotency-Key'))
    return Response(OrderSerializer(Order.objects.get(pk=order.pk)).data, status=201)

class OrderViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class=OrderSerializer
    def get_queryset(self): return Order.objects.filter(user=self.request.user).prefetch_related('items','history')

@api_view(['POST'])
def cancel_request(request,pk):
    order=get_object_or_404(Order,user=request.user,pk=pk)
    if order.fulfilment in ('delivered','cancelled'): raise ValidationError('This order cannot be cancelled.')
    order.cancellation_requested=True; order.save(update_fields=['cancellation_requested'])
    return Response(OrderSerializer(order).data)

@api_view(['POST'])
def simulate(request):
    if not settings.DEBUG or settings.PAYMENT_MODE!='simulator': return Response(status=404)
    order=get_object_or_404(Order,user=request.user,pk=request.data.get('order_id'))
    if request.data.get('result')=='failed':
        release_order(order.pk); return Response(OrderSerializer(Order.objects.get(pk=order.pk)).data)
    return Response(OrderSerializer(confirm_payment(order.pk,'sim_pay_'+order.id.hex,order.total)).data)

@api_view(['POST'])
def verify(request):
    order=get_object_or_404(Order,user=request.user,pk=request.data.get('order_id'))
    pid=str(request.data.get('razorpay_payment_id',''))
    provider_id=order.payment.provider_order_id
    if not provider_id or not check_signature(f'{provider_id}|{pid}'.encode(),str(request.data.get('razorpay_signature','')),settings.RAZORPAY_KEY_SECRET): raise ValidationError('Invalid payment signature.')
    try: payment=provider_request('GET','payments/'+pid)
    except requests.RequestException: return Response({'error':'Verification temporarily unavailable; webhook can still confirm.'},status=503)
    if payment.get('order_id')!=provider_id: raise ValidationError('Payment order mismatch.')
    if payment.get('status')!='captured': return Response({'message':'Payment awaiting capture.'},status=202)
    return Response(OrderSerializer(confirm_payment(order.pk,pid,payment['amount'],payment['currency'])).data)

@csrf_exempt
def webhook(request):
    if request.method!='POST': return JsonResponse({'error':'POST required'},status=405)
    if not check_signature(request.body,request.headers.get('X-Razorpay-Signature',''),settings.RAZORPAY_WEBHOOK_SECRET): return JsonResponse({'error':'Invalid signature'},status=400)
    try:
        event=json.loads(request.body)
        if event.get('event')!='payment.captured': return JsonResponse({'ignored':True})
        p=event['payload']['payment']['entity']
        with transaction.atomic():
            payment=Payment.objects.filter(provider_order_id=p['order_id']).first()
            if not payment: return JsonResponse({'error':'Unknown provider order; retry after reconciliation'},status=503)
            event_id=request.headers.get('X-Razorpay-Event-Id') or hashlib.sha256(request.body).hexdigest()
            _,created=WebhookEvent.objects.get_or_create(event_id=event_id)
            if created: confirm_payment(payment.order_id,p['id'],p['amount'],p['currency'])
        return JsonResponse({'ok':True})
    except (KeyError,ValueError,ValidationError): return JsonResponse({'error':'Invalid payment event'},status=400)

class SellerProductViewSet(viewsets.ModelViewSet):
    permission_classes=[permissions.IsAdminUser]
    serializer_class=ProductSerializer
    queryset=Product.objects.all().select_related('category').prefetch_related('images','variants').order_by('id')
    http_method_names=['get','post','patch','head','options']

class SellerVariantViewSet(viewsets.ModelViewSet):
    permission_classes=[permissions.IsAdminUser]
    class SellerSerializer(VariantSerializer):
        class Meta(VariantSerializer.Meta): fields=VariantSerializer.Meta.fields+['product']
    serializer_class=SellerSerializer
    queryset=ProductVariant.objects.all()
    http_method_names=['get','post','patch','head','options']
    def update(self,request,*args,**kwargs):
        with transaction.atomic():
            instance=ProductVariant.objects.select_for_update().get(pk=kwargs['pk'])
            serializer=self.get_serializer(instance,data=request.data,partial=True); serializer.is_valid(raise_exception=True); serializer.save()
            return Response(serializer.data)

class SellerOrderViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes=[permissions.IsAdminUser]
    serializer_class=OrderSerializer
    queryset=Order.objects.all().prefetch_related('items','history')

@api_view(['POST'])
@permission_classes([permissions.IsAdminUser])
def fulfil(request,pk):
    transitions={'unfulfilled':['processing','cancelled'],'processing':['shipped','cancelled'],'shipped':['delivered'],'delivered':[],'cancelled':[]}
    with transaction.atomic():
        order=get_object_or_404(Order.objects.select_for_update(),pk=pk)
        target=request.data.get('status')
        if order.payment_state!='paid' or target not in transitions[order.fulfilment]: raise ValidationError('Invalid fulfilment transition or unpaid order.')
        if target=='cancelled': raise ValidationError('Paid cancellations require manual refund reconciliation; no automatic refund is implemented.')
        order.fulfilment=target; order.save(update_fields=['fulfilment'])
        OrderStatusHistory.objects.create(order=order,status=target.title())
    return Response(OrderSerializer(order).data)

@api_view(['GET'])
@permission_classes([permissions.IsAdminUser])
def summary(request):
    paid=Order.objects.filter(payment_state='paid')
    return Response({'revenue':paid.aggregate(total=Sum('total'))['total'] or 0,'paid_orders':paid.count(),'pending_orders':Order.objects.filter(payment_state='pending').count(),'reconciliation':Order.objects.filter(Q(payment_state='reconciliation')|Q(payment__state='needs_review')).count(),'low_stock':VariantSerializer(ProductVariant.objects.filter(stock__lte=F('reserved')+5),many=True).data})

@api_view(['POST'])
@permission_classes([permissions.IsAdminUser])
def upload_image(request):
    from PIL import Image
    import io, time
    file=request.FILES.get('image')
    if not file or file.size>5*1024*1024: raise ValidationError('Choose an image up to 5 MB.')
    try:
        im=Image.open(file); im.verify()
        if im.format not in ('JPEG','PNG','WEBP'): raise ValueError()
        file.seek(0); im=Image.open(file); im.thumbnail((2000,2000)); output=io.BytesIO(); im.convert('RGB').save(output,format='JPEG',quality=85)
    except Exception: raise ValidationError('Invalid JPEG, PNG, or WebP image.')
    product=get_object_or_404(Product,pk=request.data.get('product_id'))
    cloud=os.getenv('CLOUDINARY_CLOUD_NAME'); key=os.getenv('CLOUDINARY_API_KEY'); secret=os.getenv('CLOUDINARY_API_SECRET')
    if not all((cloud,key,secret)): return Response({'error':'Cloudinary credentials are not configured.'},status=503)
    timestamp=str(int(time.time())); signature=hashlib.sha1(f'folder=craftcart&timestamp={timestamp}{secret}'.encode()).hexdigest()
    try:
        r=requests.post(f'https://api.cloudinary.com/v1_1/{cloud}/image/upload',data={'api_key':key,'timestamp':timestamp,'folder':'craftcart','signature':signature},files={'file':('product.jpg',output.getvalue(),'image/jpeg')},timeout=30); r.raise_for_status()
        with transaction.atomic():
            ProductImage.objects.filter(product=product).update(position=F('position')+1)
            image=ProductImage.objects.create(product=product,url=r.json()['secure_url'],alt=product.name)
    except (requests.RequestException,KeyError): return Response({'error':'Image upload failed.'},status=502)
    return Response(ImageSerializer(image).data,status=201)

@api_view(['GET'])
@permission_classes([permissions.AllowAny])
def health(request):
    with connection.cursor() as c: c.execute('SELECT 1')
    return Response({'status':'ok'})

@api_view(['POST'])
@permission_classes([permissions.IsAdminUser])
def create_category(request):
    class Input(serializers.Serializer): name=serializers.CharField(max_length=60)
    s=Input(data=request.data);s.is_valid(raise_exception=True)
    category,_=Category.objects.get_or_create(name=s.validated_data['name'])
    return Response({'id':category.pk,'name':category.name},status=201)
