from django.contrib import admin
from unfold.admin import ModelAdmin  # পরিবর্তন: admin.ModelAdmin থেকে unfold.admin.ModelAdmin
from .models import Customer, Due, DuePayment, DueItem


@admin.register(Customer)
class CustomerAdmin(ModelAdmin):  # পরিবর্তন
    list_display = ('customer_id', 'name', 'phone', 'created_at')
    search_fields = ('customer_id', 'name', 'phone')
    readonly_fields = ('customer_id', 'created_at', 'updated_at')
    ordering = ('-created_at',)


@admin.register(Due)
class DueAdmin(ModelAdmin):  # পরিবর্তন
    list_display = ('id', 'customer', 'amount', 'invoice_ref', 'due_date', 'status', 'created_at')
    search_fields = ('customer__name', 'customer__phone', 'invoice_ref', 'description')
    list_filter = ('due_date', 'created_at')
    readonly_fields = ('created_at', 'updated_at')
    ordering = ('-created_at',)
    autocomplete_fields = ('customer',)

    def status(self, obj):
        return obj.status
    status.short_description = 'Status'


@admin.register(DuePayment)
class DuePaymentAdmin(ModelAdmin):  # পরিবর্তন
    list_display = ('id', 'customer', 'due', 'amount', 'payment_method', 'paid_at')
    search_fields = ('customer__name', 'customer__phone', 'note')
    list_filter = ('payment_method', 'paid_at')
    readonly_fields = ('created_at',)
    ordering = ('-paid_at',)
    autocomplete_fields = ('customer', 'due')


@admin.register(DueItem)
class DueItemAdmin(ModelAdmin):  # পরিবর্তন
    list_display = ('id', 'due', 'product_name', 'qty', 'price', 'total')
    search_fields = ('product_name', 'due__customer__name')
    readonly_fields = ('total', 'created_at')
    ordering = ('id',)
    autocomplete_fields = ('due',)