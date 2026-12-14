from django.contrib import admin
from .models import Warranty, Supplier, ShopSettings, Dispatch, DispatchItem


# ============================================================
# Warranty Admin
# ============================================================
@admin.register(Warranty)
class WarrantyAdmin(admin.ModelAdmin):
    list_display = (
        'invoice_number', 'product_name', 'customer_name',
        'customer_phone', 'supplier', 'status', 'expiry_date', 'created_at',
    )
    list_filter = ('status', 'duration_unit', 'created_at')
    search_fields = (
        'invoice_number', 'product_name', 'serial_number',
        'customer_name', 'customer_phone', 'supplier__name',
    )
    readonly_fields = ('invoice_number', 'expiry_date', 'approved_at', 'created_at', 'updated_at')
    date_hierarchy = 'created_at'
    ordering = ('-created_at',)
    list_select_related = ('supplier',)


# ============================================================
# Supplier Admin
# ============================================================
@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):
    list_display = ('name', 'contact_person', 'phone', 'email', 'is_active', 'created_at')
    list_filter = ('is_active', 'created_at')
    search_fields = ('name', 'contact_person', 'phone', 'email')
    list_editable = ('is_active',)
    ordering = ('-created_at',)


# ============================================================
# DispatchItem Inline
# ============================================================
class DispatchItemInline(admin.TabularInline):
    model = DispatchItem
    extra = 1
    fields = ('warranty', 'old_serial_number', 'note')
    readonly_fields = ('old_serial_number',)
    autocomplete_fields = ('warranty',)


# ============================================================
# Dispatch Admin
# ============================================================
@admin.register(Dispatch)
class DispatchAdmin(admin.ModelAdmin):
    list_display = (
        'dispatch_number_display', 'supplier', 'courier_name',
        'tracking_number', 'dispatch_date', 'status', 'total_products', 'created_at',
    )
    list_filter = ('status', 'dispatch_date', 'created_at', 'supplier')
    search_fields = (
        'courier_name', 'tracking_number', 'supplier__name',
        'items__warranty__invoice_number',
    )
    readonly_fields = ('created_at', 'updated_at')
    date_hierarchy = 'created_at'
    ordering = ('-created_at',)
    list_select_related = ('supplier',)
    inlines = [DispatchItemInline]

    def dispatch_number_display(self, obj):
        return obj.dispatch_number
    dispatch_number_display.short_description = 'Dispatch #'

    def total_products(self, obj):
        return obj.total_products
    total_products.short_description = 'Products'


# ============================================================
# Shop Settings Admin (Singleton)
# ============================================================
@admin.register(ShopSettings)
class ShopSettingsAdmin(admin.ModelAdmin):
    list_display = ('name', 'phone', 'email', 'updated_at')

    def has_add_permission(self, request):
        return not ShopSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

# ============================================================
from .models import Courier


@admin.register(Courier)
class CourierAdmin(admin.ModelAdmin):
    list_display = ('name', 'phone', 'email', 'is_active', 'created_at')
    list_filter = ('is_active', 'created_at')
    search_fields = ('name', 'phone', 'email')
    list_editable = ('is_active',)
    ordering = ('-created_at',)

# ============================================================

