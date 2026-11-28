from django.core.management.base import BaseCommand,CommandError
from django.conf import settings
from django.contrib.auth import get_user_model
from shop.models import Category,Product,ProductVariant,ProductImage
class Command(BaseCommand):
    help='Idempotently add sample jewellery. Does not create shared administrator credentials.'
    def add_arguments(self,parser): parser.add_argument("--with-demo-user",action="store_true")
    def handle(self,*args,**kwargs):
        if kwargs.get("with_demo_user"):
            if not settings.DEBUG: raise CommandError("Demo credentials may only be created with DEBUG=true.")
            if not get_user_model().objects.filter(username="demo").exists(): get_user_model().objects.create_user("demo","demo@example.test","CraftCartDemo!2026")
        products=[('Luna pearl necklace','Necklaces',249900,'A luminous freshwater-inspired pearl pendant on a delicate gold-tone chain. An understated companion for everyday moments.','photo-1599643477877-530eb83abc8e'),('Solstice hoops','Earrings',129900,'Sculptural golden hoops with a soft, brushed finish. Lightweight and made for effortless everyday styling.','photo-1630019852942-f89202989a4d'),('Dewdrop pendant','Necklaces',189900,'A single polished drop, suspended from a fine chain. Simple lines with a beautiful sense of movement.','photo-1611652022419-a9419f74343d'),('Petal stacking ring','Rings',99900,'A softly curved band inspired by opening petals. Wear alone or make it your own with a layered stack.','photo-1605100804763-247f67b3557e'),('Aurora bracelet','Bracelets',159900,'A warm golden chain with delicate detailing and an adjustable clasp. A little light around your wrist.','photo-1611591437281-460bfbe1220a'),('Celeste studs','Earrings',89900,'Small, luminous studs for days that call for a subtle sparkle. A thoughtful gift or a treat to keep.','photo-1535632066927-ab7c9ab60908')]
        for index,(name,category,price,description,photo) in enumerate(products):
            cat,_=Category.objects.get_or_create(name=category)
            p,_=Product.objects.get_or_create(name=name,defaults={'category':cat,'description':description,'featured':index<3})
            for j,label in enumerate(['Gold tone','Silver tone']):
                ProductVariant.objects.get_or_create(sku=f'CC-{index+1:03}-{j+1}',defaults={'product':p,'label':label,'price':price,'stock':12 if index!=5 else 4})
            ProductImage.objects.get_or_create(product=p,position=0,defaults={'url':f'https://images.unsplash.com/{photo}?auto=format&fit=crop&w=900&q=85','alt':name+' — illustrative jewellery photograph'})
        self.stdout.write('Seeded 6 sample products. Photographs are illustrative, not product guarantees.')
