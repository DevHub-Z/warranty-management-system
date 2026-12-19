from django.contrib import admin
from .models import Customer


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ('customer_id', 'name', 'phone', 'created_at')
    search_fields = ('customer_id', 'name', 'phone')
    readonly_fields = ('customer_id', 'created_at', 'updated_at')
    ordering = ('-created_at',)