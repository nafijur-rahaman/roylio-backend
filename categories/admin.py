from django.contrib import admin

from utils.admin import ReadOnlyAdmin
from .models import Category

admin.site.register(Category, ReadOnlyAdmin)
