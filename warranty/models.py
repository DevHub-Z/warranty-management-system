from django.db import models
from django.utils import timezone
from datetime import timedelta
from django.conf import settings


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
    purchase_date = models.DateField(default=timezone.now)
    duration_value = models.PositiveIntegerField(default=12)
    duration_unit = models.CharField(max_length=10, choices=DURATION_UNIT_CHOICES, default='months')
    expiry_date = models.DateField(editable=False, null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='pending')

    # --- Extra ---
    invoice_number = models.CharField(max_length=30, unique=True, editable=False, blank=True)
    note = models.TextField(blank=True)
    invoice_file = models.FileField(upload_to='invoices/', blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Warranty"
        verbose_name_plural = "Warranties"

    def __str__(self):
        return f"{self.invoice_number} - {self.product_name} ({self.customer_name})"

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

    def calculate_expiry(self):
        if not self.purchase_date:
            return None
        if self.duration_unit == 'days':
            return self.purchase_date + timedelta(days=self.duration_value)
        elif self.duration_unit == 'months':
            return self.purchase_date + timedelta(days=self.duration_value * 30)
        elif self.duration_unit == 'years':
            return self.purchase_date + timedelta(days=self.duration_value * 365)
        return None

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


# ============================================================
# Dispatch (Courier Trip) + DispatchItem (Product)
# ============================================================
# ============================================================
# Dispatch (Courier Trip) + DispatchItem (Product)
# ============================================================
class Dispatch(models.Model):
    """A courier trip for a single supplier with multiple products."""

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
    null=True,          # ← যোগ করুন
    blank=True,         # ← যোগ করুন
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


class DispatchItem(models.Model):
    """A single warranty inside a dispatch."""

    dispatch = models.ForeignKey(
        Dispatch,
        on_delete=models.CASCADE,
        related_name='items',
    )
    warranty = models.ForeignKey(
        Warranty,
        on_delete=models.PROTECT,
        related_name='dispatch_items',
    )
    old_serial_number = models.CharField(max_length=100, blank=True)
    note = models.CharField(max_length=255, blank=True)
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


# ============================================================
# Shop Settings (Singleton)
# ============================================================
class ShopSettings(models.Model):
    """Shop info for invoices. Only one row should exist."""

    name = models.CharField(max_length=200, default="WarrantyMS")
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=50, blank=True)
    email = models.EmailField(blank=True)
    logo = models.ImageField(upload_to='shop/', blank=True, null=True)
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
        # Enforce singleton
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

