from django.contrib import admin

from utils.admin import ReadOnlyAdmin
from .models import Payment, PaymentTransaction

admin.site.register(Payment, ReadOnlyAdmin)
admin.site.register(PaymentTransaction, ReadOnlyAdmin)
