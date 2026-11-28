from django.core.management.base import BaseCommand,CommandError
from django.db import transaction
from shop.models import Order,Payment,OrderStatusHistory
from shop.services import provider_request
class Command(BaseCommand):
    help='Attach a provider order after an ambiguous creation timeout. Verify receipt/amount before linking.'
    def add_arguments(self,p):
        p.add_argument('order_id');p.add_argument('provider_order_id')
    def handle(self,*args,**opts):
        data=provider_request('GET','orders/'+opts['provider_order_id'])
        with transaction.atomic():
            order=Order.objects.select_for_update().get(pk=opts['order_id'])
            payment=Payment.objects.select_for_update().get(order=order)
            if data.get('receipt')!=order.id.hex or data.get('amount')!=order.total or data.get('currency')!='INR': raise CommandError('Provider order does not match the saved order snapshot.')
            if payment.provider_order_id and payment.provider_order_id!=data['id']: raise CommandError('A different provider order is already attached.')
            payment.provider_order_id=data['id']
            if payment.state not in ('captured','reconciliation'):payment.state='ready'
            payment.save();OrderStatusHistory.objects.create(order=order,status='Provider order reconciled')
        self.stdout.write('Order linked. Retry the verified webhook or customer payment verification; stock is not consumed here.')
