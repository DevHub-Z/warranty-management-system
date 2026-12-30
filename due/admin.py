from django.contrib import admin
from unfold.admin import ModelAdmin
from django.utils.html import format_html

from .models import Customer, Due, DuePayment, DueItem
from .forms import (
    CustomerAdminForm,
    DueAdminForm,
    DuePaymentAdminForm,
    DueItemAdminForm,
)


class DueItemInline(admin.TabularInline):
    model = DueItem
    form = DueItemAdminForm
    extra = 0
    readonly_fields = ('total',)


class DuePaymentInline(admin.TabularInline):
    model = DuePayment
    form = DuePaymentAdminForm
    extra = 0
    fields = ('amount', 'payment_method', 'paid_at', 'note')
    readonly_fields = ()      # paid_at readonly নয়
    can_delete = True

# ============================================================
# CUSTOMER
# ============================================================
@admin.register(Customer)
class CustomerAdmin(ModelAdmin):
    form = CustomerAdminForm
    list_display = ('customer_id', 'name', 'phone', 'address_display', 'created_at')
    search_fields = ('customer_id', 'name', 'phone', 'address')
    readonly_fields = ('customer_id', 'created_at', 'updated_at')
    ordering = ('-created_at',)
    list_per_page = 25

    fieldsets = (
        ('Customer Info', {
            'fields': ('customer_id', 'name', 'phone', 'address')
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )

    @admin.display(description='Address')
    def address_display(self, obj):
        return (obj.address or '—')[:40]


# ============================================================
# DUE
# ============================================================
@admin.register(Due)
class DueAdmin(ModelAdmin):
    form = DueAdminForm
    list_display = (
        'id', 'customer', 'amount', 'paid_display', 'remaining_display',
        'invoice_ref', 'due_date', 'status', 'created_at'
    )
    search_fields = ('customer__name', 'customer__phone', 'invoice_ref', 'description')
    list_filter = ('due_date', 'expected_date', 'created_at')
    readonly_fields = ('created_at', 'updated_at', 'paid_display', 'remaining_display')
    ordering = ('-created_at',)
    autocomplete_fields = ('customer',)
    list_per_page = 25

    inlines = [DueItemInline, DuePaymentInline]

    fieldsets = (
        ('Customer & Amount', {
            'fields': ('customer', 'amount', 'invoice_ref')
        }),
        ('Dates', {
            'fields': ('due_date', 'expected_date')
        }),
        ('Details', {
            'fields': ('description', 'remarks')
        }),
        ('Summary', {
            'fields': ('paid_display', 'remaining_display'),
            'classes': ('collapse',)
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )

    @admin.display(description='Paid')
    def paid_display(self, obj):
        return format_html('৳{}', f'{obj.paid_amount:.2f}')

    @admin.display(description='Remaining')
    def remaining_display(self, obj):
        return format_html('৳{}', f'{obj.remaining:.2f}')

    @admin.display(description='Status')
    def status(self, obj):
        return obj.status


# ============================================================
# DUE PAYMENT (collection)
# ============================================================
@admin.register(DuePayment)
class DuePaymentAdmin(ModelAdmin):
    form = DuePaymentAdminForm
    list_display = (
        'id', 'customer', 'due', 'amount', 'payment_method',
        'paid_at', 'note_display'
    )
    search_fields = ('customer__name', 'customer__phone', 'note')
    list_filter = ('payment_method', 'paid_at', 'created_at')
    readonly_fields = ('created_at',)
    ordering = ('-paid_at',)
    autocomplete_fields = ('customer', 'due')
    date_hierarchy = 'paid_at'
    list_per_page = 25

    fieldsets = (
        ('Payment Info', {
            'fields': ('customer', 'due', 'amount', 'payment_method', 'paid_at')
        }),
        ('Note', {
            'fields': ('note',)
        }),
        ('Timestamps', {
            'fields': ('created_at',),
            'classes': ('collapse',)
        }),
    )

    @admin.display(description='Note')
    def note_display(self, obj):
        return (obj.note or '—')[:40]


# ============================================================
# DUE ITEM
# ============================================================
@admin.register(DueItem)
class DueItemAdmin(ModelAdmin):
    form = DueItemAdminForm
    list_display = ('id', 'due', 'product_name', 'qty', 'price', 'total', 'created_at')
    search_fields = ('product_name', 'due__customer__name')
    readonly_fields = ('total', 'created_at')
    ordering = ('id',)
    autocomplete_fields = ('due',)
    list_per_page = 25