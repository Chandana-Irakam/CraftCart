from django.contrib import admin
from django.urls import path,include
from rest_framework.routers import DefaultRouter
from shop import views as v
router=DefaultRouter()
router.register('products',v.ProductViewSet,basename='products')
router.register('addresses',v.AddressViewSet,basename='addresses')
router.register('orders',v.OrderViewSet,basename='orders')
router.register('admin/products',v.SellerProductViewSet,basename='seller-products')
router.register('admin/variants',v.SellerVariantViewSet,basename='seller-variants')
router.register('admin/orders',v.SellerOrderViewSet,basename='seller-orders')
urlpatterns=[path('django-admin/',admin.site.urls),path('api/auth/me/',v.me),path('api/auth/<str:action>/',v.auth),path('api/categories/',v.categories),path('api/admin/categories/',v.create_category),path('api/cart/',v.cart),path('api/checkout/',v.checkout),path('api/orders/<uuid:pk>/cancel/',v.cancel_request),path('api/payments/simulate/',v.simulate),path('api/payments/verify/',v.verify),path('api/payments/webhook/',v.webhook),path('api/admin/summary/',v.summary),path('api/admin/orders/<uuid:pk>/fulfil/',v.fulfil),path('api/admin/images/',v.upload_image),path('api/health/',v.health),path('api/',include(router.urls))]
from django.urls import re_path
from .spa import frontend
urlpatterns += [re_path(r'^(?!api/|django-admin/|static/)(?P<path>.*)$',frontend)]
