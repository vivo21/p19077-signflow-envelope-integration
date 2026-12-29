from django.contrib import admin

from .models import CallbackEvent, Invoice, RedReversal, Taxpayer

admin.site.register(Taxpayer)
admin.site.register(Invoice)
admin.site.register(RedReversal)
admin.site.register(CallbackEvent)
