# warranty/models.py

from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone


# ============================================================
# Supplier
# ============================================================
class Supplier(models.Model):
    """Supplier / vendor record."""

    name = models.CharField(max_length=200, unique=True)
    contact_person = models.CharField(max_length=200, blank=True)
    phone = models.CharField(max_length=20)
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Supplier"
        verbose_name_plural = "Suppliers"

    def __str__(self):
        return self.name


# ============================================================
# Warranty
# ============================================================
class Warranty(models.Model):
    """Warranty record with auto-generated invoice number and expiry."""

    DURATION_UNIT_CHOICES = [
        ('days', 'Days'),
        ('months', 'Months'),
        ('years', 'Years'),
    ]

    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('active', 'Active'),
        ('expired', 'Expired'),
        ('claimed', 'Claimed'),
    ]

    # --- Product Info ---
    product_name = models.CharField(max_length=200)
    brand = models.CharField(max_length=100, blank=True)
    model_number = models.CharField(max_length=100, blank=True)
    serial_number = models.CharField(max_length=100, unique=True)
    problem_description = models.TextField(help_text="Describe the issue or product condition.")
    quantity = models.PositiveIntegerField(default=1)

    # --- Supplier Info (assigned on approval) ---
    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.PROTECT,
        related_name='warranties',
        null=True,
        blank=True,
        help_text="Assigned during approval."
    )

    # --- Approval tracking ---
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='approved_warranties',
    )

    # --- Customer Info ---
    customer_name = models.CharField(max_length=200)
    customer_phone = models.CharField(max_length=20)
    customer_address = models.TextField(blank=True)

    # --- Warranty Info ---
    # ✅ purchase_date is OPTIONAL (blank=True, null=True)
    purchase_date = models.DateField(blank=True, null=True)
    duration_value = models.PositiveIntegerField(default=12)
    duration_unit = models.CharField(max_length=10, choices=DURATION_UNIT_CHOICES, default='months')
    expiry_date = models.DateField(editable=False, null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='pending')

    # --- Extra ---
    invoice_number = models.CharField(max_length=30, unique=True, editable=False, blank=True)
    note = models.TextField(blank=True)
    invoice_file = models.FileField(upload_to='invoices/', blank=True, null=True)

    # --- Customer Delivery ---
    delivered_to_customer = models.BooleanField(default=False)
    delivery_date = models.DateField(null=True, blank=True)
    delivery_note = models.TextField(blank=True)
    delivery_charge = models.DecimalField(
        max_digits=10, decimal_places=2,
        default=0, blank=True, null=True,
        help_text="Charge applied at delivery time."
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Warranty"
        verbose_name_plural = "Warranties"

    def __str__(self):
        return f"{self.invoice_number} - {self.product_name} ({self.customer_name})"

    # ---------- Invoice number ----------
    def generate_invoice_number(self):
        """Generate sequential invoice number: WRT-000001, WRT-000002, ..."""
        prefix = "WRT-"
        last = Warranty.objects.filter(
            invoice_number__startswith=prefix
        ).order_by('-id').first()
        if last and last.invoice_number:
            try:
                last_seq = int(last.invoice_number.replace(prefix, ''))
            except ValueError:
                last_seq = 0
        else:
            last_seq = 0
        return f"{prefix}{last_seq + 1:06d}"

    # ---------- Expiry calculation ----------
    def calculate_expiry(self):
        """Return expiry date from purchase_date + duration.
        Returns None if purchase_date is not set.
        """
        if not self.purchase_date:
            return None
        if self.duration_unit == 'days':
            return self.purchase_date + timedelta(days=self.duration_value)
        elif self.duration_unit == 'months':
            return self.purchase_date + timedelta(days=self.duration_value * 30)
        elif self.duration_unit == 'years':
            return self.purchase_date + timedelta(days=self.duration_value * 365)
        return None

    # ---------- Status auto-update ----------
    def update_status(self):
        """Auto-update status based on expiry (only for approved/active)."""
        if self.status in ('pending', 'claimed'):
            return
        if self.expiry_date and self.expiry_date < timezone.now().date():
            self.status = 'expired'
        elif self.status == 'expired':
            self.status = 'active'

    def save(self, *args, **kwargs):
        if not self.invoice_number:
            self.invoice_number = self.generate_invoice_number()
        self.expiry_date = self.calculate_expiry()
        self.update_status()
        super().save(*args, **kwargs)

    # ---------- Properties ----------
    @property
    def days_remaining(self):
        if not self.expiry_date:
            return 0
        delta = self.expiry_date - timezone.now().date()
        return max(delta.days, 0)

    @property
    def is_expired(self):
        return self.status == 'expired'

    @property
    def is_pending(self):
        return self.status == 'pending'

    @property
    def is_approved(self):
        return self.status == 'approved'

    @property
    def can_be_dispatched(self):
        return self.status == 'approved' and self.supplier_id is not None

    @property
    def is_ready_for_delivery(self):
        """True if not yet delivered AND all dispatch items reached 'supplier_to_shop' or beyond."""
        if self.delivered_to_customer:
            return False
        items = self.dispatch_items.all()
        if not items.exists():
            return False
        return all(it.status in ('supplier_to_shop', 'customer_delivered') for it in items)

    def sync_delivery_status(self):
        """Auto-mark delivered_to_customer if all dispatch items are delivered."""
        if self.is_ready_for_delivery:
            self.delivered_to_customer = True
            self.delivery_date = timezone.now().date()
            self.save(update_fields=['delivered_to_customer', 'delivery_date'])


# ============================================================
# Dispatch (Courier Trip) + DispatchItem (Product)
# ============================================================
class Dispatch(models.Model):
    """A courier trip for a supplier with multiple products."""

    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('in_courier', 'In Courier'),
        ('delivered', 'Delivered'),
    ]

    STATUS_FLOW = ['pending', 'in_courier', 'delivered']

    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.PROTECT,
        related_name='dispatches',
        null=True,
        blank=True,
        help_text="Set automatically for single-supplier dispatch; null for mixed."
    )

    courier_name = models.CharField(max_length=100)
    tracking_number = models.CharField(max_length=100, blank=True)
    dispatch_date = models.DateField(default=timezone.now)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    notes = models.TextField(blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Dispatch"
        verbose_name_plural = "Dispatches"

    def __str__(self):
        return f"{self.dispatch_number} — {self.courier_name} ({self.get_status_display()})"

    @property
    def dispatch_number(self):
        return f"DISP-{self.created_at.strftime('%Y%m%d')}-{self.pk:04d}"

    @property
    def total_products(self):
        return self.items.count()

    @property
    def total_qty(self):
        return sum(item.warranty.quantity for item in self.items.select_related('warranty'))

    def next_status(self):
        try:
            idx = self.STATUS_FLOW.index(self.status)
            if idx + 1 < len(self.STATUS_FLOW):
                return self.STATUS_FLOW[idx + 1]
        except ValueError:
            pass
        return None

    def next_status_display(self):
        nxt = self.next_status()
        return dict(self.STATUS_CHOICES).get(nxt, nxt) if nxt else None

    def can_advance(self):
        return self.status != 'delivered'

    def advance_status(self):
        nxt = self.next_status()
        if not nxt:
            return False
        self.status = nxt
        self.save(update_fields=['status', 'updated_at'])
        return True

    def sync_status_from_items(self):
        """Sync Dispatch.status field from items' statuses."""
        items = list(self.items.all())
        if not items:
            return
        statuses = {item.status for item in items}
        if statuses == {'customer_delivered'}:
            new_status = 'delivered'
        elif statuses <= {'pending'}:
            new_status = 'pending'
        else:
            new_status = 'in_courier'
        if self.status != new_status:
            self.status = new_status
            self.save(update_fields=['status', 'updated_at'])


class DispatchItem(models.Model):
    """A single warranty inside a dispatch, with supplier-wise tracking."""

    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('courier', 'In Courier'),
        ('supplier_received', 'Supplier Received'),
        ('supplier_to_shop', 'Supplier to Shop'),
        ('customer_delivered', 'Customer Delivered'),
    ]

    STATUS_FLOW = ['pending', 'courier', 'supplier_received', 'supplier_to_shop', 'customer_delivered']

    dispatch = models.ForeignKey(
        Dispatch,
        on_delete=models.CASCADE,
        related_name='items',
    )
    warranty = models.ForeignKey(
        Warranty,
        on_delete=models.CASCADE,
        related_name='dispatch_items',
    )
    delivery_charge = models.DecimalField(
        max_digits=10, decimal_places=2,
        default=0, blank=True, null=True,
        help_text="Charge applied at delivery time."
    )
    old_serial_number = models.CharField(max_length=100, blank=True)
    new_serial_number = models.CharField(max_length=100, blank=True)
    is_replaced = models.BooleanField(default=False)
    note = models.CharField(max_length=255, blank=True)

    # Supplier-wise tracking
    status = models.CharField(max_length=25, choices=STATUS_CHOICES, default='pending')
    status_updated_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']
        verbose_name = "Dispatch Item"
        verbose_name_plural = "Dispatch Items"

    def __str__(self):
        return f"{self.warranty.invoice_number} — {self.old_serial_number}"

    def save(self, *args, **kwargs):
        if not self.old_serial_number and self.warranty_id:
            self.old_serial_number = self.warranty.serial_number
        super().save(*args, **kwargs)

    def next_status(self):
        try:
            idx = self.STATUS_FLOW.index(self.status)
            if idx + 1 < len(self.STATUS_FLOW):
                return self.STATUS_FLOW[idx + 1]
        except ValueError:
            pass
        return None

    def next_status_display(self):
        nxt = self.next_status()
        return dict(self.STATUS_CHOICES).get(nxt, nxt) if nxt else None

    def can_advance(self):
        return self.status != 'customer_delivered'

    def advance_status(self):
        nxt = self.next_status()
        if not nxt:
            return False
        self.status = nxt
        self.status_updated_at = timezone.now()
        self.save(update_fields=['status', 'status_updated_at'])
        try:
            self.dispatch.sync_status_from_items()
        except Exception:
            pass
        return True

    @property
    def status_step(self):
        try:
            return self.STATUS_FLOW.index(self.status) + 1
        except ValueError:
            return 0

    @property
    def needs_replacement_form(self):
        return self.status == 'supplier_received'


# ============================================================
# Shop Settings (Singleton)
# ============================================================
class ShopSettings(models.Model):
    """Shop info for invoices. Only one row should exist."""

    name = models.CharField(max_length=200, default="WarrantyMS")
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=50, blank=True)
    email = models.EmailField(blank=True)
    footer_note = models.CharField(
        max_length=255,
        default="This is a computer-generated invoice. No signature required.",
    )

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Shop Settings"
        verbose_name_plural = "Shop Settings"

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


# ============================================================
# Courier
# ============================================================
class Courier(models.Model):
    """Courier service company."""

    name = models.CharField(max_length=200, unique=True)
    phone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)
    tracking_url = models.URLField(
        blank=True,
        help_text="Optional tracking URL, e.g., https://sundarbancourier.com/track"
    )
    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Courier"
        verbose_name_plural = "Couriers"

    def __str__(self):
        return self.name


# ============================================================
# Activity Log (Global History)
# ============================================================
class ActivityLog(models.Model):
    """Track all user actions for global history."""

    ACTION_CHOICES = [
        ('warranty_add', 'Warranty Added'),
        ('warranty_approve', 'Warranty Approved'),
        ('warranty_delete', 'Warranty Deleted'),
        ('warranty_deliver', 'Warranty Delivered'),
        ('dispatch_create', 'Dispatch Created'),
        ('dispatch_update', 'Dispatch Updated'),
        ('dispatch_delete', 'Dispatch Deleted'),
        ('supplier_add', 'Supplier Added'),
        ('supplier_update', 'Supplier Updated'),
        ('supplier_delete', 'Supplier Deleted'),
        ('courier_add', 'Courier Added'),
        ('courier_update', 'Courier Updated'),
        ('courier_delete', 'Courier Deleted'),
        ('profile_update', 'Profile Updated'),
        ('password_change', 'Password Changed'),
        ('user_create', 'User Created'),
        ('user_delete', 'User Deleted'),
        ('settings_update', 'Settings Updated'),
        ('database_clear', 'Database Cleared'),
        ('backup_import', 'Backup Imported'),
        ('other', 'Other'),
    ]

    action = models.CharField(max_length=30, choices=ACTION_CHOICES)
    description = models.TextField(blank=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='activities',
    )
    related_object_type = models.CharField(max_length=50, blank=True)
    related_object_id = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Activity Log"
        verbose_name_plural = "Activity Logs"

    def __str__(self):
        return f"[{self.created_at:%d %b %Y %H:%M}] {self.get_action_display()} — {self.description[:50]}"

# ===================ENd==========================
    