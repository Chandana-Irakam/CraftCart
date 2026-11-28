from django.core.management.base import BaseCommand
from django.utils import timezone
from shop.models import Order
from shop.services import release_order
class Command(BaseCommand):
    help='Release inventory for expired unpaid orders; run every minute.'
    def handle(self,*args,**kwargs):
        count=0
        for pk in Order.objects.filter(payment_state='pending',expires_at__lte=timezone.now()).values_list('pk',flat=True): count+=release_order(pk)
        self.stdout.write(f'Released {count} reservations')
